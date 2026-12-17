#!/usr/bin/env python3
"""Разбор ролика-образца: достаёт кадры, по которым Claude видит стиль субтитров.

Запуск (это делает Claude по навыку subtitry):
    <python из .montazh/venv> obrazec.py "Референсы/ролик.mp4"
    <python из .montazh/venv> obrazec.py "https://www.instagram.com/reel/…"     скачает в «Референсы» (yt-dlp)
    ... --podryad 5.2          ещё полоса кадров подряд с этой секунды (смена слов и анимация)
    ... --kadr 5.2             один кадр крупно с линейкой (точная позиция и размер)
    ... --pipetka 5.2:540:1350 цвет в точке (x, y — в координатах 1080 по короткой стороне)

Кладёт в «Референсы/_razbor/<имя>/»:
    obzor.jpg      — 12 кадров по всему ролику с линейкой: y в долях 1920 (вертикаль) или % (горизонталь)
    podryad_*.jpg  — 12 кадров подряд (8 в секунду): сколько слов за раз, подсветка, как появляется
    kadr_*.jpg     — один кадр крупно с линейкой
Mac, Windows, Linux.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def find_root() -> Path:
    for s in [Path.cwd(), Path(__file__).resolve().parent]:
        for p in [s, *s.parents]:
            if (p / ".montazh" / "instrumenty.json").exists():
                return p
    return Path.cwd()


def tools(root: Path) -> dict:
    info = {}
    f = root / ".montazh" / "instrumenty.json"
    if f.exists():
        info = json.loads(f.read_text(encoding="utf-8"))
    ff = info.get("ffmpeg") or shutil.which("ffmpeg")
    fp = info.get("ffprobe") or shutil.which("ffprobe")
    if not ff or not Path(ff).exists():
        sys.exit("Не нашёл ffmpeg. Сначала поставь площадку монтажа (ii-montazher).")
    if not fp or not Path(fp).exists():
        cand = Path(ff).with_name("ffprobe" + (".exe" if os.name == "nt" else ""))
        fp = str(cand) if cand.exists() else None
    return {"ffmpeg": ff, "ffprobe": fp}


def run(cmd, **kw):
    return subprocess.run([str(c) for c in cmd], capture_output=True, **kw)


def say(msg: str) -> None:
    print(msg, flush=True)


def download(url: str, folder: Path) -> Path:
    import yt_dlp
    folder.mkdir(parents=True, exist_ok=True)
    say("• Скачиваю образец по ссылке…")
    opts = {"outtmpl": str(folder / "%(title).60B [%(id)s].%(ext)s"), "quiet": True, "no_warnings": True,
            "format": "bv*[height<=1920][ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b", "merge_output_format": "mp4",
            "restrictfilenames": False}
    with yt_dlp.YoutubeDL(opts) as y:
        info = y.extract_info(url, download=True)
        path = Path(y.prepare_filename(info))
    if not path.exists():
        cand = sorted(folder.glob(f"*[[]{info.get('id')}[]]*"), key=lambda p: p.stat().st_mtime)
        if not cand:
            sys.exit("Не скачалось. Закрытый аккаунт или нужна авторизация — попроси ученика скачать ролик "
                     "и положить файл в папку «Референсы».")
        path = cand[-1]
    return path


def probe(fp: str, src: Path) -> dict:
    r = run([fp, "-v", "error", "-show_streams", "-show_format", "-of", "json", src])
    d = json.loads(r.stdout.decode("utf-8", "ignore"))
    v = next((s for s in d["streams"] if s["codec_type"] == "video"), None)
    if v is None:
        sys.exit("В файле нет видео.")
    w, h = int(v["width"]), int(v["height"])
    for sd in v.get("side_data_list", []) or []:
        if abs(int(float(sd.get("rotation", 0)))) in (90, 270):
            w, h = h, w
    return {"dur": float(d["format"]["duration"]), "w": w, "h": h}


def grab(ff: str, src: Path, t: float, w: int, h: int, out: Path) -> bool:
    run([ff, "-y", "-v", "error", "-ss", f"{max(0.0, t):.3f}", "-i", src, "-frames:v", 1,
         "-vf", f"scale={w}:{h}", out])
    return out.exists()


def ruler(im, vertical: bool):
    """Линейка поверх кадра: вертикаль — метки y в координатах 1920 (300 и 1550 — граница безопасной зоны)."""
    from PIL import ImageDraw
    d = ImageDraw.Draw(im, "RGBA")
    W, H = im.size
    if vertical:
        for y in range(0, 1921, 100):
            yy = round(H * y / 1920)
            strong = y in (300, 1550)
            d.line([(0, yy), (W if strong else 18, yy)], fill=(255, 40, 40, 200) if strong else (0, 255, 255, 220),
                   width=2 if strong else 1)
            if y % 200 == 0 or strong:
                d.text((20, yy - 6), str(y), fill=(255, 255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0, 255))
    else:
        for p in range(0, 101, 10):
            yy = round(H * p / 100)
            d.line([(0, yy), (18, yy)], fill=(0, 255, 255, 220), width=1)
            d.text((20, yy - 6), f"{p}%", fill=(255, 255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0, 255))
    for p in (25, 50, 75):
        xx = round(W * p / 100)
        d.line([(xx, 0), (xx, 12)], fill=(0, 255, 255, 220), width=1)
    return im


def sheet(images, cols: int, gap: int = 6, title: str = ""):
    from PIL import Image, ImageDraw
    w, h = images[0].size
    rows = (len(images) + cols - 1) // cols
    s = Image.new("RGB", (cols * w + (cols + 1) * gap, rows * h + (rows + 1) * gap + 26), (20, 20, 20))
    ImageDraw.Draw(s).text((8, 7), title, fill=(255, 255, 255))
    for i, im in enumerate(images):
        s.paste(im, (gap + (i % cols) * (w + gap), 26 + gap + (i // cols) * (h + gap)))
    return s


def label(im, text: str):
    from PIL import ImageDraw
    d = ImageDraw.Draw(im)
    d.rectangle([im.size[0] - 64, 0, im.size[0], 18], fill=(0, 0, 0))
    d.text((im.size[0] - 60, 4), text, fill=(255, 255, 0))
    return im


def strip(ff, src, info, t0, folder, tmp, vertical) -> Path:
    from PIL import Image
    tw = 300 if vertical else 480
    th = round(tw * info["h"] / info["w"])
    ims = []
    for i in range(12):
        t = t0 + i / 8
        if t >= info["dur"]:
            break
        p = tmp / f"p{i}.png"
        if grab(ff, src, t, tw, th, p):
            ims.append(label(ruler(Image.open(p).convert("RGB"), vertical), f"{t:.2f}s"))
    out = folder / f"podryad_{t0:.1f}.jpg"
    if ims:
        sheet(ims, 6 if vertical else 4, title=f"podryad from {t0:.1f}s, 8 fps").save(out, quality=88)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description="Разбор ролика-образца для стиля субтитров.")
    ap.add_argument("video", help="файл или ссылка")
    ap.add_argument("--podryad", type=float, action="append", help="полоса кадров подряд с этой секунды")
    ap.add_argument("--kadr", type=float, action="append", help="один кадр крупно")
    ap.add_argument("--pipetka", action="append", help="t:x:y — цвет в точке")
    a = ap.parse_args()

    root = find_root()
    tl = tools(root)
    if re.match(r"^https?://", a.video):
        src = download(a.video, root / "Референсы")
    else:
        src = Path(a.video).expanduser().resolve()
    if not src.exists():
        sys.exit(f"Нет файла: {src}")
    info = probe(tl["ffprobe"], src)
    vertical = info["h"] > info["w"]
    folder = root / "Референсы" / "_razbor" / re.sub(r"[^\w\-]+", "_", src.stem)[:60]
    folder.mkdir(parents=True, exist_ok=True)
    from PIL import Image
    made = []
    with tempfile.TemporaryDirectory(prefix="obrazec_") as td:
        tmp = Path(td)
        if a.pipetka:
            k = 1080 / min(info["w"], info["h"])
            vw, vh = round(info["w"] * k), round(info["h"] * k)
            for p in a.pipetka:
                t, x, y = (float(v) for v in p.split(":"))
                f = tmp / "pip.png"
                grab(tl["ffmpeg"], src, t, vw, vh, f)
                im = Image.open(f).convert("RGB")
                px = [im.getpixel((min(vw - 1, max(0, int(x) + dx)), min(vh - 1, max(0, int(y) + dy))))
                      for dx in (-2, 0, 2) for dy in (-2, 0, 2)]
                c = tuple(sorted(v[i] for v in px)[4] for i in range(3))
                say(f"Цвет на {t:.2f} с в точке ({int(x)}, {int(y)}): #{c[0]:02X}{c[1]:02X}{c[2]:02X}")
            return
        if a.kadr:
            for t in a.kadr:
                k = 1080 / min(info["w"], info["h"])
                vw, vh = round(info["w"] * k), round(info["h"] * k)
                f = tmp / "k.png"
                grab(tl["ffmpeg"], src, t, vw, vh, f)
                out = folder / f"kadr_{t:.1f}.jpg"
                label(ruler(Image.open(f).convert("RGB"), vertical), f"{t:.2f}s").save(out, quality=90)
                made.append(out)
        if not a.kadr and not a.podryad:
            tw = 300 if vertical else 480
            th = round(tw * info["h"] / info["w"])
            ims = []
            for i in range(12):
                t = info["dur"] * (i + 0.5) / 12
                f = tmp / f"o{i}.png"
                if grab(tl["ffmpeg"], src, t, tw, th, f):
                    ims.append(label(ruler(Image.open(f).convert("RGB"), vertical), f"{t:.1f}s"))
            out = folder / "obzor.jpg"
            sheet(ims, 6 if vertical else 4, title="obzor").save(out, quality=88)
            made.append(out)
            for t0 in (info["dur"] * 0.3, info["dur"] * 0.6):
                made.append(strip(tl["ffmpeg"], src, info, round(t0, 1), folder, tmp, vertical))
        for t0 in a.podryad or []:
            made.append(strip(tl["ffmpeg"], src, info, t0, folder, tmp, vertical))
    say(f"Образец: {src.name}, {info['dur']:.1f} с, {info['w']}×{info['h']} "
        f"({'вертикальный' if vertical else 'горизонтальный'})")
    say("Кадры для разбора стиля:")
    for m in made:
        say(f"  {m}")


if __name__ == "__main__":
    main()
