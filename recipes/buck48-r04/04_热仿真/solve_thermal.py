"""Four-layer finite-volume thermal model from the same native PCB copper export."""

import argparse
import csv
from hashlib import sha256
import importlib.util
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
import numpy as np
from scipy import sparse
from scipy.sparse.linalg import spsolve
import shapely as geo


COPPER_K = 385.0
FR4_XY_K = 0.35
FR4_Z_K = 0.30
VIA_PLATING_MM = 0.025
SOLDER_K = 50.0
SOLDER_THICKNESS_M = 0.00008
U1_JUNCTION_PAD_K_PER_W = 4.3
U1_SOLDER_WET_AREA_FRACTION = 0.70
U1_MASK_OPENING_MM = (2.71, 3.40)
SIGMA = 5.670374419e-8


def intersect_grid(shape, xx, yy, step, samples=4):
    if shape.is_empty:
        return np.zeros_like(xx)
    block = np.zeros_like(xx)
    for row in range(samples):
        for col in range(samples):
            ox = ((col + .5) / samples - .5) * step
            oy = ((row + .5) / samples - .5) * step
            block += geo.intersects_xy(shape, xx + ox, yy + oy)
    return block / samples**2


def pad_figure(data, reference, filled):
    pads = [filled(p["polygons"]) for p in data["pads"] if p["pad"].startswith(reference + ".") and p["layer"] == "F.Cu"]
    if not pads:
        raise ValueError(f"No front copper for thermal source {reference}")
    return geo.union_all(pads)


