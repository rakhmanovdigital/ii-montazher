#!/usr/bin/env python3
"""Моушн-графика поверх видео: счётчики, плашки, заголовки, списки, иконки, стрелки, перебивки, субтитры.

Как работает (это делает Claude по навыку moushn):
    python moushn.py slova "Исходники/видео.mp4" [--kuski "0-22.5,61-70"] [--format vertikal]
        → расшифровка с временем слов, где лицо, свободные зоны; заготовка плана .montazh/rabota/<имя>/plan.json
    python moushn.py proba  <plan.json> --t 2,6.5,11     → кадры-пробы поверх видео (посмотреть глазами)
    python moushn.py proverka <plan.json>                → мини-ОТК: текст в кадре, не у края, не на лице, не налезает
    python moushn.py sobrat <plan.json> [--bystro]       → проверка + сборка в «Готовые видео/<имя>_moushn.mp4» + отчёт

Графику рисует браузер (Playwright, кадр за кадром, страница moushn.js), ffmpeg кладёт её поверх видео.
Mac, Windows, Linux. Python и ffmpeg — из площадки (.montazh/instrumenty.json).
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
FPS = 30
SR = 48000

# ---------- где что лежит ----------

def find_root() -> Path:
    for s in [Path.cwd(), HERE]:
        for p in [s, *s.parents]:
            if (p / ".montazh" / "instrumenty.json").exists():
                return p
    return Path.cwd()


ROOT = find_root()


def tools() -> dict:
    info = {}
    f = ROOT / ".montazh" / "instrumenty.json"
    if f.exists():
        info = json.loads(f.read_text(encoding="utf-8"))
    ff = info.get("ffmpeg") or shutil.which("ffmpeg")
    fp = info.get("ffprobe") or shutil.which("ffprobe")
    if not ff or not Path(ff).exists():
        sys.exit("Не нашёл ffmpeg. Сначала поставь площадку монтажа (ii-montazher).")
    if not fp or not Path(fp).exists():
        cand = Path(ff).with_name("ffprobe" + (".exe" if os.name == "nt" else ""))
        fp = str(cand) if cand.exists() else None
    if not fp:
        sys.exit("Не нашёл ffprobe рядом с ffmpeg.")
    return {"ffmpeg": ff, "ffprobe": fp, "modeli": info.get("modeli_whisper") or str(ROOT / ".montazh" / "modeli")}


def read_env_key(name: str) -> str | None:
    if os.environ.get(name):
        return os.environ[name].strip()
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if line.startswith("export "):
                line = line[7:].strip()
            if line.startswith(name + "="):
                return line.split("=", 1)[1].strip().strip('"').strip("'") or None
    return None


def run(cmd, **kw):
    return subprocess.run([str(c) for c in cmd], capture_output=True, **kw)


def say(msg: str = "") -> None:
    print(msg, flush=True)


def mmss(t: float) -> str:
    return f"{int(t // 60)}:{t % 60:04.1f}"


# ---------- исходник ----------

def probe(src: Path, video: bool = True) -> dict:
    r = run([TL["ffprobe"], "-v", "error", "-show_streams", "-show_format", "-of", "json", src])
    d = json.loads(r.stdout.decode("utf-8", "ignore") or "{}")
    v = next((s for s in d.get("streams", []) if s["codec_type"] == "video"), None)
    a = next((s for s in d.get("streams", []) if s["codec_type"] == "audio"), None)
    if v is None:
        if not video:
            return {"dur": float(d.get("format", {}).get("duration", 0)), "w": 0, "h": 0, "audio": a is not None, "trc": "", "hdr": False}
        sys.exit(f"В файле {src.name} нет видео.")
    w, h = int(v["width"]), int(v["height"])
    rot = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = int(sd["rotation"])
    if "rotate" in v.get("tags", {}):
        rot = int(v["tags"]["rotate"])
    if abs(rot) % 180 == 90:  # телефон снимал вертикально: ffmpeg повернёт сам, размеры меняем местами
        w, h = h, w
    return {"dur": float(d["format"]["duration"]), "w": w, "h": h, "audio": a is not None,
            "trc": v.get("color_transfer", ""), "hdr": v.get("color_transfer", "") in ("arib-std-b67", "smpte2084")}


def load_audio16(src: Path, a: float | None = None, b: float | None = None) -> np.ndarray:
    cmd = [TL["ffmpeg"], "-v", "error"]
    if a is not None:
        cmd += ["-ss", f"{a:.3f}", "-to", f"{b:.3f}"]
    cmd += ["-i", src, "-vn", "-map", "0:a:0", "-ac", 1, "-ar", 16000, "-f", "f32le", "-"]
    r = run(cmd)
    if r.returncode != 0:
        sys.exit("ffmpeg не смог прочитать звук:\n" + r.stderr.decode("utf-8", "ignore")[-600:])
    return np.frombuffer(r.stdout, np.float32)


# ---------- расшифровка (как у склейщика: Deepgram, если есть ключ, иначе Whisper на компьютере) ----------

def asr_deepgram(key: str, a16: np.ndarray) -> list[dict]:
    pcm = (np.clip(a16, -1, 1) * 32767).astype("<i2").tobytes()
    url = ("https://api.deepgram.com/v1/listen?model=nova-3&language=ru&punctuate=true"
           "&smart_format=true&encoding=linear16&sample_rate=16000&channels=1")
    req = urllib.request.Request(url, data=pcm, method="POST",
                                 headers={"Authorization": f"Token {key}", "Content-Type": "audio/raw"})
    with urllib.request.urlopen(req, timeout=600) as resp:
        d = json.loads(resp.read().decode("utf-8"))
    words = d["results"]["channels"][0]["alternatives"][0].get("words", [])
    return [{"w": w.get("punctuated_word") or w["word"], "s": round(float(w["start"]), 3), "e": round(float(w["end"]), 3)} for w in words]


def asr_whisper(a16: np.ndarray) -> list[dict]:
    os.environ.setdefault("HF_HOME", TL["modeli"])
    from faster_whisper import WhisperModel
    say("• Расшифровываю речь на компьютере (faster-whisper small)…")
    variants = [("cpu", "int8")]
    if sys.platform == "darwin":
        variants.insert(0, ("mps", "float16"))  # Mac на Apple Silicon: видеоядро, в 2+ раза быстрее
    for k, (dev, ct) in enumerate(variants):
        try:
            model = WhisperModel("small", device=dev, compute_type=ct)
            segs, _ = model.transcribe(a16, language="ru", word_timestamps=True, condition_on_previous_text=False,
                                       initial_prompt="Привет! Сегодня расскажу, как это работает. Смотрите.")
            out = []
            for s in segs:
                for w in s.words or []:
                    if w.word.strip():
                        out.append({"w": w.word.strip(), "s": round(float(w.start), 3), "e": round(float(w.end), 3)})
            return out
        except Exception as e:  # noqa: BLE001
            if k == len(variants) - 1:
                raise
            say(f"  ({dev} не сработал: {e})")
    return []


def asr(a16: np.ndarray, whisper: bool) -> tuple[list[dict], str]:
    key = None if whisper else read_env_key("DEEPGRAM_API_KEY")
    if key:
        try:
            say("• Расшифровываю через Deepgram (nova-3)…")
            return asr_deepgram(key, a16), "Deepgram nova-3"
        except Exception as e:  # noqa: BLE001
            say(f"  Deepgram не ответил ({e}) — расшифрую бесплатно на компьютере.")
    return asr_whisper(a16), "faster-whisper small (на компьютере)"


def transcribe(src: Path, work: Path, whisper: bool = False, kuski=None) -> tuple[list[dict], str]:
    """Слова со временем (секунды исходника). Расшифровываем только нужные куски; всё сохраняется рядом с работой —
    второй раз не тратим ни время, ни деньги. Если весь файл уже расшифрован — берём оттуда."""
    size = src.stat().st_size
    full = work / f"slova-{src.stem}.json"
    if full.exists():
        d = json.loads(full.read_text(encoding="utf-8"))
        if d.get("razmer") == size:
            return d["slova"], d["dvizhok"]
    dur = probe(src, video=False)["dur"]
    if not kuski or (len(kuski) == 1 and kuski[0][0] < 0.5 and kuski[0][1] > dur - 0.5):
        words, eng = asr(load_audio16(src), whisper)
        work.mkdir(parents=True, exist_ok=True)
        full.write_text(json.dumps({"razmer": size, "dvizhok": eng, "slova": words}, ensure_ascii=False), encoding="utf-8")
        return words, eng
    out, eng = [], ""
    for a, b in kuski:
        a0, b0 = max(0.0, a - 0.3), min(dur, b + 0.3)
        f = work / f"slova-{src.stem}-{a0:.1f}-{b0:.1f}.json"
        # этот кусок уже расшифрован в составе другого — берём оттуда (быстрее и слова те же)
        for g in sorted(work.glob(f"slova-{src.stem}-*-*.json")):
            m = re.match(r".*-(\d+\.\d)-(\d+\.\d)$", g.stem)
            if m and float(m.group(1)) <= a0 + 0.05 and float(m.group(2)) >= b0 - 0.05:
                d = json.loads(g.read_text(encoding="utf-8"))
                if d.get("razmer") == size:
                    f = g
                    break
        if f.exists() and json.loads(f.read_text(encoding="utf-8")).get("razmer") == size:
            d = json.loads(f.read_text(encoding="utf-8"))
            ws, eng = [w for w in d["slova"] if a0 <= (w["s"] + w["e"]) / 2 < b0], d["dvizhok"]
        else:
            ws, eng = asr(load_audio16(src, a0, b0), whisper)
            ws = [{"w": w["w"], "s": round(w["s"] + a0, 3), "e": round(w["e"] + a0, 3)} for w in ws]
            work.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps({"razmer": size, "dvizhok": eng, "slova": ws}, ensure_ascii=False), encoding="utf-8")
        out += ws
    return out, eng


# ---------- куски (собрать ролик из лучших мест длинной записи) ----------

def parse_kuski(s, dur: float) -> list[list[float]]:
    if not s:
        return [[0.0, dur]]
    if isinstance(s, list):
        out = [[float(a), float(b)] for a, b in s]
    else:
        out = []
        for part in str(s).split(","):
            a, b = part.strip().split("-")
            out.append([float(a), float(b)])
    return [[max(0.0, a), min(dur, b)] for a, b in out if b > a]


def fix_words(words: list[dict], fixes: dict | None) -> list[dict]:
    """Исправить слова, которые расшифровка услышала неверно («клод» → «Claude»): по слову без знаков и регистра."""
    if not fixes:
        return words
    fx = {norm(k): v for k, v in fixes.items()}
    out = []
    for w in words:
        v = fx.get(norm(w["w"]))
        if v is None:
            out.append(w)
        else:
            tail = re.search(r"[.,!?:;…]+$", w["w"])
            out.append({**w, "w": v + (tail.group(0) if tail and not re.search(r"[.,!?:;…]$", v) else "")})
    return out


def map_words(words: list[dict], kuski: list[list[float]]) -> list[dict]:
    """Слова исходника → время готового ролика (куски встают друг за другом)."""
    out, off = [], 0.0
    for a, b in kuski:
        for w in words:
            mid = (w["s"] + w["e"]) / 2
            if a <= mid < b:
                out.append({"w": w["w"], "s": round(max(w["s"], a) - a + off, 3), "e": round(min(w["e"], b) - a + off, 3)})
        off += b - a
    return out


def src_time(t: float, kuski) -> float:
    off = 0.0
    for a, b in kuski:
        if t < off + (b - a):
            return a + (t - off)
        off += b - a
    return kuski[-1][1] - 0.05


# ---------- лицо и кадр ----------

def frame_bgr(src: Path, t: float, width: int = 960):
    import cv2
    r = run([TL["ffmpeg"], "-v", "error", "-ss", f"{t:.3f}", "-i", src, "-frames:v", 1, "-vf", f"scale={width}:-2",
             "-f", "image2pipe", "-vcodec", "png", "-"])
    if r.returncode != 0 or not r.stdout:
        return None
    return cv2.imdecode(np.frombuffer(r.stdout, np.uint8), cv2.IMREAD_COLOR)


def find_face(src: Path, info: dict, kuski) -> dict | None:
    """Где голова человека (в пикселях исходника). Берём 10 кадров по ролику, лицо — OpenCV."""
    import cv2
    casc = cv2.CascadeClassifier(os.path.join(cv2.data.haarcascades, "haarcascade_frontalface_default.xml"))
    total = sum(b - a for a, b in kuski)
    boxes = []
    for i in range(10):
        t = src_time(total * (i + 0.5) / 10, kuski)
        img = frame_bgr(src, t)
        if img is None:
            continue
        k = info["w"] / img.shape[1]
        g = cv2.equalizeHist(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))
        f = casc.detectMultiScale(g, 1.1, 6, minSize=(img.shape[0] // 12, img.shape[0] // 12))
        if len(f):
            x, y, w, h = max(f, key=lambda r: r[2] * r[3])
            boxes.append([x * k, y * k, w * k, h * k])
    if len(boxes) < 3:
        return None
    b = np.array(boxes)
    cx, cy = np.median(b[:, 0] + b[:, 2] / 2), np.median(b[:, 1] + b[:, 3] / 2)
    fw, fh = np.percentile(b[:, 2], 80), np.percentile(b[:, 3], 80)
    spread_x = np.percentile(np.abs(b[:, 0] + b[:, 2] / 2 - cx), 80)
    spread_y = np.percentile(np.abs(b[:, 1] + b[:, 3] / 2 - cy), 80)
    # голова целиком: волосы сверху, подбородок снизу, запас на движение
    w = fw * 1.25 + 2 * spread_x
    top = cy - fh * 0.5 - fh * 0.38 - spread_y
    bot = cy + fh * 0.5 + fh * 0.12 + spread_y
    return {"cx": float(cx), "cy": float(cy), "x": float(cx - w / 2), "y": float(top), "w": float(w), "h": float(bot - top)}


def layout(info: dict, fmt: str, face: dict | None) -> dict:
    """Кадр готового ролика, как вырезаем исходник и где можно ставить графику."""
    sw, sh = info["w"], info["h"]
    if fmt == "kak_est":
        fmt = "vertikal" if sh > sw else "gorizont"
    W, H = (1080, 1920) if fmt == "vertikal" else (1920, 1080)
    ar = W / H
    if sw / sh > ar:  # исходник шире — режем по бокам, держим лицо в центре
        cw, ch = int(round(sh * ar / 2) * 2), sh
        cx = (face["cx"] if face else sw / 2) - cw / 2
        cx, cy = int(max(0, min(sw - cw, cx)) // 2 * 2), 0
    else:  # исходник уже/выше — режем сверху и снизу, голова в верхней трети
        cw, ch = sw, int(round(sw / ar / 2) * 2)
        cy = (face["cy"] if face else sh / 2) - ch * 0.4
        cx, cy = 0, int(max(0, min(sh - ch, cy)) // 2 * 2)
    k = W / cw
    lico = None
    if face:
        x0, y0 = (face["x"] - cx) * k, (face["y"] - cy) * k
        x1, y1 = x0 + face["w"] * k, y0 + face["h"] * k
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
        lico = {"x": round(x0), "y": round(y0), "w": round(x1 - x0), "h": round(y1 - y0)}
    zony = {}
    if fmt == "vertikal":
        bez = {"x0": 40, "x1": 1040, "y0": 330, "y1": 1550, "knopki": {"x": 940, "y0": 1000, "y1": 1750}}
        sub = {"x": 140, "y": 1405, "w": 800, "h": 120, "fs": 54, "znakov": 22}
        top = lico["y"] - 30 if lico else 760
        bot = lico["y"] + lico["h"] + 30 if lico else 1000
        if top - 340 >= 90:  # узкая полоса над головой — под заголовок в одну строку
            zony["verh"] = {"x": 80, "y": 340, "w": 920, "h": top - 340}
        if 1385 - bot >= 150:
            zony["niz"] = {"x": 80, "y": bot, "w": 840, "h": 1385 - bot}
        zony["pod"] = {"x": 80, "y": 1395, "w": 840, "h": 150}
        zony["centr"] = {"x": 80, "y": 380, "w": 920, "h": 600}
        zony["centr_niz"] = {"x": 80, "y": 1000, "w": 840, "h": 385}
        kd = {"x": 70, "y": 905, "w": 480, "h": 480}
        zk = {"centr_k": {"x": 80, "y": 380, "w": 920, "h": 500}, "centr_niz_k": {"x": 590, "y": 905, "w": 330, "h": 480}}
    else:
        bez = {"x0": 96, "x1": 1824, "y0": 54, "y1": 1026, "knopki": None}
        sub = {"x": 260, "y": 915, "w": 1400, "h": 100, "fs": 50, "znakov": 34}
        if lico:
            left, right = lico["x"] - 40 - 110, 1810 - (lico["x"] + lico["w"] + 40)
            if max(left, right) >= 460:
                x = 110 if left >= right else lico["x"] + lico["w"] + 40
                wz = max(left, right)
                zony["verh"] = {"x": x, "y": 90, "w": wz, "h": 380}
                zony["niz"] = {"x": x, "y": 490, "w": wz, "h": 390}
            else:
                if lico["y"] - 30 - 70 >= 150:
                    zony["verh"] = {"x": 110, "y": 70, "w": 1700, "h": lico["y"] - 100}
                if 890 - (lico["y"] + lico["h"] + 30) >= 150:
                    zony["niz"] = {"x": 110, "y": lico["y"] + lico["h"] + 30, "w": 1700, "h": 890 - lico["y"] - lico["h"] - 30}
        else:
            zony["verh"] = {"x": 110, "y": 70, "w": 1700, "h": 380}
            zony["niz"] = {"x": 110, "y": 480, "w": 1700, "h": 400}
        zony["centr"] = {"x": 160, "y": 110, "w": 1600, "h": 770}
        zony["pod"] = {"x": 160, "y": 900, "w": 1600, "h": 120}
        kd = {"x": 1300, "y": 380, "w": 500, "h": 500}
        zk = {"centr_k": {"x": 140, "y": 110, "w": 1110, "h": 770}}
    # карточка: на перебивке человек уезжает в квадрат с головой, графика встаёт рядом (лицо не закрываем)
    karta = None
    if lico:
        side = min(W, H, max(lico["w"], lico["h"]) * 1.25)
        hx, hy = lico["x"] + lico["w"] / 2, lico["y"] + lico["h"] / 2
        sx, sy = max(0, min(W - side, hx - side / 2)), max(0, min(H - side, hy - side / 2 + side * 0.04))
        sx, sy, side = int(sx) // 2 * 2, int(sy) // 2 * 2, int(side) // 2 * 2
        kk = kd["w"] / side
        karta = {"src": [sx, sy, side, side], "dst": [kd["x"], kd["y"], kd["w"], kd["h"]],
                 "lico": {"x": round(kd["x"] + (lico["x"] - sx) * kk), "y": round(kd["y"] + (lico["y"] - sy) * kk),
                          "w": round(lico["w"] * kk), "h": round(lico["h"] * kk)}}
        zony.update(zk)
    return {"format": fmt, "W": W, "H": H, "crop": [cw, ch, cx, cy], "lico": lico, "zony": zony, "bezopasno": bez, "sub": sub, "karta": karta}


# ---------- стиль ----------

STIL_ZAGOTOVKI = {
    "temnyy": {"akcent": "#FFD60A", "akcent_tekst": "#111111", "tekst": "#FFFFFF", "plashka": "rgba(16,17,20,.92)", "plashka_tekst": "#FFFFFF",
               "fon": "radial-gradient(120% 90% at 50% 40%, #23252B 0%, #0E0F12 75%)", "setka": "rgba(255,255,255,.06)",
               "sub_fon": "rgba(10,11,14,.82)", "sub_tekst": "#FFFFFF"},
    "svetlyy": {"akcent": "#FF5A1F", "akcent_tekst": "#FFFFFF", "tekst": "#FFFFFF", "plashka": "#FFFFFF", "plashka_tekst": "#111111",
                "fon": "radial-gradient(120% 90% at 50% 40%, #FFFFFF 0%, #ECEAE4 80%)", "setka": "rgba(0,0,0,.05)",
                "sub_fon": "#FFFFFF", "sub_tekst": "#111111"},
    "neon": {"akcent": "#B8FF3C", "akcent_tekst": "#111111", "tekst": "#FFFFFF", "plashka": "rgba(20,10,40,.9)", "plashka_tekst": "#FFFFFF",
             "fon": "radial-gradient(120% 90% at 50% 40%, #2A1460 0%, #0B0618 75%)", "setka": "rgba(184,255,60,.08)",
             "sub_fon": "rgba(11,6,24,.85)", "sub_tekst": "#FFFFFF"},
}
STIL_BAZA = {"shrift": '"Montserrat","Inter","SF Pro Display","Segoe UI","Roboto","Helvetica Neue",Arial,sans-serif', "ves": 800}


def stil_for(plan: dict) -> dict:
    """Стиль: заготовка → стиль ученика (Референсы/stil-moushn.json, монтажёр его помнит) → правки в плане."""
    s = dict(STIL_BAZA)
    moy = {}
    f = ROOT / "Референсы" / "stil-moushn.json"
    if f.exists():
        try:
            moy = json.loads(f.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            say("  (Референсы/stil-moushn.json не читается — беру стиль по умолчанию)")
    p = dict(plan.get("stil") or {})
    zag = p.get("zagotovka") or moy.get("zagotovka") or "temnyy"
    s.update(STIL_ZAGOTOVKI.get(zag, STIL_ZAGOTOVKI["temnyy"]))
    s.update({k: v for k, v in moy.items() if k != "zagotovka"})
    s.update({k: v for k, v in p.items() if k != "zagotovka"})
    if s.get("shrift_fayl"):
        ff = Path(s["shrift_fayl"])
        if not ff.is_absolute():
            ff = ROOT / ff
        if ff.exists():
            s["shrift_url"] = ff.resolve().as_uri()
        else:
            say(f"  (шрифт {ff} не найден — беру обычный)")
    if s.get("shrift") and not any(c in s["shrift"] for c in ',"'):
        s["shrift"] = f'"{s["shrift"]}",' + STIL_BAZA["shrift"]
    return s


# ---------- план: время каждого элемента ----------

DLIT = {"zagolovok": 2.6, "plashka": 2.6, "schetchik": 2.4, "spisok": 3.0, "ikonka": 1.8, "strelka": 1.6, "perebivka": 3.0}


def norm(w: str) -> str:
    return re.sub(r"[^\w]", "", w.lower().replace("ё", "е"))


def find_word(words, phrase: str, n: int = 1, after: float = -1.0):
    """Секунда, когда звучит фраза (слова совпадают по началу: «ссылк» найдёт «ссылку»)."""
    toks = [norm(x) for x in str(phrase).split() if norm(x)]
    if not toks:
        return None
    c = 0
    for i, w in enumerate(words):
        if w["s"] < after:
            continue
        ok = all(i + j < len(words) and norm(words[i + j]["w"]).startswith(tk[: max(3, len(tk) - 2)] if len(tk) > 4 else tk)
                 for j, tk in enumerate(toks))
        if ok:
            c += 1
            if c == n:
                return words[i], words[i + len(toks) - 1]
    return None


def resolve_plan(plan: dict, words: list[dict], dur: float, lay: dict, spans=None) -> tuple[list[dict], list[str]]:
    errs, out = [], []
    for k, e0 in enumerate(plan.get("elementy", [])):
        e = copy.deepcopy(e0)
        e["id"] = e.get("id") or f"{e.get('tip', 'el')}{k + 1}"
        tip = e.get("tip")
        if tip not in DLIT:
            errs.append(f"{e['id']}: неизвестный тип «{tip}» (есть: {', '.join(DLIT)})")
            continue
        if "pri" in e and "s" not in e:
            f = find_word(words, e["pri"], int(e.get("n", 1)))
            if not f:
                errs.append(f"{e['id']}: не нашёл в речи слово «{e['pri']}» — посмотри slova.txt и поправь")
                continue
            e["s"] = max(0.0, f[0]["s"] - 0.12)  # картинка чуть раньше голоса
        if "s" not in e:
            errs.append(f"{e['id']}: нет времени — укажи \"s\" (секунда) или \"pri\" (слово)")
            continue
        e["s"] = float(e["s"])
        if "do" in e and isinstance(e["do"], str) and tip != "schetchik":
            f = find_word(words, e["do"], 1, after=e["s"])
            e["e"] = f[1]["e"] + 0.4 if f else e["s"] + DLIT[tip]
        if tip == "spisok":
            pp = e.get("pri_punkty") or []
            vr = []
            for i, _ in enumerate(e.get("punkty", [])):
                t = None
                if i < len(pp) and pp[i]:
                    f = find_word(words, pp[i], 1, after=(vr[-1] if vr else e["s"]) - 0.2)
                    if f:
                        t = f[0]["s"] - 0.12
                    else:
                        errs.append(f"{e['id']}: пункт {i + 1} — не нашёл слово «{pp[i]}»")
                vr.append(t if t is not None else (vr[-1] + 0.45 if vr else e["s"] + 0.2))
            e["vremya"] = [round(x, 3) for x in vr]
            if "e" not in e and "dlit" not in e:
                e["e"] = (vr[-1] if vr else e["s"]) + 1.6
        if "e" not in e:
            e["e"] = e["s"] + float(e.get("dlit", DLIT[tip]))
        e["e"] = min(float(e["e"]), dur - 0.35)
        if e["e"] - e["s"] < 0.6:
            errs.append(f"{e['id']}: слишком короткий ({e['e'] - e['s']:.1f} с) — нужно хотя бы 0,6 с, иначе не прочитать")
        if tip == "schetchik":
            e["do"] = float(e.get("do", 100))
            e["ot"] = float(e.get("ot", 0))
        out.append(e)
    # зона: внутри перебивки — центр, иначе по типу
    pbs = [e for e in out if e["tip"] == "perebivka"]
    for p in pbs:
        p["karta"] = bool(lay.get("karta")) and p.get("karta", True) is not False
    for e in out:
        if e["tip"] in ("perebivka", "strelka"):
            continue
        z = e.get("zona")
        if not z:
            inside = any(p["s"] - 0.05 <= e["s"] < p["e"] for p in pbs)
            z = "centr" if inside else ("verh" if e["tip"] in ("zagolovok", "ikonka") else "niz")
            if z == "verh" and "verh" not in lay["zony"] and e["tip"] == "zagolovok":
                z = "pod"  # над головой места нет — крючок в полосу субтитров (они на это время прячутся)
            # рядом с персонажем: зона без его полосы, чтобы он не закрывал текст
            if spans and any(a < e["e"] + 0.3 and e["s"] < b for a, b in spans) and z + "_ryadom" in lay["zony"]:
                z = z + "_ryadom"
        if z not in lay["zony"]:
            alt = ("pod" if e["tip"] == "zagolovok" else "niz") if z == "verh" else "verh" if z == "niz" else "centr"
            alt = alt if alt in lay["zony"] else "centr"
            errs.append(f"{e['id']}: зона «{z}» здесь занята лицом — ставлю в «{alt}» (или сделай перебивку)") if z in ("verh", "niz") else None
            z = alt
        if z in ("centr", "centr_niz") and any(p["karta"] and p["s"] - 0.05 <= e["s"] < p.get("karta_do", p["e"]) for p in pbs):
            z = z + "_k"  # человек в карточке — графика рядом с ней
        e["zona"] = z
    for e in out:
        if e["tip"] == "strelka" and not e.get("ot"):
            prev = [x for x in out if x["tip"] not in ("strelka", "perebivka") and x["s"] <= e["s"]]
            if prev:
                e["ot"] = prev[-1]["id"]
        if e["tip"] == "strelka":
            e.setdefault("k", "lico")
    return out, errs


# ---------- страница ----------

def write_page(work: Path, data: dict, extra_js: list[Path] | None = None) -> Path:
    page = work / "scena.html"
    js = (HERE / "moushn.js").read_text(encoding="utf-8")
    extra = ""
    for p in extra_js or []:
        extra += f"<script>{p.read_text(encoding='utf-8')}</script>\n"
    html = ("<!DOCTYPE html><html><head><meta charset='utf-8'></head><body>\n"
            f"<script>window.PLAN={json.dumps(data, ensure_ascii=False)};</script>\n"
            f"<script>{js}</script>\n{extra}</body></html>")
    page.write_text(html, encoding="utf-8")
    (work / "timeline.json").write_text(json.dumps({"dur": data["dur"], "fps": FPS}), encoding="utf-8")
    return page


class Browser:
    def __init__(self, page_path: Path, W: int, H: int):
        from playwright.sync_api import sync_playwright
        self.pw = sync_playwright().start()
        try:
            self.b = self.pw.chromium.launch()
        except Exception as e:  # noqa: BLE001
            self.pw.stop()
            sys.exit(f"Не запустился браузер для графики ({e}).\nПоставь его: <python площадки> -m playwright install chromium")
        self.p = self.b.new_page(viewport={"width": W, "height": H}, device_scale_factor=1)
        self.errors = []
        self.p.on("pageerror", lambda e: self.errors.append(str(e)))
        self.p.on("console", lambda m: self.errors.append(m.text) if m.type in ("error", "warning") else None)
        self.p.goto(page_path.resolve().as_uri())
        self.p.wait_for_function("typeof window.render === 'function'", timeout=20000)
        self.p.evaluate("document.fonts.ready.then(() => 1)")
        if self.errors:
            say("  Ошибки на странице графики: " + " | ".join(self.errors[:3]))

    def render(self, t: float):
        self.p.evaluate(f"window.render({t:.4f})")

    def png(self) -> bytes:
        return self.p.screenshot(type="png", omit_background=True)

    def close(self):
        self.b.close()
        self.pw.stop()


# ---------- проверка (мини-ОТК) ----------

KIND = {"ZONA": "вне безопасной зоны", "KRAY": "у края кадра", "LICO": "на лице", "NALEZ": "налезает",
        "VYLEZ": "вылез из плашки", "PERENOS": "плашка в две строки"}


def otk(br: Browser, dur: float, work: Path, step: float = 0.2) -> tuple[list[dict], list[dict]]:
    live, bad, warn = {}, [], []
    t = 0.0
    times = [round(i * step, 3) for i in range(int(dur / step))]
    for t in times:
        br.render(t)
        found = br.p.evaluate("window.proverka()")
        keys = set()
        for k, txt in found:
            key = k + "|" + txt
            keys.add(key)
            if key not in live:
                live[key] = {"k": k, "txt": txt, "t0": t, "t1": t}
            else:
                live[key]["t1"] = t
        for key in [x for x in live if x not in keys]:
            v = live.pop(key)
            (bad if v["t1"] - v["t0"] >= 0.4 - 1e-6 else warn).append(v)
    for v in live.values():
        (bad if v["t1"] - v["t0"] >= 0.4 - 1e-6 else warn).append(v)
    bad.sort(key=lambda v: v["t0"])
    shots = work / "otk"
    shutil.rmtree(shots, ignore_errors=True)
    shots.mkdir(parents=True, exist_ok=True)
    for i, v in enumerate(bad[:8]):
        br.render((v["t0"] + v["t1"]) / 2)
        (shots / f"oshibka_{i + 1:02d}.png").write_bytes(br.png())
    return bad, warn


def otk_text(bad, warn) -> str:
    if not bad:
        s = "ОТК: ЧИСТО — текст в безопасной зоне, не у края, не на лице, ничего не налезает"
    else:
        s = f"ОТК: ОШИБКИ — {len(bad)}\n" + "\n".join(f"  {mmss(v['t0'])}–{mmss(v['t1'] + 0.2)} · {v['txt']}" for v in bad)
    if warn:
        s += "\n  мелочи (меньше 0,4 с, обычно влёт/вылет — глянуть глазами):\n" + "\n".join(
            f"  {mmss(v['t0'])} · {v['txt']}" for v in warn[:10])
    return s


# ---------- звук ----------

def sfx_cues(els: list[dict]) -> list[dict]:
    cues = []
    for e in els:
        t, tip = e["s"], e["tip"]
        if tip in ("zagolovok", "plashka"):
            cues.append({"t": t, "z": "whoosh"})
        elif tip == "perebivka":
            cues.append({"t": t, "z": "whoosh_nizkiy"})
        elif tip == "schetchik":
            cues.append({"t": t + 0.12, "z": "tiki"})
            cues.append({"t": t + 0.92, "z": "pop"})
        elif tip == "spisok":
            cues += [{"t": x, "z": "pop"} for x in e.get("vremya", [])]
        elif tip in ("ikonka", "strelka"):
            cues.append({"t": t, "z": "pop"})
    return cues


ZVUK = {  # звуки рисуем сами формулой — ничего не скачиваем
    "whoosh": "anoisesrc=d=0.42:c=pink:a=0.5:r=48000,bandpass=f=1400:width_type=o:w=1.6,afade=t=in:d=0.2:curve=exp,afade=t=out:st=0.2:d=0.22,volume=0.55",
    "whoosh_nizkiy": "anoisesrc=d=0.5:c=brown:a=0.7:r=48000,lowpass=f=900,afade=t=in:d=0.25:curve=exp,afade=t=out:st=0.25:d=0.25,volume=0.9",
    "pop": "aevalsrc=exprs='0.5*sin(2*PI*t*(380+2600*t))*exp(-28*t)':s=48000:d=0.16",
    "tiki": "aevalsrc=exprs='0.22*sin(2*PI*2300*t)*exp(-160*mod(t\\,0.045))*lt(t\\,0.8)':s=48000:d=0.82",
}


# ---------- сборка ----------

def karta_spans(data: dict) -> list[list[float]]:
    """Когда человек в карточке: с конца «шторки» перебивки до её ухода (в эти кадры страница рисует окно под карточку)."""
    return [[round(e["s"] + 0.4, 4), round(min(e["e"], e.get("karta_do", e["e"])), 4)] for e in data["elementy"] if e["tip"] == "perebivka" and e.get("karta")]


def video_chain(info: dict, lay: dict) -> str:
    cw, ch, cx, cy = lay["crop"]
    tm = ""
    if info["hdr"]:  # HDR с iPhone → обычные цвета (иначе графика и лицо «выцветут»)
        tm = "zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,"
    return f"{tm}crop={cw}:{ch}:{cx}:{cy},scale={lay['W']}:{lay['H']}:flags=lanczos,setsar=1,fps={FPS},format=yuv420p"


def graf_opt() -> str:
    ver = run([TL["ffmpeg"], "-hide_banner", "-version"]).stdout.decode("utf-8", "ignore")
    mv = re.search(r"version\s+n?(\d+)", ver)
    return "-/filter_complex" if (mv and int(mv.group(1)) >= 7) else "-filter_complex_script"


def build(plan_path: Path, data: dict, info: dict, src: Path, kuski, work: Path, out: Path, bystro: bool,
          br: Browser, repliki: list[dict]) -> None:
    dur = data["dur"]
    lay = data["_lay"]
    n_fr = int(math.ceil(dur * FPS))
    base_dur = sum(b - a for a, b in kuski)
    # Два прохода. 1) звук — отдельной командой в work/zvuk.wav (без трубы); 2) видео + графика из браузера по трубе.
    # В одной команде ffmpeg вставал навсегда: звук и видео идут из одного файла, видео ждёт кадров графики,
    # очередь звука переполняется — и труба с кадрами перестаёт читаться.
    vparts, aparts = [], []
    for i, (a, b) in enumerate(kuski):
        vparts.append(f"[0:v]trim={a:.3f}:{b:.3f},setpts=PTS-STARTPTS[v{i}]")
        if info["audio"]:
            aparts.append(f"[0:a]atrim={a:.3f}:{b:.3f},asetpts=PTS-STARTPTS,afade=t=in:d=0.015,afade=t=out:st={max(0, b - a - 0.015):.3f}:d=0.015[a{i}]")
    n = len(kuski)
    vparts.append("".join(f"[v{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[vc]")
    if info["audio"]:
        aparts.append("".join(f"[a{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1[ac]")
    else:
        aparts.append(f"anullsrc=r={SR}:cl=stereo,atrim=0:{dur:.3f}[ac]")
    pad = max(0.0, dur - base_dur)
    vparts.append(f"[vc]{video_chain(info, lay)}" + (f",tpad=stop_mode=clone:stop_duration={pad + 0.1:.3f}" if pad > 0 else "") + "[base]")
    kint = karta_spans(data)
    if kint:
        sx, sy, side, _ = lay["karta"]["src"]
        dx, dy, dw, dh = lay["karta"]["dst"]
        en = "+".join(f"between(t,{a:.4f},{b:.4f})" for a, b in kint)
        vparts[-1] = vparts[-1].replace("[base]", "[full]")
        vparts.append("[full]split[f1][f2]")
        vparts.append(f"[f2]crop={side}:{side}:{sx}:{sy},scale={dw}:{dh}:flags=lanczos,pad={lay['W']}:{lay['H']}:{dx}:{dy}:black,setsar=1[kv]")
        vparts.append(f"[f1][kv]overlay=0:0:enable='{en}'[base]")
    # основа ролика (куски, кадр, карточка) — отдельным проходом в work/baza.mp4: склейка кусков в одной команде
    # с трубой графики вставала на 5-й секунде (ffmpeg ждал кадров исходника, которые придерживал сам)
    bfile = work / "graph-baza.txt"
    bfile.write_text(";\n".join(vparts), encoding="utf-8")
    baza = work / "baza.mp4"
    r = run([TL["ffmpeg"], "-y", "-hide_banner", "-v", "error", "-an", "-i", src, graf_opt(), bfile, "-map", "[base]",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "12", "-pix_fmt", "yuv420p", "-r", FPS, "-t", f"{dur:.3f}", baza])
    if r.returncode != 0:
        sys.exit("ffmpeg не собрал основу ролика:\n" + r.stderr.decode("utf-8", "ignore")[-1500:])
    vparts = ["[1:v]format=rgba[ov]", f"[0:v][ov]overlay=0:0:eof_action=pass:format=auto,format=yuv420p,trim=0:{dur:.3f}[v]"]
    # звук: голос ролика + звуки графики + реплики персонажа (под репликой ролик тише)
    inputs, mix = [], []
    aidx = 1
    duck = ""
    if repliki:
        duck = ",volume='" + "*".join(f"(1-0.8*between(t,{r['t']:.3f},{r['t'] + r['dur']:.3f}))" for r in repliki) + "':eval=frame"
    aparts.append(f"[ac]aresample={SR},aformat=channel_layouts=stereo{duck},apad=whole_dur={dur:.3f}[a0]")
    mix.append("[a0]")
    for r in repliki:
        inputs += ["-i", r["fayl"]]
        aparts.append(f"[{aidx}:a]aresample={SR},aformat=channel_layouts=stereo,adelay={int(r['t'] * 1000)}:all=1,volume={r.get('gromkost', 1.0)}[r{aidx}]")
        mix.append(f"[r{aidx}]")
        aidx += 1
    if data.get("zvuki", True):
        for c in data.get("cues", []):
            inputs += ["-f", "lavfi", "-i", ZVUK[c["z"]]]
            aparts.append(f"[{aidx}:a]aformat=channel_layouts=stereo:sample_rates={SR},adelay={int(c['t'] * 1000)}:all=1,volume=0.35[s{aidx}]")
            mix.append(f"[s{aidx}]")
            aidx += 1
    aparts.append("".join(mix) + f"amix=inputs={len(mix)}:normalize=0:duration=first,atrim=0:{dur:.3f},loudnorm=I=-14:TP=-1.5:LRA=11,aresample={SR}[a]")
    afile = work / "graph-zvuk.txt"
    afile.write_text(";\n".join(aparts), encoding="utf-8")
    zvuk = work / "zvuk.wav"
    r = run([TL["ffmpeg"], "-y", "-hide_banner", "-v", "error", "-i", src, *inputs, graf_opt(), afile,
             "-map", "[a]", "-c:a", "pcm_s16le", "-t", f"{dur:.3f}", zvuk])
    if r.returncode != 0:
        sys.exit("ffmpeg не собрал звук:\n" + r.stderr.decode("utf-8", "ignore")[-1500:])
    gfile = work / "graph.txt"
    gfile.write_text(";\n".join(vparts), encoding="utf-8")
    venc = ["-c:v", "libx264", "-preset", "veryfast" if bystro else "medium", "-crf", "20" if bystro else "17", "-pix_fmt", "yuv420p",
            "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709"]
    cmd = [TL["ffmpeg"], "-y", "-hide_banner", "-v", "error",
           "-i", baza, "-f", "image2pipe", "-framerate", FPS, "-c:v", "png", "-i", "-", "-i", zvuk,
           graf_opt(), gfile, "-map", "[v]", "-map", "2:a", *venc, "-r", FPS,
           "-c:a", "aac", "-b:a", "192k", "-map_metadata", "-1", "-movflags", "+faststart", "-t", f"{dur:.3f}", out]
    # ошибки ffmpeg — в файл, не в трубу: непрочитанная труба stderr переполняется, ffmpeg встаёт, сборка виснет навсегда
    errf = open(work / "ffmpeg-oshibki.txt", "w+b")
    proc = subprocess.Popen([str(c) for c in cmd], stdin=subprocess.PIPE, stderr=errf)
    empty = None
    t0 = time.time()
    try:
        for i in range(n_fr):
            br.render(i / FPS)
            if br.p.evaluate("window.KADR_PUST"):
                if empty is None:
                    empty = br.png()
                frame = empty
            else:
                frame = br.png()
            proc.stdin.write(frame)
            if i and i % (FPS * 5) == 0:
                say(f"  графика: {i / FPS:.0f} из {dur:.0f} с ({time.time() - t0:.0f} с прошло)")
        proc.stdin.close()
    except BrokenPipeError:
        pass
    code = proc.wait()
    errf.seek(0)
    err = errf.read().decode("utf-8", "ignore")
    errf.close()
    if code != 0:
        sys.exit("ffmpeg не собрал видео:\n" + err[-1500:])


def measure_lufs(path: Path) -> float | None:
    r = run([TL["ffmpeg"], "-hide_banner", "-i", path, "-vn", "-af", "loudnorm=print_format=json", "-f", "null", "-"])
    txt = r.stderr.decode("utf-8", "ignore")
    try:
        return float(json.loads(txt[txt.rfind("{"): txt.rfind("}") + 1])["input_i"])
    except Exception:  # noqa: BLE001
        return None


# ---------- подготовка: план + страница ----------

def work_dir(src: Path) -> Path:
    return ROOT / ".montazh" / "rabota" / src.stem


def load_plan(plan_path: Path) -> dict:
    try:
        return json.loads(plan_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        sys.exit(f"План {plan_path.name} не читается: строка {e.lineno}, {e.msg}. Поправь JSON.")


def src_path(p: str) -> Path:
    s = Path(p).expanduser()
    if not s.is_absolute():
        s = ROOT / s
    if not s.exists():
        sys.exit(f"Нет файла: {s}")
    return Path(os.path.abspath(s))


def prepare(plan_path: Path, need_words: bool = True):
    plan = load_plan(plan_path)
    src = src_path(plan["video"])
    work = plan_path.parent
    info = probe(src)
    kuski = parse_kuski(plan.get("kuski"), info["dur"])
    words_src, eng = transcribe(src, work, bool(plan.get("whisper")), kuski)
    words = fix_words(map_words(words_src, kuski), plan.get("ispravit"))
    face_f = work / "lico.json"
    if face_f.exists():
        face = json.loads(face_f.read_text(encoding="utf-8"))
    else:  # лицо ищем один раз и запоминаем: проба, проверка и сборка видят одно и то же место
        face = find_face(src, info, kuski)
        face_f.write_text(json.dumps(face), encoding="utf-8")
    if face_f.exists() and face_f.read_text(encoding="utf-8").strip() == "null":
        face = None
    lay = layout(info, plan.get("format", "kak_est"), face)
    if plan.get("lico") == "net":
        lay["lico"] = None
    base_dur = sum(b - a for a, b in kuski)
    repl, rerrs = prepare_repliki(plan, work)
    dur = base_dur + float(plan.get("hvost", 0))
    for r in repl:
        dur = max(dur, r["t"] + r["dur"] + 0.6)
    allw = sorted(words + [w for r in repl for w in r["slova"]], key=lambda w: w["s"])
    errs = list(rerrs)
    extra, geroy, spans = [], None, []
    if plan.get("geroy"):
        gj = geroy_js()
        if not gj:
            errs.append("в плане есть персонаж, но навык «personazh» не установлен (урок 8)")
        else:
            geroy = geroy_data(plan["geroy"], repl, allw, work)
            if geroy.get("govorit"):
                geroy["_amp_osnova"] = True
            spans = geroy_zones(geroy, lay)
            extra.append(gj)
    els, errs2 = resolve_plan(plan, allw, dur, lay, spans)
    errs += errs2
    subs = allw if plan.get("subtitry", True) else []
    data = {"W": lay["W"], "H": lay["H"], "dur": round(dur, 3), "fps": FPS, "zony": lay["zony"], "lico": lay["lico"], "karta": lay["karta"],
            "bezopasno": lay["bezopasno"], "sub": lay["sub"], "stil": stil_for(plan), "elementy": els,
            "subtitry": bool(plan.get("subtitry", True)), "slova": subs, "zvuki": plan.get("zvuki", True), "_lay": lay}
    data["cues"] = sfx_cues(els)
    if geroy:
        data["geroy"] = geroy
        if geroy.get("_amp_osnova"):
            data["amp"] = base_amp(src, kuski)
        data["cues"] += geroy_cues(geroy)
    page = write_page(work, {k: v for k, v in data.items() if k != "_lay"}, extra)
    return plan, src, info, kuski, words, eng, data, page, errs, repl, work


# ---------- персонаж (урок 8, навык personazh) ----------

def geroy_js() -> Path | None:
    for p in [HERE.parent / "personazh" / "geroy.js", ROOT / ".claude" / "skills" / "personazh" / "geroy.js"]:
        if p.exists():
            return p
    return None


def geroy_zones(g: dict, lay: dict) -> list[list[float]]:
    """Где стоит персонаж: добавляем зоны «…_ryadom» (без его полосы) и возвращаем, когда он в кадре."""
    W, H = lay["W"], lay["H"]
    hw = {"kub": 112, "krug": 118, "kapsula": 98, "yaytso": 108}.get((g.get("vid") or {}).get("telo", "kub"), 112)
    rost = g.get("rost") or (420 if H > W else 380)
    half = (hw + 75) * rost / 300  # с поднятыми руками, как в geroy.js
    if g.get("x") is not None:
        c0, c1 = g["x"] - half, g["x"] + half
    elif g.get("mesto") == "sprava":
        c0, c1 = W - 50 - 2 * half, W - 50
    else:
        c0, c1 = 50, 50 + 2 * half
    pol = g.get("pol") if g.get("pol") is not None else (lay["sub"]["y"] - 20)
    g0 = pol - rost * 1.12  # верх персонажа (с шапкой, антенной)
    for name, z in list(lay["zony"].items()):
        if name.endswith("_ryadom") or z["x"] + z["w"] <= c0 or z["x"] >= c1:
            continue
        if min(z["y"] + z["h"], pol) - max(z["y"], g0) < 60:  # по высоте не пересекаются
            continue
        left, right = c0 - 30 - z["x"], z["x"] + z["w"] - (c1 + 30)
        if max(left, right) >= 300:
            nz = dict(z)
            if right >= left:
                nz["x"], nz["w"] = round(c1 + 30), round(right)
            else:
                nz["w"] = round(left)
            lay["zony"][name + "_ryadom"] = nz
    acts = sorted(g.get("deystviya", []), key=lambda a: a["s"])
    spans = [] if acts and acts[0].get("d") == "vbegaet" else [[0.0, 1e9]]
    for a in acts:
        if a.get("d") == "vbegaet":
            spans.append([a["s"], 1e9])
        if a.get("d") == "ubegaet" and spans:
            spans[-1][1] = a["s"] + 0.75
    return spans


def geroy_cues(g: dict) -> list[dict]:
    out = []
    for a in g.get("deystviya", []):
        if a.get("d") in ("vbegaet", "ubegaet"):
            out.append({"t": a["s"], "z": "whoosh"})
        elif a.get("d") == "prygaet":
            out.append({"t": a["s"] + 0.12, "z": "pop"})
    return out


def base_amp(src: Path, kuski) -> list[float]:
    a = np.concatenate([load_audio16(src, x, y) for x, y in kuski])
    hop = 16000 // FPS
    n = len(a) // hop
    rms = np.sqrt((a[: n * hop].reshape(n, hop) ** 2).mean(axis=1) + 1e-12)
    pk = float(np.percentile(rms, 98)) or 1.0
    return [round(float(min(1.0, x / pk)), 3) for x in rms]


def amp_env(path: Path) -> tuple[list[float], float]:
    r = run([TL["ffmpeg"], "-v", "error", "-i", path, "-ac", 1, "-ar", 16000, "-f", "f32le", "-"])
    a = np.frombuffer(r.stdout, np.float32)
    hop = 16000 // FPS
    n = len(a) // hop
    rms = np.sqrt((a[: n * hop].reshape(n, hop) ** 2).mean(axis=1) + 1e-12)
    pk = float(np.percentile(rms, 98)) or 1.0
    return [round(float(min(1.0, x / pk)), 3) for x in rms], len(a) / 16000


def prepare_repliki(plan: dict, work: Path) -> tuple[list[dict], list[str]]:
    """Реплики персонажа: отдельные звуковые файлы (например, голос из ElevenLabs), ставятся на свою секунду."""
    out, errs = [], []
    g = plan.get("geroy") or {}
    for i, r in enumerate(g.get("repliki", [])):
        f = Path(r["fayl"]).expanduser()
        f = f if f.is_absolute() else ROOT / f
        if not f.exists():
            errs.append(f"реплика {i + 1}: нет файла {f}")
            continue
        amp, d = amp_env(f)
        words, _ = transcribe(f, work, bool(plan.get("whisper")))
        t = float(r.get("s", 0))
        out.append({"fayl": str(f), "t": t, "dur": d, "amp": amp, "gromkost": r.get("gromkost", 1.0),
                    "slova": [{"w": w["w"], "s": round(w["s"] + t, 3), "e": round(w["e"] + t, 3)} for w in words]})
    return out, errs


def geroy_data(g: dict, repl: list[dict], words: list[dict], work: Path) -> dict:
    d = copy.deepcopy(g)
    ff = Path(d.get("fayl", "Референсы/geroy.json"))
    ff = ff if ff.is_absolute() else ROOT / ff
    d["vid"] = json.loads(ff.read_text(encoding="utf-8")) if ff.exists() else d.get("vid", {})
    d["repliki"] = [{"t": r["t"], "dur": r["dur"], "amp": r["amp"]} for r in repl]
    for a in d.get("deystviya", []):
        if "pri" in a and "s" not in a:
            f = find_word(words, a["pri"], int(a.get("n", 1)))
            a["s"] = round(f[0]["s"] - 0.1, 3) if f else None
    d["deystviya"] = [a for a in d.get("deystviya", []) if a.get("s") is not None]
    return d


# ---------- команды ----------

def cmd_slova(a) -> None:
    src = src_path(a.video)
    info = probe(src)
    kuski = parse_kuski(a.kuski, info["dur"])
    work = work_dir(src)
    work.mkdir(parents=True, exist_ok=True)
    words_src, eng = transcribe(src, work, a.whisper, kuski if a.kuski else None)
    words = map_words(words_src, kuski)
    face = find_face(src, info, kuski)
    (work / "lico.json").write_text(json.dumps(face), encoding="utf-8")
    lay = layout(info, a.format, face)
    # расшифровка фразами со временем — по ней Claude ставит графику на слова
    lines, cur = [], []
    for w in words:
        if cur and (w["s"] - cur[-1]["e"] > 0.45 or re.search(r"[.!?]$", cur[-1]["w"]) or len(cur) >= 12):
            lines.append(cur)
            cur = []
        cur.append(w)
    if cur:
        lines.append(cur)
    txt = "\n".join(f"{c[0]['s']:6.2f}–{c[-1]['e']:6.2f}  " + " ".join(w["w"] for w in c) for c in lines)
    (work / "slova.txt").write_text(txt + "\n", encoding="utf-8")
    plan_f = work / "plan.json"
    if not plan_f.exists():
        rel = src.relative_to(ROOT) if src.is_relative_to(ROOT) else src
        plan = {"video": str(rel).replace("\\", "/"), "format": lay["format"], "subtitry": True, "stil": {}, "elementy": []}
        if a.kuski:
            plan["kuski"] = kuski
        plan_f.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    total = sum(b - x for x, b in kuski)
    say(f"Видео: {src.name}, {mmss(info['dur'])}, {info['w']}×{info['h']}{' (HDR)' if info['hdr'] else ''} · расшифровка: {eng}")
    say(f"Готовый ролик: {lay['format']} {lay['W']}×{lay['H']}, длина {mmss(total)}" + (f" из {len(kuski)} кусков" if len(kuski) > 1 else ""))
    if lay["lico"]:
        L = lay["lico"]
        say(f"Лицо в кадре: x {L['x']}–{L['x'] + L['w']}, y {L['y']}–{L['y'] + L['h']} — сюда графику не ставим")
    else:
        say("Лица в кадре не нашёл — графику можно ставить везде")
    say("Свободные зоны: " + ", ".join(f"{k} ({v['w']}×{v['h']})" for k, v in lay["zony"].items()))
    say(f"Расшифровка фразами: {work / 'slova.txt'}")
    say(f"План графики: {plan_f}")
    say("")
    say(txt)


def cmd_proverka(a, quiet=False):
    plan, src, info, kuski, words, eng, data, page, errs, repl, work = prepare(Path(a.plan).resolve())
    for e in errs:
        say("  ⚠ " + e)
    br = Browser(page, data["W"], data["H"])
    say("• Проверяю каждый кадр (мини-ОТК)…")
    bad, warn = otk(br, data["dur"], work)
    br.close()
    txt = otk_text(bad, warn)
    (work / "otk.txt").write_text(txt + "\n", encoding="utf-8")
    say(txt)
    if bad:
        say(f"  кадры с ошибками: {work / 'otk'}")
    return bad, errs


def cmd_proba(a) -> None:
    from PIL import Image
    import io
    plan, src, info, kuski, words, eng, data, page, errs, repl, work = prepare(Path(a.plan).resolve())
    for e in errs:
        say("  ⚠ " + e)
    lay = data["_lay"]
    times = [float(x) for x in a.t.split(",")] if a.t else [round(e["s"] + 0.8, 2) for e in data["elementy"]][:12]
    pdir = work / "proba"
    shutil.rmtree(pdir, ignore_errors=True)
    pdir.mkdir(parents=True)
    br = Browser(page, data["W"], data["H"])
    base_dur = sum(b - x for x, b in kuski)
    shots = []
    for t in times:
        st = src_time(min(t, base_dur - 0.05), kuski)
        r = run([TL["ffmpeg"], "-v", "error", "-ss", f"{st:.3f}", "-i", src, "-frames:v", 1, "-vf", video_chain(info, lay),
                 "-f", "image2pipe", "-vcodec", "png", "-"])
        bg = Image.open(io.BytesIO(r.stdout)).convert("RGBA") if r.stdout else Image.new("RGBA", (data["W"], data["H"]), (30, 30, 30, 255))
        if any(x <= t <= y for x, y in karta_spans(data)):
            sx, sy, side, _ = lay["karta"]["src"]
            dx, dy, dw, dh = lay["karta"]["dst"]
            card = bg.crop((sx, sy, sx + side, sy + side)).resize((dw, dh))
            bg = Image.new("RGBA", bg.size, (0, 0, 0, 255))
            bg.paste(card, (dx, dy))
        br.render(t)
        ov = Image.open(io.BytesIO(br.png())).convert("RGBA")
        img = Image.alpha_composite(bg, ov).convert("RGB")
        f = pdir / f"kadr_{t:06.2f}.jpg"
        img.save(f, quality=88)
        shots.append(img)
    br.close()
    # лист: все пробы рядом
    tw = 360 if data["W"] < data["H"] else 480
    th = int(tw * data["H"] / data["W"])
    cols = min(len(shots), 6)
    rows = math.ceil(len(shots) / cols)
    sheet = Image.new("RGB", (cols * tw, rows * th), (0, 0, 0))
    for i, im in enumerate(shots):
        sheet.paste(im.resize((tw, th)), ((i % cols) * tw, (i // cols) * th))
    sheet.save(pdir / "list.jpg", quality=85)
    say(f"Пробы: {pdir} (лист: {pdir / 'list.jpg'}) — {', '.join(f'{t:g} с' for t in times)}")


def cmd_sobrat(a) -> None:
    t0 = time.time()
    plan_path = Path(a.plan).resolve()
    plan, src, info, kuski, words, eng, data, page, errs, repl, work = prepare(plan_path)
    for e in errs:
        say("  ⚠ " + e)
    br = Browser(page, data["W"], data["H"])
    say("• Проверяю каждый кадр (мини-ОТК)…")
    bad, warn = otk(br, data["dur"], work)
    txt = otk_text(bad, warn)
    (work / "otk.txt").write_text(txt + "\n", encoding="utf-8")
    say(txt)
    if bad and not a.vse_ravno:
        br.close()
        say(f"Сборку не запускаю: сначала поправь план (кадры с ошибками: {work / 'otk'}). Собрать всё равно: --vse-ravno")
        sys.exit(1)
    gotovo = ROOT / "Готовые видео"
    gotovo.mkdir(exist_ok=True)
    out = Path(a.out).resolve() if a.out else gotovo / f"{plan_path.parent.name}_moushn.mp4"  # имя папки работы (обычно = имя видео)
    say(f"• Собираю: {len(data['elementy'])} элементов графики, {mmss(data['dur'])}, {data['W']}×{data['H']}…")
    build(plan_path, data, info, src, kuski, work, out, a.bystro, br, repl)
    br.close()
    lufs = measure_lufs(out)
    names = {"zagolovok": "заголовок", "plashka": "плашка", "schetchik": "счётчик", "spisok": "список", "ikonka": "иконка",
             "strelka": "стрелка", "perebivka": "перебивка на весь кадр"}
    lines = [f"# Моушн: {out.name}", "",
             f"- Исходник: `{src.name}`" + (f", куски: {', '.join(f'{mmss(x)}–{mmss(y)}' for x, y in kuski)}" if len(kuski) > 1 or kuski[0][0] > 0 else ""),
             f"- Кадр: {data['W']}×{data['H']}, длина {mmss(data['dur'])}, громкость {lufs:.1f} LUFS (цель −14)" if lufs is not None else f"- Кадр: {data['W']}×{data['H']}",
             f"- Субтитры: {'да' if data['subtitry'] else 'нет'} · звуки графики: {'да' if data.get('zvuki', True) else 'нет'}",
             f"- {txt.splitlines()[0]}", "", "## Графика по времени", "", "| Когда | Что | Текст |", "|---|---|---|"]
    for e in data["elementy"]:
        tx = e.get("tekst") or e.get("podpis") or ", ".join(e.get("punkty", [])) or (f"{e.get('prefiks', '')}{e.get('do', '')}{e.get('suffiks', '')}" if e["tip"] == "schetchik" else "") or e.get("znak", "")
        lines.append(f"| {mmss(e['s'])}–{mmss(e['e'])} | {names[e['tip']]} | {str(tx).replace('*', '').replace('_', '')} |")
    rep = out.with_name(out.stem + "_otchet.md")
    rep.write_text("\n".join(lines) + "\n", encoding="utf-8")
    say("")
    say(f"Готово за {int(time.time() - t0)} с: {out}")
    say(f"  отчёт: {rep}")


TL: dict = {}


def main() -> None:
    global TL
    ap = argparse.ArgumentParser(description="Моушн-графика поверх видео.")
    sp = ap.add_subparsers(dest="cmd", required=True)
    s1 = sp.add_parser("slova", help="расшифровка, лицо, зоны, заготовка плана")
    s1.add_argument("video")
    s1.add_argument("--kuski", help="какие куски взять, секунды: 0-22.5,61-70")
    s1.add_argument("--format", default="kak_est", choices=["kak_est", "vertikal", "gorizont"])
    s1.add_argument("--whisper", action="store_true")
    s2 = sp.add_parser("proba", help="кадры-пробы")
    s2.add_argument("plan")
    s2.add_argument("--t", help="секунды через запятую")
    s3 = sp.add_parser("proverka", help="мини-ОТК")
    s3.add_argument("plan")
    s4 = sp.add_parser("sobrat", help="собрать ролик")
    s4.add_argument("plan")
    s4.add_argument("--out")
    s4.add_argument("--bystro", action="store_true")
    s4.add_argument("--vse-ravno", action="store_true", help="собрать, даже если проверка нашла ошибки")
    a = ap.parse_args()
    TL = tools()
    {"slova": cmd_slova, "proba": cmd_proba, "proverka": cmd_proverka, "sobrat": cmd_sobrat}[a.cmd](a)


if __name__ == "__main__":
    main()
