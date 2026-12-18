#!/usr/bin/env python3
"""YouTube-монтажёр: длинный горизонтальный ролик — склейка, смена крупности, главы, обложка.

Шаги (их делает Claude по навыку youtube):
  1) расшифровка, текст по фразам:
       <python> youtube.py tekst "Исходники/запись.mp4"
     → «Готовые видео/запись_youtube/tekst.md». Claude читает текст ЦЕЛИКОМ, делит на главы.
  2) Claude пишет план «Готовые видео/запись_youtube/plan.json» (формат — в SKILL.md).
  3) монтаж:
       <python> youtube.py montazh "Исходники/запись.mp4"
       ... --krupnost net|redko|normalno|chasto       как часто менять крупность (по умолчанию normalno)
       ... --4k                                       итог в 4K (по умолчанию 1920×1080)
       ... --pauza --zapas --bez-dubley --bystro      как у склейщика
  4) только обложки (3 варианта) или только описание с главами:
       <python> youtube.py oblozhka "Исходники/запись.mp4"   [--kadr 12:30]
       <python> youtube.py glavy "Исходники/запись.mp4"

Крупность меняется без «наезда»: на склейке (и раз в 12–20 с на паузе между фразами) кадр переключается
между общим, средним и крупным планом — это статичные кропы по лицу. Главы ложатся в видео (плеер их видит)
и в opisanie.txt — таймкоды для описания на YouTube. Нужен склейщик (навык skleyka) в соседней папке.
"""
from __future__ import annotations

import argparse
import base64
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import obshee as O  # noqa: E402

PLANY = {"obshij": 1.0, "srednij": 1.3, "krupnyj": 1.65}
NAZV = {"obshij": "общий", "srednij": "средний", "krupnyj": "крупный"}
CHASTOTA = {  # (минимум секунд на одном плане, максимум без смены)
    "net": (1e9, 1e9), "redko": (10, 40), "normalno": (4, 18), "chasto": (2.5, 10)}
TSIKL = ["obshij", "srednij", "obshij", "krupnyj"]


def papka(root: Path, src: Path, out: str | None) -> Path:
    d = Path(out).expanduser().resolve() if out else root / "Готовые видео" / f"{src.stem}_youtube"
    d.mkdir(parents=True, exist_ok=True)
    return d


def zagruzit_plan(d: Path, a) -> dict:
    f = Path(a.plan).expanduser().resolve() if a.plan else d / "plan.json"
    if not f.exists():
        sys.exit(f"Нет плана {f}. Сначала: youtube.py tekst, потом запиши plan.json.")
    return json.loads(f.read_text(encoding="utf-8"))


def ramka(info: dict, plan_: str, lico, oaspect: float) -> tuple[int, int, int, int]:
    """Статичный кроп: общий — весь кадр; средний/крупный — меньше кадра, лицо по центру, глаза на верхней трети."""
    W, H = info["w"], info["h"]
    z = PLANY[plan_]
    w = int(W / z) // 2 * 2
    h = int(w / oaspect) // 2 * 2
    if h > H:
        h = H - H % 2
        w = int(h * oaspect) // 2 * 2
    if z == 1.0 or not lico:
        return (W - w) // 2 // 2 * 2, (H - h) // 2 // 2 * 2, w, h
    cx, cy = lico[0] * W, lico[1] * H
    x = int(min(max(cx - w / 2, 0), W - w)) // 2 * 2
    y = int(min(max(cy - h * 0.42, 0), H - h)) // 2 * 2
    return x, y, w, h


def razbit_dlinnye(segs, ft, words, maks: float):
    """Длинный кусок без склеек режем на паузе между фразами (≥0,25 с), чтобы сменить план — раз в maks секунд."""
    out = []
    for a, b in segs:
        start = a
        while ft[b] - ft[start] > maks * 1.2:
            lim0, lim1 = ft[start] + maks * 0.7, ft[start] + maks * 1.3
            best = None
            for i in range(len(words) - 1):
                g0, g1 = words[i]["e"], words[i + 1]["s"]
                if lim0 <= g0 <= lim1 and g1 - g0 >= 0.12:
                    m = (g0 + g1) / 2
                    if best is None or abs(m - ft[start] - maks) < abs(best - ft[start] - maks):
                        best = m
                if g0 > lim1:
                    break
            if best is None:
                break
            i = int(np.searchsorted(ft, best))
            if i - start < 3 or b - i < 3:
                break
            out.append((start, i - 1))
            start = i
        out.append((start, b))
    return out


