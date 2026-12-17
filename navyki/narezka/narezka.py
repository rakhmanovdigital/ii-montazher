#!/usr/bin/env python3
"""Нарезчик: из длинной записи (эфир, подкаст, урок) — короткие вертикальные ролики 9:16.

Три шага (их делает Claude по навыку narezka):
  1) расшифровка, текст по фразам с таймкодами:
       <python> narezka.py tekst "Исходники/эфир.mp4"
     → «Готовые видео/эфир_rilsy/tekst.md». Claude читает текст ЦЕЛИКОМ и выбирает 5–10 мыслей.
  2) Claude пишет план «Готовые видео/эфир_rilsy/plan.json» (формат — в SKILL.md).
  3) нарезка:
       <python> narezka.py rezat "Исходники/эфир.mp4"                 все ролики по плану
       ... --tolko 3,5                                             только эти номера (после правок)
       ... --pauza 0.4 --zapas 0.12 --bez-dubley --bystro            как у склейщика
Помощник: где сказана фраза —  <python> narezka.py najti "Исходники/эфир.mp4" "сорок процентов"

Каждый ролик: края по словам (слово не обрезается), паузы / «э-э» / дубли вычищены склейщиком,
вертикаль 1080×1920 с рамкой по лицу (OpenCV), без дрожащего наезда — рамка статичная и меняется
только на склейке, громкость −14 LUFS. Рядом — spisok.md: ролик — о чём — крючок — длина.
Нужен склейщик (навык skleyka) в соседней папке. Mac, Windows, Linux.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import obshee as O  # noqa: E402

SLABOE_NACHALO = {"так", "ну", "вот", "и", "а", "значит", "короче", "типа", "в", "общем", "смотрите", "да",
                  "кстати", "то", "есть", "это", "самое", "окей", "ладно"}
DLINA_MIN, DLINA_MAX = 15, 90


def papka(root: Path, src: Path, out: str | None) -> Path:
    d = Path(out).expanduser().resolve() if out else root / "Готовые видео" / f"{src.stem}_rilsy"
    d.mkdir(parents=True, exist_ok=True)
    return d


def kusok_po_slovam(words: list[dict], a: float, b: float, pervyj: bool, srezat_nachalo: bool):
    """Отрезок → ровно по словам (середина слова внутри). В первом куске срезаем слабое начало («так, ну, вот»)."""
    ids = [i for i, w in enumerate(words) if a <= (w["s"] + w["e"]) / 2 <= b]
    if not ids:
        return None
    srezano = []
    if pervyj and srezat_nachalo:
        while len(ids) > 3:
            n = O.SK.norm(words[ids[0]]["t"])
            if n in SLABOE_NACHALO or O.SK.FILLER_RE.match(n or "x"):
                srezano.append(words[ids[0]]["t"])
                ids = ids[1:]
            else:
                break
    return words[ids[0]]["s"], words[ids[-1]]["e"], srezano


def ramka_9x16(info: dict, lico) -> tuple[int, int, int, int]:
    """Вертикальная рамка по лицу: полная высота, ширина 9/16; лицо по центру (у края — сдвиг к краю)."""
    W, H = info["w"], info["h"]
    if W * 16 >= H * 9:  # горизонталь или квадрат: режем по ширине
        h = H - H % 2
        w = int(h * 9 / 16) // 2 * 2
        cx = (lico[0] if lico else 0.5) * W
        x = int(min(max(cx - w / 2, 0), W - w)) // 2 * 2
        return x, 0, w, h
    w = W - W % 2  # уже вертикаль: режем по высоте, лицо в верхней трети
    h = int(w * 16 / 9) // 2 * 2
    cy = (lico[1] if lico else 0.4) * H
    y = int(min(max(cy - h * 0.38, 0), H - h)) // 2 * 2
    return 0, y, w, h


def gruppy_9x16(segs, ft, info, lc, obshchee) -> list[dict]:
    """Каждому куску — рамка по лицу; мелкие сдвиги (<6% кадра) не делаем, чтобы картинка не дёргалась."""
    gr = []
    for a, b in segs:
        l = O.lico_v(lc, float(ft[a]), float(ft[b])) or obshchee
        kr = ramka_9x16(info, l)
        # кусок раньше предыдущего (крючок переставлен) — всегда новая часть: часть читается по времени вперёд
        if gr and a > gr[-1]["segs"][-1][1] and abs(kr[0] - gr[-1]["krop"][0]) < 0.06 * info["w"] and abs(kr[1] - gr[-1]["krop"][1]) < 0.06 * info["h"]:
            gr[-1]["segs"].append((a, b))
        else:
            gr.append({"krop": kr, "segs": [(a, b)]})
    return gr


def cmd_tekst(a, root, tl, src, info) -> None:
    d = papka(root, src, a.out)
    words, _a16, engine = O.rasshifrovka(root, tl, src, a.whisper)
    f = d / "tekst.md"
    O.zapisat_tekst(f, src, words, engine, info["dur"], "Текст для нарезки")
    O.say(f"• Текст по фразам: {f}")
    O.say(f"  дальше: прочитай его целиком, выбери 5–10 мыслей и запиши план в {d / 'plan.json'}")


def cmd_najti(a, root, tl, src, info) -> None:
    words, _a16, _ = O.rasshifrovka(root, tl, src, a.whisper)
    res = O.najti(words, a.fraza)
    if not res:
        O.say("Не нашёл такую фразу (расшифровка могла записать слово иначе — попробуй 1–2 слова).")
    for s, e, ctx in res[:15]:
        O.say(f"[{O.mmss(s)}–{O.mmss(e)}] …{ctx}…")


def cmd_rezat(a, root, tl, src, info) -> None:
    d = papka(root, src, a.out)
    plan_f = Path(a.plan).expanduser().resolve() if a.plan else d / "plan.json"
    if not plan_f.exists():
        sys.exit(f"Нет плана {plan_f}. Сначала: narezka.py tekst, потом запиши plan.json.")
    plan = json.loads(plan_f.read_text(encoding="utf-8"))
    rilsy = plan.get("rilsy", [])
    for k, r in enumerate(rilsy, 1):
        r.setdefault("n", k)
    tolko = {int(x) for x in a.tolko.split(",")} if a.tolko else None

    words, a16, engine = O.rasshifrovka(root, tl, src, a.whisper)
    lc = O.lica(root, tl, src, info)
    obshchee = O.lico_v(lc, 0, info["dur"])
    ft = O.frame_times(tl["ffprobe"], src)
    ow, oh = (1080, 1920) if min(info["w"], info["h"]) >= 1080 else (720, 1280)
    gotovye = []
    for r in rilsy:
        if tolko and r["n"] not in tolko:
            continue
        t0 = time.time()
        segs, cuts, kept_words, srezano, dubli = [], [], [], [], []
        for k, (ka, kb) in enumerate(r["kuski"]):
            sn = kusok_po_slovam(words, O.t_sec(ka), O.t_sec(kb), k == 0, not r.get("ne_rezat_nachalo"))
            if not sn:
                O.say(f"  ⚠ ролик {r['n']}: в куске {ka}–{kb} нет слов — пропускаю кусок")
                continue
            s, e, sr = sn
            srezano += sr
            keep, c, lw = O.chistye_kuski(words, a16, max(s - 0.3, 0), min(e + 0.5, info["dur"]),
                                          r.get("pauza", a.pauza), a.zapas, not (a.bez_dubley or r.get("bez_dubley")))
            keep = [(max(x, s - a.zapas), min(y, e + 0.35)) for x, y in keep if y > s - a.zapas and x < e + 0.35]
            segs += O.kuski_po_kadram(keep, ft)
            cuts += c
            kept_words += [w for w in lw if w.get("why") is None and w.get("n") and s <= w["s"] <= e]
            dubli += [w["t"] for w in lw if w.get("why") == "dubl" and s <= w["s"] <= e]
        if not segs:
            O.say(f"  ⚠ ролик {r['n']}: нечего резать — проверь таймкоды в плане")
            continue
        out = d / f"{r['n']:02d}_{O.slug(r.get('nazvanie', ''))}.mp4"
        for old in d.glob(f"{r['n']:02d}_*.mp4"):
            old.unlink()
        O.say(f"• Ролик {r['n']}: {r.get('nazvanie', '')} — собираю…")
        gr = gruppy_9x16(segs, ft, info, lc, obshchee)
        dlina = O.sobrat(tl, src, info, ft, gr, ow, oh, out, a.bystro)
        # что звучит в первые 2 секунды — это и есть крючок
        zvuchit = [w["t"] for w in kept_words if O.v_itoge(w["s"], segs, ft, info["fps"]) < 2.0]
        n_p = sum(1 for c in cuts if c[2] == "pause")
        n_f = sum(1 for c in cuts if c[2] == "filler")
        n_d = sum(1 for c in cuts if c[2] == "dubl")
        gotovye.append({**r, "fajl": out.name, "dlina": dlina, "pervye_2s": " ".join(zvuchit),
                        "srezano": " ".join(srezano), "pauz": n_p, "parazitov": n_f, "dubley": n_d,
                        "smen_ramki": len(gr) - 1, "dubli": " ".join(dubli), "sek": int(time.time() - t0)})
        O.say(f"  готово: {out.name}, {O.mmss(dlina)} (за {int(time.time() - t0)} с)")

    # отчёт: все ролики (пересобранные + собранные раньше)
    old_rep = d / "spisok.json"
    prev = {x["n"]: x for x in json.loads(old_rep.read_text(encoding="utf-8"))} if old_rep.exists() else {}
    for g in gotovye:
        prev[g["n"]] = g
    valid = {r["n"] for r in rilsy}
    allr = [prev[n] for n in sorted(prev) if n in valid and (d / prev[n]["fajl"]).exists()]
    old_rep.write_text(json.dumps(allr, ensure_ascii=False, indent=1), encoding="utf-8")
    if plan_f.parent != d:
        (d / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    lines = [f"# Нарезка: {src.name}", "",
             f"Исходник {O.mmss(info['dur'])} → {len(allr)} вертикальных роликов 9:16 ({ow}×{oh}), "
             f"рамка по лицу, паузы и «э-э» вычищены, громкость −14 LUFS. Расшифровка: {engine}.", "",
             "| № | Ролик | О чём | Крючок (первые 2 с) | Длина |", "|---|---|---|---|---|"]
    for g in allr:
        lines.append(f"| {g['n']} | `{g['fajl']}` | {g.get('o_chem', '')} | «{g['pervye_2s']}» | {O.mmss(g['dlina'])} |")
    lines += ["", "## Подробно", ""]
    for g in allr:
        warn = []
        if g["dlina"] < DLINA_MIN:
            warn.append("короче 15 с — мысль может не раскрыться")
        if g["dlina"] > DLINA_MAX:
            warn.append("длиннее 90 с — для рилса много, предложи сократить")
        lines.append(f"- **{g['n']}. {g.get('nazvanie', '')}** — {O.mmss(g['dlina'])}; задуманный крючок: "
                     f"«{g.get('kryuchok', '')}»; убрано пауз {g['pauz']}, «э-э» {g['parazitov']}, дублей {g['dubley']}; "
                     f"смен рамки {g['smen_ramki']}"
                     + (f"; срезано слабое начало «{g['srezano']}»" if g["srezano"] else "")
                     + (f"; вырезан повтор «{g['dubli']}» (если это не повтор — в план \"bez_dubley\": true)"
                        if g.get("dubli") else "")
                     + (f". ⚠ {'; '.join(warn)}" if warn else ""))
    lines += ["", "Правки словами: «третий короче», «пятый начни с цифры», «первый убери» — Claude правит plan.json "
              "и пересобирает только эти ролики (--tolko)."]
    (d / "spisok.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    O.say("")
    O.say(f"Готово: {len(gotovye)} роликов собрано, всего в папке {len(allr)}.")
    O.say(f"  папка: {d}")
    O.say(f"  список: {d / 'spisok.md'}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Нарезчик: длинное видео → короткие вертикальные ролики.")
    ap.add_argument("komanda", choices=["tekst", "rezat", "najti"])
    ap.add_argument("video")
    ap.add_argument("fraza", nargs="?", default="")
    ap.add_argument("--plan")
    ap.add_argument("--out", help="папка для роликов (по умолчанию «Готовые видео/<имя>_rilsy»)")
    ap.add_argument("--tolko", help="номера роликов через запятую: пересобрать только их")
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
    {"tekst": cmd_tekst, "rezat": cmd_rezat, "najti": cmd_najti}[a.komanda](a, root, tl, src, info)


if __name__ == "__main__":
    main()
