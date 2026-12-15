// Standalone native SVG. Its timeline also works when JavaScript is disabled.
const Artwork = (() => {
  const el = Circuit.make,
    ns = "http://www.w3.org/2000/svg";
  function build(m, r, options, vertical) {
    const w = vertical ? 900 : 1600,
      h = vertical ? 1600 : 900;
    const svg = document.createElementNS(ns, "svg");
    for (const [k, v] of Object.entries({
      xmlns: ns,
      width: "100%",
      height: "100%",
      viewBox: "0 0 " + w + " " + h,
      style: "display:block;background:#0d111c",
      role: "img",
    }))
      svg.setAttribute(k, v);
    el("title", {}, svg).textContent =
      "反激能量场 · " + m.controls.vin + " V / " + m.controls.watts + " W";
    el("desc", {}, svg).textContent =
      "绕组参考电流流入同名端。Gate 为逻辑指令，Bλ 为原边磁链折算。P/S/AUX 位于同一磁芯。数据 " +
      m.source.sha256;
    const defs = el("defs", {}, svg);
    const bg = el(
      "linearGradient",
      { id: "artBackdrop", x2: "1", y2: ".8" },
      defs,
    );
    for (const [off, col] of [
      [0, "#10111b"],
      [0.48, "#191929"],
      [1, "#0b1822"],
    ])
      el("stop", { offset: off, "stop-color": col }, bg);
    const grid = el(
      "pattern",
      { id: "artGrid", width: 46, height: 46, patternUnits: "userSpaceOnUse" },
      defs,
    );
    el(
      "path",
      { d: "M46 0H0V46", stroke: "#9eafc5", opacity: 0.085, fill: "none" },
      grid,
    );
    el("rect", { width: w, height: h, fill: "url(#artBackdrop)" }, svg);
    el("rect", { width: w, height: h, fill: "url(#artGrid)" }, svg);
    const txt = (x, y, text, size, color = "#eaf0f7", extra = {}) => {
      const a = el(
        "text",
        {
          x,
          y,
          fill: color,
          "font-size": size,
          "font-family": "'Microsoft YaHei UI','PingFang SC',Arial,sans-serif",
          ...extra,
        },
        svg,
      );
      a.textContent = text;
      return a;
    };
    const margin = vertical ? 46 : 55;
    txt(
      margin,
      vertical ? 64 : 47,
      "FLUX LAB     /     磁通实验室",
      vertical ? 21 : 17,
      "#e2bb9f",
      { "letter-spacing": 2 },
    );
    txt(
      w - margin,
      vertical ? 64 : 47,
      m.controls.watts +
        " W   /   " +
        m.controls.volts +
        " V   ·   " +
        (m.key === "qr" ? "QR" : "PWM") +
        " / " +
        m.mode,
      vertical ? 18 : 15,
      "#a6c9d2",
      { "text-anchor": "end", "letter-spacing": 2 },
    );
    txt(
      margin,
      vertical ? 175 : 147,
      "反激能量场",
      vertical ? 83 : 70,
      "#f8f4f1",
      { "font-weight": "700", "letter-spacing": -2 },
    );
    txt(
      margin,
      vertical ? 222 : 188,
      "F L Y B A C K     /     F I E L D",
      vertical ? 22 : 16,
      "#adb7cb",
    );
    const coords = vertical
      ? { x: margin, y: 240, w: w - 2 * margin, h: options.wave ? 540 : 875 }
      : { x: 444, y: 56, w: 1110, h: options.wave ? 480 : 745 };
    // Keep every SMIL target in the root time container, including the circuit.
    const native = r.viewport,
      scale = Math.min(coords.w / native.width, coords.h / native.height);
    const offsetX = coords.x + (coords.w - native.width * scale) / 2,
      offsetY = coords.y + (coords.h - native.height * scale) / 2;
    const drawing = el(
      "g",
      {
        id: "fieldDrawing",
        transform:
          "translate(" + offsetX + " " + offsetY + ") scale(" + scale + ")",
      },
      svg,
    );
    for (const child of r.svg.children) drawing.append(child.cloneNode(true));
    drawing.querySelector("#coilBody").removeAttribute("style");
    drawing.querySelector("#coilBody").setAttribute("transform", "scale(1)");
    const clip = el("clipPath", { id: "artCameraClip" }, defs);
    el(
      "rect",
      { x: coords.x, y: coords.y, width: coords.w, height: coords.h },
      clip,
    );
    const camera = el("g", { "clip-path": "url(#artCameraClip)" }, svg);
    const cx = coords.x + coords.w * 0.49,
      cy = coords.y + coords.h * 0.47;
    const center = el(
      "g",
      { transform: "translate(" + cx + " " + cy + ")" },
      camera,
    );
    const lens = el("g", {}, center);
    el(
      "animateTransform",
      {
        attributeName: "transform",
        type: "scale",
        values: "1.48;1.42;1.00",
        keyTimes: "0;.30;1",
        calcMode: "spline",
        keySplines: ".2 .1 .6 1;.15 .7 .25 1",
        dur: "2.25s",
        fill: "freeze",
      },
      lens,
    );
    el("g", { transform: "translate(" + -cx + " " + -cy + ")" }, lens).append(
      drawing,
    );
    const phaseY = vertical ? (options.wave ? 839 : 1190) : 286,
      metricsY = vertical ? (options.wave ? 924 : 1330) : 403;
    const dur = m.period / 7e-6;
    const anim = (node, attr, values, times, mode = "linear") =>
      el(
        "animate",
        {
          attributeName: attr,
          dur: dur.toFixed(7) + "s",
          repeatCount: "indefinite",
          values: values.join(";"),
          keyTimes: times.join(";"),
          calcMode: mode,
        },
        node,
      );
    const ends =
      m.transferEnd < 1 ? [0, m.duty, m.transferEnd, 1] : [0, m.duty, 1];
    const phases =
      m.transferEnd < 1
        ? ["on", "off", m.key === "qr" ? "idle" : "rest"]
        : ["on", "off"];
    phases.forEach((stage, i) => {
      const e = Cycle.names[stage],
        a = txt(
          margin,
          phaseY,
          e[1] + "   /   " + e[0],
          vertical ? 28 : 25,
          e[3],
          { "font-weight": 600 },
        );
      anim(
        a,
        "opacity",
        ends.map((_, j) => +(j % phases.length === i)),
        ends,
        "discrete",
      );
    });
    txt(
      margin,
      metricsY - 36,
      "输入端口   /   实际开关频率",
      vertical ? 20 : 14,
      "#a7b5c5",
    );
    txt(
      margin,
      metricsY,
      m.controls.vin +
        " V     ·     " +
        (m.frequency / 1000).toFixed(2) +
        " kHz",
      vertical ? 37 : 31,
      "#f2e5d6",
    );
    txt(
      vertical ? margin : coords.x + coords.w,
      vertical ? metricsY + 40 : coords.y + coords.h - 13,
      "T1  " +
        m.turns.join(" : ") +
        "       Bλ,pk  " +
        m.peaks.b.toFixed(1) +
        " mT",
      vertical ? 19 : 15,
      "#b3bfcb",
      { "text-anchor": vertical ? "start" : "end" },
    );
    const samples = Array.from(
      new Set([
        0,
        1,
        m.duty,
        m.transferEnd,
        ...Array.from({ length: 113 }, (_, i) => i / 112),
        ...m.t.filter((p, i) => i && p - m.t[i - 1] < 1e-7),
      ]),
    ).sort((a, b) => a - b);
    const vals = samples.map((p) => Cycle.read(m, p));
    function animateValues(selector, attr, fn) {
      const node = drawing.querySelector(selector);
      node.style.removeProperty("display");
      node.removeAttribute(attr);
      anim(
        node,
        attr,
        vals.map((v, i) => fn(v, samples[i]).toFixed(4)),
        samples,
      );
    }
    for (const name of Object.keys(r.tracks)) {
      const path = drawing.querySelector('[data-track="' + name + '"]');
      path.removeAttribute("style");
      const children = path.querySelectorAll("path");
      children.forEach((n) => n.removeAttribute("stroke-dashoffset"));
      anim(
        path,
        "opacity",
        vals.map((v) => {
          const level = Cycle.lightLevel(name, v, m);
          return options.flow && level > 0.00001
            ? (0.18 + 0.82 * Math.sqrt(level)).toFixed(3)
            : 0;
        }),
        samples,
      );
      for (const [j, dist] of [
        [1, 560],
        [2, 756],
      ]) {
        if (name === "capacitor") {
          anim(
            children[j],
            "stroke-dashoffset",
            vals.map((v, i) =>
              (-samples[i] * dist * (v.ic < 0 ? -1 : 1)).toFixed(3),
            ),
            samples,
          );
        } else anim(children[j], "stroke-dashoffset", [0, -dist], [0, 1]);
      }
    }
    animateValues("#fieldLines", "opacity", (v) =>
      options.flux
        ? Math.min(
            1,
            (options.energy ? 0.24 : 0.07) +
              (Math.abs(v.b) / m.peaks.b) * (options.energy ? 1.1 : 0.82),
          )
        : 0,
    );
    animateValues("#fieldGlints", "opacity", (v) =>
      options.flux ? (Math.abs(v.b) / m.peaks.b) * 0.6 : 0,
    );
    animateValues("#coreFlux", "opacity", (v) =>
      options.flux
        ? (Math.abs(v.b) / m.peaks.b) * (options.energy ? 0.97 : 0.22)
        : 0,
    );
    anim(
      drawing.querySelector("#coreFlux"),
      "stroke-dashoffset",
      [0, -176],
      [0, 1],
    );
    for (const [id, k] of [
      ["priSkin", "isw"],
      ["secSkin", "is"],
      ["auxSkin", "ia"],
    ]) {
      animateValues("#" + id, "opacity", (v) =>
        options.flow
          ? Math.min(
              1,
              Math.sqrt(Math.abs(v[k]) / (m.peaks[k] || 1)) *
                (options.energy ? 1.45 : 1.03),
            )
          : 0,
      );
    }
    animateValues("#releaseFlash", "opacity", (_, p) => {
      const age = (p - m.duty) / 0.071;
      return options.flow && age >= 0 && age < 1
        ? Math.sin(Math.PI * age) * (1 - age)
        : 0;
    });
    animateValues("#warmAura", "opacity", (v) =>
      options.flux
        ? (0.23 + (0.72 * Math.abs(v.b)) / m.peaks.b) * (v.gate ? 0.99 : 0.57)
        : 0,
    );
    animateValues("#coolAura", "opacity", (v) =>
      options.flux ? 0.17 + (0.85 * v.is) / m.peaks.is : 0,
    );
    anim(
      drawing.querySelector("#mosLamp"),
      "opacity",
      [1, 0.08, 1],
      [0, m.duty, 1],
      "discrete",
    );
    anim(
      drawing.querySelector("#gateOnText"),
      "opacity",
      [1, 0, 1],
      [0, m.duty, 1],
      "discrete",
    );
    anim(
      drawing.querySelector("#gateOffText"),
      "opacity",
      [0, 1, 0],
      [0, m.duty, 1],
      "discrete",
    );
    animateValues("#diodeLamp", "opacity", (v) =>
      Math.min(1, Math.sqrt(Math.abs(v.is) / (m.peaks.is || 1))),
    );
    if (!options.wave)
      return (
        '<?xml version="1.0" encoding="UTF-8"?>\n' +
        new XMLSerializer().serializeToString(svg)
      );
    const top = vertical ? 1030 : 563,
      rh = vertical ? 60 : 37,
      x = vertical ? 196 : 239,
      span = w - x - margin;
    txt(
      margin,
      top - 25,
      "同步示波器   /   SYNCHRONOUS SCOPE",
      vertical ? 23 : 18,
      "#e0e7f2",
    );
    const stripes = [
      [0, m.duty, "#f8af79"],
      [m.duty, m.transferEnd, "#79d6d0"],
      [m.transferEnd, 1, "#b0a0ed"],
    ];
    for (const [a, b, c] of stripes) {
      if (a >= b) continue;
      el(
        "rect",
        {
          x: x + a * span,
          y: top,
          width: (b - a) * span,
          height: rh * 7,
          fill: c,
          opacity: 0.055,
        },
        svg,
      );
      el(
        "path",
        {
          d: "M" + (x + a * span) + " " + top + "v" + rh * 7,
          stroke: c,
          opacity: 0.4,
          "stroke-dasharray": "4 7",
        },
        svg,
      );
    }
    Scope.rows.forEach(([key, label, unit, color], i) => {
      const y = top + i * rh;
      txt(
        margin,
        y + rh * 0.46,
        label + " / " + unit,
        vertical ? 17 : 14,
        color,
      );
      const a = m.series[key],
        min =
          key === "vo"
            ? Math.min(...a)
            : key === "gate"
              ? 0
              : Math.min(0, ...a);
      const max = key === "gate" ? 1 : Math.max(...a),
        yy = (v) => y + rh - 6 - ((v - min) / (max - min || 1)) * (rh - 12);
      txt(
        margin,
        y + rh * 0.83,
        Scope.scaleLabel(key, min, max, unit),
        vertical ? 13 : 10,
        "#a8b5c7",
      );
      const pts =
        key === "gate"
          ? [
              [0, 1],
              [m.duty, 1],
              [m.duty, 0],
              [1, 0],
            ]
          : m.t.map((t, j) => [t, a[j]]);
      el(
        "path",
        {
          d:
            "M" +
            pts
              .map(
                ([p, v]) => (x + p * span).toFixed(2) + " " + yy(v).toFixed(2),
              )
              .join(" "),
          fill: "none",
          stroke: color,
          "stroke-width": vertical ? 2.4 : 1.8,
        },
        svg,
      );
      const probe = el(
        "circle",
        {
          r: vertical ? 3.5 : 3,
          fill: color,
          stroke: "#12202b",
          "stroke-width": 1,
        },
        svg,
      );
      anim(probe, "cx", [x, x + span], [0, 1]);
      if (key === "gate")
        anim(probe, "cy", [yy(1), yy(0), yy(1)], [0, m.duty, 1], "discrete");
      else
        anim(
          probe,
          "cy",
          m.series[key].map((v) => yy(v).toFixed(2)),
          m.t,
        );
      el(
        "path",
        {
          d: "M" + margin + " " + (y + rh) + "H" + (w - margin),
          stroke: "#77879d",
          opacity: 0.15,
        },
        svg,
      );
    });
    const needle = el(
      "path",
      {
        d: "M" + x + " " + top + "v" + rh * 7,
        stroke: "#fff6e5",
        opacity: 0.7,
        "stroke-width": 1.4,
      },
      svg,
    );
    el(
      "animateTransform",
      {
        attributeName: "transform",
        type: "translate",
        from: "0 0",
        to: span + " 0",
        dur: dur.toFixed(7) + "s",
        repeatCount: "indefinite",
      },
      needle,
    );
    txt(
      margin,
      h - 26,
      "Gate 逻辑  ·  Bλ 原边磁链参考  ·  计算器稳态周期",
      vertical ? 16 : 13,
      "#a5b2c3",
    );
    txt(
      w - margin,
      h - 26,
      "T = " + (m.period * 1e6).toFixed(3) + " µs",
      vertical ? 16 : 13,
      "#bfcadd",
      { "text-anchor": "end" },
    );
    return (
      '<?xml version="1.0" encoding="UTF-8"?>\n' +
      new XMLSerializer().serializeToString(svg)
    );
  }
  return { build };
})();
