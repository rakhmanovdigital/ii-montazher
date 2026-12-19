// Свой персонаж, нарисованный кодом (SVG): тело, глаза, рот, ручки, ножки, аксессуары.
// Внешность — из geroy.json (что описал ученик словами или по картинке). 5 эмоций, позы, бег, прыжок, рот по громкости голоса.
// Два режима:
//   · лист эскиза (personazh.py eskiz): window.GEROY_LIST = { vid, kadry: [{emocia, poza}, …] } → все позы рядом;
//   · ролик (moushn.py, план с "geroy"): window.PLAN.geroy = { vid, rost, mesto, pol, deystviya, repliki } → window.GEROY(t).
(() => {
  const NS = "http://www.w3.org/2000/svg";
  const clamp = (v, a = 0, b = 1) => Math.max(a, Math.min(b, v));
  const lerp = (a, b, p) => a + (b - a) * p;
  const glide = (p) => 1 - Math.pow(1 - clamp(p), 1.7);
  const accelExit = (p) => Math.pow(clamp(p), 2.2);
  const back = (p) => { p = clamp(p); const c = 1.7; return 1 + (c + 1) * Math.pow(p - 1, 3) + c * Math.pow(p - 1, 2); };
  const inOut = (p) => { p = clamp(p); return p < 0.5 ? 2 * p * p : 1 - Math.pow(-2 * p + 2, 2) / 2; };

  const DEF = { imya: "Герой", telo: "kub", stil: "ploskiy", cvet: "#4DA3FF", glaza: "krug", nogi: 2, akses: [], akses_cvet: "#FFD60A", rot_cvet: "#3A1408", shcheki: true };

  // оттенки цвета: светлее / темнее
  function shade(hex, k) {
    const n = parseInt(hex.replace("#", "").padEnd(6, "0").slice(0, 6), 16);
    let r = (n >> 16) & 255, g = (n >> 8) & 255, b = n & 255;
    const f = (c) => Math.round(k >= 0 ? c + (255 - c) * k : c * (1 + k));
    r = f(r); g = f(g); b = f(b);
    return "#" + ((1 << 24) + (r << 16) + (g << 8) + b).toString(16).slice(1);
  }
  const svg = (tag, attrs = {}, parent) => {
    const e = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
    if (parent) parent.appendChild(e);
    return e;
  };
  let uid = 0;

  // форма тела: верх, центр лица, полуширина, плечи
  const FORMA = {
    kub: { top: -285, bot: -60, hw: 112, fy: -190, path: "M-112,-285 H112 V-60 H-112 Z" },
    krug: { top: -292, bot: -58, hw: 118, fy: -180, path: "M0,-292 A118,117 0 1,1 -0.1,-292 Z" },
    kapsula: { top: -300, bot: -55, hw: 98, fy: -205, path: "M-98,-202 A98,98 0 0,1 98,-202 V-140 A98,85 0 0,1 -98,-140 Z" },
    yaytso: { top: -300, bot: -55, hw: 108, fy: -185, path: "M0,-300 C80,-300 112,-200 108,-130 C104,-75 60,-55 0,-55 C-60,-55 -104,-75 -108,-130 C-112,-200 -80,-300 0,-300 Z" },
  };

  // ── построить персонажа (один экземпляр) ──
  function build(parent, vid0) {
    const V = { ...DEF, ...vid0 };
    const F = FORMA[V.telo] || FORMA.kub;
    const id = "g" + (++uid);
    const c1 = V.cvet, c2 = V.cvet2 || shade(c1, -0.18), c3 = V.cvet3 || shade(c1, 0.16), dark = V.kontur || shade(c1, -0.62);
    const root = svg("g", { class: "geroy-g" }, parent);
    const shadow = svg("ellipse", { cx: 0, cy: 4, rx: F.hw + 20, ry: 14, fill: "#000", opacity: 0.32 }, root);
    const body = svg("g", {}, root); // всё, что качается и сжимается
    // ножки
    const legs = [];
    const nl = V.nogi === 4 ? [-80, -28, 28, 80] : [-46, 46];
    for (const x of nl) {
      const lg = svg("g", {}, body);
      svg("rect", { x: x - 17, y: F.bot - 12, width: 34, height: 74 + (F.bot + 60) * -1 + 0, rx: V.stil === "voksel" ? 2 : 14, fill: c2 }, lg);
      svg("rect", { x: x - 22, y: -16, width: 44, height: 16, rx: V.stil === "voksel" ? 2 : 8, fill: shade(c2, -0.25) }, lg);
      legs.push(lg);
    }
    const torso = svg("g", {}, body);
    const armB = svg("g", {}, torso);
    // тело
    const clipId = id + "c";
    const defs = svg("defs", {}, root);
    svg("path", { d: F.path, id: clipId + "p" }, svg("clipPath", { id: clipId }, defs));
    svg("path", { d: F.path, fill: c1 }, torso);
    if (V.stil === "voksel") {
      // кубики трёх оттенков (зерно — постоянное: кадр всегда одинаковый)
      const g = svg("g", { "clip-path": `url(#${clipId})` }, torso);
      let s = 7;
      const rnd = () => ((s = (s * 9301 + 49297) % 233280) / 233280);
      for (let x = -130; x < 130; x += 20) for (let y = F.top - 10; y < F.bot + 10; y += 20) {
        const k = rnd();
        svg("rect", { x, y, width: 20.6, height: 20.6, fill: k < 0.33 ? c1 : k < 0.66 ? c2 : c3 }, g);
      }
      svg("rect", { x: -130, y: F.top - 10, width: 260, height: 26, fill: c3, opacity: 0.55, "clip-path": `url(#${clipId})` }, torso);
    } else {
      // плоский стиль: тень снизу, блик сверху
      svg("path", { d: `M-140,${(F.bot + F.fy) / 2 + 30} H140 V${F.bot + 20} H-140 Z`, fill: c2, "clip-path": `url(#${clipId})` }, torso);
      svg("ellipse", { cx: -F.hw * 0.42, cy: F.top + 40, rx: F.hw * 0.32, ry: 20, fill: "#fff", opacity: 0.22, "clip-path": `url(#${clipId})` }, torso);
    }
    svg("path", { d: F.path, fill: "none", stroke: dark, "stroke-width": V.stil === "voksel" ? 0 : 7, opacity: 0.85 }, torso);

    // аксессуары на теле (галстук, борода) — до лица
    const A = new Set(V.akses || []), ac = V.akses_cvet;
    if (A.has("galstuk")) { svg("path", { d: `M-14,${F.fy + 88} H14 L20,${F.fy + 150} L0,${F.fy + 172} L-20,${F.fy + 150} Z`, fill: ac, stroke: shade(ac, -0.4), "stroke-width": 4 }, torso); }
    if (A.has("boroda")) { svg("path", { d: `M-70,${F.fy + 40} Q0,${F.fy + 150} 70,${F.fy + 40} Q40,${F.fy + 95} 0,${F.fy + 98} Q-40,${F.fy + 95} -70,${F.fy + 40} Z`, fill: V.boroda_cvet || "#5A3A22" }, torso); }

    // лицо
    const face = svg("g", {}, torso);
    const eyes = svg("g", {}, face), brows = svg("g", {}, face), mouthG = svg("g", {}, face), cheeks = svg("g", {}, face);
    const E = [];
    for (const sx of [-1, 1]) {
      const g = svg("g", { transform: `translate(${sx * 46},${F.fy})` }, eyes);
      const o = {};
      if (V.glaza === "krug") {
        o.white = svg("circle", { cx: 0, cy: 0, r: 25, fill: "#fff", stroke: dark, "stroke-width": 5 }, g);
        o.pup = svg("circle", { cx: 0, cy: 0, r: 12, fill: "#151515" }, g);
        o.glint = svg("circle", { cx: 4, cy: -5, r: 4, fill: "#fff" }, g);
      } else if (V.glaza === "ovaly") {
        o.pup = svg("ellipse", { cx: 0, cy: 0, rx: 12, ry: 19, fill: "#151515" }, g);
        o.glint = svg("circle", { cx: 3, cy: -8, r: 4.5, fill: "#fff" }, g);
      } else { // tochki, ochki
        o.pup = svg("rect", { x: -11, y: -15, width: 22, height: 30, rx: V.stil === "voksel" ? 2 : 11, fill: "#151515" }, g);
        o.glint = svg("rect", { x: -6, y: -11, width: 8, height: 8, fill: "#fff" }, g);
      }
      o.happy = svg("path", { d: "M-18,6 Q0,-16 18,6", fill: "none", stroke: "#151515", "stroke-width": 8, "stroke-linecap": "round", opacity: 0 }, g);
      o.g = g;
      o.brow = svg("path", { d: "M-20,0 L20,0", stroke: dark, "stroke-width": 8, "stroke-linecap": "round", fill: "none" }, brows);
      o.sx = sx;
      E.push(o);
    }
    let glasses = null;
    if (V.glaza === "ochki") {
      glasses = svg("g", {}, face);
      for (const sx of [-1, 1]) svg("circle", { cx: sx * 46, cy: F.fy, r: 38, fill: "rgba(255,255,255,.1)", stroke: "#1B1D2B", "stroke-width": 9 }, glasses);
      svg("path", { d: `M-10,${F.fy - 4} Q0,${F.fy - 12} 10,${F.fy - 4}`, stroke: "#1B1D2B", "stroke-width": 8, fill: "none" }, glasses);
    }
    const my = F.fy + 62;
    const M = {
      smile: svg("path", { d: `M-28,${my - 6} Q0,${my + 16} 28,${my - 6}`, fill: "none", stroke: V.rot_cvet, "stroke-width": 8, "stroke-linecap": "round" }, mouthG),
      grin: svg("path", { d: `M-40,${my - 12} Q0,${my - 14} 40,${my - 12} Q36,${my + 30} 0,${my + 32} Q-36,${my + 30} -40,${my - 12} Z`, fill: V.rot_cvet }, mouthG),
      o: svg("ellipse", { cx: 0, cy: my + 4, rx: 15, ry: 19, fill: V.rot_cvet }, mouthG),
      flat: svg("path", { d: `M-20,${my} L18,${my - 4}`, stroke: V.rot_cvet, "stroke-width": 8, "stroke-linecap": "round" }, mouthG),
      sad: svg("path", { d: `M-26,${my + 8} Q0,${my - 12} 26,${my + 8}`, fill: "none", stroke: V.rot_cvet, "stroke-width": 8, "stroke-linecap": "round" }, mouthG),
      talk: svg("rect", { x: -26, y: my - 10, width: 52, height: 20, rx: 10, fill: V.rot_cvet }, mouthG),
      tongue: svg("ellipse", { cx: 0, cy: my + 14, rx: 15, ry: 7, fill: "#FF7B8A" }, mouthG),
    };
    if (V.shcheki !== false) for (const sx of [-1, 1]) svg("ellipse", { cx: sx * 82, cy: F.fy + 42, rx: 17, ry: 10, fill: "#FF6F7D", opacity: 0.35, class: "shch" }, cheeks);

    // ручки (плечо — точка вращения)
    const shY = F.fy + 70, shX = F.hw - 6;
    const mkArm = (g, sx) => {
      const a = svg("g", { transform: `translate(${sx * shX},${shY})` }, g);
      const inner = svg("g", {}, a);
      svg("rect", { x: 0, y: -15, width: 84, height: 30, rx: V.stil === "voksel" ? 3 : 15, fill: c2, stroke: V.stil === "voksel" ? "none" : dark, "stroke-width": 5 }, inner);
      svg("circle", { cx: 86, cy: 0, r: 19, fill: c3, stroke: V.stil === "voksel" ? "none" : dark, "stroke-width": 5 }, inner);
      return { a, inner, sx };
    };
    const armBack = mkArm(armB, -1);
    const armF = svg("g", {}, torso);
    const armFront = mkArm(armF, 1);

    // аксессуары сверху
    const top = svg("g", {}, torso);
    let antBall = null;
    if (A.has("kepka")) {
      svg("path", { d: `M-${F.hw * 0.86},${F.top + 16} Q0,${F.top - 70} ${F.hw * 0.86},${F.top + 16} Z`, fill: ac, stroke: shade(ac, -0.45), "stroke-width": 5 }, top);
      svg("path", { d: `M${F.hw * 0.5},${F.top + 12} Q${F.hw + 50},${F.top + 2} ${F.hw + 66},${F.top + 22} L${F.hw * 0.5},${F.top + 24} Z`, fill: shade(ac, -0.2) }, top);
    }
    if (A.has("shapka")) {
      svg("path", { d: `M-${F.hw * 0.9},${F.top + 22} Q0,${F.top - 80} ${F.hw * 0.9},${F.top + 22} Z`, fill: ac }, top);
      svg("rect", { x: -F.hw * 0.95, y: F.top + 8, width: F.hw * 1.9, height: 26, rx: 12, fill: shade(ac, -0.25) }, top);
      svg("circle", { cx: 0, cy: F.top - 52, r: 20, fill: shade(ac, 0.4) }, top);
    }
    if (A.has("naushniki")) {
      svg("path", { d: `M-${F.hw + 8},${F.fy - 10} Q0,${F.top - 90} ${F.hw + 8},${F.fy - 10}`, fill: "none", stroke: "#22242C", "stroke-width": 14 }, top);
      for (const sx of [-1, 1]) svg("rect", { x: sx * (F.hw + 8) - 20, y: F.fy - 40, width: 40, height: 64, rx: 14, fill: ac, stroke: "#22242C", "stroke-width": 6 }, top);
    }
    if (A.has("antenna")) {
      svg("path", { d: `M0,${F.top} L0,${F.top - 60}`, stroke: dark, "stroke-width": 8, "stroke-linecap": "round" }, top);
      antBall = svg("circle", { cx: 0, cy: F.top - 66, r: 16, fill: ac }, top);
    }
    if (A.has("bant")) {
      svg("path", { d: `M${F.hw * 0.3},${F.top + 6} l-46,-30 v60 z M${F.hw * 0.3},${F.top + 6} l46,-30 v60 z`, fill: ac }, top);
      svg("circle", { cx: F.hw * 0.3, cy: F.top + 6, r: 12, fill: shade(ac, -0.25) }, top);
    }

    // ── поза кадра ──
    // st = { x, y(пол), sc, dir(1 — смотрит вправо), emocia, talk(0..1), run(фаза|null), jump(0..1 высота), squash, lean,
    //        ruka: null | "mashet" | "dumaet" | {ang} (указывает), t, blink }
    function pose(st) {
      const em = st.emocia || "spokoen";
      const sq = st.squash || 0;
      root.setAttribute("transform", `translate(${st.x.toFixed(2)},${st.y.toFixed(2)}) scale(${st.sc.toFixed(4)})`);
      shadow.setAttribute("rx", (F.hw + 20) * (1 - 0.45 * clamp(st.lift / 160)));
      shadow.setAttribute("opacity", 0.32 * (1 - 0.5 * clamp(st.lift / 160)));
      const breath = Math.sin(st.t * 2.4) * 0.012 + (st.talk || 0) * 0.03;
      body.setAttribute("transform", `translate(0,${(-st.lift).toFixed(2)}) rotate(${(st.lean || 0).toFixed(2)}) scale(${(st.dir * (1 + sq * 0.18 - breath * 0.5)).toFixed(4)},${(1 - sq * 0.2 + breath).toFixed(4)})`);
      // ножки: бег — поочерёдно; в воздухе — поджаты
      legs.forEach((lg, i) => {
        let up = 0;
        if (st.run != null) up = Math.max(0, Math.sin(st.run + (i % 2) * Math.PI)) * 24;
        if (st.lift > 8) up = 14;
        lg.setAttribute("transform", `translate(0,${(-up).toFixed(2)})`);
      });
      // ручки
      let aF = 62 + Math.sin(st.t * 2) * 5, aB = 62 - Math.sin(st.t * 2) * 5;
      if (st.run != null) { aF = 60 + Math.sin(st.run) * 32; aB = 60 - Math.sin(st.run) * 32; }
      if (st.lift > 8) { aF = -55; aB = -55; }
      if (st.ruka === "mashet") aF = -70 + Math.sin(st.t * 12) * 24;
      else if (st.ruka === "dumaet") aF = 140;
      else if (st.ruka && st.ruka.ang != null) aF = st.ruka.ang;
      if (em === "radost" && !st.ruka && st.run == null && st.lift <= 8) { aF = -40 + Math.sin(st.t * 6) * 8; aB = -40 - Math.sin(st.t * 6) * 8; }
      armFront.a.setAttribute("transform", `translate(${shX},${shY}) rotate(${aF.toFixed(2)})`);
      armBack.a.setAttribute("transform", `translate(${-shX},${shY}) scale(-1,1) rotate(${aB.toFixed(2)})`);
      // глаза: моргание, взгляд, эмоция
      const blink = st.blink ? 0.1 : 1;
      const big = em === "udivlenie" ? 1.22 : 1;
      const look = st.look || [0, 0];
      E.forEach((o) => {
        const happy = em === "radost" && !(st.talk > 0.06);
        o.g.setAttribute("transform", `translate(${o.sx * 46},${F.fy}) scale(${big},${(big * blink).toFixed(3)})`);
        if (o.white) o.white.setAttribute("opacity", happy ? 0 : 1);
        o.pup.setAttribute("opacity", happy ? 0 : 1);
        o.glint.setAttribute("opacity", happy ? 0 : 1);
        o.happy.setAttribute("opacity", happy ? 1 : 0);
        o.pup.setAttribute("transform", `translate(${look[0].toFixed(1)},${look[1].toFixed(1)})`);
        o.glint.setAttribute("transform", `translate(${look[0].toFixed(1)},${look[1].toFixed(1)})`);
        // брови: радость — вверх, удивление — высоко, грусть — домиком, думает — одна выше
        let by = -38, ang = 0;
        if (em === "radost") by = -44;
        if (em === "udivlenie") by = -52;
        if (em === "grust") { by = -36; ang = o.sx * 16; }
        if (em === "dumaet") { by = o.sx > 0 ? -48 : -36; ang = o.sx * 6; }
        if (em === "zlost") { by = -32; ang = o.sx * -18; }
        o.brow.setAttribute("transform", `translate(${o.sx * 46},${F.fy + by * big}) rotate(${ang})`);
      });
      if (glasses) glasses.setAttribute("transform", `translate(0,${(Math.sin(st.t * 2.4) * 1.5 + (st.lift > 8 ? -6 : 0)).toFixed(2)})`);
      // рот: говорит — открывается по громкости; иначе — по эмоции
      const talk = st.talk || 0;
      const show = (k) => { for (const [n, el] of Object.entries(M)) el.setAttribute("opacity", k.includes(n) ? 1 : 0); };
      if (talk > 0.06) {
        const h = 10 + talk * 40, w = 46 + talk * 14;
        M.talk.setAttribute("height", h.toFixed(1)); M.talk.setAttribute("y", (my - h / 2 + 4).toFixed(1));
        M.talk.setAttribute("width", w.toFixed(1)); M.talk.setAttribute("x", (-w / 2).toFixed(1));
        M.talk.setAttribute("rx", Math.min(h, w) / 2);
        M.tongue.setAttribute("cy", (my + h / 2 - 2).toFixed(1));
        show(h > 26 ? ["talk", "tongue"] : ["talk"]);
      } else if (em === "radost") show(["grin", "tongue"]);
      else if (em === "udivlenie") show(["o"]);
      else if (em === "dumaet") show(["flat"]);
      else if (em === "grust" || em === "zlost") show(["sad"]);
      else show(["smile"]);
      M.tongue.setAttribute("cx", 0);
      if (em === "radost" && talk <= 0.06) M.tongue.setAttribute("cy", my + 18);
      cheeks.setAttribute("opacity", em === "radost" ? 1.6 : em === "grust" ? 0.3 : 1);
      if (antBall) { const lag = Math.sin(st.t * 5) * 6 + (st.lean || 0) * -1.5; antBall.setAttribute("transform", `translate(${lag.toFixed(2)},0)`); }
    }
    return { pose, root, body, F, V, hw: F.hw };
  }

  // ── режим «лист эскиза» ──
  if (window.GEROY_LIST) {
    const L = window.GEROY_LIST;
    const W = L.W || 1800, n = L.kadry.length, cols = Math.min(n, L.cols || 4), rows = Math.ceil(n / cols);
    const cw = W / cols, chh = 620;
    document.body.style.cssText = `margin:0;background:${L.fon || "#F3F1EC"};font-family:system-ui,Segoe UI,Roboto,sans-serif`;
    const root = svg("svg", { width: W, height: rows * chh, viewBox: `0 0 ${W} ${rows * chh}` }, document.body);
    L.kadry.forEach((k, i) => {
      const cx = (i % cols) * cw + cw / 2, fy = Math.floor(i / cols) * chh + 500;
      const g = build(root, L.vid);
      const st = { x: cx, y: fy, sc: 1.1, dir: k.dir || 1, emocia: k.emocia, talk: k.talk || 0, run: k.beg ? 1.2 : null, lift: k.prizhok ? 70 : 0,
        lean: k.beg ? 8 : 0, ruka: k.ruka === "pokazyvaet" ? { ang: -18 } : k.ruka || null, t: 0.6 + i * 0.37, look: k.look || [0, 0], squash: 0 };
      g.pose(st);
      const tx = svg("text", { x: cx, y: fy + 80, "text-anchor": "middle", "font-size": 30, "font-weight": 700, fill: "#2B2B2B" }, root);
      tx.textContent = k.podpis || k.emocia;
    });
    document.body.style.width = W + "px";
    window.LIST_GOTOV = true;
    return;
  }

  // ── режим «ролик» ──
  const P = window.PLAN, G = P && P.geroy;
  if (!G) return;
  const W = P.W, H = P.H;
  const layer = svg("svg", { width: W, height: H, viewBox: `0 0 ${W} ${H}`, class: "geroy" });
  layer.style.cssText = "position:absolute;left:0;top:0;overflow:visible;pointer-events:none";
  document.getElementById("m-root").appendChild(layer);
  const ch = build(layer, G.vid);
  const sc = (G.rost || (H > W ? 420 : 380)) / 300;
  const side = G.mesto === "sprava" ? 1 : -1;
  const halfW = (ch.hw + 75) * sc; // +75: поднятые руки и взмах не уходят за край
  const standX = G.x != null ? G.x : side < 0 ? 50 + halfW : W - 50 - halfW;
  const floor = G.pol != null ? G.pol : P.sub ? P.sub.y - 20 : H - 120;
  const acts = (G.deystviya || []).slice().sort((a, b) => a.s - b.s);
  const offL = -halfW - 60, offR = W + halfW + 60;
  const edgeX = (k) => (k === "sprava" ? offR : k === "sleva" ? offL : side < 0 ? offL : offR);

  // маршрут: вбегает → стоит → переходит → убегает
  const route = [];
  let visible = acts.length && acts[0].d === "vbegaet" ? [] : [[-1, 1e9]];
  let curX = standX;
  for (const a of acts) {
    if (a.d === "vbegaet") { const x0 = edgeX(a.s_kraya), x1 = a.x != null ? a.x : standX; route.push({ s: a.s, e: a.s + 0.9, x0, x1, kind: "in" }); curX = x1; visible.push([a.s, 1e9]); }
    if (a.d === "pereyti") { route.push({ s: a.s, e: a.s + 0.8, x0: curX, x1: a.x, kind: "walk" }); curX = a.x; }
    if (a.d === "ubegaet") { const x1 = edgeX(a.v); route.push({ s: a.s, e: a.s + 0.75, x0: curX, x1, kind: "out" }); if (visible.length) visible[visible.length - 1][1] = a.s + 0.75; }
  }
  function xAt(t) {
    let x = route.length && route[0].kind === "in" ? route[0].x0 : standX;
    for (const r of route) {
      if (t < r.s) break;
      const p = clamp((t - r.s) / (r.e - r.s));
      x = lerp(r.x0, r.x1, r.kind === "in" ? glide(p) : r.kind === "out" ? accelExit(p) : inOut(p));
    }
    return x;
  }
  const isVis = (t) => visible.some(([a, b]) => t >= a && t < b);
  const ampAt = (t) => {
    for (const r of G.repliki || []) if (t >= r.t && t < r.t + r.dur) { const i = Math.floor((t - r.t) * 30); const a = r.amp[i] || 0, b = r.amp[i + 1] ?? a; return (a + b) / 2; }
    if (G.govorit) for (const [a0, b0] of G.govorit) if (t >= a0 && t < b0 && P.amp) return P.amp[Math.floor(t * 30)] || 0;
    return 0;
  };
  const target = (na) => {
    if (Array.isArray(na)) return { x: na[0], y: na[1] };
    if (na === "lico" && P.lico) return { x: P.lico.x + P.lico.w / 2, y: P.lico.y + P.lico.h / 2 };
    const el = document.querySelector(`[data-id="${na}"] .m-in`);
    if (el && el.parentElement.style.display !== "none") { const r = el.getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; }
    return null;
  };

  let running = false;
  window.GEROY_VIDEN = isVis;
  window.GEROY_BEZhIT = () => running;
  window.GEROY_RECT = () => (layer.style.display === "none" ? null : ch.body.getBoundingClientRect());
  window.GEROY = (t) => {
    if (!isVis(t)) { layer.style.display = "none"; return; }
    layer.style.display = "";
    const x = xAt(t), v = (xAt(t + 1 / 30) - xAt(t - 1 / 30)) * 15;
    running = Math.abs(v) > 80;
    // эмоция — последняя заданная до этого момента
    let em = G.emocia || "spokoen", ruka = null, lift = 0, squash = 0, lean = 0, look = [0, 0];
    for (const a of acts) if (a.s <= t && a.d === "emocia") em = a.e;
    for (const a of acts) {
      const loc = t - a.s, d = a.dlit || 1.6;
      if (loc < 0) continue;
      if (a.d === "mashet" && loc < (a.dlit || 1.4)) ruka = "mashet";
      if (a.d === "dumaet" && loc < d) { ruka = "dumaet"; look = [8, -8]; }
      if (a.d === "pokazyvaet" && loc < d) {
        const tg = target(a.na);
        if (tg) {
          const dir0 = tg.x >= x ? 1 : -1;
          const ang = Math.atan2(tg.y - (floor + (ch.F.fy + 70) * sc), Math.abs(tg.x - x)) * 180 / Math.PI;
          const p = back(clamp(loc / 0.35));
          ruka = { ang: lerp(60, clamp(ang, -75, 40), p), dir: dir0 };
          look = [8, clamp(ang / 6, -6, 6)];
        }
      }
      if (a.d === "prygaet") {
        const pj = loc;
        if (pj < 0.12) squash = Math.sin((pj / 0.12) * Math.PI / 2) * 0.6;                 // присел
        else if (pj < 0.62) { const q = (pj - 0.12) / 0.5; lift = Math.sin(q * Math.PI) * 130; squash = q < 0.2 ? -0.3 : 0; } // прыжок, тянется вверх
        else if (pj < 0.8) squash = Math.sin(((pj - 0.62) / 0.18) * Math.PI) * 0.5;         // приземлился
      }
    }
    // торможение после вбегания: корпус откидывается
    for (const r of route) if (r.kind === "in") { const pb = (t - r.e) / 0.45; if (pb > 0 && pb < 1) lean -= Math.sign(r.x1 - r.x0) * Math.sin(pb * Math.PI * 1.5) * 9 * (1 - pb); }
    let dir;
    if (running) { dir = Math.sign(v); lean += Math.sign(v) * 7; }
    else if (ruka && ruka.dir) dir = ruka.dir;
    else dir = G.smotrit === "vlevo" ? -1 : G.smotrit === "vpravo" ? 1 : x < W / 2 ? 1 : -1;
    const amp = ampAt(t);
    ch.pose({ x, y: floor, sc, dir, emocia: em, talk: clamp(amp * 1.3), run: running ? t * 14 : null, lift, squash, lean,
      ruka: running ? null : ruka, t, blink: (t % 3.4) < 0.12, look });
  };
})();