def gruppy_krupnost(segs, ft, info, lc, obshchee, words, glavy_t, akcenty, chastota, oaspect):
    mn, mx = CHASTOTA[chastota]
    if chastota != "net":
        segs = razbit_dlinnye(segs, ft, words, mx)
    gr, k_tsikl, dlit = [], 0, 0.0
    for a, b in segs:
        t0, t1 = float(ft[a]), float(ft[b])
        akc = any(x <= t0 + 0.5 and t1 - 0.5 <= y or (t0 < y and t1 > x and min(t1, y) - max(t0, x) > 0.5 * (t1 - t0))
                  for x, y in akcenty)
        glava = any(t0 - 1.0 <= g <= t0 + 1.0 for g in glavy_t[1:])
        if not gr:
            plan_ = "obshij"
        elif glava:
            plan_ = "obshij"
        elif akc:
            plan_ = "krupnyj"
        elif dlit >= mn and chastota != "net":
            k_tsikl += 1
            plan_ = TSIKL[k_tsikl % len(TSIKL)]
            if plan_ == gr[-1]["plan"]:
                k_tsikl += 1
                plan_ = TSIKL[k_tsikl % len(TSIKL)]
        else:
            plan_ = gr[-1]["plan"]
        l = O.lico_v(lc, t0, t1) or obshchee
        if gr and plan_ == gr[-1]["plan"]:
            gr[-1]["segs"].append((a, b))
            dlit += t1 - t0
        else:
            gr.append({"plan": plan_, "krop": ramka(info, plan_, l, oaspect), "segs": [(a, b)]})
            dlit = t1 - t0
    # кроп группы — по лицу на всём её отрезке (стабильно), общий план — весь кадр
    for g in gr:
        l = O.lico_v(lc, float(ft[g["segs"][0][0]]), float(ft[g["segs"][-1][1]])) or obshchee
        g["krop"] = ramka(info, g["plan"], l, oaspect)
    return gr


def chistka(a, words, a16, info, plan) -> tuple[list, list]:
    keep, cuts, lw = O.chistye_kuski(words, a16, 0.0, info["dur"], a.pauza, a.zapas, not a.bez_dubley)
    vyr = []
    for x, y in plan.get("vyrezat", []):  # куски, которые попросили убрать целиком — по границам слов
        x, y = O.t_sec(x), O.t_sec(y)
        ids = [w for w in words if x <= (w["s"] + w["e"]) / 2 <= y]
        if ids:
            vyr.append((ids[0]["s"] - 0.05, ids[-1]["e"] + 0.05))
    if vyr:
        res = []
        for s, e in keep:
            parts = [(s, e)]
            for x, y in vyr:
                nxt = []
                for p, q in parts:
                    if y <= p or x >= q:
                        nxt.append((p, q))
                    else:
                        if x > p:
                            nxt.append((p, x))
                        if y < q:
                            nxt.append((y, q))
                parts = nxt
            res += [(p, q) for p, q in parts if q - p > 0.15]
        keep = res
    return keep, cuts + [(x, y, "vyrez") for x, y in vyr]


def glavy_v_itoge(plan, segs, ft, fps, dlina) -> list[tuple[float, str]]:
    gl = []
    for g in plan.get("glavy", []):
        t = O.v_itoge(O.t_sec(g["start"]), segs, ft, fps)
        gl.append((t, g["nazvanie"]))
    gl.sort()
    if gl:
        gl[0] = (0.0, gl[0][1])
    return [x for x in gl if x[0] < dlina - 5]


def ffmeta_glavy(gl, dlina) -> str:
    s = ";FFMETADATA1\n"
    for k, (t, nm) in enumerate(gl):
        end = gl[k + 1][0] if k + 1 < len(gl) else dlina
        s += f"[CHAPTER]\nTIMEBASE=1/1000\nSTART={int(t * 1000)}\nEND={int(end * 1000)}\ntitle={nm}\n"
    return s


def zapisat_opisanie(d: Path, plan, gl) -> list[str]:
    warn = []
    if len(gl) < 3:
        warn.append("YouTube покажет главы, только если их 3 и больше")
    for k in range(len(gl) - 1):
        if gl[k + 1][0] - gl[k][0] < 10:
            warn.append(f"глава «{gl[k][1]}» короче 10 с — YouTube такие не показывает")
    txt = (plan.get("opisanie", "").strip() + "\n\n" if plan.get("opisanie") else "")
    txt += "Таймкоды:\n" + "\n".join(f"{O.hms(t)} {nm}" for t, nm in gl) + "\n"
    (d / "opisanie.txt").write_text(txt, encoding="utf-8")
    return warn


