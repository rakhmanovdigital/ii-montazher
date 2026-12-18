// Видео без съёмки — сцены кодом. Ролик собирается из сцен, по одной на фразу озвучки:
// kryuchok · lenta · direkt · kalendar · schetchik · shagi · chek · prizyv · tekst · foto.
// Всё рисует браузер: телефон, лента, переписка, календарь, цифры. Никакой съёмки и генерации видео.
// bez_semki.py кладёт данные в window.D и для каждого кадра зовёт window.render(t); window.OTK() — проверка кадра.
(() => {
const D = window.D;
const SW = 1080, SH = 1920;                       // сцена всегда вертикальная 1080×1920; для 16:9 — колонкой по центру
const S = Object.assign({}, D.stil);
const $ = (q, r = document) => r.querySelector(q);
const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
const lerp = (a, b, p) => a + (b - a) * p;
const out3 = (p) => 1 - Math.pow(1 - p, 3);
const back = (p) => { const c = 1.6; p = clamp(p); return 1 + (c + 1) * Math.pow(p - 1, 3) + c * Math.pow(p - 1, 2); };
const esc = (s) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
const akc = (s) => esc(s).replace(/\*([^*]+)\*/g, `<b class="ak">$1</b>`).replace(/\n|\|/g, "<br>");
const norm = (w) => String(w).toLowerCase().replace(/ё/g, "е").replace(/[^\p{L}\p{N}]/gu, "");
window.OSHIBKI = [];
const bad = (m) => { if (!window.OSHIBKI.includes(m)) window.OSHIBKI.push(m); };

// ── стиль ──
const F1 = S.shrift_fayl ? `"Svoy", ` : "";
const FONT = `${F1}system-ui, -apple-system, "Segoe UI", Roboto, Arial, "DejaVu Sans", sans-serif`;
document.head.insertAdjacentHTML("beforeend", `<style>
${S.shrift_fayl ? `@font-face{font-family:"Svoy";src:url("${S.shrift_fayl}")}` : ""}
body{width:${D.W}px;height:${D.H}px;background:${S.fon}}
#stage{position:absolute;left:0;top:0;width:${SW}px;height:${SH}px;transform-origin:0 0;overflow:hidden;background:${S.fon};font-family:${FONT};color:${S.tekst}}
#bg{position:absolute;inset:0;background:
  radial-gradient(900px 700px at 50% 38%, ${S.svechenie}, transparent 70%),
  linear-gradient(${S.setka} 2px, transparent 2px) 0 0/90px 90px,
  linear-gradient(90deg, ${S.setka} 2px, transparent 2px) 0 0/90px 90px}
.sc{position:absolute;inset:0;will-change:transform,opacity,filter}
.e{position:absolute;opacity:0}
.tx{white-space:nowrap}
.ak{color:${S.akcent};font-weight:inherit}
.big{font-weight:900;letter-spacing:-.02em;line-height:1.08;text-align:center}
.pill{display:inline-flex;align-items:center;justify-content:center;height:78px;padding:0 36px;border-radius:39px;font-size:38px;font-weight:800;white-space:nowrap}
.card{background:${S.karta};border-radius:36px;box-shadow:0 30px 80px rgba(0,0,0,${S.ten})}
.phone{position:absolute;left:210px;top:350px;width:660px;height:1010px;border-radius:70px;background:${S.ramka};padding:12px;box-shadow:0 40px 110px rgba(0,0,0,${S.ten})}
.scr{position:relative;width:100%;height:100%;border-radius:58px;background:${S.ekran};overflow:hidden;color:${S.ekran_tekst}}
.sk{background:${S.skelet};border-radius:10px}
.bub{position:absolute;max-width:470px;padding:22px 28px;border-radius:30px;font-size:34px;line-height:1.28;font-weight:600}
#sub{position:absolute;left:0;right:0;top:${D.sub_y}px;display:flex;justify-content:center;z-index:50}
#sub .s{max-width:960px;padding:14px 30px 18px;border-radius:24px;background:${S.sub_fon};color:${S.sub_tekst};font-size:60px;font-weight:800;line-height:1.12;text-align:center;white-space:nowrap}
#metka{position:absolute;right:40px;top:300px;z-index:60;padding:8px 18px;border-radius:16px;background:rgba(0,0,0,.45);color:#fff;font-size:26px;font-weight:700}
</style>`);

const stage = $("#stage");
if (D.W !== SW || D.H !== SH) {                    // 16:9 и др.: колонка по центру, по краям — фон
  const k = Math.min(D.W / SW, D.H / SH);
  stage.style.transform = `scale(${k})`;
  stage.style.left = Math.round((D.W - SW * k) / 2) + "px"; stage.style.top = Math.round((D.H - SH * k) / 2) + "px";
}
stage.insertAdjacentHTML("beforeend", `<div id="bg"></div><div id="sub"><div class="s tx" style="opacity:0"></div></div>${D.metka ? `<div id="metka" class="tx">${esc(D.metka)}</div>` : ""}`);

// ── время слов ──
const WORDS = D.slova;   // [{w, s, e}] — уже со сдвигом начала ролика
function T(sc, ph, n = 1) {   // когда в этой сцене прозвучало слово/фраза (по началу слов)
  if (ph == null) return null;
  if (typeof ph === "number") return sc.a + ph;
  const q = String(ph).split(/\s+/).map(norm).filter(Boolean);
  let seen = 0;
  for (let i = 0; i < WORDS.length; i++) {
    if (WORDS[i].s < sc.a - .4 || WORDS[i].s > sc.b + .4) continue;
    let ok = true;
    for (let j = 0; j < q.length; j++) { const w = WORDS[i + j]; if (!w || !norm(w.w).startsWith(q[j])) { ok = false; break; } }
    if (ok && ++seen === n) return WORDS[i].s;
  }
  bad(`сцена ${sc.n + 1} (${sc.tip}): не нашёл в речи «${ph}»`);
  return sc.a + .5;
}

// ── появление элементов ──
function pop(el, t, at, opt = {}) {
  if (at == null) return;
  const p = clamp((t - at) / (opt.d || .42));
  el.style.opacity = clamp((t - at) / .2).toFixed(3);
  const dy = opt.dy ?? 40, sc0 = opt.s ?? .9;
  el.style.transform = `${opt.base || ""} translateY(${((1 - back(p)) * dy).toFixed(1)}px) scale(${lerp(sc0, 1, back(p)).toFixed(4)})`;
}
const hide = (el) => { el.style.opacity = 0; };

// ── части телефона ──
const avatar = (letter, size = 64, bg = S.akcent, fg = S.akcent_tekst) =>
  `<div style="width:${size}px;height:${size}px;border-radius:50%;background:${bg};color:${fg};display:flex;align-items:center;justify-content:center;font-size:${size * .46}px;font-weight:800;flex:none">${esc(letter)}</div>`;
const skel = (w, h = 18, x = 0, y = 0, extra = "") => `<div class="sk" style="position:absolute;left:${x}px;top:${y}px;width:${w}px;height:${h}px;${extra}"></div>`;
function foto(src, w, h, extra = "") {
  return src ? `<img src="${src}" style="position:absolute;left:0;top:0;width:${w}px;height:${h}px;object-fit:cover;${extra}">` : "";
}
const zaglushka = (w, h, vopros, emo) => `<div style="position:absolute;inset:0;background:radial-gradient(${w * .6}px ${h * .5}px at 50% 55%, ${S.akcent}55, transparent 70%), ${S.skelet}"></div>
  ${emo ? `<div style="position:absolute;inset:0;display:flex;align-items:center;justify-content:center;font-size:${w * .42}px;line-height:1">${esc(emo)}</div>` : ""}
  ${vopros ? `<div style="position:absolute;inset:26px;border:5px dashed ${S.akcent};border-radius:22px;display:flex;align-items:center;justify-content:center;font-size:${w * .36}px;font-weight:900;color:${S.akcent}">?</div>` : ""}`;

// ── сцены ──
const BUILD = {};

BUILD.kryuchok = (sc) => {
  const lines = String(sc.tekst || "").split("|");
  const fs = sc.razmer || (lines.length > 2 ? 100 : 124);
  const top = 780 - lines.length * fs * .56 - (sc.cifra ? 120 : 0);
  sc.el.innerHTML = `${sc.pod ? `<div class="e" data-k="pod" style="left:0;right:0;top:${top - 140}px;display:flex;justify-content:center"><div class="pill tx" style="background:${S.stop};color:#fff">${akc(sc.pod)}</div></div>` : ""}
    ${lines.map((l, i) => `<div class="e big tx" data-k="l${i}" style="left:0;right:0;top:${top + i * fs * 1.12}px;font-size:${fs}px">${akc(l)}</div>`).join("")}
    ${sc.plashka ? `<div class="e" data-k="pl" style="left:0;right:0;top:${top + lines.length * fs * 1.12 + 60}px;display:flex;justify-content:center"><div class="pill tx" style="height:96px;font-size:44px;background:${S.karta};color:${S.tekst};box-shadow:0 20px 50px rgba(0,0,0,${S.ten})">${akc(sc.plashka.tekst)}</div></div>` : ""}
    ${sc.cifra ? `<div class="e big tx" data-k="cif" style="left:0;right:0;top:${top + lines.length * fs * 1.12 + 40}px;font-size:210px;color:${S.akcent}"></div>` : ""}`;
  sc.tl = lines.map((_, i) => sc.a + .1 + i * .28);
  if (sc.cifra) sc.tc = T(sc, sc.cifra.pri) ?? sc.a + .4;
  if (sc.plashka) sc.tpl = T(sc, sc.plashka.pri) ?? sc.a + 1;
  sc.upd = (t) => {
    if (sc.pod) pop(sc.q("pod"), t, sc.a + .05);
    if (sc.plashka) pop(sc.q("pl"), t, sc.tpl, { dy: 50 });
    lines.forEach((_, i) => pop(sc.q("l" + i), t, sc.tl[i], { dy: 60 }));
    if (sc.cifra) { const c = sc.cifra, e = sc.q("cif"); pop(e, t, sc.tc);
      const v = Math.round(lerp(c.ot ?? 0, c.do, out3(clamp((t - sc.tc) / (c.dlit || .9)))));
      e.textContent = `${c.prefiks || ""}${v.toLocaleString("ru-RU")}${c.suffiks || ""}`; }
  };
};

function lentaHTML(sc, withFoto) {
  const ph = sc.foto, W = 600;
  return `<div style="position:absolute;left:30px;top:50px;right:30px;display:flex;gap:18px">${[0, 1, 2, 3, 4].map(() => `<div style="width:92px;height:92px;border-radius:50%;border:4px solid ${S.akcent};background:${S.skelet}"></div>`).join("")}</div>
    <div class="feed" style="position:absolute;left:0;top:180px;width:100%">
      ${[0, 1].map((k) => `<div style="position:relative;height:820px;margin-top:${k ? 0 : -1640}px">${skel(64, 64, 30, 20, "border-radius:50%")}${skel(200, 22, 110, 30)}${skel(120, 16, 110, 62)}<div class="sk" style="position:absolute;left:0;top:110px;width:100%;height:560px;border-radius:0;opacity:.7"></div>${skel(380, 20, 30, 700)}</div>`).join("")}
      <div class="post" style="position:relative;height:900px">
        <div style="position:absolute;left:30px;top:20px;display:flex;align-items:center;gap:18px">${avatar((sc.imya || "M")[0].toUpperCase(), 64)}
          <div><div class="tx" style="font-size:30px;font-weight:800">${esc(sc.imya || "master")}</div><div class="tx" style="font-size:24px;opacity:.6">Реклама</div></div></div>
        <div style="position:absolute;left:0;top:110px;width:${W + 36}px;height:${W}px;overflow:hidden">
          ${zaglushka(W + 36, W, sc.vopros, sc.emodzi)}
          ${withFoto ? `<div data-k="foto" style="position:absolute;inset:0;opacity:0">${foto(ph, W + 36, W)}</div>` : ""}</div>
        ${sc.cena ? `<div class="e" data-k="cena" style="left:30px;top:${110 + W - 100}px"><div class="pill tx" style="height:70px;font-size:34px;background:${S.akcent};color:${S.akcent_tekst}">${esc(sc.cena)}</div></div>` : ""}
        <div data-k="btn" style="position:absolute;left:0;top:${110 + W}px;width:100%;height:84px;background:${S.knopka};display:flex;align-items:center;justify-content:space-between;padding:0 30px;font-size:30px;font-weight:700;color:${S.knopka_tekst}"><span class="tx">${esc(sc.knopka || "Отправить сообщение")}</span><span>›</span></div>
        ${skel(420, 20, 30, 110 + W + 120)}${skel(300, 20, 30, 110 + W + 160)}
      </div></div>`;
}

BUILD.lenta = (sc) => {
  sc.el.innerHTML = `${sc.metka ? `<div class="e" data-k="metka" style="left:0;right:0;top:300px;display:flex;justify-content:center;z-index:3"><div class="pill tx" style="height:70px;font-size:32px;background:${S.akcent};color:${S.akcent_tekst}">📍 ${esc(sc.metka)}</div></div>` : ""}
    <div class="phone" data-k="ph"><div class="scr">${lentaHTML(sc, !!sc.foto)}</div></div>
    ${sc.palec ? `<div class="e" data-k="tap" style="left:0;top:0;width:90px;height:90px;border-radius:50%;border:8px solid ${S.akcent};z-index:4"></div>` : ""}`;
  sc.tSkroll = T(sc, sc.skroll_pri) ?? sc.a + .15;
  sc.tFoto = sc.foto ? (T(sc, sc.foto_pri) ?? sc.a + .2) : null;
  sc.tCena = T(sc, sc.cena_pri) ?? (sc.tFoto ?? sc.a) + .5;
  sc.tMetka = T(sc, sc.metka_pri) ?? sc.a + .1;
  sc.tTap = sc.palec ? T(sc, sc.palec) : null;
  sc.upd = (t) => {
    const feed = sc.el.querySelector(".feed"), p = clamp((t - sc.tSkroll) / 1.1);
    const y = sc.skroll === false ? 0 : (1 - out3(p)) * 1640;
    feed.style.transform = `translateY(${y.toFixed(1)}px)`;
    feed.style.filter = sc.skroll !== false && p > 0 && p < .85 ? `blur(${(Math.sin(p * Math.PI) * 6).toFixed(1)}px)` : "none";
    if (sc.tFoto != null) { const f = sc.q("foto"); f.style.opacity = clamp((t - sc.tFoto) / .35).toFixed(3); }
    if (sc.cena) pop(sc.q("cena"), t, sc.tCena);
    if (sc.metka) pop(sc.q("metka"), t, sc.tMetka);
    if (sc.tTap != null) { const e = sc.q("tap"), q = clamp((t - sc.tTap) / .5);
      e.style.left = "500px"; e.style.top = (350 + 12 + 180 + 110 + 600 + 0) + "px";
      e.style.opacity = (q > 0 && q < 1 ? 1 - q : 0).toFixed(3); e.style.transform = `scale(${lerp(.4, 1.4, q).toFixed(3)})`;
      sc.q("btn").style.filter = q > 0 && q < .6 ? "brightness(1.25)" : "none"; }
  };
};

function chatHTML(sc, msgs, extraBottom = "") {
  return `<div style="position:absolute;left:0;top:0;right:0;height:150px;padding:56px 30px 0;display:flex;align-items:center;gap:18px;border-bottom:2px solid ${S.skelet}">
      <div style="font-size:44px;opacity:.7">‹</div>${avatar((sc.imya || "A")[0].toUpperCase(), 70, S.skelet, S.ekran_tekst)}
      <div><div class="tx" style="font-size:32px;font-weight:800">${esc(sc.imya || "anna")}</div>
      ${sc.metka ? `<div class="tx" style="display:inline-block;margin-top:6px;padding:3px 12px;border-radius:10px;background:${S.akcent};color:${S.akcent_tekst};font-size:20px;font-weight:800">${esc(sc.metka)}</div>` : ""}</div></div>
    ${sc.zapros !== false ? `<div class="tx" style="position:absolute;left:0;right:0;top:190px;text-align:center;font-size:24px;opacity:.55">${esc(sc.zapros || "Запрос на переписку")}</div>` : ""}
    ${msgs.map((m, i) => `<div class="bub tx" data-k="m${i}" style="${m.ot === "ya" ? "right:30px" : "left:30px"};top:0;white-space:normal;opacity:0;background:${m.ot === "ya" ? S.akcent : S.skelet};color:${m.ot === "ya" ? S.akcent_tekst : S.ekran_tekst}">${esc(m.tekst)}</div>
      ${m.ot !== "ya" ? `<div class="bub" data-k="d${i}" style="left:30px;top:0;opacity:0;background:${S.skelet};display:flex;gap:10px">${[0, 1, 2].map(() => `<i style="display:block;width:14px;height:14px;border-radius:7px;background:${S.ekran_tekst}"></i>`).join("")}</div>` : ""}`).join("")}
    ${extraBottom}`;
}
function chatUpd(sc, t, msgs) {
  let y = 260;
  msgs.forEach((m, i) => {
    const e = sc.q("m" + i), at = m.t, d = sc.q("d" + i);
    if (d) { const on = t > at - .75 && t < at; d.style.top = y + "px"; d.style.opacity = on ? 1 : 0;
      d.querySelectorAll("i").forEach((b, k) => { b.style.opacity = (.35 + .65 * Math.abs(Math.sin(t * 6 - k * .8))).toFixed(2); }); }
    e.style.top = y + "px"; pop(e, t, at, { dy: 30, s: .85 });
    if (t >= at - .75 || t >= at) y += e.offsetHeight + 22;
  });
}

BUILD.direkt = (sc) => {
  const msgs = (sc.soobshcheniya || []).map((m) => Object.assign({}, m));
  sc.el.innerHTML = `<div class="phone" data-k="ph"><div class="scr">${chatHTML(sc, msgs)}</div></div>`;
  msgs.forEach((m, i) => { m.t = T(sc, m.pri) ?? sc.a + .6 + i * 1.2; });
  sc.upd = (t) => chatUpd(sc, t, msgs);
};

BUILD.kalendar = (sc) => {
  const dni = sc.dni || ["ПН", "ВТ", "СР", "ЧТ", "ПТ", "СБ", "ВС"], R = sc.ryady || 5, N = 7 * R;
  const bylo = sc.bylo ?? 4, stalo = sc.stalo ?? N - 3;
  const order = Array.from({ length: N }, (_, i) => i).sort((a, b) => ((a * 7919) % 97) - ((b * 7919) % 97));
  sc.el.innerHTML = `<div class="e big tx" data-k="z" style="left:0;right:0;top:400px;font-size:76px">${akc(sc.zagolovok || "Запись на неделю")}</div>
    <div class="e card" data-k="c" style="left:90px;top:${sc.zagolovok && sc.zagolovok.includes("|") ? 640 : 560}px;width:900px;padding:40px 36px">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:26px"><div class="tx" style="font-size:34px;font-weight:800">${esc(sc.podpis || "Запись · неделя")}</div>
      <div class="tx" data-k="cnt" style="font-size:30px;font-weight:700;opacity:.75"></div></div>
      <div style="display:grid;grid-template-columns:repeat(7,1fr);gap:14px">${dni.map((d) => `<div class="tx" style="text-align:center;font-size:24px;font-weight:700;opacity:.55">${d}</div>`).join("")}
      ${Array.from({ length: N }, (_, i) => `<div data-k="k${i}" style="height:66px;border-radius:14px;background:${S.skelet}"></div>`).join("")}</div></div>`;
  sc.tz = sc.a + .1; sc.tf = T(sc, sc.pri) ?? sc.a + 1;
  sc.upd = (t) => {
    pop(sc.q("z"), t, sc.tz); pop(sc.q("c"), t, sc.tz + .25);
    let n = 0;
    order.forEach((cell, k) => {
      const on = k < bylo || (k < stalo && t >= sc.tf + (k - bylo) * .045), e = sc.q("k" + cell);
      if (on) n++;
      e.style.background = on ? (k < bylo ? S.pustoj : S.akcent) : S.skelet;
      e.style.transform = on && k >= bylo ? `scale(${lerp(.6, 1, back(clamp((t - sc.tf - (k - bylo) * .045) / .3))).toFixed(3)})` : "none";
    });
    sc.q("cnt").textContent = `занято ${n} из ${N}`;
  };
};

BUILD.schetchik = (sc) => {
  sc.el.innerHTML = `${sc.zagolovok ? `<div class="e big tx" data-k="z" style="left:0;right:0;top:470px;font-size:70px">${akc(sc.zagolovok)}</div>` : ""}
    <div class="e big tx" data-k="n" style="left:0;right:0;top:620px;font-size:${sc.razmer || 240}px;color:${S.akcent}"></div>
    ${sc.podpis ? `<div class="e" data-k="p" style="left:0;right:0;top:${640 + (sc.razmer || 240) * 1.1}px;display:flex;justify-content:center"><div class="pill tx" style="background:${S.karta};color:${S.tekst}">${akc(sc.podpis)}</div></div>` : ""}`;
  sc.tn = T(sc, sc.pri) ?? sc.a + .3;
  sc.upd = (t) => {
    if (sc.zagolovok) pop(sc.q("z"), t, sc.a + .05);
    const e = sc.q("n"); pop(e, t, sc.tn, { s: .7 });
    const v = lerp(sc.ot ?? 0, sc.do, out3(clamp((t - sc.tn) / (sc.dlit || 1))));
    e.textContent = `${sc.prefiks || ""}${(sc.drob ? v.toFixed(sc.drob) : Math.round(v).toLocaleString("ru-RU"))}${sc.suffiks || ""}`;
    if (sc.podpis) pop(sc.q("p"), t, sc.tn + .5);
  };
};

BUILD.shagi = (sc) => {
  const P = sc.punkty || [];
  const top = sc.zagolovok ? 560 : 470;
  sc.el.innerHTML = `${sc.zagolovok ? `<div class="e big tx" data-k="z" style="left:0;right:0;top:400px;font-size:74px">${akc(sc.zagolovok)}</div>` : ""}
    ${P.map((p, i) => `<div class="e card" data-k="p${i}" style="left:90px;top:${top + i * 170}px;width:900px;height:140px;display:flex;align-items:center;gap:30px;padding:0 40px">
      <div data-k="c${i}" style="width:76px;height:76px;border-radius:50%;background:${S.skelet};display:flex;align-items:center;justify-content:center;font-size:38px;font-weight:900;flex:none">${i + 1}</div>
      <div class="tx" style="font-size:42px;font-weight:800">${akc(p.tekst ?? p)}</div></div>`).join("")}`;
  sc.tp = P.map((p, i) => T(sc, p.pri) ?? sc.a + .3 + i * .5);
  sc.upd = (t) => {
    if (sc.zagolovok) pop(sc.q("z"), t, sc.a + .05);
    P.forEach((_, i) => { pop(sc.q("p" + i), t, sc.tp[i], { dy: 50 }); const c = sc.q("c" + i), on = t > sc.tp[i] + .45;
      c.style.background = on ? S.ok : S.skelet; c.style.color = on ? "#111" : S.tekst; c.textContent = on ? "✓" : String(i + 1); });
  };
};

BUILD.chek = (sc) => {
  const R = sc.stroki || [];
  sc.el.innerHTML = `${sc.zagolovok ? `<div class="e big tx" data-k="z" style="left:0;right:0;top:390px;font-size:70px">${akc(sc.zagolovok)}</div>` : ""}
    <div class="e" data-k="ch" style="left:160px;top:520px;width:760px;padding:44px 50px 50px;background:#F4F1EA;color:#1A1A1A;border-radius:10px;box-shadow:0 30px 80px rgba(0,0,0,.4);font-family:ui-monospace,Menlo,Consolas,monospace">
      <div class="tx" style="text-align:center;font-size:30px;letter-spacing:.2em;font-weight:700;margin-bottom:28px">${esc(sc.shapka || "ЧЕК")}</div>
      ${R.map((r, i) => `<div data-k="r${i}" style="position:relative;display:flex;justify-content:space-between;font-size:36px;padding:10px 0;opacity:0"><span class="tx">${esc(r[0])}</span><span class="tx">${esc(r[1])}</span>
        <i data-k="x${i}" style="position:absolute;left:-10px;right:-10px;top:50%;height:6px;border-radius:3px;background:${S.stop};transform:scaleX(0);transform-origin:0 50%"></i></div>`).join("")}
      ${sc.itog ? `<div data-k="it" style="margin-top:20px;border-top:3px dashed #999;padding-top:20px;display:flex;justify-content:space-between;font-size:40px;font-weight:800;opacity:0"><span class="tx">${esc(sc.itog[0])}</span><span class="tx">${esc(sc.itog[1])}</span></div>` : ""}</div>
    ${sc.bilet ? `<div class="e" data-k="b" style="left:120px;top:${560 + R.length * 64 + (sc.itog ? 120 : 0) + 170}px;width:840px;height:150px;border-radius:30px;background:${S.ok};color:#111;display:flex;align-items:center;justify-content:center;gap:20px;font-size:44px;font-weight:900"><span class="tx">${akc(sc.bilet.tekst)}</span> ✓</div>` : ""}`;
  const t0 = T(sc, sc.pri) ?? sc.a + .3;
  sc.tr = R.map((_, i) => t0 + i * .35);
  sc.tx_ = T(sc, sc.zacherknut_pri);
  sc.tb = sc.bilet ? (T(sc, sc.bilet.pri) ?? (sc.tx_ ?? t0) + .6) : null;
  sc.upd = (t) => {
    if (sc.zagolovok) pop(sc.q("z"), t, sc.a + .05);
    pop(sc.q("ch"), t, sc.a + .15);
    R.forEach((_, i) => { const r = sc.q("r" + i); r.style.opacity = clamp((t - sc.tr[i]) / .15);
      if (sc.tx_ != null) sc.q("x" + i).style.transform = `scaleX(${out3(clamp((t - sc.tx_ - i * .12) / .3)).toFixed(3)})`; });
    if (sc.itog) sc.q("it").style.opacity = clamp((t - sc.tr[R.length - 1] - .35) / .2);
    if (sc.bilet) pop(sc.q("b"), t, sc.tb, { dy: 120 });
  };
};

BUILD.prizyv = (sc) => {
  const forma = sc.kuda === "zayavka", slovo = sc.slovo || "";
  const inp = forma ? `<div data-k="form" style="position:absolute;left:36px;right:36px;top:220px">
      <div class="tx" style="font-size:34px;font-weight:800;margin-bottom:26px;white-space:normal">${esc(sc.forma_zagolovok || "Оставьте заявку")}</div>
      ${(sc.polya || ["Имя", "Телефон"]).map((p, i) => `<div class="tx" style="font-size:24px;opacity:.6;margin:16px 0 8px">${esc(p)}</div><div data-k="f${i}" style="height:78px;border-radius:16px;border:3px solid ${S.skelet};padding:0 22px;display:flex;align-items:center;font-size:32px"></div>`).join("")}
      <div data-k="send" style="margin-top:30px;height:88px;border-radius:44px;background:${S.akcent};color:${S.akcent_tekst};display:flex;align-items:center;justify-content:center;font-size:34px;font-weight:800" class="tx">Отправить</div>
      <div data-k="ok" style="position:absolute;inset:-20px;background:${S.ekran};display:flex;flex-direction:column;align-items:center;justify-content:center;gap:24px;opacity:0"><div style="width:150px;height:150px;border-radius:50%;background:${S.ok};display:flex;align-items:center;justify-content:center;font-size:90px;color:#111">✓</div><div class="tx" style="font-size:40px;font-weight:800">Заявка отправлена</div></div></div>`
    : `<div style="position:absolute;left:24px;right:24px;bottom:30px;height:96px;border-radius:48px;border:3px solid ${S.skelet};display:flex;align-items:center;padding:0 30px;font-size:36px;font-weight:700"><span data-k="in" class="tx"></span><span data-k="car" style="width:3px;height:44px;background:${S.ekran_tekst};margin-left:4px"></span>
      <div data-k="send" style="position:absolute;right:12px;top:10px;width:70px;height:70px;border-radius:35px;background:${S.akcent};color:${S.akcent_tekst};display:flex;align-items:center;justify-content:center;font-size:36px;font-weight:900">↑</div></div>`;
  const msgs = forma ? [] : [{ ot: "ya", tekst: slovo }];
  sc.el.innerHTML = `<div class="e big tx" data-k="z" style="left:0;right:0;top:330px;font-size:${sc.razmer || 72}px">${akc(sc.zagolovok || `Напиши «${slovo}»|в директ`)}</div>
    <div class="phone" data-k="ph" style="top:${!sc.zagolovok || sc.zagolovok.includes("|") ? 540 : 470}px;height:${forma ? 900 : 760}px"><div class="scr">${forma ? inp : chatHTML(Object.assign({ zapros: false }, sc), msgs, inp)}</div></div>
    ${sc.knopka ? `<div class="e" data-k="kn" style="left:90px;top:${forma ? 1260 : 1150}px;width:900px;height:150px;border-radius:34px;background:${S.karta};box-shadow:0 30px 80px rgba(0,0,0,${S.ten});display:flex;align-items:center;justify-content:center;font-size:46px;font-weight:900;border:4px solid ${S.akcent}"><span class="tx">${akc(sc.knopka.tekst)}</span></div>` : ""}`;
  sc.tz = sc.a + .05; sc.tt = T(sc, sc.pri) ?? sc.a + .5;
  sc.ts = sc.tt + (forma ? 1.6 : .25 + slovo.length * .07);
  sc.tk = sc.knopka ? (T(sc, sc.knopka.pri) ?? sc.ts + .6) : null;
  if (!forma) msgs[0].t = sc.ts + .2;
  sc.upd = (t) => {
    pop(sc.q("z"), t, sc.tz); pop(sc.q("ph"), t, sc.tz + .15, { dy: 80, s: .95 });
    if (forma) { (sc.polya || ["Имя", "Телефон"]).forEach((_, i) => { const v = (sc.znachenia || ["Анна", "+7 ··· ··· ·· ··"])[i] || "", f = sc.q("f" + i), q = clamp((t - sc.tt - i * .7) / .6);
        f.textContent = v.slice(0, Math.round(v.length * q)); f.style.borderColor = q > 0 && q < 1 ? S.akcent : S.skelet; });
      sc.q("send").style.filter = t > sc.ts - .15 && t < sc.ts + .2 ? "brightness(1.3)" : "none";
      sc.q("ok").style.opacity = clamp((t - sc.ts) / .3); }
    else { const n = Math.round(slovo.length * clamp((t - sc.tt) / (slovo.length * .07))), sent = t >= sc.ts;
      sc.q("in").textContent = sent ? "" : slovo.slice(0, n); sc.q("car").style.opacity = Math.sin(t * 9) > 0 ? 1 : 0;
      sc.q("send").style.transform = `scale(${t > sc.ts - .15 && t < sc.ts + .15 ? 1.2 : 1})`; chatUpd(sc, t, msgs); }
    if (sc.knopka) pop(sc.q("kn"), t, sc.tk, { dy: 100 });
  };
};

BUILD.tekst = (sc) => {
  const P = sc.punkty || [];
  const lines = String(sc.tekst || "").split("|"), fs = sc.razmer || 84;
  const top = 640 - lines.length * fs * .5 - (P.length ? 80 : 0);
  sc.el.innerHTML = `${lines.map((l, i) => `<div class="e big tx" data-k="l${i}" style="left:0;right:0;top:${top + i * fs * 1.12}px;font-size:${fs}px">${akc(l)}</div>`).join("")}
    ${P.map((p, i) => `<div class="e" data-k="p${i}" style="left:0;right:0;top:${top + lines.length * fs * 1.12 + 70 + i * 100}px;display:flex;justify-content:center"><div class="pill tx" style="background:${i === 0 ? S.akcent : S.karta};color:${i === 0 ? S.akcent_tekst : S.tekst}">${akc(p.tekst ?? p)}</div></div>`).join("")}`;
  sc.tl = lines.map((l, i) => sc.a + .1 + i * .25);
  sc.tp = P.map((p, i) => T(sc, p.pri) ?? sc.a + .6 + i * .45);
  sc.upd = (t) => { lines.forEach((_, i) => pop(sc.q("l" + i), t, sc.tl[i], { dy: 60 })); P.forEach((_, i) => pop(sc.q("p" + i), t, sc.tp[i])); };
};

BUILD.foto = (sc) => {
  sc.el.innerHTML = `<div class="e card" data-k="f" style="left:130px;top:400px;width:820px;height:820px;overflow:hidden;padding:0">${sc.foto ? foto(sc.foto, 820, 820) : zaglushka(820, 820, false, sc.emodzi)}</div>
    ${sc.podpis ? `<div class="e" data-k="p" style="left:0;right:0;top:1150px;display:flex;justify-content:center"><div class="pill tx" style="background:${S.akcent};color:${S.akcent_tekst}">${akc(sc.podpis)}</div></div>` : ""}`;
  sc.tp = T(sc, sc.pri) ?? sc.a + .6;
  sc.upd = (t) => { pop(sc.q("f"), t, sc.a + .05, { s: .94 }); if (sc.podpis) pop(sc.q("p"), t, sc.tp); };
};

// ── сборка сцен ──
const SC = D.sceny.map((s, n) => Object.assign({}, s, { n }));
SC.forEach((sc) => {
  if (!BUILD[sc.tip]) { bad(`сцена ${sc.n + 1}: тип «${sc.tip}» не знаю — бывают: ${Object.keys(BUILD).join(", ")}`); sc.tip = "tekst"; sc.tekst = sc.tekst || ""; }
  stage.insertAdjacentHTML("beforeend", `<div class="sc" id="sc${sc.n}" style="opacity:0;visibility:hidden"></div>`);
  sc.el = $("#sc" + sc.n);
  sc.q = (k) => sc.el.querySelector(`[data-k="${k}"]`);
  BUILD[sc.tip](sc);
});

const SUB = D.sub || [];
const subEl = $("#sub .s");
window.render = (t) => {
  SC.forEach((sc) => {
    const pin = clamp((t - sc.a + .05) / .4), outp = sc.n < SC.length - 1 ? clamp((t - sc.b + .05) / .35) : 0;
    const vis = t >= sc.a - .06 && outp < 1;
    sc.el.style.visibility = vis ? "visible" : "hidden";
    if (!vis) return;
    const y = (1 - out3(pin)) * 170 - out3(outp) * 170, bl = (1 - pin) * 14 + outp * 14;
    sc.el.style.opacity = Math.min(pin, 1 - outp).toFixed(3);
    sc.el.style.transform = `translateY(${y.toFixed(1)}px)`;
    sc.el.style.filter = bl > .3 ? `blur(${bl.toFixed(1)}px)` : "none";
    sc.upd(t);
  });
  const c = SUB.find((x) => t >= x.s && t < x.e);
  subEl.style.opacity = c ? 1 : 0;
  if (c && subEl.textContent !== c.t) subEl.textContent = c.t;
  return true;
};

// проверка кадра: текст внутри безопасной зоны соцсетей, не у края, не вылез из своей коробки
window.OTK = () => {
  const out = [], top = D.zona[0], bot = D.zona[1];
  const k = D.W !== SW || D.H !== SH ? Math.min(D.W / SW, D.H / SH) : 1;
  const sr = stage.getBoundingClientRect();
  document.querySelectorAll(".tx").forEach((el) => {
    let o = 1, p = el; while (p && p !== stage) { const cs = getComputedStyle(p); if (cs.visibility === "hidden" || cs.display === "none") { o = 0; break; } o *= +cs.opacity; p = p.parentElement; }
    if (o < .9 || !el.textContent.trim()) return;
    const rg = document.createRange(); rg.selectNodeContents(el);
    const r = rg.getBoundingClientRect(), x0 = (r.left - sr.left) / k, x1 = (r.right - sr.left) / k, y0 = (r.top - sr.top) / k, y1 = (r.bottom - sr.top) / k;
    const nm = `«${el.textContent.trim().slice(0, 40)}»`;
    if (x0 < 30 || x1 > SW - 30) out.push(`${nm} у края или за краем`);
    if (y0 < top || y1 > bot) out.push(`${nm} вне безопасной зоны (y ${Math.round(y0)}–${Math.round(y1)})`);
    if (el.scrollWidth > el.clientWidth + 2 && getComputedStyle(el).whiteSpace === "nowrap" && getComputedStyle(el).overflow !== "visible") out.push(`${nm} не влез`);
    const box = el.closest(".pill,.card,.bub,.phone");
    if (box && box !== el) { const b = box.getBoundingClientRect(); if (r.right > b.right + 1 || r.left < b.left - 1) out.push(`${nm} вылез из плашки`); }
  });
  return out;
};
window.GOTOVO = true;
})();
