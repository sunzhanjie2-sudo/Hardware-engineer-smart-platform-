(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const data = JSON.parse($("film-data").textContent),
    catalog = data.projects;
  const icons = {
    pause: "M7 5v14M17 5v14",
    play: "m7 4 12 8-12 8z",
    step: "m5 5 10 7-10 7zM18 5v14",
    book: "M4 4h6q2 0 2 2 0-2 2-2h6v14h-6q-2 0-2 2 0-2-2-2H4zM12 6v14",
    tune: "M3 6h6m5 0h7M3 12h11m5 0h2M3 18h2m5 0h11M9 3v6m5 0v6M6 15v6",
    full: "M4 9V4h5m6 0h5v5m0 6v5h-5m-6 0H4v-5",
    energy: "m13 2-9 12h7l-1 8 10-14h-7z",
    wave: "M2 12h4l3-8 5 16 3-9h5",
    magnet: "M4 7v6a8 8 0 0 0 16 0V7h-4v6a4 4 0 0 1-8 0V7zM4 10h4m8 0h4",
    flow: "M2 7h15m-4-3 4 3-4 3M6 17h16m-4-3 4 3-4 3",
    close: "m5 5 14 14M19 5 5 19",
    cursor: "m5 3 4 17 4-6 6-3z",
    download: "M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4",
    once: "M5 7h13v11H5M5 3v8l4-4",
  };
  function icon(name) {
    return (
      '<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="' +
      icons[name] +
      '"/></svg>'
    );
  }
  document
    .querySelectorAll("[data-icon]")
    .forEach((n) => (n.innerHTML = icon(n.dataset.icon)));
  const clock = new Cycle.Clock(),
    options = { energy: false, flow: true, flux: true, wave: true };
  let key =
    new URLSearchParams(location.search).get("project") === "pwm"
      ? "pwm"
      : "qr";
  let m = catalog[key].cases[0],
    rig,
    scope,
    cycles = 1,
    preview = null,
    hoverWasRunning = false;
  let live = false,
    sourceToken = "",
    requestId = 0,
    pendingId = 0,
    timer,
    aborter,
    status = "",
    panelKind = "",
    openTour = true;
  let launchTime = performance.now(),
    requestBusy = false,
    lastScopeWidth = 0;
  let desired = { ...m.controls },
    lastStage = "",
    lastPlay = "",
    previousMobile = null;
  const short = (n, d = 2) =>
    Number(n)
      .toFixed(d)
      .replace(/\.?0+$/, "") || "0";
  const mobile = () => matchMedia("(max-width:700px)").matches;
  function html(s) {
    return String(s).replace(
      /[&<>"']/g,
      (c) =>
        ({
          "&": "&amp;",
          "<": "&lt;",
          ">": "&gt;",
          '"': "&quot;",
          "'": "&#39;",
        })[c],
    );
  }
  function setText(id, value) {
    if ($(id).textContent !== value) $(id).textContent = value;
  }
  function toast(msg) {
    const n = $("toast");
    n.textContent = msg;
    n.style.display = "block";
    clearTimeout(toast.timer);
    toast.timer = setTimeout(() => (n.style.display = ""), 3200);
  }
  function setStatus(msg) {
    status = msg;
    const box = $("changeStatus");
    if (box) box.textContent = msg;
  }
  function artwork(vert = mobile()) {
    return Artwork.build(m, rig, options, vert);
  }
  function saveSvg() {
    const url = URL.createObjectURL(
      new Blob([artwork()], { type: "image/svg+xml;charset=utf-8" }),
    );
    const a = document.createElement("a");
    a.href = url;
    a.download =
      "反激能量场-" + m.controls.vin + "V-" + m.controls.watts + "W.svg";
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  }
  function trackMarkup() {
    const idle = Math.max(0, 1 - m.transferEnd);
    $("trackSegs").innerHTML = [m.duty, m.transferEnd - m.duty, idle]
      .map((n) => '<i style="width:' + n * 100 + '%"></i>')
      .join("");
    $("gotoIdle").hidden = idle < 1e-7;
    $("idleLegend").hidden = idle < 1e-7;
    const idleLabel = key === "qr" ? "谷底等待" : "零电流间隔";
    $("gotoIdle").querySelector("span").textContent = idleLabel;
    $("idleLegend").innerHTML = '<i class="swatch idle"></i>' + idleLabel;
    $("regime").textContent = (key === "qr" ? "QR / " : "PWM / ") + m.mode;
    const liveEdit = m.source.snapshot === "";
    $("projectLabel").textContent =
      (liveEdit ? "工程输入" : key === "qr" ? "92 W" : "30 W") +
      " · " +
      (key === "qr" ? "QR FLYBACK" : "PWM FLYBACK");
    setText(
      "revision",
      liveEdit ? "LIVE" : catalog[key].revision.toUpperCase(),
    );
    setText(
      "sceneLabel",
      "T1 · " + m.core.replace("-", "/") + "  /  " + m.turns.join("·"),
    );
    $("metricVin").innerHTML = short(m.controls.vin) + " <b>V</b>";
    $("metricFreq").innerHTML = (m.frequency / 1000).toFixed(2) + " <b>kHz</b>";
    setText("timeSpan", "0 — " + (cycles * m.period * 1e6).toFixed(2) + " µs");
    setText(
      "footerSource",
      (live ? "本机计算器" : "离线计算快照") +
        " · " +
        (liveEdit
          ? "已保存工程"
          : catalog[key].revision + " · " + sourceKind()),
    );
  }
  function clearPreview(resume = true) {
    if (preview === null) return;
    preview = null;
    if (resume && hoverWasRunning) clock.running = true;
    hoverWasRunning = false;
    clock.previous = null;
  }
  function point(u) {
    if (preview === null) {
      hoverWasRunning = clock.running;
      clock.running = false;
    }
    preview = Math.max(0, Math.min(cycles, u));
    openTour = false;
    render();
  }
  function commit(u) {
    clearPreview(false);
    clock.running = false;
    clock.turns = u >= cycles ? cycles - 1 : Math.floor(u);
    clock.seek(u >= cycles ? 1 : u % 1);
    openTour = false;
    render();
  }
  function buildScope() {
    if (!options.wave) return;
    lastScopeWidth = $("scopeMount").clientWidth;
    scope = Scope.build(
      $("scopeMount"),
      m,
      cycles,
      point,
      () => {
        clearPreview();
        render();
      },
      commit,
    );
    setText("timeSpan", "0 — " + (cycles * m.period * 1e6).toFixed(2) + " µs");
  }
  function mount() {
    rig = Circuit.mount(m, mobile());
    previousMobile = mobile();
    buildScope();
    trackMarkup();
    lastStage = "";
    render();
  }
  function adopt(record, adjustControls = true) {
    m = record;
    key = record.key;
    if (adjustControls) desired = { ...m.controls };
    clearPreview();
    mount();
    if (panelKind === "settings") showSettings();
  }
  function setPlayUI() {
    const state = clock.running ? "pause" : "play";
    if (lastPlay === state) return;
    lastPlay = state;
    $("playBtn").innerHTML = icon(state);
    $("playBtn").setAttribute("aria-label", clock.running ? "暂停" : "播放");
    $("playBtn").title = clock.running ? "暂停 · 空格" : "播放 · 空格";
  }
  function render(ts = performance.now()) {
    if (!rig) return;
    const p =
      preview === null ? clock.phase : preview >= cycles ? 1 : preview % 1;
    const turn =
      preview === null
        ? clock.turns
        : Math.min(cycles - 1, Math.floor(preview));
    const v = Cycle.read(m, p),
      phase = Cycle.names[v.stage];
    Cycle.paint(rig, m, v, p, options);
    // The opening iris is optical only. It never changes electrical timing.
    const intro =
      openTour && !matchMedia("(prefers-reduced-motion: reduce)").matches
        ? Math.max(0, 1 - (ts - launchTime) / 2100)
        : 0;
    if (intro > 0 || rig.zoomed) {
      const { cx, cy, width, height } = rig.viewport;
      const zoom = 1 + 0.52 * intro * intro,
        offset = 1 - 1 / zoom;
      rig.svg.setAttribute(
        "viewBox",
        [cx * offset, cy * offset, width / zoom, height / zoom].join(" "),
      );
      rig.svg.style.overflow = intro > 0 ? "hidden" : "visible";
      rig.zoomed = intro > 0;
    }
    if (intro > 0) {
      rig.wires.setAttribute(
        "opacity",
        (
          (options.energy ? 0.24 : 0.7) * Math.min(1, 0.16 + (1 - intro) * 1.35)
        ).toFixed(3),
      );
    }
    if (lastStage !== v.stage) {
      lastStage = v.stage;
      $("field").style.setProperty("--phase", phase[3]);
      setText("phaseEn", phase[0]);
      setText("phaseName", phase[1]);
      setText("phaseDesc", phase[2]);
      for (const [id, st] of [
        ["gotoOn", "on"],
        ["gotoOff", "off"],
        ["gotoIdle", key === "qr" ? "idle" : "rest"],
      ])
        $(id).setAttribute("aria-current", String(st === v.stage));
    }
    if (v.stage === "on" && m.mode === "CCM" && v.is > m.peaks.is * 0.001)
      setText("phaseDesc", "Q1 已开通，副边电流在漏感换流期间降至零。");
    else if (v.stage === "off" && v.ic < 0 && v.is > m.peaks.is * 0.001)
      setText(
        "phaseDesc",
        "副边仍在传能，整流电流低于负载需求，输出电容同时补流。",
      );
    else if (v.stage === "off" && v.ic > 0)
      setText("phaseDesc", "Q1 关断。副边电流供给负载，余量为输出电容充电。");
    else setText("phaseDesc", phase[2]);
    setText("fieldEnergy", v.energy.toFixed(3));
    setText(
      "clockValue",
      (p * m.period * 1e6).toFixed(2) +
        " / " +
        (m.period * 1e6).toFixed(2) +
        " µs",
    );
    $("trackPin").style.left = p * 100 + "%";
    $("scrubber").value = Math.round(p * 10000);
    setPlayUI();
    if (options.wave && scope) scope.update(v, p, turn);
    const probes = $("windingRead");
    if (
      probes &&
      (!render.lastProbe || ts - render.lastProbe > 70 || !clock.running)
    ) {
      render.lastProbe = ts;
      const values = [v.ip, v.is, v.ia, v.vp, v.vs, v.va];
      probes
        .querySelectorAll("b")
        .forEach(
          (el, i) =>
            (el.textContent =
              values[i].toFixed(i < 3 ? 3 : 2) + (i < 3 ? " A" : " V")),
        );
    }
  }
  function frame(stamp) {
    if (!document.hidden) {
      clock.tick(stamp, m.period);
      if (
        clock.running ||
        clock.once ||
        lastPlay === "pause" ||
        preview !== null ||
        (openTour && stamp - launchTime < 2400)
      )
        render(stamp);
    }
    requestAnimationFrame(frame);
  }
  function pauseAt(p) {
    clearPreview(false);
    clock.running = false;
    clock.once = false;
    clock.seek(p);
    openTour = false;
    render();
  }
  function togglePlay() {
    clearPreview(false);
    openTour = false;
    clock.once = false;
    if (!clock.running && clock.phase >= 1) clock.seek(0);
    clock.running = !clock.running;
    clock.previous = null;
    render();
  }
  $("playBtn").onclick = togglePlay;
  $("stepBtn").onclick = () => pauseAt((clock.phase + 1 / 64) % 1);
  const once = document.createElement("button");
  once.className = "step";
  once.id = "onceBtn";
  once.title = "播放一个完整周期后暂停";
  once.setAttribute("aria-label", "单周期播放一次");
  once.innerHTML = icon("once");
  $("stepBtn").after(once);
  once.onclick = () => {
    clearPreview(false);
    openTour = false;
    clock.seek(0);
    clock.turns = 0;
    clock.once = true;
    clock.running = true;
    render();
  };
  $("speed").onchange = (e) => {
    clock.speed = Number(e.target.value);
    clock.previous = null;
  };
  $("speed").title = "1× 每秒推进 7 µs 物理时间";
  $("scrubber").oninput = (e) => pauseAt(Number(e.target.value) / 10000);
  $("gotoOn").onclick = () => pauseAt(m.duty * 0.52);
  $("gotoOff").onclick = () =>
    pauseAt(m.duty + (m.transferEnd - m.duty) * 0.32);
  $("gotoIdle").onclick = () => pauseAt((m.transferEnd + 1) / 2);
  for (const [id, flag] of [
    ["energyBtn", "energy"],
    ["flowBtn", "flow"],
    ["fluxBtn", "flux"],
    ["waveBtn", "wave"],
  ]) {
    $(id).onclick = () => {
      options[flag] = !options[flag];
      $(id).setAttribute("aria-pressed", String(options[flag]));
      document.body.classList.toggle("energy-active", options.energy);
      if (flag === "wave") {
        clearPreview();
        $("scope").hidden = !options.wave;
        if (options.wave) buildScope();
      }
      openTour = false;
      render();
    };
  }
  document.querySelectorAll("[data-cycles]").forEach(
    (b) =>
      (b.onclick = () => {
        clearPreview();
        cycles = Number(b.dataset.cycles);
        clock.turns = 0;
        document.querySelectorAll("[data-cycles]").forEach((x) => {
          const selected = x === b;
          x.classList.toggle("selected", selected);
          x.setAttribute("aria-pressed", String(selected));
        });
        buildScope();
        render();
      }),
  );
  function openPanel(kind) {
    panelKind = kind;
    openTour = false;
    clearPreview();
    if (kind === "settings") showSettings();
    else showSources();
    if (!$("panel").open) $("panel").showModal();
  }
  $("settingsBtn").onclick = () => openPanel("settings");
  $("infoBtn").onclick = () => openPanel("sources");
  $("panel").addEventListener("close", () => (panelKind = ""));
  $("closePanel").onclick = () => $("panel").close();
  $("panel").addEventListener("click", (e) => {
    if (e.target === $("panel")) {
      const b = $("panel").getBoundingClientRect();
      if (
        e.clientX < b.left ||
        e.clientX > b.right ||
        e.clientY < b.top ||
        e.clientY > b.bottom
      )
        $("panel").close();
    }
  });
  $("fullBtn").onclick = async () => {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else await document.documentElement.requestFullscreen();
    } catch {
      toast("此浏览器需从菜单进入全屏");
    }
  };
  $("svgBtn").onclick = saveSvg;
  const metric = (k, v) =>
    "<div><span>" + html(k) + "</span><b>" + html(v) + "</b></div>";
  function showSettings() {
    const focused = $("panel").open
      ? document.activeElement?.dataset.field
      : null;
    $("panelTitle").textContent = "工况设置";
    const bundle = catalog[key],
      cases = bundle.cases;
    const sel = (field, title, unit) => {
      const vals = [...new Set(cases.map((c) => c.controls[field]))].sort(
        (a, b) => a - b,
      );
      return (
        "<label>" +
        title +
        " / " +
        unit +
        '<select data-field="' +
        field +
        '">' +
        vals
          .map(
            (n) =>
              '<option value="' +
              n +
              '" ' +
              (Math.abs(n - desired[field]) < 1e-7 ? "selected" : "") +
              ">" +
              n +
              "</option>",
          )
          .join("") +
        "</select></label>"
      );
    };
    const num = (field, title, unit, scale = 1) =>
      "<label>" +
      title +
      " / " +
      unit +
      '<input data-field="' +
      field +
      '" data-scale="' +
      scale +
      '" type="number" min="0.001" step="any" value="' +
      Number((desired[field] / scale).toFixed(6)) +
      '"></label>';
    $("panelBody").innerHTML =
      '<label>工程<select id="projectSel">' +
      Object.entries(catalog)
        .map(
          ([k, p]) =>
            '<option value="' +
            k +
            '" ' +
            (k === key ? "selected" : "") +
            ">" +
            html(p.label + " · " + p.revision) +
            "</option>",
        )
        .join("") +
      "</select></label>" +
      '<div class="formgrid">' +
      (live
        ? num("vin", "输入端口", "V") +
          num("watts", "主路功率", "W") +
          num("volts", "输出目标", "V") +
          num(
            "frequency",
            key === "qr" ? "设计频率上限" : "开关频率",
            "kHz",
            1000,
          )
        : sel("vin", "输入端口", "V") + sel("watts", "主路功率", "W")) +
      "</div>" +
      '<p class="panel-note">' +
      (live
        ? "修改数值会调用本机计算器。已连接的工程保存后会自动重读。"
        : "离线可选 18 组原生计算工况。双击「启动实时计算」可输入任意工况并跟随工程保存。") +
      "</p>" +
      "<h3>工作模式</h3>" +
      [
        ["qr", "QR / BCM"],
        ["CCM", "定频 CCM"],
        ["DCM", "定频 DCM"],
      ]
        .map(
          ([k, t]) =>
            '<button class="chip" data-reg="' +
            k +
            '" aria-pressed="' +
            ((k === "qr" && key === "qr") || (key === "pwm" && k === m.mode)) +
            '">' +
            t +
            "</button>",
        )
        .join("") +
      '<p class="panel-status" id="changeStatus" role="status">' +
      html(status) +
      "</p>" +
      '<h3>磁件与周期</h3><div class="matrix">' +
      [
        ["磁芯", m.core],
        ["匝数 P : S : AUX", m.turns.join(" : ")],
        ["原边自感 Lp", short(m.selfUH, 3) + " µH"],
        ["原边短路漏感", short(m.leakUH, 3) + " µH"],
        ["有效截面 Aₑ", short(m.area, 2) + " mm²"],
        ["导通占空比", (m.duty * 100).toFixed(2) + "%"],
        ["主路峰值电流", m.peaks.is.toFixed(3) + " A"],
        ["原边峰值电流", m.peaks.ip.toFixed(3) + " A"],
        ["VDS 周期峰值", m.peaks.vds.toFixed(2) + " V"],
        ["整流反压峰值", m.diodeReverse.toFixed(2) + " V"],
        ["Bλ 峰值", m.peaks.b.toFixed(2) + " mT"],
        ["辅助端电压", m.aux.toFixed(2) + " V"],
      ]
        .map(([k, v]) => metric(k, v))
        .join("") +
      "</div>" +
      '<details><summary>绕组瞬时值与参考方向</summary><p>正电流流入各绕组同名端。电压为同名端对另一端的感应电压，未计绕组铜阻压降。</p><div id="windingRead" class="matrix">' +
      ["iP", "iS", "iAUX", "eP", "eS", "eAUX"]
        .map((k) => metric(k, "—"))
        .join("") +
      "</div></details>";
    $("projectSel").onchange = (e) =>
      switchCase(e.target.value, catalog[e.target.value].cases[0]);
    $("panelBody")
      .querySelectorAll("[data-field]")
      .forEach((input) => {
        const update = () => {
          const raw =
            input.valueAsNumber !== undefined
              ? input.valueAsNumber
              : Number(input.value);
          if (!Number.isFinite(raw) || raw <= 0) {
            cancelPending();
            setStatus("请输入大于零的有效数值。");
            return;
          }
          desired[input.dataset.field] = raw * Number(input.dataset.scale || 1);
          queueChange();
        };
        if (input.tagName === "SELECT") input.onchange = update;
        else input.oninput = update;
      });
    $("panelBody")
      .querySelectorAll("[data-reg]")
      .forEach(
        (btn) =>
          (btn.onclick = () => {
            const r = btn.dataset.reg,
              dest = r === "qr" ? "qr" : "pwm";
            const c = catalog[dest].cases.find(
              (x) => r === "qr" || x.mode === r,
            );
            switchCase(dest, c);
          }),
      );
    if (focused)
      $("panelBody")
        .querySelector('[data-field="' + focused + '"]')
        ?.focus({ preventScroll: true });
    render();
  }
  function sourceKind() {
    const nominal = catalog[key].cases[0].controls;
    const endpoint =
      m.bounds.includes(m.controls.vin) &&
      ["watts", "volts", "frequency"].every(
        (field) => Math.abs(m.controls[field] - nominal[field]) < 1e-8,
      );
    return endpoint ? "联合归档端点复算" : "冻结硬件变工况复算";
  }
  function showSources() {
    $("panelTitle").textContent = "数据来源";
    const scale = (m.period * 1e6).toFixed(3);
    let chart = "";
    if (key === "qr" && m.source.snapshot === catalog.qr.archive.snapshot) {
      const refs = data.startup,
        selected = refs.reduce((a, b) =>
          Math.abs(b.vin - m.controls.vin) < Math.abs(a.vin - m.controls.vin)
            ? b
            : a,
        );
      const ww = 400,
        hh = 83,
        x = 10,
        y = 9,
        tmax = selected.time.at(-1),
        max = Math.max(...selected.vo);
      const d = selected.time
        .map(
          (t, i) =>
            (x + (t / tmax) * (ww - 20)).toFixed(2) +
            " " +
            (y + (1 - selected.vo[i] / max) * (hh - 19)).toFixed(2),
        )
        .join(" ");
      chart =
        "<h3>板级 LTspice · 冷启动对照</h3><p>" +
        selected.vin +
        " V 归档工况，J2 峰值 " +
        selected.peak.toFixed(2) +
        " V，观察窗 " +
        tmax.toFixed(2) +
        ' s。横轴从启动命令起算。</p><svg viewBox="0 0 400 83" width="100%" role="img" aria-label="J2 冷启动时序"><rect width="400" height="83" rx="5" fill="#0c121e"/><path d="M10 71H390" stroke="#425168"/><path d="M' +
        d +
        '" fill="none" stroke="#82dbd4" stroke-width="1.6"/></svg><p><code>' +
        html(selected.file) +
        "</code></p>";
    }
    $("panelBody").innerHTML =
      '<p class="panel-note">' +
      html(
        m.source.snapshot
          ? catalog[key].label +
              " · " +
              catalog[key].revision +
              " · " +
              sourceKind()
          : "正在跟随本机保存的工程输入",
      ) +
      "</p>" +
      '<div class="matrix">' +
      [
        ["周期", scale + " µs"],
        ["绕组模型", "互感矩阵 RL"],
        ["电荷残差", m.chargeError.toExponential(2)],
        ["能量相对残差", m.energyError.toExponential(2)],
      ]
        .map(([k, v]) => metric(k, v))
        .join("") +
      "</div>" +
      "<h3>七路波形怎样读取</h3><ul><li>Gate 表示 Q1 开关指令，单位为逻辑 0 / 1。此周期解没有模拟 VGS 或米勒平台。原边电流取物理绕组支路，RCD 换流期间可在 Q1 关断后短暂延续。</li>" +
      "<li>主输出的次级绕组与整流器串联，两路电流重合。输出纹波取计算器的电容组 ESR 与电荷模型，输出端在防反级之后。</li>" +
      "<li>Bλ = λp / (Np·Ae) 为原边磁链折算的截面参考。磁场能量 W = ½ iᵀLi，涵盖互感与漏磁。场线和绕组分层用于演示强弱和方向，局部磁密需另取场解。</li>" +
      "<li>QR 单周期模型给出退磁终点和谷底等待，VDS 沿用矩阵解。谷底期间的 Coss 振铃、硅片延时和启动过程另由板级模型验证。辅助端按当前求解配置加载。</li>" +
      "<li>1× 每秒推进 7 µs；CCM / DCM 由同一硬件的工况求解判定。频率、占空比、Bλ、波形与读数均取当前周期。</li></ul>" +
      chart +
      "<details><summary>追溯当前输入</summary><p><code>" +
      html(m.source.file) +
      "</code></p><p>输入 SHA-256<br><code>" +
      html(m.source.sha256) +
      "</code></p>" +
      (m.source.snapshot
        ? "<p>联合快照 ID<br><code>" + html(m.source.snapshot) + "</code></p>"
        : "") +
      "<p>默认跟随的可编辑文件为 <code>" +
      html(catalog[key].editable) +
      "</code>。实时入口也接受拖入的一主一辅反激工程 JSON。</p></details>";
  }
  function cancelPending() {
    requestId++;
    clearTimeout(timer);
    if (aborter) aborter.abort();
    requestBusy = false;
  }
  function switchCase(newKey, record) {
    cancelPending();
    pendingId++;
    sourceToken = "";
    setStatus("");
    key = newKey;
    adopt(record);
    if (live) refreshState(true, { ...record.controls });
  }
  function queueChange() {
    cancelPending();
    const found = catalog[key].cases.find((x) =>
      Object.entries(desired).every(
        ([k, v]) => Math.abs(x.controls[k] - v) < 1e-7,
      ),
    );
    if (!live) {
      if (found) {
        adopt(found);
        setStatus("已载入该工况的计算器周期。");
      }
      return;
    }
    const ticket = requestId;
    setStatus("正在重算，画面暂时保留上一个有效周期…");
    timer = setTimeout(() => solveLive(ticket, { ...desired }), 190);
  }
  async function solveLive(id, controls) {
    if (id !== requestId) return;
    requestBusy = true;
    aborter = new AbortController();
    try {
      const response = await fetch("/api/cycle", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ project: key, controls }),
        signal: aborter.signal,
      });
      const body = await response.json();
      if (id !== requestId) return;
      if (!response.ok) throw Error(body.error || "未得到有效的周期解");
      sourceToken = body.stamp;
      setStatus("已更新本机计算结果。");
      adopt(body.cycle);
    } catch (error) {
      if (id === requestId && error.name !== "AbortError") {
        setStatus("该工况未采用，保留上次有效结果。" + error.message);
        setText("footerSource", "本次求解未采用 · 画面为上次有效工况");
      }
    } finally {
      if (id === requestId) requestBusy = false;
    }
  }
  async function refreshState(force = false, requested = null) {
    const k = key,
      seq = pendingId;
    try {
      const res = await fetch("/api/state?project=" + encodeURIComponent(k), {
        cache: "no-store",
      });
      const body = await res.json();
      if (!res.ok) throw Error(body.error || "无法读取工程状态");
      if (seq !== pendingId || k !== key) return;
      const was = live;
      live = true;
      if (force || body.stamp !== sourceToken || !was) {
        cancelPending();
        sourceToken = body.stamp;
        desired = requested || body.defaults;
        setStatus("正在同步计算器工程…");
        if (panelKind === "settings") showSettings();
        await solveLive(requestId, { ...desired });
      }
    } catch (e) {
      if (seq !== pendingId || k !== key) return;
      if (live) {
        setStatus("工程连接异常，保留上一次有效解。" + e.message);
        setText("footerSource", "工程连接异常 · 画面为上次有效工况");
      }
    }
  }
  document.addEventListener("keydown", (e) => {
    if (
      $("panel").open ||
      ["INPUT", "SELECT", "BUTTON", "TEXTAREA", "A"].includes(e.target.tagName)
    )
      return;
    if (e.code === "Space") {
      e.preventDefault();
      togglePlay();
    } else if (e.code === "ArrowRight") {
      e.preventDefault();
      $("stepBtn").click();
    } else if (e.key.toLowerCase() === "e") $("energyBtn").click();
  });
  document.addEventListener("visibilitychange", () => {
    clock.previous = null;
    if (document.hidden) clearPreview();
  });
  let sizing;
  window.addEventListener("resize", () => {
    clearTimeout(sizing);
    sizing = setTimeout(() => {
      if (previousMobile !== mobile()) mount();
      else if (lastScopeWidth !== $("scopeMount").clientWidth) {
        buildScope();
        render();
      }
    }, 70);
  });
  // This namespace also enables deterministic frame export and numerical regression checks.
  window.FluxLab = {
    get cycle() {
      return m;
    },
    get phase() {
      return clock.phase;
    },
    get running() {
      return clock.running;
    },
    sample: (p) => Cycle.read(m, p),
    seek: pauseAt,
    artwork,
    select: (k, i = 0) => switchCase(k, catalog[k].cases[i]),
    present(p, introFraction = 1) {
      pauseAt(p);
      if (introFraction < 1) {
        openTour = true;
        launchTime = performance.now() - introFraction * 2100;
        render();
      }
    },
    get state() {
      return {
        key,
        live,
        requestBusy,
        cycles,
        options: { ...options },
        status,
        sourceToken,
      };
    },
  };
  mount();
  requestAnimationFrame(frame);
  if (location.protocol === "http:" || location.protocol === "https:") {
    refreshState(true);
    setInterval(() => {
      if (!document.hidden && !requestBusy) refreshState();
    }, 2000);
  }
})();
