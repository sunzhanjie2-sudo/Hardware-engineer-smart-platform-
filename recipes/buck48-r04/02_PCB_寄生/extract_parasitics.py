"""Rasterized DC copper sheet extraction plus 3D Neumann inductance projection."""

import argparse
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
from scipy import sparse
from scipy.sparse import csgraph
from scipy.sparse.linalg import spsolve
from scipy.signal import fftconvolve
import shapely as geo


COPPER_RHO = 1.724e-8
VIA_PLATING_MM = 0.025
EPSILON_0 = 8.85419e-12


def filled(polygons):
    return geo.union_all([geo.make_valid(geo.Polygon(p["shell"], p["holes"])) for p in polygons])


def geometry(data):
    shapes = {}

    def store(item, shape):
        shapes.setdefault((item["net"], item["layer"]), []).append(shape)

    for row in data["tracks"]:
        store(row, geo.LineString([row["start"], row["end"]]).buffer(row["width_mm"] / 2))
    for row in data["pads"] + data["filled_zones"]:
        store(row, filled(row["polygons"]))
    for row in data["via_pads"]:
        store(row, geo.Point(row["at"]).buffer(row["radius_mm"]))
    return {key: geo.union_all(shapes[key]) for key in shapes}


class Projection:
    def __init__(self, data, shapes, step):
        self.data, self.shapes, self.step = data, shapes, step
        self.layers = list(data["stack"]["copper"])
        self.z = np.array([data["stack"]["copper"][layer]["z_mm"] for layer in self.layers])
        self.t = np.array([data["stack"]["copper"][layer]["copper_mm"] for layer in self.layers])
        _, _, width, height = filled(data["outline"]).bounds
        self.width, self.height = int(np.ceil(width / step)), int(np.ceil(height / step))
        self.x, self.y = np.meshgrid((np.arange(self.width) + 0.5) * step, (np.arange(self.height) + 0.5) * step)
        self.plane_shape = (self.height, self.width)
        self.shape = (len(self.layers), *self.plane_shape)
        self.empty = geo.GeometryCollection()

    def port(self, ref, net=None):
        match = [p for p in self.data["pads"] if p["pad"] == ref and p["layer"] == "F.Cu"]
        if len(match) != 1 or (net is not None and match[0]["net"] != net):
            raise ValueError(f"Port {ref} is absent or on the wrong net")
        return match[0]

    def project(self, start_name, end_name, halo_mm=None):
        first = self.port(start_name)
        net = first["net"]
        last = self.port(end_name, net)
        occupied = []
        clipping = geo.LineString([first["at"], last["at"]]).buffer(halo_mm) if halo_mm else None
        for layer in self.layers:
            shape = self.shapes.get((net, layer), self.empty)
            if clipping is not None:
                shape = shape.intersection(clipping)
            # Add copper centers within one small fractional cell of the real polygon, to retain
            # a valid skinny trace at both mesh offsets. The dilation is refined in the second mesh.
            occupied.append(geo.intersects_xy(shape.buffer(self.step * 0.12), self.x, self.y))
        occupied = np.stack(occupied)
        labels = np.arange(np.prod(self.shape)).reshape(self.shape)
        src, dst, conductance, groups = [], [], [], []

        def add(a, b, g, axis, lyr):
            begin = sum(len(group) for group in src)
            src.append(np.atleast_1d(a))
            dst.append(np.atleast_1d(b))
            conductance.append(np.broadcast_to(g, src[-1].shape))
            groups.append((begin, begin + len(src[-1]), axis, lyr))

        for idx, thickness in enumerate(self.t):
            m = occupied[idx]
            grid = labels[idx]
            for axis, side, other in (
                (0, (slice(None), slice(None, -1)), (slice(None), slice(1, None))),
                (1, (slice(None, -1), slice(None)), (slice(1, None), slice(None))),
            ):
                connected = m[side] & m[other]
                add(grid[side][connected], grid[other][connected], thickness * 1e-3 / COPPER_RHO, axis, idx)

        for via in self.data["vias"]:
            if via["net"] != net:
                continue
            x, y = [int(v / self.step) for v in via["at"]]
            if x < 0 or y < 0 or x >= self.width or y >= self.height:
                continue
            active = [self.layers.index(layer) for layer in via["layers"]]
            if not all(occupied[k, y, x] for k in active):
                continue
            area = np.pi * VIA_PLATING_MM * (via["drill_mm"] + VIA_PLATING_MM)
            for a, b in zip(active[:-1], active[1:]):
                span = self.z[b] - self.z[a]
                add(labels[a, y, x], labels[b, y, x], area * 1e-3 / (COPPER_RHO * span), 2, (a, b))

        terminal = []
        for pad in (first, last):
            mask = occupied[0] & geo.intersects_xy(filled(pad["polygons"]), self.x, self.y)
            indices = labels[0, mask]
            if not len(indices):
                raise ValueError(f"No cells on pad {pad['pad']}")
            terminal.append(indices)
        a, b, g = map(np.concatenate, (src, dst, conductance))
        node_alias = np.arange(labels.size)
        for aliases in terminal:
            node_alias[aliases] = aliases[0]
        an, bn = node_alias[a], node_alias[b]
        ids = np.unique(np.concatenate([an, bn]))
        fa, fb = np.searchsorted(ids, an), np.searchsorted(ids, bn)
        ports = [np.searchsorted(ids, t[0]) for t in terminal]
        matrix = sparse.coo_matrix((np.r_[g, g, -g, -g], (np.r_[fa, fb, fa, fb], np.r_[fa, fb, fb, fa])),
                                   shape=(len(ids), len(ids))).tocsr()
        _, components = csgraph.connected_components(matrix, directed=False)
        if (max(ports) >= len(ids) or np.any(ids[ports] != [t[0] for t in terminal])
                or components[ports[0]] != components[ports[1]]):
            raise ValueError(f"Copper graph is open at resolution {self.step:.3f}: {start_name} to {end_name}")
        used = (components == components[ports[0]])
        used[ports[1]] = False
        forcing = np.zeros(len(ids))
        forcing[ports[0]] = 1.0
        voltage = np.zeros(len(ids))
        voltage[used] = spsolve(matrix[used, :][:, used], forcing[used])
        currents = (voltage[fa] - voltage[fb]) * g
        error = np.abs((matrix @ voltage - forcing)[used]).max()
        if error > 1e-7:
            raise ValueError(f"Insufficient DC current balance: {error}")
        film = np.zeros((2, *self.shape))
        via_xyz, via_flux = [], []
        for lo, hi, axis, lyr in groups:
            if axis in (0, 1):
                _, yy, xx = np.unravel_index(a[lo:hi], self.shape)
                film[axis, lyr, yy, xx] = currents[lo:hi] * self.step
            elif np.abs(currents[lo]) > 1e-10:
                _, yy, xx = np.unravel_index(a[lo], self.shape)
                za, zb = self.z[list(lyr)]
                # Split vertical segment into short current elements, preserving its flux.
                span = zb - za
                num = max(1, int(np.ceil(span / self.step)))
                for z in za + (np.arange(num) + 0.5) * span / num:
                    via_xyz.append([(xx + 0.5) * self.step, (yy + 0.5) * self.step, z])
                    via_flux.append(currents[lo] * span / num)
        return {"film": film, "via_xyz": np.reshape(via_xyz, (-1, 3)), "via_flux": np.array(via_flux),
                "resistance_20C_ohm": float(voltage[ports[0]]), "current_residual_A": float(error),
                "from_pad": start_name, "to_pad": end_name, "net": net}

    @lru_cache(maxsize=30)
    def kernel(self, dz):
        x, y = np.meshgrid(np.arange(-self.width + 1, self.width) * self.step,
                           np.arange(-self.height + 1, self.height) * self.step)
        gmr = self.step * 0.23
        return 1.0 / np.sqrt(x * x + y * y + dz * dz + gmr * gmr)

    def inductance(self, p, q):
        terms = 0.0
        for direction in (0, 1):
            for i, j in np.ndindex((len(self.layers), len(self.layers))):
                left, right = p["film"][direction, i], q["film"][direction, j]
                if not np.any(left) or not np.any(right):
                    continue
                kernel = self.kernel(round(abs(self.z[i] - self.z[j]), 8))
                terms += np.sum(left * fftconvolve(right, kernel, mode="same"))
        if len(p["via_xyz"]) and len(q["via_xyz"]):
            difference = p["via_xyz"][:, None, :] - q["via_xyz"][None, :, :]
            inverse = 1.0 / np.sqrt(np.sum(difference**2, axis=2) + (0.23 * self.step)**2)
            terms += p["via_flux"] @ inverse @ q["via_flux"]
        return float(1e-10 * terms)


