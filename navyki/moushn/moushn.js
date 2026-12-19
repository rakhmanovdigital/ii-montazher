// Моушн-графика поверх видео: цифры-счётчики, плашки, заголовки, списки, иконки, стрелки, перебивки, субтитры.
// Страницу собирает moushn.py: кладёт сюда window.PLAN (кадр, зоны, лицо, стиль, элементы со временем) и рисует
// кадр за кадром через window.render(t). Всё детерминировано: кадр зависит только от t (без таймеров и случайностей).
// Проверка кадра (мини-ОТК) — window.proverka(): что вышло из безопасной зоны, налезло, заехало на лицо.
(() => {
  const P = window.PLAN;
  const W = P.W, H = P.H, S = P.stil;
  const $ = (q, el = document) => el.querySelector(q);
  const mk = (tag, cls, parent) => { const e = document.createElement(tag); if (cls) e.className = cls; if (parent) parent.appendChild(e); return e; };
  const clamp = (v, a = 0, b = 1) => Math.max(a, Math.min(b, v));
  const lerp = (a, b, p) => a + (b - a) * p;
  // кривые движения: прилёт тормозит, уход разгоняется, отскок — только у иконок и счётчика
  const softLand = (p) => (1 - Math.exp(-3.41 * clamp(p))) / (1 - Math.exp(-3.41));
  const accelExit = (p) => Math.pow(clamp(p), 2.6);
  const back = (p) => { p = clamp(p); const c = 1.7; return 1 + (c + 1) * Math.pow(p - 1, 3) + c * Math.pow(p - 1, 2); };
  const inOut = (p) => { p = clamp(p); const a = Math.pow(p, 1.42); return a / (a + Math.pow(1 - p, 1.42)); };
  const K = W / 1080; // масштаб под кадр (вертикаль 1080 по ширине, горизонталь 1920)
  const U = Math.min(W, H) / 1080;

  // ── стиль ──
  const css = `
  ${S.shrift_url ? `@font-face{font-family:"Svoy";src:url("${S.shrift_url}")}` : ""}
  html,body{margin:0;width:${W}px;height:${H}px;overflow:hidden;background:transparent}
  #m-root{position:absolute;inset:0;overflow:hidden;font-family:${S.shrift_url ? '"Svoy",' : ""}${S.shrift};font-weight:${S.ves};color:${S.tekst}}
  .zone{position:absolute;pointer-events:none;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:${24 * U}px}
  .m-el{display:none;position:relative;max-width:100%}
  .m-in{will-change:transform,opacity,filter;transform-origin:50% 50%}
  .acc{color:${S.akcent}}
  .zone>*{pointer-events:auto}
  .mark{background:linear-gradient(${S.akcent},${S.akcent}) no-repeat 0 50%/0% 100%;padding:0 .24em;border-radius:.12em}
  .zag{font-size:${96 * U}px;line-height:1.06;text-align:center;letter-spacing:-.01em;text-shadow:0 ${4 * U}px ${24 * U}px rgba(0,0,0,.55)}
  .zag .w{display:inline-block;white-space:pre}
  .pl{background:${S.plashka};color:${S.plashka_tekst};border-radius:${30 * U}px;padding:${26 * U}px ${40 * U}px ${30 * U}px;
      font-size:${70 * U}px;line-height:1.14;text-align:center;box-shadow:0 ${18 * U}px ${50 * U}px rgba(0,0,0,.35)}
  .pl .w{display:inline-block;white-space:pre}
  .sch{display:flex;flex-direction:column;align-items:center}
  .sch .num{font-size:${230 * U}px;line-height:1;color:${S.akcent};letter-spacing:-.03em;white-space:nowrap;text-shadow:0 ${8 * U}px ${40 * U}px rgba(0,0,0,.45);font-variant-numeric:tabular-nums}
  .sch .bar{height:${12 * U}px;border-radius:${6 * U}px;background:${S.akcent};margin-top:${10 * U}px;width:0}
  .sch .cap{margin-top:${18 * U}px;font-size:${56 * U}px;line-height:1.15;text-align:center;background:${S.plashka};color:${S.plashka_tekst};
      border-radius:${22 * U}px;padding:${14 * U}px ${30 * U}px ${18 * U}px}
  .sp{display:flex;flex-direction:column;align-items:flex-start;gap:${18 * U}px}
  .sp .kick{font-size:${50 * U}px;color:${S.akcent};white-space:nowrap;align-self:center;text-shadow:0 ${4 * U}px ${18 * U}px rgba(0,0,0,.5)}
  .sp .it{display:flex;align-items:center;gap:${22 * U}px;background:${S.plashka};color:${S.plashka_tekst};border-radius:${999}px;
      padding:${18 * U}px ${44 * U}px ${18 * U}px ${20 * U}px;font-size:${64 * U}px;line-height:1.1;white-space:nowrap;box-shadow:0 ${12 * U}px ${34 * U}px rgba(0,0,0,.3)}
  .sp .ok{width:${72 * U}px;height:${72 * U}px;border-radius:50%;background:${S.akcent};flex:none;display:flex;align-items:center;justify-content:center}
  .sp .ok svg{width:62%;height:62%}
  .ik{display:flex;flex-direction:column;align-items:center}
  .ik .krug{width:${230 * U}px;height:${230 * U}px;border-radius:50%;background:${S.akcent};display:flex;align-items:center;justify-content:center;box-shadow:0 ${16 * U}px ${46 * U}px rgba(0,0,0,.4)}
  .ik .krug svg{width:58%;height:58%}
  .ik .cap{margin-top:${20 * U}px;font-size:${50 * U}px;text-align:center;background:${S.plashka};color:${S.plashka_tekst};border-radius:${22 * U}px;padding:${12 * U}px ${28 * U}px ${16 * U}px;white-space:nowrap}
  .pb{position:absolute;inset:0;display:none;overflow:hidden;background:${S.fon}}
  .pb .setka{position:absolute;left:-10%;top:-10%;width:120%;height:120%;opacity:.5;
      background-image:linear-gradient(${S.setka} 2px,transparent 2px),linear-gradient(90deg,${S.setka} 2px,transparent 2px);background-size:${90 * U}px ${90 * U}px}
  .pb .svet{position:absolute;width:${1100 * U}px;height:${1100 * U}px;border-radius:50%;left:50%;top:40%;margin:${-550 * U}px 0 0 ${-550 * U}px;
      background:radial-gradient(circle,${S.akcent}33,${S.akcent}00 65%)}
  #m-arrows{position:absolute;inset:0;pointer-events:none;overflow:visible}
  #m-sub{position:absolute;pointer-events:none;left:${P.sub.x}px;top:${P.sub.y}px;width:${P.sub.w}px;height:${P.sub.h}px;display:flex;align-items:center;justify-content:center}
  #m-sub .s{pointer-events:auto;font-size:${P.sub.fs}px;line-height:1.1;white-space:nowrap;padding:${10 * U}px ${24 * U}px ${14 * U}px;border-radius:${18 * U}px;
      background:${S.sub_fon};color:${S.sub_tekst}}
  #m-sub .s b{color:${S.akcent};font-weight:inherit}
  #m-face{position:absolute}
  .ring{position:absolute;display:none;border:${8 * U}px solid ${S.akcent};border-radius:${40 * U}px;box-shadow:0 ${20 * U}px ${60 * U}px rgba(0,0,0,.45);box-sizing:border-box}
  `;
  mk("style", "", document.head).textContent = css;
  const root = mk("div", "", document.body); root.id = "m-root";

  // лицо — невидимая рамка (для проверки: ничего на лицо)
  const face = mk("div", "", root); face.id = "m-face";
  if (P.lico) Object.assign(face.style, { left: P.lico.x + "px", top: P.lico.y + "px", width: P.lico.w + "px", height: P.lico.h + "px" });
  face.setAttribute("data-otk", "face");

  // перебивки — фон на весь кадр (под графикой)
  const pbs = (P.elementy || []).filter((e) => e.tip === "perebivka").map((e) => {
    const d = mk("div", "pb", root); mk("div", "setka", d); mk("div", "svet", d); e.dom = d;
    if (e.karta && P.karta) { e.ring = mk("div", "ring", root); }
    return e;
  });
  // зоны
  const zones = {};
  for (const [name, z] of Object.entries(P.zony)) {
    const d = mk("div", "zone", root); d.dataset.zona = name;
    Object.assign(d.style, { left: z.x + "px", top: z.y + "px", width: z.w + "px", height: z.h + "px" });
    zones[name] = d;
  }
  const svgNS = "http://www.w3.org/2000/svg";
  const arrows = document.createElementNS(svgNS, "svg"); arrows.id = "m-arrows";
  arrows.setAttribute("viewBox", `0 0 ${W} ${H}`); arrows.setAttribute("width", W); arrows.setAttribute("height", H); root.appendChild(arrows);
  const sub = mk("div", "", root); sub.id = "m-sub";

  // ── иконки (свои, рисуем линиями — одинаково на Mac, Windows, Linux) ──
  const IK = {
    galochka: '<path d="M14 34 L28 48 L52 18" fill="none" stroke="COL" stroke-width="8" stroke-linecap="round" stroke-linejoin="round"/>',
    krestik: '<path d="M18 18 L46 46 M46 18 L18 46" stroke="COL" stroke-width="8" stroke-linecap="round"/>',
    papka: '<path d="M8 20 h18 l6 6 h24 v26 H8z" fill="none" stroke="COL" stroke-width="6" stroke-linejoin="round"/>',
    video: '<rect x="8" y="16" width="34" height="32" rx="6" fill="none" stroke="COL" stroke-width="6"/><path d="M42 28 L56 20 V44 L42 36z" fill="COL"/>',
    nozhnicy: '<circle cx="18" cy="46" r="8" fill="none" stroke="COL" stroke-width="6"/><circle cx="46" cy="46" r="8" fill="none" stroke="COL" stroke-width="6"/><path d="M23 40 L46 10 M41 40 L18 10" stroke="COL" stroke-width="6" stroke-linecap="round"/>',
    molniya: '<path d="M36 6 L14 36 H30 L26 58 L50 26 H34z" fill="COL"/>',
    dollar: '<path d="M44 20 C40 13 24 12 22 22 C20 32 44 30 42 42 C40 52 24 51 20 44 M32 8 V56" fill="none" stroke="COL" stroke-width="7" stroke-linecap="round"/>',
    chasy: '<circle cx="32" cy="32" r="24" fill="none" stroke="COL" stroke-width="6"/><path d="M32 18 V33 L42 39" fill="none" stroke="COL" stroke-width="6" stroke-linecap="round"/>',
    kompyuter: '<rect x="8" y="12" width="48" height="32" rx="4" fill="none" stroke="COL" stroke-width="6"/><path d="M24 54 H40 M32 44 V54" stroke="COL" stroke-width="6" stroke-linecap="round"/>',
    ssylka: '<path d="M28 36 L36 28 M24 30 L18 36 a8 8 0 0 0 11 11 l6-6 M40 34 l6-6 a8 8 0 0 0-11-11 l-6 6" fill="none" stroke="COL" stroke-width="6" stroke-linecap="round"/>',
    zvezda: '<path d="M32 6 L39 24 L58 25 L43 37 L48 56 L32 45 L16 56 L21 37 L6 25 L25 24z" fill="COL"/>',
    ogon: '<path d="M32 58 C18 58 12 46 16 36 C19 28 26 26 26 14 C36 20 40 28 38 36 C42 34 44 30 44 26 C52 34 52 58 32 58z" fill="COL"/>',
    raketa: '<path d="M32 6 C44 14 46 30 40 44 H24 C18 30 20 14 32 6z" fill="none" stroke="COL" stroke-width="6" stroke-linejoin="round"/><circle cx="32" cy="24" r="5" fill="COL"/><path d="M24 44 L16 54 M40 44 L48 54 M32 48 V58" stroke="COL" stroke-width="6" stroke-linecap="round"/>',
    strelka: '<path d="M10 32 H50 M36 18 L52 32 L36 46" fill="none" stroke="COL" stroke-width="8" stroke-linecap="round" stroke-linejoin="round"/>',
    podarok: '<rect x="10" y="24" width="44" height="32" rx="3" fill="none" stroke="COL" stroke-width="6"/><path d="M6 24 H58 M32 24 V56 M32 24 C24 10 12 16 20 24 M32 24 C40 10 52 16 44 24" fill="none" stroke="COL" stroke-width="6" stroke-linecap="round"/>',
    mikrofon: '<rect x="22" y="6" width="20" height="32" rx="10" fill="none" stroke="COL" stroke-width="6"/><path d="M14 30 a18 18 0 0 0 36 0 M32 48 V58" fill="none" stroke="COL" stroke-width="6" stroke-linecap="round"/>',
    grafik: '<path d="M8 52 H56 M14 44 L26 30 L36 38 L54 14" fill="none" stroke="COL" stroke-width="7" stroke-linecap="round" stroke-linejoin="round"/>',
  };
  const icon = (name, col) => `<svg viewBox="0 0 64 64">${(IK[name] || IK.zvezda).replaceAll("COL", col)}</svg>`;

  // текст: *слово* — акцент цветом, _слово_ — маркер-подчёркивание
  function words(el, text) {
    const parts = String(text).split(/\s+/).filter(Boolean);
    const out = [];
    let mode = null; // внутри *…* или _…_ из нескольких слов
    parts.forEach((w0, i) => {
      const sp = mk("span", "w", el);
      let w = w0, cls = mode;
      if (!mode && /^[*_]/.test(w)) { mode = w[0] === "*" ? "acc" : "mark"; cls = mode; w = w.slice(1); }
      const end = w.match(/^(.*?)([*_])([.,!?:;»—-]*)$/);
      let tail = "";
      if (mode && end) { w = end[1]; tail = end[3]; mode = null; }
      if (cls) { const a = mk("span", cls, sp); a.textContent = w; sp.append(tail); if (cls === "mark") sp.dataset.mark = 1; }
      else sp.textContent = w;
      if (i < parts.length - 1) el.append(" ");
      out.push(sp);
    });
    return out;
  }

  // ── собираем элементы ──
  const EL = (P.elementy || []).filter((e) => e.tip !== "perebivka");
  for (const e of EL) {
    if (e.tip === "strelka") continue;
    const z = zones[e.zona] || zones.niz || Object.values(zones)[0];
    const box = mk("div", "m-el", z); box.dataset.id = e.id;
    const inn = mk("div", "m-in", box);
    e.dom = box; e.inn = inn;
    if (e.tip === "zagolovok") { inn.classList.add("zag"); e.w = words(inn, e.tekst); }
    else if (e.tip === "plashka") { inn.classList.add("pl"); e.w = words(inn, e.tekst); }
    else if (e.tip === "schetchik") {
      inn.classList.add("sch");
      e.num = mk("div", "num", inn); e.bar = mk("div", "bar", inn);
      if (e.podpis) { e.cap = mk("div", "cap", inn); words(e.cap, e.podpis); }
      e.num.textContent = fmtNum(e, e.do); // ширина — по финальному числу
    } else if (e.tip === "spisok") {
      inn.classList.add("sp");
      if (e.zagolovok) { e.kick = mk("div", "kick", inn); e.kick.textContent = e.zagolovok; }
      e.items = (e.punkty || []).map((txt) => {
        const it = mk("div", "it", inn); const ok = mk("div", "ok", it); ok.innerHTML = icon("galochka", S.plashka);
        const tx = mk("span", "", it); words(tx, txt); return it;
      });
    } else if (e.tip === "ikonka") {
      inn.classList.add("ik");
      const k = mk("div", "krug", inn); k.innerHTML = icon(e.znak, S.plashka); e.krug = k;
      if (e.podpis) { e.cap = mk("div", "cap", inn); words(e.cap, e.podpis); }
    } else { inn.classList.add("pl"); e.w = words(inn, e.tekst || ""); }
  }
  for (const e of P.elementy || []) if (e.tip === "strelka") {
    const g = document.createElementNS(svgNS, "g"); arrows.appendChild(g);
    const path = document.createElementNS(svgNS, "path"), head = document.createElementNS(svgNS, "path");
    for (const p of [path, head]) { p.setAttribute("fill", "none"); p.setAttribute("stroke", S.akcent); p.setAttribute("stroke-width", 14 * U); p.setAttribute("stroke-linecap", "round"); p.setAttribute("stroke-linejoin", "round"); g.appendChild(p); }
    e.g = g; e.path = path; e.head = head;
  }

  function fmtNum(e, v) {
    const s = Math.round(v).toString().replace(/\B(?=(\d{3})+(?!\d))/g, " ");
    return (e.prefiks || "") + s + (e.suffiks || "");
  }

  // ── подгонка размера: элемент целиком влезает в свою зону (шрифт уменьшается, а не вылезает) ──
  function fit() {
    for (const e of EL) {
      if (!e.dom) continue;
      const z = e.dom.parentElement, zw = z.clientWidth, zh = z.clientHeight;
      e.dom.style.display = "block";
      let k = 1;
      for (let i = 0; i < 30; i++) {
        e.inn.style.zoom = k;
        const r = e.inn.getBoundingClientRect();
        if (r.width <= zw + 0.5 && r.height <= zh + 0.5) break;
        k *= 0.93;
      }
      e.k = k; e.dom.style.display = "none";
    }
    // субтитры: строка не шире своей полосы
    for (const L of SUBL) {
      sub.innerHTML = `<div class="s">${L.map((w) => w.w).join(" ")}</div>`;
      const s = $(".s", sub); let k = 1;
      for (let i = 0; i < 20 && s.getBoundingClientRect().width > P.sub.w; i++) { k *= 0.94; s.style.fontSize = P.sub.fs * k + "px"; }
      L.k = k;
    }
    sub.innerHTML = "";
  }

  // ── субтитры: группы по 2–4 слова, произносимое слово — акцентом ──
  const SUBL = [];
  if (P.subtitry && P.slova) {
    let cur = [];
    for (const w of P.slova) {
      const prev = cur[cur.length - 1];
      const len = [...cur, w].map((x) => x.w).join(" ").length;
      if (cur.length && (cur.length >= 4 || len > P.sub.znakov || /[.!?…]$/.test(prev.w) || w.s - prev.e > 0.35)) { SUBL.push(cur); cur = []; }
      cur.push(w);
    }
    if (cur.length) SUBL.push(cur);
  }
  const esc = (s) => s.replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));
  function subs(t) {
    let html = "", k = 1;
    for (let i = 0; i < SUBL.length; i++) {
      const L = SUBL[i], st = L[0].s, en = Math.min(SUBL[i + 1] ? SUBL[i + 1][0].s : 1e9, L[L.length - 1].e + 0.5);
      if (t >= st - 0.05 && t < en) { html = L.map((w) => (t >= w.s - 0.03 && t < w.e + 0.05 ? `<b>${esc(w.w)}</b>` : esc(w.w))).join(" "); k = L.k || 1; break; }
    }
    sub.innerHTML = html ? `<div class="s" style="font-size:${P.sub.fs * k}px">${html}</div>` : "";
  }

  // ── кадр ──
  const ENTER = 0.45, EXIT = 0.32;
  function state(e, t) { // 0..1 вход, 1 держится, выход 0..1
    return { pin: clamp((t - e.s) / ENTER), pout: clamp((t - e.e) / EXIT), on: t >= e.s - 0.001 && t < e.e + EXIT };
  }
  function blurIn(p, px) { return `blur(${((1 - softLand(p)) * px).toFixed(2)}px)`; }

  function drawEl(e, t) {
    const { pin, pout, on } = state(e, t);
    e.dom.style.display = on ? "block" : "none";
    if (!on) return;
    const inn = e.inn, hold = clamp((t - e.s - ENTER) / Math.max(0.1, e.e - e.s - ENTER));
    inn.style.zoom = e.k || 1;
    const out = accelExit(pout);
    if (e.tip === "zagolovok") {
      e.w.forEach((w, i) => {
        const p = clamp((t - e.s - i * 0.07) / 0.32), q = softLand(p);
        w.style.opacity = clamp(p * 2.5);
        w.style.transform = `translateY(${((1 - q) * 0.35).toFixed(3)}em)`;
        w.style.filter = blurIn(p, 10 * U);
      });
      marks(e, t);
      inn.style.opacity = 1 - out;
      inn.style.transform = `translateY(${(-out * 60 * U).toFixed(1)}px) scale(${(1 + hold * 0.025).toFixed(4)})`;
      inn.style.filter = out > 0 ? `blur(${(out * 12 * U).toFixed(1)}px)` : "none";
    } else if (e.tip === "plashka") {
      const q = softLand(pin);
      inn.style.opacity = clamp(pin * 3) * (1 - out);
      const dx = e.vyhod === "vverh" ? 0 : -out * 115, dy = e.vyhod === "vverh" ? -out * 80 : 0;
      inn.style.transform = `translate(${dx}%, ${dy * U}px) scale(${(lerp(1.35, 1, q) * (1 + hold * 0.02)).toFixed(4)}) rotate(${lerp(-3, 0, q) - out * 5}deg)`;
      inn.style.filter = pin < 1 ? blurIn(pin, 12 * U) : "none";
      e.w.forEach((w, i) => { w.style.opacity = clamp((t - e.s - 0.08 - i * 0.045) / 0.18); });
      marks(e, t);
    } else if (e.tip === "schetchik") {
      const q = softLand(pin);
      inn.style.opacity = clamp(pin * 3) * (1 - out);
      // цифра бежит ступеньками (18 шагов за 0,8 с), в конце — один «удар»
      const c0 = e.s + 0.12, steps = 18, pc = clamp((t - c0) / 0.8);
      const v = pc >= 1 ? e.do : lerp(e.ot || 0, e.do, Math.floor(pc * steps) / steps);
      e.num.textContent = fmtNum(e, v);
      const pop = clamp((t - c0 - 0.8) / 0.35), popS = pop > 0 && pop < 1 ? 1 + Math.sin(pop * Math.PI) * 0.08 : 1;
      inn.style.transform = `scale(${(lerp(1.5, 1, q) * popS * (1 - out * 0.25) * (1 + hold * 0.02)).toFixed(4)})`;
      inn.style.filter = pin < 1 ? blurIn(pin, 14 * U) : "none";
      e.bar.style.width = (softLand(clamp((t - c0) / 0.9)) * 100).toFixed(1) + "%";
      if (e.cap) { const pc2 = clamp((t - e.s - 0.35) / 0.35); e.cap.style.opacity = pc2; e.cap.style.transform = `translateY(${((1 - softLand(pc2)) * 30 * U).toFixed(1)}px)`; }
    } else if (e.tip === "spisok") {
      inn.style.opacity = 1;
      if (e.kick) { const pk = clamp((t - e.s) / 0.3); e.kick.style.opacity = clamp(pk * 2) * (1 - out); e.kick.style.transform = `translateY(${((1 - softLand(pk)) * 30 * U).toFixed(1)}px)`; }
      e.items.forEach((it, i) => {
        const ti = e.vremya[i], p = clamp((t - ti) / 0.38), q = softLand(p);
        const po = accelExit(clamp((t - e.e - i * 0.05) / EXIT));
        it.style.opacity = clamp(p * 3) * (1 - po);
        it.style.transform = `translateX(${((1 - q) * -80 * U + po * 120 * U).toFixed(1)}px) scale(${lerp(1.12, 1, q).toFixed(4)})`;
        it.style.filter = p < 1 ? blurIn(p, 8 * U) : "none";
        const ok = it.firstChild, pok = clamp((t - ti - 0.12) / 0.3);
        ok.style.transform = `scale(${back(pok).toFixed(4)}) rotate(${((1 - pok) * -90).toFixed(1)}deg)`;
      });
      inn.style.transform = `scale(${(1 + hold * 0.02).toFixed(4)})`;
    } else if (e.tip === "ikonka") {
      const b = back(clamp((t - e.s) / 0.5));
      inn.style.opacity = clamp(pin * 4) * (1 - out);
      e.krug.style.transform = `scale(${(b * (1 - out * 0.4)).toFixed(4)}) rotate(${(Math.sin((t - e.s) * 2.2) * 4).toFixed(2)}deg)`;
      if (e.cap) { const pc2 = clamp((t - e.s - 0.25) / 0.35); e.cap.style.opacity = pc2 * (1 - out); e.cap.style.transform = `translateY(${((1 - softLand(pc2)) * 30 * U).toFixed(1)}px)`; }
    }
  }
  function marks(e, t) {
    e.w.forEach((w, i) => { if (!w.dataset.mark) return; const m = w.firstChild; const p = softLand(clamp((t - e.s - 0.35 - i * 0.03) / 0.35)); m.style.backgroundSize = `${(p * 100).toFixed(1)}% 100%`; m.style.color = p > 0.45 ? S.akcent_tekst : ""; });
  }

  // стрелка: от элемента «ot» к лицу / к точке / к элементу «k»
  function anchor(id) { const e = EL.find((x) => x.id === id); return e && e.dom && e.dom.style.display !== "none" ? e.inn.getBoundingClientRect() : null; }
  function drawArrow(e, t) {
    const { pin, pout, on } = state(e, t);
    e.g.style.display = on ? "" : "none";
    if (!on) return;
    const a = anchor(e.ot); if (!a) { e.g.style.display = "none"; return; }
    let tx, ty;
    if (e.k === "lico" && P.lico) {
      const f = P.lico, cx = f.x + f.w / 2, cy = f.y + f.h / 2, ax = a.left + a.width / 2, ay = a.top + a.height / 2;
      const dx = ax - cx, dy = ay - cy, m = 1.0;
      // точка на краю рамки лица (с запасом), в сторону элемента
      const sx = Math.abs(dx) > 1 ? (f.w / 2 + 40 * U) / Math.abs(dx) : 1e9, sy = Math.abs(dy) > 1 ? (f.h / 2 + 40 * U) / Math.abs(dy) : 1e9;
      const s = Math.min(sx, sy) * m; tx = cx + dx * s; ty = cy + dy * s;
    } else if (Array.isArray(e.k)) { [tx, ty] = e.k; }
    else { const b = anchor(e.k); if (!b) { e.g.style.display = "none"; return; } tx = b.left + b.width / 2; ty = b.top; }
    const ax0 = a.left + a.width / 2, ay0 = ty < a.top ? a.top - 18 * U : a.bottom + 18 * U;
    const mx = (ax0 + tx) / 2 + (ty < ay0 ? 1 : -1) * 120 * U, my = (ay0 + ty) / 2;
    const d = `M${ax0.toFixed(1)},${ay0.toFixed(1)} Q${mx.toFixed(1)},${my.toFixed(1)} ${tx.toFixed(1)},${ty.toFixed(1)}`;
    e.path.setAttribute("d", d);
    const len = e.path.getTotalLength(), p = softLand(clamp((t - e.s) / 0.45));
    e.path.setAttribute("stroke-dasharray", len); e.path.setAttribute("stroke-dashoffset", (len * (1 - p)).toFixed(1));
    const pt = e.path.getPointAtLength(len * p), pt0 = e.path.getPointAtLength(Math.max(0, len * p - 4));
    const ang = Math.atan2(pt.y - pt0.y, pt.x - pt0.x), hs = 34 * U;
    const h = (sgn) => `${(pt.x - Math.cos(ang + sgn * 0.6) * hs).toFixed(1)},${(pt.y - Math.sin(ang + sgn * 0.6) * hs).toFixed(1)}`;
    e.head.setAttribute("d", `M${h(1)} L${pt.x.toFixed(1)},${pt.y.toFixed(1)} L${h(-1)}`);
    e.head.style.opacity = p > 0.15 ? 1 : 0;
    e.g.style.opacity = 1 - accelExit(pout);
  }

  const rr = (x, y, w, h, r) => `M${x + r},${y} H${x + w - r} A${r},${r} 0 0 1 ${x + w},${y + r} V${y + h - r} A${r},${r} 0 0 1 ${x + w - r},${y + h} H${x + r} A${r},${r} 0 0 1 ${x},${y + h - r} V${y + r} A${r},${r} 0 0 1 ${x + r},${y} Z`;
  // перебивка: фон «шторкой» на весь кадр; если человек уезжает в карточку — в фоне окно, вокруг рамка
  function drawPb(e, t) {
    const pin = clamp((t - e.s) / 0.4), pout = clamp((t - e.e) / 0.35), on = t >= e.s && t < e.e + 0.35;
    e.dom.style.display = on ? "block" : "none";
    if (e.ring) e.ring.style.display = "none";
    if (!on) return { full: false, karta: 0 };
    const loc = t - e.s;
    $(".setka", e.dom).style.transform = `translate(${(-loc * 14 * U).toFixed(2)}px, ${(-loc * 22 * U).toFixed(2)}px)`;
    $(".svet", e.dom).style.transform = `translate(${(Math.sin(loc * 0.7) * 60 * U).toFixed(1)}px, ${(Math.cos(loc * 0.5) * 40 * U).toFixed(1)}px)`;
    if (t >= e.e) { e.dom.style.clipPath = `inset(0 0 ${(accelExit(pout) * 100).toFixed(2)}% 0)`; return { full: false, karta: 0 }; }
    if (!e.ring || t < e.s + 0.4) { e.dom.style.clipPath = `circle(${(inOut(pin) * 150).toFixed(2)}% at 50% 45%)`; return { full: pin >= 1, karta: 0 }; }
    // окно под карточку: открывается с отскоком, перед уходом закрывается (в этот миг видео переключается обратно)
    const kdo = Math.min(e.e, e.karta_do ?? e.e);
    if (t >= kdo) { e.dom.style.clipPath = "none"; return { full: true, karta: 0 }; } // карточка ушла, фон остался
    const po = back(clamp((t - e.s - 0.4) / 0.4)), pc = accelExit(clamp((t - (kdo - 0.3)) / 0.3));
    const k = Math.max(0, po * (1 - pc));
    const [x, y, w, h] = P.karta.dst, cx = x + w / 2, cy = y + h / 2, ww = w * k, hh = h * k, r = Math.min(40 * U, ww / 2, hh / 2);
    e.dom.style.clipPath = k > 0.01 ? `path(evenodd, "M0,0 H${W} V${H} H0 Z ${rr(cx - ww / 2, cy - hh / 2, ww, hh, r)}")` : "none";
    if (k > 0.01) Object.assign(e.ring.style, { display: "block", left: (cx - ww / 2).toFixed(1) + "px", top: (cy - hh / 2).toFixed(1) + "px", width: ww.toFixed(1) + "px", height: hh.toFixed(1) + "px", borderRadius: r.toFixed(1) + "px" });
    return { full: true, karta: k };
  }

  let fitted = false;
  window.render = (t) => {
    if (!fitted) { fit(); fitted = true; }
    let full = false, karta = 0;
    for (const e of pbs) { const r = drawPb(e, t); full = full || r.full; karta = Math.max(karta, r.karta); }
    // лицо: в карточке — рамка лица внутри неё; закрыто перебивкой — проверять нечего
    const L = karta > 0.9 ? P.karta.lico : P.lico;
    if (L) Object.assign(face.style, { left: L.x + "px", top: L.y + "px", width: L.w + "px", height: L.h + "px" });
    face.style.opacity = (full && karta <= 0.9) ? 0 : 1;
    for (const e of EL) if (e.dom) drawEl(e, t);
    for (const e of P.elementy || []) if (e.tip === "strelka") drawArrow(e, t);
    const podOn = EL.some((e) => e.zona === "pod" && e.dom && e.dom.style.display !== "none");
    if (P.subtitry) { if (podOn) sub.innerHTML = ""; else subs(t); }
    if (window.GEROY) window.GEROY(t);
    window.KADR_PUST = !full && !EL.some((e) => e.dom && e.dom.style.display !== "none") && !sub.innerHTML && !(window.GEROY_VIDEN && window.GEROY_VIDEN(t))
      && !(P.elementy || []).some((e) => e.tip === "strelka" && e.g.style.display !== "none") && !pbs.some((e) => e.dom.style.display !== "none");
  };

  // ── мини-ОТК: что в этом кадре не так (простыми словами) ──
  window.proverka = () => {
    const out = [], Z = P.bezopasno;
    const alpha = (c) => { const m = c.match(/rgba?\(([^)]+)\)/); if (!m) return 1; const p = m[1].split(","); return p.length > 3 ? +p[3] : 1; };
    const vis = (el) => { let o = 1; for (let x = el; x && x.nodeType === 1; x = x.parentElement) { const cs = getComputedStyle(x); if (cs.display === "none" || cs.visibility === "hidden") return 0; o *= +cs.opacity; } return o; };
    const name = (el) => { const b = el.closest("[data-id]"); return b ? b.dataset.id : el.closest("#m-sub") ? "субтитры" : el.closest(".geroy") ? "персонаж" : "графика"; };
    const leaves = [];
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      if (!n.textContent.trim()) continue;
      const el = n.parentElement; if (vis(el) < 0.6) continue;
      const rg = document.createRange(); rg.selectNodeContents(n);
      const rects = [...rg.getClientRects()].filter((r) => r.width > 2 && r.height > 2);
      if (rects.length) leaves.push({ el, rects, txt: n.textContent.trim().slice(0, 30) });
    }
    const inter = (a, b) => Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left)) * Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top));
    const faceOn = (P.lico || P.karta) && +face.style.opacity > 0.5;
    const F = faceOn ? face.getBoundingClientRect() : null;
    for (const L of leaves) {
      const who = name(L.el) + " «" + L.txt + "»";
      for (const r of L.rects) {
        if (r.top < Z.y0 - 2 || r.bottom > Z.y1 + 2) out.push(["ZONA", who + " — выше или ниже безопасной зоны (там шапка или кнопки соцсети)"]);
        if (Z.knopki && r.right > Z.knopki.x && r.bottom > Z.knopki.y0 && r.top < Z.knopki.y1) out.push(["ZONA", who + " — заходит под кнопки справа (лайк, комментарии)"]);
        if (r.left < Z.x0 - 1 || r.right > Z.x1 + 1) out.push(["KRAY", who + " — слишком близко к краю кадра"]);
        if (F && inter(r, F) > 0.08 * r.width * r.height) out.push(["LICO", who + " — заходит на лицо"]);
      }
      // текст вылез из своей плашки
      for (let p = L.el.parentElement; p && p !== root; p = p.parentElement) {
        const cs = getComputedStyle(p);
        if (alpha(cs.backgroundColor) > 0.5) {
          const pr = p.getBoundingClientRect();
          for (const r of L.rects) if (r.left < pr.left - 4 || r.right > pr.right + 4 || r.top < pr.top - 6 || r.bottom > pr.bottom + 6) { out.push(["VYLEZ", who + " — вылез из своей плашки"]); break; }
          if (cs.whiteSpace === "nowrap" && new Set(L.rects.map((r) => Math.round(r.top / 6))).size > 1) out.push(["PERENOS", who + " — плашка разъехалась на две строки"]);
          break;
        }
      }
    }
    // не-текстовая графика на лице (плашки, иконки, стрелки)
    if (F) {
      for (const e of EL) if (e.dom && e.dom.style.display !== "none" && vis(e.inn) > 0.5) {
        const r = e.inn.getBoundingClientRect(); if (inter(r, F) > 0.03 * F.width * F.height) out.push(["LICO", e.id + " — графика заходит на лицо"]);
      }
      for (const e of P.elementy || []) if (e.tip === "strelka" && e.g.style.display !== "none" && +e.g.style.opacity > 0.5) {
        const r = e.g.getBBox(); const rr = { left: r.x, top: r.y, right: r.x + r.width, bottom: r.y + r.height };
        // стрелка может подойти к лицу, но не заходить на него: проверяем конец
        const len = e.path.getTotalLength(), pt = e.path.getPointAtLength(len);
        if (pt.x > F.left + 10 && pt.x < F.right - 10 && pt.y > F.top + 10 && pt.y < F.bottom - 10) out.push(["LICO", e.id + " — стрелка упирается в лицо"]);
      }
      if (window.GEROY_RECT) { const r = window.GEROY_RECT(); if (r && inter(r, F) > 0.05 * F.width * F.height) out.push(["LICO", "персонаж закрывает лицо"]); }
    }
    // текст налезает на текст
    for (let i = 0; i < leaves.length; i++) for (let j = i + 1; j < leaves.length; j++) {
      const A = leaves[i], B = leaves[j]; if (A.el.contains(B.el) || B.el.contains(A.el)) continue;
      if (name(A.el) === name(B.el) && A.el.closest(".zag,.pl,.sp,.sch,.ik") === B.el.closest(".zag,.pl,.sp,.sch,.ik") && name(A.el) !== "графика") continue;
      for (const a of A.rects) for (const b of B.rects) {
        const core = (r) => ({ left: r.left, right: r.right, top: r.top + r.height * 0.22, bottom: r.bottom - r.height * 0.22, width: r.width, height: r.height * 0.56 });
        const ca = core(a), cb = core(b);
        if (inter(ca, cb) > 0.2 * Math.min(ca.width * ca.height, cb.width * cb.height)) out.push(["NALEZ", name(A.el) + " «" + A.txt + "» налезает на " + name(B.el) + " «" + B.txt + "»"]);
      }
    }
    if (window.GEROY_RECT) {
      const r = window.GEROY_RECT();
      if (r) for (const L of leaves) { if (L.el.closest(".geroy")) continue; for (const x of L.rects) if (inter(x, r) > 0.15 * x.width * x.height) { out.push(["NALEZ", "персонаж закрывает " + name(L.el) + " «" + L.txt + "»"]); break; } }
      if (r && (r.left < -5 || r.right > W + 5 || r.bottom > H + 5) && !(window.GEROY_BEZhIT && window.GEROY_BEZhIT())) out.push(["KRAY", "персонаж обрезан краем кадра"]);
    }
    const seen = new Set();
    return out.filter(([k, t]) => (seen.has(k + t) ? false : (seen.add(k + t), true)));
  };
})();
