const Circuit = (() => {
  const NS = "http://www.w3.org/2000/svg",
    gold = "#ffb477",
    cyan = "#83e7e0",
    violet = "#c1a8ff";
  const make = (name, attrs = {}, parent) => {
    const node = document.createElementNS(NS, name);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    if (parent) parent.append(node);
    return node;
  };
  function label(g, x, y, str, fill, options = {}) {
    const el = make(
      "text",
      {
        x,
        y,
        fill,
        "font-size": options.size || 12,
        "font-family": options.mono
          ? "Consolas,monospace"
          : "'Microsoft YaHei UI','PingFang SC',Arial,sans-serif",
        "text-anchor": options.align || "middle",
        "letter-spacing": options.mono ? ".7" : ".3",
      },
      g,
    );
    el.textContent = str;
    return el;
  }
  const line = (g, d, color = "#8194ac", width = 1.6, extra = {}) =>
    make(
      "path",
      {
        d,
        fill: "none",
        stroke: color,
        "stroke-width": width,
        "stroke-linejoin": "round",
        "stroke-linecap": "round",
        ...extra,
      },
      g,
    );
  const dot = (g, x, y, color, r = 2.8) =>
    make("circle", { cx: x, cy: y, r, fill: color }, g);
  function diode(g, x, y, c, dir = 1, size = 1) {
    const a = make(
      "g",
      {
        transform:
          "translate(" +
          x +
          " " +
          y +
          ") scale(" +
          dir * size +
          " " +
          size +
          ")",
      },
      g,
    );
    make(
      "path",
      {
        d: "M-7 -8 6 0 -7 8Z",
        fill: "#15222d",
        stroke: c,
        "stroke-width": 1.8,
      },
      a,
    );
    line(a, "M7 -9V9", c, 2);
  }
  function ground(g, x, y, c) {
    line(g, "M" + x + " " + y + "v5m-7 0h14m-11 3h8m-6 3h4", c, 1.1);
  }
  function mount(model, compact) {
    const svg = document.getElementById("fieldScene"),
      studio = svg.querySelector("#studio");
    const w = compact ? 600 : 940,
      cx = compact ? 300 : 457,
      cy = compact ? 203 : 200,
      k = compact ? 1.06 : 1;
    svg.setAttribute("viewBox", "0 0 " + w + " " + (compact ? 419 : 430));
    studio.setAttribute(
      "transform",
      "translate(" + cx + " " + cy + ") scale(" + k + ")",
    );
    svg.querySelector("#coreEtch").textContent = model.core.replace("-", "/");
    const rear = svg.querySelector("#rearFields"),
      front = svg.querySelector("#frontFields");
    rear.replaceChildren();
    front.replaceChildren();
    const warm = make(
      "ellipse",
      {
        cx: -59,
        cy: 14,
        rx: 132,
        ry: 119,
        fill: "url(#ember)",
        id: "warmAura",
      },
      rear,
    );
    const cool = make(
      "ellipse",
      { cx: 66, cy: 12, rx: 139, ry: 124, fill: "url(#ocean)", id: "coolAura" },
      rear,
    );
    const loops = make("g", { id: "fieldLines", fill: "none" }, rear),
      glints = make("g", { id: "fieldGlints", fill: "none" }, front);
    const coreFlux = make("g", { id: "coreFlux", fill: "none" }, front);
    // One center limb and two return limbs. Flux keeps its polarity as its magnitude decays.
    for (const side of [-1, 1]) {
      const x = side * 101;
      const route =
        "M0 71V-66Q0 -78 " +
        side * 17 +
        " -82L" +
        x +
        " " +
        (-83 + side * 17) +
        "V" +
        (67 + side * 18) +
        "L0 87V71";
      line(coreFlux, route, "#ab9bf8", 8, { opacity: ".18" });
      line(coreFlux, route, "#c9b9ff", 1.4, { opacity: ".72" });
      line(coreFlux, route, "#f4eaff", 2.5, {
        "stroke-dasharray": "2 20",
        class: "flux-motion",
      });
    }
    const flash = make(
      "g",
      {
        id: "releaseFlash",
        opacity: 0,
        transform: "translate(78 1) rotate(-8)",
      },
      front,
    );
    make("ellipse", { rx: 74, ry: 30, fill: "url(#ocean)" }, flash);
    line(flash, "M-51 0H91", "#acfbed", 1, { opacity: ".75" });
    const skin = ["priSkin", "secSkin", "auxSkin"].map((id) =>
      svg.querySelector("#" + id),
    );
    for (let i = 0; i < 7; i++) {
      const s = 1 + i * 0.1;
      for (const side of [-1, 1]) {
        const curve =
          "M " +
          side * 25 +
          " -90 C " +
          side * 172 * s +
          " " +
          (-136 - i * 4) +
          " " +
          side * 219 * s +
          " " +
          (61 + i * 6) +
          " " +
          side * 64 +
          " 95";
        line(loops, curve, side < 0 ? gold : cyan, i % 3 === 0 ? 1.3 : 0.7, {
          opacity: 0.24 + i * 0.026,
        });
      }
    }
    for (let i = 0; i < 4; i++) {
      const dy = 22 - i * 27;
      line(
        glints,
        "M-81 " + dy + " Q-12 " + (dy + 77) + " 80 " + (dy + 24),
        i % 2 ? cyan : gold,
        1.15,
        { opacity: 0.58, "stroke-dasharray": "3 11" },
      );
    }
    const root = svg.querySelector("#circuit");
    root.replaceChildren();
    const artLabels = make("g", { id: "engineeringLabels" }, root);
    const wires = make("g", { id: "traces", fill: "none" }, root),
      symbols = make("g", { id: "schematicParts" }, root);
    const flows = make(
      "g",
      { id: "energyTracks", fill: "none", "pointer-events": "none" },
      root,
    );
    const tracks = {};
    function track(key, d, col) {
      const g = make("g", { "data-track": key }, flows);
      const bloom = line(g, d, col, 5, { opacity: ".14" });
      const ribbon = line(g, d, col, 2.2, {
        "stroke-dasharray": "6 22",
        opacity: ".84",
      });
      const flecks = line(g, d, "#fff5df", 2.6, {
        "stroke-dasharray": "1 83",
        opacity: ".95",
      });
      tracks[key] = { g, bloom, ribbon, flecks };
    }
    const src = compact ? 24 : 61,
      q = compact ? 85 : 196,
      c = compact ? 513 : 768,
      out = compact ? 574 : 876,
      px = cx - 156 * k,
      sx = cx + 156 * k,
      ptop = cy - 45 * k,
      pbot = cy + 59 * k,
      stop = cy - 35 * k,
      sbot = cy + 50 * k,
      top = compact ? 139 : 137,
      bot = compact ? 340 : 317,
      secTop = compact ? 143 : 142,
      secBot = compact ? 326 : 297;
    const rect = (sx + c) / 2 - 3,
      loadY = (secTop + secBot) / 2,
      capY = loadY + 2;
    function circuitPath(d, col) {
      line(wires, d, col, 1.65);
    }
    const dcUp =
      "M" +
      src +
      " " +
      (top + 40) +
      "V" +
      (top + 9) +
      "l9 -9H" +
      (px - 22) +
      "L" +
      px +
      " " +
      ptop;
    const drain = "M" + px + " " + pbot + "H" + (q + 14) + "l-14 12v12";
    const sourceReturn =
      "M" +
      q +
      " " +
      (pbot + 48) +
      "V" +
      (bot - 7) +
      "l-7 7H" +
      (src + 9) +
      "l-9 -9V" +
      (top + 74);
    circuitPath(dcUp, gold);
    circuitPath(drain, gold);
    circuitPath(sourceReturn, gold);
    const srcY = top + 57;
    make(
      "circle",
      {
        cx: src,
        cy: srcY,
        r: 17,
        fill: "#18202a",
        stroke: gold,
        "stroke-width": 1.7,
      },
      symbols,
    );
    line(
      symbols,
      "M" + (src - 5) + " " + (srcY - 5) + "h10m-5 -5v10m-5 8h10",
      gold,
      1.5,
    );
    label(artLabels, src, top - 12, "DC IN", gold, { mono: true });
    label(artLabels, src + 3, bot + 23, "PGND", "#a1afc0", {
      mono: true,
      size: 10,
    });
    ground(symbols, src + 12, bot, "#8e8b9a");
    // Input ceramics are drawn across the local switched rails.
    const cin = compact ? 54 : 111;
    line(
      wires,
      "M" +
        cin +
        " " +
        top +
        "V" +
        (srcY - 5) +
        "M" +
        cin +
        " " +
        (srcY + 3) +
        "V" +
        bot,
      "#847467",
      1,
    );
    line(
      symbols,
      "M" + (cin - 8) + " " + (srcY - 5) + "h16m-16 8h16",
      "#d2b39d",
      1.6,
    );
    label(
      artLabels,
      cin,
      srcY + 22,
      model.key === "qr" ? "C22" : "Cᵢₙ",
      "#afa395",
      { mono: true, size: 10 },
    );
    // The low-side N-MOS and the clamp both connect to the bottom of Np.
    const qy = pbot + 35;
    const qlamp = make(
      "circle",
      { id: "mosLamp", cx: q, cy: qy, r: 20, fill: "url(#ember)" },
      symbols,
    );
    line(
      symbols,
      "M" +
        q +
        " " +
        (qy - 12) +
        "v4h-9v4m0 2v4m0 2v4h9v5M" +
        (q - 13) +
        " " +
        (qy - 10) +
        "v20m-15 0h15",
      gold,
      2,
    );
    line(symbols, "M" + (q - 6) + " " + (qy + 5) + "l-4 -2 4 -2", gold, 1.1);
    label(artLabels, q - 23, qy - 2, "Q1", gold, {
      mono: true,
      size: 12,
      align: "end",
    });
    const qOn = label(artLabels, q - 21, qy + 14, "ON", gold, {
      mono: true,
      size: 10,
      align: "end",
    });
    const qOff = label(artLabels, q - 21, qy + 14, "OFF", "#b8c0d4", {
      mono: true,
      size: 10,
      align: "end",
    });
    qOn.id = "gateOnText";
    qOff.id = "gateOffText";
    const clamp = compact ? q + 21 : q + 31,
      boxY = top + 31;
    circuitPath(
      "M" +
        clamp +
        " " +
        pbot +
        "V" +
        (boxY + 13) +
        "M" +
        clamp +
        " " +
        (boxY - 12) +
        "V" +
        top,
      "#816957",
    );
    make(
      "rect",
      {
        x: clamp - 15,
        y: boxY - 12,
        width: 30,
        height: 24,
        rx: 3,
        fill: "#241f23",
        stroke: "#91715b",
      },
      symbols,
    );
    label(symbols, clamp, boxY + 3, "RCD", "#d9b695", { mono: true, size: 9 });
    dot(symbols, clamp, top, gold, 2);
    dot(symbols, clamp, pbot, gold, 2);
    track(
      "primary",
      dcUp +
        " M" +
        px +
        " " +
        pbot +
        "H" +
        (q + 14) +
        "l-14 12V" +
        (qy + 13) +
        " " +
        sourceReturn,
      gold,
    );
    track(
      "clamp",
      "M" +
        px +
        " " +
        pbot +
        "H" +
        clamp +
        "V" +
        top +
        "H" +
        (px - 22) +
        "L" +
        px +
        " " +
        ptop,
      gold,
    );
    dot(symbols, px, ptop, gold, 3.2);
    label(artLabels, px - 3, ptop - 12, "P · " + model.turns[0], gold, {
      mono: true,
      size: 11,
      align: "end",
    });
    // Dot is on the return end of both flyback outputs.
    const outStart =
      "M" + sx + " " + stop + "L" + (sx + 20) + " " + secTop + "H";
    circuitPath(outStart + (rect - 8), cyan);
    circuitPath("M" + (rect + 8) + " " + secTop + "H" + (c + 10), cyan);
    const dLamp = make(
      "ellipse",
      {
        id: "diodeLamp",
        cx: rect,
        cy: secTop,
        rx: 24,
        ry: 18,
        fill: "url(#ocean)",
      },
      symbols,
    );
    diode(symbols, rect, secTop, cyan);
    label(
      artLabels,
      rect,
      secTop - 13,
      model.key === "qr" ? "D3" : "D_O1",
      cyan,
      { mono: true, size: 11 },
    );
    const block = (out + c) / 2;
    circuitPath("M" + (c + 10) + " " + secTop + "H" + (block - 8), cyan);
    if (model.key === "qr") {
      diode(symbols, block, secTop, "#8bc7c9", 1, 0.77);
    } else {
      make(
        "rect",
        {
          x: block - 9,
          y: secTop - 5,
          width: 18,
          height: 10,
          rx: 2,
          fill: "#132b32",
          stroke: cyan,
        },
        symbols,
      );
    }
    label(
      artLabels,
      block,
      secTop - 14,
      model.key === "qr" ? "D5" : "Q_OUT",
      "#9cbec5",
      { mono: true, size: 10 },
    );
    circuitPath(
      "M" +
        (block + 8) +
        " " +
        secTop +
        "H" +
        (out - 8) +
        "l8 8V" +
        (loadY - 16),
      cyan,
    );
    circuitPath(
      "M" +
        out +
        " " +
        (loadY + 16) +
        "V" +
        (secBot - 9) +
        "l-9 9H" +
        (sx + 25) +
        "L" +
        sx +
        " " +
        sbot,
      cyan,
    );
    make(
      "rect",
      {
        x: out - 5,
        y: loadY - 16,
        width: 10,
        height: 32,
        fill: "#1b2d36",
        stroke: cyan,
        "stroke-width": 1.7,
      },
      symbols,
    );
    label(artLabels, out, loadY + 37, "Rᴸ", "#b4e4e1", {
      mono: true,
      size: 13,
    });
    label(artLabels, out, secTop - 17, "OUT", "#a8d4d4", {
      mono: true,
      size: 12,
    });
    const cdn =
      "M" +
      c +
      " " +
      secTop +
      "V" +
      (capY - 4) +
      "M" +
      c +
      " " +
      (capY + 4) +
      "V" +
      secBot;
    circuitPath(cdn, cyan);
    line(
      symbols,
      "M" + (c - 10) + " " + (capY - 4) + "h20m-20 8h20",
      cyan,
      2.1,
    );
    label(artLabels, c - 13, capY + 4, "Cₒ", cyan, {
      mono: true,
      size: 13,
      align: "end",
    });
    ground(symbols, out - 14, secBot, "#72a2ad");
    label(artLabels, out - 12, secBot + 25, "SGND", "#92b1bc", {
      mono: true,
      size: 10,
    });
    for (const yy of [secTop, secBot]) dot(symbols, c, yy, cyan);
    dot(symbols, sx, sbot, cyan, 3.3);
    label(
      artLabels,
      compact ? sx + 36 : sx + 1,
      compact ? secBot + 19 : sbot - 11,
      "S · " + model.turns[1],
      cyan,
      {
        mono: true,
        size: 11,
        align: compact ? "middle" : "start",
      },
    );
    track(
      "secondary",
      outStart +
        c +
        " M" +
        c +
        " " +
        secBot +
        "H" +
        (sx + 25) +
        "L" +
        sx +
        " " +
        sbot,
      cyan,
    );
    track(
      "load",
      "M" +
        c +
        " " +
        secTop +
        "H" +
        (out - 8) +
        "l8 8V" +
        (secBot - 9) +
        "l-9 9H" +
        c,
      cyan,
    );
    track("capacitor", "M" + c + " " + secTop + "V" + secBot, cyan);
    // Auxiliary rectification belongs to the hot-side controller supply.
    const ax = compact ? 50 : 207,
      ay = compact ? 76 : 73,
      mx = px + 38 * k,
      my = ptop - 44 * k,
      ax2 = mx - 23;
    const auxD = "M" + mx + " " + my + "L" + ax2 + " " + ay + "H" + (ax + 15),
      auxR =
        "M" +
        (ax + 15) +
        " " +
        (ay + 35) +
        "H" +
        (ax2 - 5) +
        "L" +
        (mx - 1) +
        " " +
        (my + 22);
    circuitPath(auxD, violet);
    circuitPath(auxR, "#817295");
    diode(symbols, ax + 49, ay, violet, -1, 0.75);
    make(
      "rect",
      {
        x: ax - 11,
        y: ay - 1,
        width: 30,
        height: 37,
        rx: 4,
        fill: "#232033",
        stroke: "#a997c7",
      },
      symbols,
    );
    label(symbols, ax + 4, ay + 21, "VCC", "#dfd1f8", { mono: true, size: 9 });
    dot(symbols, mx - 1, my + 22, violet, 2.8);
    ground(symbols, ax + 26, ay + 35, "#9487a5");
    label(
      artLabels,
      ax + 43,
      ay - 13,
      (model.key === "qr" ? "D4" : "D_O2") + " · AUX " + model.turns[2],
      violet,
      { mono: true, size: 10 },
    );
    track("aux", auxD + " " + auxR, violet);
    return {
      svg,
      viewport: { width: w, height: compact ? 419 : 430, cx, cy },
      tracks,
      artLabels,
      wires,
      symbols,
      qlamp,
      qOn,
      qOff,
      dLamp,
      loops,
      glints,
      warm,
      cool,
      coreFlux,
      skin,
      flash,
      compact,
    };
  }
  return { mount, make, label, gold, cyan, violet };
})();