def foil_c(data, shapes, sw, ground):
    stack = data["stack"]
    layers = list(stack["copper"])
    rows = []
    for a, b, ply in zip(layers, layers[1:], stack["dielectric"]):
        empty = geo.GeometryCollection()
        surface = sum(shapes.get((sw, l), empty).intersection(shapes.get((ground, r), empty)).area
                      for l, r in [(a, b), (b, a)])
        cap = EPSILON_0 * ply["er"] * surface * 1e-3 / ply["thickness_mm"]
        rows.append({"layers": [a, b], "overlap_mm2": surface, "capacitance_F": cap})
    return rows


def superpose(*paths):
    return {"film": sum(path["film"] for path in paths),
            "via_xyz": np.concatenate([path["via_xyz"] for path in paths]),
            "via_flux": np.concatenate([path["via_flux"] for path in paths])}


def draw_current(data, model, vin, gnd, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import LogNorm

    fig, axs = plt.subplots(1, 2, figsize=(10.5, 4.5), layout="constrained", sharex=True, sharey=True)
    pads = [(model.port(ref)["at"], ref) for ref in (vin["from_pad"], vin["to_pad"], gnd["from_pad"], gnd["to_pad"])]
    x_ports, y_ports = np.array([point for point, _ in pads]).T
    region = ((model.x >= x_ports.min()-5) & (model.x <= x_ports.max()+5)
              & (model.y >= y_ports.min()-5) & (model.y <= y_ports.max()+5))
    for layer, ax in zip((0, 1), axs):
        label = "Top copper: VIN & GND" if layer == 0 else "In1.Cu: GND return"
        u, v = (vin["film"] + gnd["film"])[:, layer] / model.step**2
        mag = np.sqrt(u*u+v*v)
        im = ax.imshow(np.ma.masked_less(mag, 0.005), extent=(0, model.width*model.step, model.height*model.step, 0),
                       origin="upper", cmap="viridis", norm=LogNorm(vmin=0.005, vmax=2.5), interpolation="nearest")
        m = region & (mag > 0.013)
        step = max(1, round(0.48/model.step))
        select = np.array(np.mgrid[:model.height, :model.width]) % step == 0
        m = m & select.all(axis=0)
        direction_scale = np.maximum(mag[m], 0.027)
        ax.quiver(model.x[m], model.y[m], u[m]/direction_scale, -v[m]/direction_scale,
                  color="#223e4f", scale=13, scale_units="inches", width=0.0031)
        phi = model.shapes.get((vin["net"], model.layers[layer]), model.empty).union(
            model.shapes.get((gnd["net"], model.layers[layer]), model.empty))
        for poly in geo.get_parts(phi):
            if poly.geom_type == "Polygon":
                x_line, y_line = poly.exterior.xy
                ax.plot(x_line, y_line, color="#7897b3", alpha=0.52, linewidth=0.65)
        for (x, y), ref in pads:
            ax.scatter(x, y, s=15, color="#c44900")
            ax.annotate(ref, (x,y), xytext=(0, 5 if ref.endswith(".1") else -11),
                        textcoords="offset points", fontsize=8, ha="center", color="#643704")
        ax.set(xlim=(x_ports.min()-4, x_ports.max()+4), ylim=(y_ports.max()+4, y_ports.min()-4),
               title=label, xlabel="X / mm", ylabel="Y / mm")
        ax.set_aspect("equal")
    fig.colorbar(im, ax=axs, label="Sheet current / A/mm", shrink=0.85)
    fig.suptitle(f"Hot-loop current basis (1 A DC sheet excitation) | mesh {model.step:g} mm", fontweight="bold")
    fig.savefig(path, dpi=165)
    plt.close(fig)


def run(data, ports, steps, halo, plot=None):
    shapes = geometry(data)
    summary = []
    for step in steps:
        model = Projection(data, shapes, step)
        paths = {name: model.project(*pair) for name, pair in ports.items()}
        local_return = model.project(*ports["hot_gnd"], halo_mm=halo)
        info = {name: {k: v for k, v in p.items() if k not in ("film", "via_xyz", "via_flux")}
                for name, p in paths.items()}
        for name in ("hot_vin", "hot_gnd", "sw", "out", "ret"):
            info[name]["partial_L_H"] = model.inductance(paths[name], paths[name])
        vin = paths["hot_vin"]
        l_vin = info["hot_vin"]["partial_L_H"]
        l_gnd = info["hot_gnd"]["partial_L_H"]
        m = model.inductance(vin, paths["hot_gnd"])
        lm = model.inductance(local_return, local_return)
        mm = model.inductance(vin, local_return)
        on = superpose(*(paths[name] for name in ("hot_vin", "sw", "out", "ret")))
        off = superpose(*(paths[name] for name in ("sw", "out", "output_ls_return")))
        summary.append(dict(mesh_mm=step, paths=info, hot_loop_L_H=l_vin+l_gnd+2*m, hot_mutual_L_H=m,
                            localized_halo_mm=halo, localized_hot_loop_L_H=l_vin+lm+2*mm,
                            localized_hot_return_R_20C_ohm=local_return["resistance_20C_ohm"],
                            high_side_output_loop_L_H=model.inductance(on,on),
                            low_side_output_loop_L_H=model.inductance(off,off)))
        if plot is not None and step == steps[-1]:
            draw_current(data, model, vin, paths["hot_gnd"], plot)
    fine = summary[-1]
    loop = fine["hot_loop_L_H"]
    l_vin = fine["paths"]["hot_vin"]["partial_L_H"] + fine["hot_mutual_L_H"]
    hot_vin_share = np.clip(l_vin / loop, 0.20, 0.80)
    foil = foil_c(data, shapes, fine["paths"]["sw"]["net"], fine["paths"]["hot_gnd"]["net"])
    cap = sum(row["capacitance_F"] for row in foil)
    result = dict(board_name=data["board_name"], board_sha256=data["board_sha256"], step_sweep=summary,
                  model="DC copper-sheet solve plus magnetoquasistatic Neumann projection on calculated 1 A current; constrained return sensitivity; parallel-plate C without fringe",
                  stack=data["stack"], via_plating_mm=VIA_PLATING_MM, c_sw_gnd_by_layer=foil,
                  geometry_only_limits="Die, package, device body diode, MLCC ESL, current redistribution at high frequency, EMI and board tolerances outside scope")
    result["spice_case_nominal_si"] = {f"R_{name}": fine["paths"][name]["resistance_20C_ohm"]*(1+0.00393*40)
                                       for name in ("hot_vin", "hot_gnd", "sw", "out", "ret")}
    result["spice_case_nominal_si"].update({"L_hot_vin": float(loop*hot_vin_share), "L_hot_gnd": float(loop*(1-hot_vin_share)),
                          "L_sw": fine["paths"]["sw"]["partial_L_H"], "L_out": fine["paths"]["out"]["partial_L_H"],
                          "L_ret": fine["paths"]["ret"]["partial_L_H"], "C_sw_gnd":cap})
    # Sensitivity cases are guard bands beyond the mesh and local-return spread, not statistical confidence bounds.
    result["hot_loop_screening_range_H"] = [0.75*min(r[key] for r in summary for key in ("hot_loop_L_H", "localized_hot_loop_L_H")),
                                             1.5*max(r[key] for r in summary for key in ("hot_loop_L_H", "localized_hot_loop_L_H"))]
    result["direct_output_copper_20C_ohm"] = sum(fine["paths"][name]["resistance_20C_ohm"]
                                               for name in ("sw", "out_direct", "output_return_direct"))
    return result


def extra_ports(data, steps, ports):
    shapes = geometry(data)
    model = Projection(data, shapes, steps[-1])
    cases = {}
    for name, pair in ports.items():
        a,b = (model.project(*branch) for branch in pair)
        aa, bb, mutual = model.inductance(a,a), model.inductance(b,b), model.inductance(a,b)
        loop = aa+bb+2*mutual
        cases[name] = {"paths": [a["from_pad"]+" -> "+a["to_pad"],b["from_pad"]+" -> "+b["to_pad"]],
                       "R_branch_60C_ohm": [p["resistance_20C_ohm"]*1.1572 for p in (a,b)],
                       "L_loop_H":loop,"L_branch_partial_H":[aa,bb], "mutual_L_H":mutual}
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("geometry", type=Path)
    parser.add_argument("ports", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--mesh-mm", nargs="+", type=float, default=[0.20, 0.14])
    parser.add_argument("--halo-mm", type=float, default=3.0)
    parser.add_argument("--plot", type=Path)
    parser.add_argument("--extra-ports", type=Path)
    args = parser.parse_args()
    geo_bytes = args.geometry.read_bytes()
    data = json.loads(geo_bytes)
    ports = json.loads(args.ports.read_text(encoding="utf-8"))
    result = run(data, ports, args.mesh_mm, args.halo_mm, args.plot)
    if args.extra_ports:
        additional = json.loads(args.extra_ports.read_text(encoding="utf-8"))
        result["other_pcb_loops"] = extra_ports(data, args.mesh_mm, additional)
    result["geometry_sha256"] = sha256(geo_bytes).hexdigest()
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    print(result["board_sha256"], result["spice_case_nominal_si"], result["hot_loop_screening_range_H"])


if __name__ == "__main__":
    main()