# ---------- обложка ----------

HTML = """<html><head><meta charset="utf-8"><style>
html,body{margin:0;width:1280px;height:720px;overflow:hidden;background:#000}
.bg{position:absolute;left:0;top:0;width:1280px;height:720px;background:url(data:image/jpeg;base64,__IMG__) no-repeat;
 background-size:__BW__px auto;background-position:__BX__px __BY__px}
.ten{position:absolute;inset:0;background:linear-gradient(90deg,rgba(0,0,0,.82) 0%,rgba(0,0,0,.55) 38%,rgba(0,0,0,0) 62%)}
.t{position:absolute;left:56px;top:0;bottom:0;width:__TW__px;display:flex;flex-direction:column;justify-content:center}
.z{font:900 96px/1.18 "Arial Black","Helvetica Neue",Arial,sans-serif;color:#fff;text-transform:uppercase;
 letter-spacing:-1px;text-shadow:0 4px 18px rgba(0,0,0,.6);overflow-wrap:normal;word-break:keep-all;hyphens:none;width:max-content;max-width:__TW__px}
.z b{color:#111;background:__AKC__;padding:0 12px;border-radius:10px;line-height:1;display:inline;box-decoration-break:clone;-webkit-box-decoration-break:clone}
.p{margin-top:22px;font:700 34px/1.2 "Helvetica Neue",Arial,sans-serif;color:#fff;opacity:.92}
</style></head><body><div class="bg"></div><div class="ten"></div>
<div class="t"><div class="z" id="z">__Z__</div>__P__</div>
<script>const z=document.getElementById('z');let f=96;
while((z.scrollHeight>560||z.scrollWidth>__TW__)&&f>40){f-=4;z.style.fontSize=f+'px';}</script></body></html>"""


def kandidaty_kadrov(lc, n: int, info) -> list[float]:
    """Лучшие кадры для обложки: лицо резкое, видны глаза, лицо крупное; разносим по времени."""
    ok = [x for x in lc if x["ok"]]
    if not ok:
        return [info["dur"] * f for f in (0.2, 0.5, 0.8)][:n]
    rmax = max(x["rez"] for x in ok) or 1
    sc = sorted(ok, key=lambda x: -(min(x["glaza"], 2) * 1.0 + x["rez"] / rmax + x["fh"] * 2))
    res, razn = [], max(info["dur"] / (n * 3), 20)
    for x in sc:
        if all(abs(x["t"] - t) > razn for t in res):
            res.append(x["t"])
        if len(res) == n:
            break
    return sorted(res)


def oblozhki(tl, src, info, lc, plan, d: Path, kadr: str | None) -> list[Path]:
    import cv2
    from playwright.sync_api import sync_playwright
    ob = plan.get("oblozhka", {})
    zag = ob.get("zagolovok") or (plan.get("glavy") or [{"nazvanie": src.stem}])[0]["nazvanie"]
    zag_html = zag.replace("&", "&amp;").replace("<", "&lt;")
    import re
    zag_html = re.sub(r"\*(.+?)\*", r"<b>\1</b>", zag_html)
    pod = ob.get("podzagolovok", "")
    pod_html = f'<div class="p">{pod}</div>' if pod else ""
    akc = ob.get("cvet", "#ffd400")
    times = [O.t_sec(kadr)] if kadr else ([O.t_sec(ob["kadr"])] if ob.get("kadr") else kandidaty_kadrov(lc, 3, info))
    for old in d.glob("oblozhka_*.jpg"):
        old.unlink()
    out = []
    with sync_playwright() as p:
        br = p.chromium.launch()
        pg = br.new_page(viewport={"width": 1280, "height": 720})
        for k, t in enumerate(times, 1):
            r = O.run([tl["ffmpeg"], "-v", "error", "-ss", f"{t:.3f}", "-i", src, "-frames:v", "1",
                       "-vf", "scale=2560:-2", "-q:v", "3", "-f", "image2pipe", "-vcodec", "mjpeg", "-"])
            img = r.stdout
            arr = cv2.imdecode(np.frombuffer(img, np.uint8), cv2.IMREAD_COLOR)
            ih, iw = arr.shape[:2]
            l = O.lico_v(lc, t - 1, t + 1) or (0.5, 0.4, 0.25)
            # лицо — справа (x≈74% ширины), высота лица ≈ 30% обложки; слева место под заголовок.
            # Кадр увеличиваем ровно настолько, чтобы лицо можно было сдвинуть вправо и края не оголились.
            cx = min(max(l[0], 0.05), 0.95)
            need = max(0.74 * 1280 / cx, 0.26 * 1280 / (1 - cx))
            po_licu = 0.30 * 720 / max(l[2], 0.05) * iw / ih
            bw = int(min(max(1280, need, po_licu), 1280 * 2.6))
            bh = bw * ih / iw
            bx = int(min(0, max(1280 - bw, 1280 * 0.74 - cx * bw)))
            by = int(min(0, max(720 - bh, 720 * 0.42 - l[1] * bh)))
            html = (HTML.replace("__IMG__", base64.b64encode(img).decode()).replace("__BW__", str(bw))
                    .replace("__BX__", str(bx)).replace("__BY__", str(by)).replace("__TW__", "600")
                    .replace("__Z__", zag_html).replace("__P__", pod_html).replace("__AKC__", akc))
            pg.set_content(html)
            f = d / f"oblozhka_{k}.jpg"
            pg.screenshot(path=str(f), type="jpeg", quality=92)
            out.append(f)
        br.close()
    return out


