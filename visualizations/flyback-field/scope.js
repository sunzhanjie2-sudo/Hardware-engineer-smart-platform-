const Scope = (() => {
  const rows = [
    ["gate", "Gate 驱动", "逻辑", "#deb18d", 0],
    ["ip", "原边电流", "A", "#ffad67", 2],
    ["is", "副边电流", "A", "#79e4df", 2],
    ["b", "磁密 Bλ", "mT", "#c1a9ff", 1],
    ["vds", "漏源电压", "V", "#94bfff", 1],
    ["id", "整流电流", "A", "#8dd5b3", 2],
    ["vo", "输出电压", "V", "#f3d297", 3],
  ];
  const add = Circuit.make;
  function scaleLabel(key, low, high, unit) {
    if (key === "gate") return "0 / 1";
    if (key === "vo") return "Δ " + ((high - low) * 1000).toFixed(1) + " mV";
    return (
      "pk " + high.toFixed(high >= 100 ? 0 : high >= 10 ? 1 : 2) + " " + unit
    );
  }
  function build(parent, m, cycles, onPoint, onLeave, onCommit) {
    parent.replaceChildren();
    const width = Math.max(
      270,
      Math.round(parent.getBoundingClientRect().width),
    );
    const narrow = width < 650,
      widescreen = innerWidth >= 980 && innerWidth / innerHeight >= 1.5;
    const rh = narrow
        ? 40
        : widescreen && innerHeight < 800
          ? 25
          : widescreen && innerHeight <= 940
            ? 30
            : 35,
      ht = rh * rows.length + 20;
    const left = narrow ? 72 : 120,
      right = narrow ? 56 : 93,
      span = width - left - right;
    const svg = add(
      "svg",
      {
        class: "axis-svg",
        xmlns: "http://www.w3.org/2000/svg",
        viewBox: "0 0 " + width + " " + ht,
        width: "100%",
        height: ht,
        role: "img",
        "aria-label": "同一时间轴上的七路稳态波形",
      },
      parent,
    );
    const top = 4;
    for (let c = 0; c < cycles; c++) {
      const stages = [
        [0, m.duty, "#d78950"],
        [m.duty, m.transferEnd, "#62c9c5"],
        [m.transferEnd, 1, "#a797da"],
      ];
      for (const [a, b, color] of stages) {
        if (b <= a) continue;
        const x = left + ((a + c) / cycles) * span;
        add(
          "rect",
          {
            x,
            y: 0,
            width: ((b - a) / cycles) * span,
            height: rh * 7 + 3,
            fill: color,
            opacity: ".052",
          },
          svg,
        );
        add(
          "path",
          {
            d: "M" + x + " 0v" + (rh * 7 + 3),
            stroke: color,
            opacity: ".48",
            "stroke-dasharray": "3 4",
            "stroke-width": 1,
          },
          svg,
        );
      }
    }
    const divisions = narrow ? 4 : 8;
    for (let i = 0; i <= divisions; i++) {
      const x = left + (span * i) / divisions;
      add(
        "path",
        {
          d: "M" + x + " 0v" + (rh * 7 + 5),
          stroke: "#54607b",
          opacity: 0.28,
          "stroke-dasharray": "1 4",
        },
        svg,
      );
      Circuit.label(
        svg,
        x,
        ht - 3,
        ((cycles * m.period * 1e6 * i) / divisions).toFixed(1),
        "#a3aec2",
        { size: 9, mono: true },
      );
    }
    const dots = [],
      digits = [],
      transforms = [];
    rows.forEach(([key, title, unit, color, precision], i) => {
      const y = top + i * rh,
        vals = m.series[key];
      const lo =
        key === "vo"
          ? Math.min(...vals)
          : key === "gate"
            ? 0
            : Math.min(0, ...vals);
      const hi = key === "gate" ? 1 : Math.max(...vals);
      const yOf = (v) =>
        y + rh - 7 - ((v - lo) / Math.max(hi - lo, 1e-20)) * (rh - 14);
      transforms.push(yOf);
      add(
        "path",
        {
          d: "M0 " + (y + rh - 3) + "H" + width,
          stroke: "#2a3242",
          opacity: 0.6,
        },
        svg,
      );
      add(
        "rect",
        { x: 8, y: y + rh / 2 - 5, width: 2.5, height: 11, rx: 1, fill: color },
        svg,
      );
      Circuit.label(svg, 16, y + rh / 2 - 1, title, "#d4deec", {
        size: narrow || rh < 30 ? 10 : 12,
        align: "start",
      });
      Circuit.label(
        svg,
        16,
        y + rh / 2 + (rh < 30 ? 8 : 10),
        scaleLabel(key, lo, hi, unit),
        "#95a2b8",
        { size: narrow || rh < 30 ? 7.5 : 9, mono: true, align: "start" },
      );
      const points = [];
      for (let cycle = 0; cycle < cycles; cycle++) {
        const xOf = (p) => left + ((p + cycle) * span) / cycles;
        if (key === "gate") {
          points.push(
            [xOf(0), yOf(1)],
            [xOf(m.duty), yOf(1)],
            [xOf(m.duty), yOf(0)],
            [xOf(1), yOf(0)],
          );
        } else {
          m.t.forEach((p, j) => points.push([xOf(p), yOf(vals[j])]));
        }
      }
      const d =
        "M" +
        points.map(([x, yy]) => x.toFixed(2) + " " + yy.toFixed(2)).join(" ");
      add(
        "path",
        { d, fill: "none", stroke: color, "stroke-width": 3.8, opacity: 0.075 },
        svg,
      );
      add(
        "path",
        {
          d,
          fill: "none",
          stroke: color,
          "stroke-width": narrow ? 1.25 : 1.65,
          "stroke-linejoin": "round",
        },
        svg,
      );
      dots.push(
        add(
          "circle",
          {
            r: narrow ? 2.2 : 2.9,
            fill: color,
            stroke: "#111725",
            "stroke-width": 1,
          },
          svg,
        ),
      );
      digits.push(
        Circuit.label(svg, width - 8, y + rh / 2 + 3, "—", color, {
          size: narrow ? 10 : 12,
          mono: true,
          align: "end",
        }),
      );
    });
    const cursor = add(
      "path",
      {
        d: "M0 0V" + (rh * 7 + 4),
        stroke: "#edf2fb",
        "stroke-width": 1,
        opacity: ".65",
      },
      svg,
    );
    const cap = add("path", { d: "M-3.5 0h7L0 4z", fill: "#f5e5cd" }, svg);
    const hit = add(
      "rect",
      {
        x: left,
        y: 0,
        width: span,
        height: rh * 7 + 4,
        fill: "transparent",
        style: "cursor:crosshair;touch-action:pan-y",
      },
      svg,
    );
    function position(e) {
      const b = svg.getBoundingClientRect();
      return Math.max(
        0,
        Math.min(cycles, ((e.clientX - b.left - left) / span) * cycles),
      );
    }
    hit.addEventListener("pointermove", (e) => {
      if (e.pointerType !== "touch") onPoint(position(e));
    });
    hit.addEventListener("pointerleave", onLeave);
    hit.addEventListener("click", (e) => onCommit(position(e)));
    return {
      svg,
      update(v, p, turn) {
        const xx = left + (((turn % cycles) + p) * span) / cycles;
        const move = "translate(" + xx.toFixed(2) + " 0)";
        cursor.setAttribute("transform", move);
        cap.setAttribute("transform", move);
        rows.forEach(([key, , unit, , prec], i) => {
          dots[i].setAttribute("cx", xx);
          dots[i].setAttribute("cy", transforms[i](v[key]));
          const str =
            key === "gate"
              ? v.gate
                ? "1 · ON"
                : "0 · OFF"
              : v[key].toFixed(prec) + " " + unit;
          if (digits[i].textContent !== str) digits[i].textContent = str;
        });
      },
    };
  }
  return { build, rows, scaleLabel };
})();
