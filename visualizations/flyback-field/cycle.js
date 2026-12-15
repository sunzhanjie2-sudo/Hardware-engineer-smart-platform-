// The only playback clock. All engineering quantities come from the same event table.
const Cycle = (() => {
  const names = {
    on: [
      "MAGNETIZE",
      "原边储能",
      "Q1 导通，原边电流爬升。输出电容向负载供电。",
      "#ffb477",
    ],
    off: [
      "TRANSFER",
      "副边传能",
      "Q1 关断，绕组极性反转。整流电流流向输出端。",
      "#83e7e0",
    ],
    idle: [
      "VALLEY WAIT",
      "等待谷底",
      "绕组已退磁，控制器等待谷底开通。负载由输出电容维持。",
      "#c1a8ff",
    ],
    rest: [
      "DISCONTINUOUS",
      "电流归零",
      "绕组电流已归零，等待定频时钟的下一个开通沿。",
      "#c1a8ff",
    ],
  };
  function locate(model, p) {
    const a = model.t;
    if (p >= 1) return [a.length - 1, a.length - 1, 0];
    let l = 0,
      r = a.length - 1;
    while (r - l > 1) {
      const mid = (l + r) >> 1;
      if (a[mid] <= p) l = mid;
      else r = mid;
    }
    return [l, r, (p - a[l]) / (a[r] - a[l] || 1)];
  }
  function read(model, p) {
    p = Math.min(1, Math.max(0, p));
    const [i, j, f] = locate(model, p),
      out = {};
    for (const [key, values] of Object.entries(model.series))
      out[key] = values[i] + f * (values[j] - values[i]);
    out.gate = p < model.duty ? 1 : 0;
    const end = model.transferEnd;
    out.stage =
      p < model.duty
        ? "on"
        : p < end || end >= 1
          ? "off"
          : model.key === "qr"
            ? "idle"
            : "rest";
    return out;
  }
  class Clock {
    constructor() {
      this.phase = 0.045;
      this.speed = 1;
      this.running = !matchMedia("(prefers-reduced-motion: reduce)").matches;
      this.previous = null;
      this.turns = 0;
    }
    tick(stamp, period) {
      if (this.previous !== null && this.running) {
        const step =
          ((Math.max(0, stamp - this.previous) / 1000) * this.speed * 7e-6) /
          period;
        const total = this.phase + step;
        if (this.once && total >= 1) {
          this.phase = 1;
          this.running = false;
          this.once = false;
        } else {
          this.turns += Math.floor(total);
          this.phase = total % 1;
        }
      }
      this.previous = stamp;
      return this.phase;
    }
    seek(p) {
      this.phase = Math.max(0, Math.min(1, p));
      this.previous = null;
    }
  }
  function lightLevel(key, v, m) {
    const factors = {
      primary: [v.isw, m.peaks.isw],
      secondary: [v.is, m.peaks.is],
      load: [m.iout, m.iout],
      capacitor: [v.ic, Math.max(m.iout, m.peaks.ic)],
      aux: [v.ia, m.peaks.ia],
      clamp: [v.iclamp, m.peaks.iclamp],
    };
    const [val, ref] = factors[key];
    return ref > 1e-12 ? Math.min(1, Math.abs(val) / ref) : 0;
  }
  function paint(r, m, v, p, options) {
    const scaleB = Math.min(1, Math.abs(v.b) / (m.peaks.b || 1));
    r.warm.setAttribute(
      "opacity",
      options.flux ? (0.23 + 0.72 * scaleB) * (v.gate ? 0.99 : 0.57) : 0,
    );
    r.cool.setAttribute(
      "opacity",
      options.flux ? 0.17 + 0.85 * Math.min(1, v.is / (m.peaks.is || 1)) : 0,
    );
    r.loops.setAttribute(
      "opacity",
      options.flux
        ? Math.min(
            1,
            (options.energy ? 0.24 : 0.07) +
              scaleB * (options.energy ? 1.1 : 0.82),
          )
        : 0,
    );
    r.glints.setAttribute(
      "opacity",
      options.flux ? scaleB * (options.energy ? 0.95 : 0.32) : 0,
    );
    r.glints.setAttribute("stroke-dashoffset", String(-p * 56));
    r.coreFlux.setAttribute(
      "opacity",
      options.flux ? scaleB * (options.energy ? 0.97 : 0.22) : 0,
    );
    r.coreFlux.setAttribute("stroke-dashoffset", String(-p * 176));
    const windings = [
      ["isw", v.isw],
      ["is", v.is],
      ["ia", v.ia],
    ];
    windings.forEach(([key, value], i) =>
      r.skin[i].setAttribute(
        "opacity",
        options.flow
          ? Math.min(
              1,
              Math.sqrt(Math.abs(value) / (m.peaks[key] || 1)) *
                (options.energy ? 1.45 : 1.03),
            )
          : 0,
      ),
    );
    const age = (p - m.duty) / 0.071;
    r.flash.setAttribute(
      "opacity",
      options.flow && age >= 0 && age < 1
        ? Math.sin(Math.PI * age) * (1 - age) * (options.energy ? 1 : 0.6)
        : 0,
    );
    r.artLabels.setAttribute("opacity", options.energy ? ".62" : "1");
    r.wires.setAttribute("opacity", options.energy ? ".24" : ".70");
    r.symbols.setAttribute("opacity", options.energy ? ".45" : "1");
    r.qlamp.setAttribute("opacity", v.gate ? "1" : ".08");
    r.qOn.setAttribute("opacity", v.gate ? "1" : "0");
    r.qOff.setAttribute("opacity", v.gate ? "0" : "1");
    r.dLamp.setAttribute(
      "opacity",
      String(Math.min(1, Math.sqrt(Math.abs(v.is) / (m.peaks.is || 1)))),
    );
    const q = Math.max(0, 1 - (p - m.duty) / 0.036);
    for (const [name, tr] of Object.entries(r.tracks)) {
      const n = lightLevel(name, v, m);
      const visible = options.flow && n > 0.00001;
      tr.g.style.display = visible ? "" : "none";
      if (!visible) continue;
      const sign = name === "capacitor" && v.ic < 0 ? -1 : 1;
      tr.g.setAttribute("opacity", Math.min(1, 0.18 + 0.84 * Math.sqrt(n)));
      tr.ribbon.setAttribute("stroke-dashoffset", String(-p * 560 * sign));
      tr.flecks.setAttribute("stroke-dashoffset", String(-p * 756 * sign));
      tr.bloom.setAttribute(
        "stroke-width",
        String(
          (options.energy ? 9 : 5) +
            8 * n +
            (name === "secondary" && !v.gate ? 7 * q : 0),
        ),
      );
    }
  }
  return { Clock, read, locate, names, paint, lightLevel };
})();