# ---------- команды ----------

def cmd_tekst(a, root, tl, src, info) -> None:
    d = papka(root, src, a.out)
    words, _a16, engine = O.rasshifrovka(root, tl, src, a.whisper)
    f = d / "tekst.md"
    O.zapisat_tekst(f, src, words, engine, info["dur"], "Текст для YouTube-монтажа")
    O.say(f"• Текст по фразам: {f}")
    O.say(f"  дальше: прочитай его целиком, раздели на главы и запиши план в {d / 'plan.json'}")


def podgotovka(a, root, tl, src, info, plan):
    words, a16, engine = O.rasshifrovka(root, tl, src, a.whisper)
    keep, cuts = chistka(a, words, a16, info, plan)
    ft = O.frame_times(tl["ffprobe"], src)
    segs = O.kuski_po_kadram(keep, ft)
    return words, engine, keep, cuts, ft, segs


def cmd_glavy(a, root, tl, src, info) -> None:
    d = papka(root, src, a.out)
    plan = zagruzit_plan(d, a)
    words, engine, keep, cuts, ft, segs = podgotovka(a, root, tl, src, info, plan)
    dlina = sum(j - i + 1 for i, j in segs) / info["fps"]
    gl = glavy_v_itoge(plan, segs, ft, info["fps"], dlina)
    for w in zapisat_opisanie(d, plan, gl):
        O.say(f"  ⚠ {w}")
    O.say((d / "opisanie.txt").read_text(encoding="utf-8"))


def cmd_oblozhka(a, root, tl, src, info) -> None:
    d = papka(root, src, a.out)
    plan = zagruzit_plan(d, a)
    lc = O.lica(root, tl, src, info)
    for f in oblozhki(tl, src, info, lc, plan, d, a.kadr):
        O.say(f"• Обложка: {f}")