def build(data, model, spec, mesh_mm):
    outline = model.filled(data["outline"])
    xmin, ymin, xmax, ymax = outline.bounds
    nx, ny = int(np.ceil((xmax - xmin) / mesh_mm)), int(np.ceil((ymax - ymin) / mesh_mm))
    # Equal square cells extend ~half a cell around the physical outline. Domain
    # selection and subcell copper coverage are both evaluated on exact KiCad geometry.
    x_arr = xmin + (np.arange(nx) + .5) * mesh_mm
    y_arr = ymin + (np.arange(ny) + .5) * mesh_mm
    xx, yy = np.meshgrid(x_arr, y_arr)
    board = geo.intersects_xy(outline, xx, yy)
    for hole in data["holes"]:
        board &= ~geo.intersects_xy(geo.Point(hole["at"]).buffer(hole["drill_mm"]/2), xx, yy)
    below_mask = board.copy()
    layers = list(data["stack"]["copper"])
    known = model.geometry(data)
    copper = []
    areas = {}
    for layer in layers:
        combined = geo.union_all([value for (net, name), value in known.items() if name == layer]).intersection(outline)
        copper.append(intersect_grid(combined, xx, yy, mesh_mm))
        areas[layer] = combined.area

    indices = np.arange(len(layers)*nx*ny).reshape((len(layers), ny, nx))
    coord_a, coord_b, gain = [], [], []

    def connect(ai, bi, kij):
        coord_a.extend(np.atleast_1d(ai))
        coord_b.extend(np.atleast_1d(bi))
        gain.extend(np.broadcast_to(kij, np.atleast_1d(ai).shape))

    dims = data["stack"]["copper"]
    z = [dims[layer]["z_mm"] for layer in layers]
    dz_gap = np.diff(z) * 1e-3
    copper_t = np.array([dims[layer]["copper_mm"] for layer in layers])*1e-3
    plate_gaps = np.array([p["thickness_mm"] for p in data["stack"]["dielectric"]]) * 1e-3
    fr4_t = (np.r_[0, plate_gaps] + np.r_[plate_gaps, 0])/2
    for idx, fill in enumerate(copper):
        cell_g = COPPER_K * copper_t[idx] * fill + FR4_XY_K * (fr4_t[idx] + copper_t[idx]*(1-fill))
        for side, other in [((slice(None), slice(None, -1)), (slice(None), slice(1, None))),
                            ((slice(None, -1), slice(None)), (slice(1, None), slice(None)))]:
            valid = board[side] & board[other]
            g_a, g_b = cell_g[side][valid], cell_g[other][valid]
            connect(indices[idx][side][valid], indices[idx][other][valid], 2*g_a*g_b/(g_a+g_b))

    cell_area = (mesh_mm*1e-3)**2
    for idx, dielectric in enumerate(plate_gaps):
        denominator = dielectric / FR4_Z_K
        denominator += (copper_t[idx]/2 + copper_t[idx+1]/2) / COPPER_K
        connect(indices[idx, board], indices[idx+1, board], cell_area/denominator)

    coupled_vias = []
    for via in data["vias"]:
        vx, vy = via["at"]
        # A through-hole pad may coincide with a removed drill cell. Use its nearest active substrate node.
        distance = np.where(board, (xx-vx)**2 + (yy-vy)**2, np.inf)
        iy, ix = np.unravel_index(np.argmin(distance), distance.shape)
        area_m2 = np.pi * VIA_PLATING_MM * (via["drill_mm"] + VIA_PLATING_MM) * 1e-6
        arc = [layers.index(layer) for layer in via["layers"]]
        for idx in range(arc[0], arc[-1]):
            connect(indices[idx, iy, ix], indices[idx+1, iy, ix], COPPER_K*area_m2/dz_gap[idx])
        if via["net"].lower() in ("gnd", "/gnd"):
            coupled_vias.append(via["at"])

    for reference in spec["shadow_refs"]:
        xmin, ymin, xmax, ymax = data["footprints"][reference]["bounds"]
        board_shadow = (xx >= xmin) & (xx <= xmax) & (yy >= ymin) & (yy <= ymax)
        below_mask &= ~board_shadow
    top, bottom = below_mask, board
    a, b, g = np.array(coord_a), np.array(coord_b), np.array(gain)
    dimension = len(layers)*nx*ny
    conduction = sparse.coo_matrix((np.r_[g,g,-g,-g], (np.r_[a,b,a,b], np.r_[a,b,b,a])),
                                   shape=(dimension, dimension)).tocsr()
    cool_surface = np.zeros_like(indices, dtype=float)
    cool_surface[0, top] = cell_area
    cool_surface[-1, bottom] = cell_area
    used = indices[:, board].ravel()
    compact = conduction[used, :][:, used]
    powers, monitor = {}, {}
    for ref in spec["sources"]:
        shape = pad_figure(data, ref, model.filled)
        if ref in ("U1", "D1"):
            reference_pad = {"U1": "U1.9", "D1": "D1.1"}[ref]
            parts = [model.filled(p["polygons"]) for p in data["pads"]
                     if p["pad"] == reference_pad and p["layer"] == "F.Cu"]
            if len(parts) != 1 or parts[0].area < 0.5:
                raise ValueError(f"{ref} requires a valid front heat contact {reference_pad}")
            shape = parts[0]
            if ref == "U1":
                # The selected footprint has oversized copper beyond the paste/mask opening.
                # Couple packaged heat through the 2.71 mm × 3.4 mm opening, leaving edge vias covered.
                x0, y0, x1, y1 = shape.bounds
                x, y = (x1+x0)/2, (y1+y0)/2
                width, height = U1_MASK_OPENING_MM
                if x1-x0 > y1-y0:
                    width, height = height, width
                shape = shape.intersection(geo.box(x-width/2, y-height/2, x+width/2, y+height/2))
        weights = intersect_grid(shape, xx, yy, mesh_mm)*board
        if not weights.sum():
            raise ValueError(f"Mesh missed {ref}")
        weights /= weights.sum()
        volume = np.zeros_like(cool_surface)
        volume[0, :, :] = weights
        powers[ref] = volume.ravel()[used]
        monitor[ref] = {"weights": weights, "area_mm2": shape.area}
    # Spread the board/connector remainder equally into two exposed outer faces.
    background = np.zeros_like(cool_surface)
    background[0, board] = 1 / (2*board.sum())
    background[-1, board] = background[0, board]
    powers["pcb_spread"] = background.ravel()[used]
    return dict(matrix=compact, surface=cool_surface.ravel()[used], used=used, board=board, mesh_mm=mesh_mm,
                xy=(xx, yy), dims=indices.shape, gnd_vias_mm=coupled_vias, areas_mm2=areas,
                basis=powers, monitor=monitor)


def simulate(net, loss, boundary, ambient_C):
    total_power = sum(loss.values())
    load = sum(net["basis"][name]*power for name, power in loss.items())
    if abs(total_power - load.sum()) > 1e-9:
        raise ValueError("Heat sources fail the watt balance")
    surf = net["surface"]
    ambient_K = ambient_C + 273.15
    rise_K = np.zeros_like(load)
    for iteration in range(30):
        temp = ambient_K + rise_K
        rad_h = boundary["emissivity"]*SIGMA*(temp+ambient_K)*(temp**2+ambient_K**2)
        net_cooling = (boundary["h_W_m2K"]+rad_h)*surf
        found = spsolve(net["matrix"]+sparse.diags(net_cooling), load)
        if abs(found-rise_K).max()<1e-6:
            break
        rise_K = found
    else:
        raise ValueError("Radiation iterations did not converge")
    ambient_extra = net.get("conductive_sink_to_ambient_W_K")
    sink_W = float(ambient_extra @ found) if ambient_extra is not None else 0.
    heat_balance = sum(net_cooling*found) + sink_W
    if abs(heat_balance - total_power) > 1e-7:
        raise ValueError(f"Thermal watt balance residual {heat_balance-total_power}")
    extended = np.full(np.prod(net["dims"]), np.nan)
    extended[net["used"]] = found
    values = extended.reshape(net["dims"])
    top = np.nan_to_num(values[0])
    results = {}
    for name, monitor in net["monitor"].items():
        weight = monitor["weights"]
        max_pad = top[weight>0].max()
        avg_pad = np.sum(top*weight)
        measure, extra = "PCB copper at the indicated pads", 0
        if name == "U1":
            solder = SOLDER_THICKNESS_M/(SOLDER_K*monitor["area_mm2"]*1e-6*U1_SOLDER_WET_AREA_FRACTION)
            extra = loss[name]*(U1_JUNCTION_PAD_K_PER_W+solder)
            measure = "junction estimated from exposed-pad hotspot + TI RthetaJC(bottom) + solder thickness"
        elif name == "D1":
            extra = loss[name]*18.0
            measure = "junction estimated from cathode solder point + Nexperia RthetaJ-sp max"
        elif name == "L1":
            extra = loss[name]*boundary["inductor_winding_pad_K_W"]
            measure = "inductor winding hotspot estimate with winding-to-pad sensitivity assumption"
        peak = max_pad+extra
        results[name] = dict(power_W=loss[name], average_pad_rise_K=float(avg_pad), peak_pad_rise_K=float(max_pad),
                             metric=measure, rise_K=float(peak), temperature_C=float(ambient_C+peak),
                             margin_to_40K=float(40-peak) if name in ("U1", "D1", "L1") else None,
                             package_increment_K=float(extra),
                             area_mm2=monitor["area_mm2"])
        if name == "L1":
            results[name]["max_winding_to_pad_K_W_to_meet_40K"] = float((40 - max_pad) / loss[name])
        if name == "U1":
            results[name]["margin_to_TI_max_junction_150C"] = float(150 - ambient_C - peak)
        if name == "D1":
            results[name]["margin_to_Nexperia_max_junction_175C"] = float(175 - ambient_C - peak)
    record = dict(total_W=total_power, heat_balance_W=float(heat_balance), peak_board_rise_K=float(np.nanmax(values)),
                  components=results)
    if ambient_extra is not None:
        record['conductive_sink_W'] = sink_W
    return record, values