def cmd_montazh(a, root, tl, src, info) -> None:
    t_start = time.time()
    d = papka(root, src, a.out)
    plan = zagruzit_plan(d, a)
    words, engine, keep, cuts, ft, segs = podgotovka(a, root, tl, src, info, plan)
    lc = O.lica(root, tl, src, info)
    obshchee = O.lico_v(lc, 0, info["dur"])
    if a.k4 and info["h"] >= 2160:
        ow, oh = 3840, 2160
    else:
        oh = min(1080, info["h"] - info["h"] % 2)
        ow = int(oh * 16 / 9) // 2 * 2
    glavy_t = [O.t_sec(g["start"]) for g in plan.get("glavy", [])]
    akcenty = [(O.t_sec(x), O.t_sec(y)) for x, y in plan.get("krupno", [])]
    gr = gruppy_krupnost(segs, ft, info, lc, obshchee, words, glavy_t, akcenty, a.krupnost, ow / oh)
    segs_vse = [s for g in gr for s in g["segs"]]
    dlina_plan = sum(j - i + 1 for i, j in segs_vse) / info["fps"]
    gl = glavy_v_itoge(plan, segs_vse, ft, info["fps"], dlina_plan)
    out = d / f"{src.stem}_youtube.mp4"
    O.say(f"• План: {O.mmss(info['dur'])} → {O.mmss(dlina_plan)}, частей с разной крупностью: {len(gr)}, "
          f"глав: {len(gl)}. Собираю {ow}×{oh} (длинное 4K — это минуты, не секунды)…")
    dlina = O.sobrat(tl, src, info, ft, gr, ow, oh, out, a.bystro, ffmeta_glavy(gl, dlina_plan) if gl else None)
    warn = zapisat_opisanie(d, plan, gl)
    O.say("• Рисую обложки…")
    obl = []
    try:
        obl = oblozhki(tl, src, info, lc, plan, d, None)
    except Exception as e:  # обложка не должна ронять готовый монтаж
        warn.append(f"обложка не нарисовалась ({e}) — запусти «oblozhka» отдельно")
    lufs = O.SK.measure_lufs(tl["ffmpeg"], out)
    n = {r: sum(1 for c in cuts if c[2] == r) for r in ("pause", "filler", "dubl", "vyrez")}
    t_vyr = sum(c[1] - c[0] for c in cuts if c[2] == "vyrez")
    po_planam = {p: sum(sum(j - i + 1 for i, j in g["segs"]) for g in gr if g["plan"] == p) / info["fps"] for p in PLANY}
    lines = [f"# YouTube-монтаж: {src.name}", "",
             f"- Итог: `{out.name}` ({ow}×{oh}), главы вшиты в видео",
             f"- Было: **{O.mmss(info['dur'])}** → стало: **{O.mmss(dlina)}**",
             f"- Убрано: пауз {n['pause']}, «э-э» {n['filler']}, дублей {n['dubl']}"
             + (f", вырезано по просьбе кусков {n['vyrez']} (≈{t_vyr:.0f} с)" if n["vyrez"] else ""),
             f"- Смен крупности: **{len(gr) - 1}** (режим «{a.krupnost}»): "
             + ", ".join(f"{NAZV[p]} {O.mmss(v)}" for p, v in po_planam.items() if v),
             f"- Громкость: {lufs:.1f} LUFS (цель −14)" if lufs is not None else "- Громкость: −14 LUFS",
             f"- Расшифровка: {engine}; собрано за {int(time.time() - t_start)} с", "",
             "## Главы (уже в `opisanie.txt` — вставить в описание на YouTube)", ""]
    lines += [f"- {O.hms(t)} {nm}" for t, nm in gl]
    lines += ["", "## Обложки (выбери одну)", ""] + [f"- `{f.name}`" for f in obl]
    lines += ["", "## Где меняется крупность (первые 25)", "", "| В итоге | План |", "|---|---|"]
    tt = 0.0
    for g in gr[:25]:
        lines.append(f"| {O.mmss(tt)} | {NAZV[g['plan']]} |")
        tt += sum(j - i + 1 for i, j in g["segs"]) / info["fps"]
    if warn:
        lines += ["", "## Обрати внимание", ""] + [f"- ⚠ {w}" for w in warn]
    (d / "otchet.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    O.say("")
    O.say(f"Готово за {int(time.time() - t_start)} с: {O.mmss(info['dur'])} → {O.mmss(dlina)}, "
          f"смен крупности {len(gr) - 1}, глав {len(gl)}, обложек {len(obl)}")
    O.say(f"  видео: {out}")
    O.say(f"  описание с главами: {d / 'opisanie.txt'}")
    O.say(f"  отчёт: {d / 'otchet.md'}")


def main() -> None:
    ap = argparse.ArgumentParser(description="YouTube-монтажёр: склейка, крупность, главы, обложка.")
    ap.add_argument("komanda", choices=["tekst", "montazh", "glavy", "oblozhka"])
    ap.add_argument("video")
    ap.add_argument("--plan")
    ap.add_argument("--out")
    ap.add_argument("--krupnost", choices=list(CHASTOTA), default="normalno")
    ap.add_argument("--4k", dest="k4", action="store_true")
    ap.add_argument("--kadr", help="время кадра для обложки, например 12:30")
    ap.add_argument("--pauza", type=float, default=0.4)
    ap.add_argument("--zapas", type=float, default=0.12)
    ap.add_argument("--bez-dubley", action="store_true")
    ap.add_argument("--whisper", action="store_true")
    ap.add_argument("--bystro", action="store_true")
    a = ap.parse_args()
    root = O.find_root()
    tl = O.tools(root)
    src = Path(a.video).expanduser().resolve()
    if not src.exists():
        sys.exit(f"Нет файла: {src}")
    info = O.probe(tl["ffprobe"], src)
    O.say(f"• Исходник: {src.name}, {O.mmss(info['dur'])}, {info['w']}×{info['h']}")
    {"tekst": cmd_tekst, "montazh": cmd_montazh, "glavy": cmd_glavy, "oblozhka": cmd_oblozhka}[a.komanda](
        a, root, tl, src, info)


if __name__ == "__main__":
    main()