def draw(data, net, values, spec, scenario, path):
    x, y = net["xy"]
    fig, axs = plt.subplots(1, 2, figsize=(11.4, 5.0), layout="constrained")
    top, bottom = values[0], values[-1]
    half = net["mesh_mm"] / 2
    extent = [x.min()-half, x.max()+half, y.max()+half, y.min()-half]
    for side, image, ax in zip(("Top board surface", "Bottom board surface"), (top, bottom), axs):
        color = ax.imshow(image, cmap="inferno", extent=extent, origin="upper",
                          vmin=np.floor(np.nanmin(values)), vmax=np.ceil(np.nanmax(values)))
        ax.set_title(side)
        ax.set_xlabel("X / mm")
        ax.set_ylabel("Y / mm")
        if side == "Top board surface":
            for ref in ("U1", "L1", "D1"):
                if ref not in spec["sources"]:
                    continue
                x0, y0, x1, y1 = data["footprints"][ref]["bounds"]
                ax.add_patch(Rectangle((x0,y0),x1-x0,y1-y0, fill=False, lw=1.4, color="white"))
                if ref == "U1":
                    ax.text(x0-1.5,(y0+y1)/2,ref,color="white",va="center",ha="right",fontweight="bold")
                else:
                    ax.text(x0+(x1-x0)/2,y0-1.5,ref,color="white",ha="center",fontweight="bold")
    fig.colorbar(color, ax=axs, label="Rise above ambient / K", shrink=0.9)
    fig.suptitle(f"48 V to 24 V buck | 20 W | {scenario} | ambient {spec['ambient_C']:g} C", fontweight="bold")
    fig.savefig(path, dpi=160)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("geometry", type=Path)
    parser.add_argument("thermal_spec", type=Path)
    parser.add_argument("--output", type=Path, default=Path(__file__).parent)
    parser.add_argument("--meshes-mm", nargs="+", type=float, default=[0.8, 0.50, 0.32])
    args = parser.parse_args()
    geo_bytes, spec_bytes = args.geometry.read_bytes(), args.thermal_spec.read_bytes()
    geom, spec = json.loads(geo_bytes), json.loads(spec_bytes)
    path = Path(__file__).resolve().parent.parent / "02_PCB_寄生" / "extract_parasitics.py"
    loader = importlib.util.spec_from_file_location("copper_geometry", path)
    helper = importlib.util.module_from_spec(loader)
    loader.loader.exec_module(helper)
    results = []
    headroom = None
    for mesh in args.meshes_mm:
        net = build(geom, helper, spec, mesh)
        for name, scenario in spec["cases"].items():
            power = spec["loss_scenarios_W"][scenario["losses"]]
            result, values = simulate(net, power, scenario, spec["ambient_C"])
            result.update(dict(mesh_mm=mesh, scenario=name, boundary=scenario))
            results.append(result)
            print(mesh, name, result["total_W"], {k: round(v["rise_K"], 2) for k,v in result["components"].items() if k in ("U1","L1")})
            if mesh == args.meshes_mm[-1]:
                draw(geom, net, values, spec, name, args.output/f"{name}.png")
                if name == "upper_h5" and scenario["emissivity"] == 0 and "L1" in power:
                    increase_W = 0.05
                    perturbed = dict(power, L1=power["L1"]+increase_W)
                    higher, _ = simulate(net, perturbed, scenario, spec["ambient_C"])
                    candidates = {}
                    for ref in ("U1", "L1", "D1"):
                        if ref not in higher["components"]:
                            continue
                        original = result["components"][ref]
                        slope = (higher["components"][ref]["rise_K"]-original["rise_K"]) / increase_W
                        candidates[ref] = {"d_temperature_K_per_incremental_L1_W":slope,
                                           "L1_total_W_at_40K":power["L1"] + original["margin_to_40K"]/slope}
                    headroom = {"scenario":name, "baseline_l1_total_W":power["L1"], "slots":candidates}
    result = {"board_name":geom["board_name"], "board_sha256":geom["board_sha256"],
              "geometry_sha256":sha256(geo_bytes).hexdigest(),
              "thermal_input_sha256":sha256(spec_bytes).hexdigest(),
              "method":"four copper sheet finite-volume thermal solve, native rasterized copper & FR-4, explicit plated barrels, case-bottom coupling and configurable convection/radiation",
              "ambient_C":spec["ambient_C"], "copper_area_mm2":net["areas_mm2"],
              "cool_surface_mm2":float(net["surface"].sum()*1e6), "gnd_vias_mm":net["gnd_vias_mm"],
              "temperatures":results, "L1_headroom":headroom}
    (args.output/"thermal-results.json").write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    with (args.output/"thermal-summary.csv").open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["Scenario", "Ref", "Power / W", "Pad rise / K", "Component temperature metric",
                         "Estimate / C", "Rise / K", "Margin to 40K / K"])
        for row in results:
            if row["mesh_mm"] != args.meshes_mm[-1]:
                continue
            for ref, value in row["components"].items():
                writer.writerow([row["scenario"],ref,value["power_W"],value["peak_pad_rise_K"],
                                 value["metric"], value["temperature_C"], value["rise_K"], value["margin_to_40K"]])


if __name__ == "__main__":
    main()
