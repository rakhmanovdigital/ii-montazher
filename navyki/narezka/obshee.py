"""Общие детали монтажа для навыков «нарезчик» и «YouTube» (файл одинаковый в обеих папках).

Опирается на склейщика (навык skleyka из урока 2): берёт у него расшифровку, поиск пауз, «э-э» и дублей,
выравнивание громкости. Склейщик должен лежать рядом: .claude/skills/skleyka/skleyka.py.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent


def say(msg: str) -> None:
    print(msg, flush=True)


# ---------- склейщик ----------

def skleyka():
    """Модуль склейщика из соседней папки навыков."""
    for p in [HERE.parent / "skleyka" / "skleyka.py", HERE / "skleyka.py"]:
        if p.exists():
            spec = importlib.util.spec_from_file_location("skleyka", p)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
    sys.exit("Не нашёл склейщика (навык skleyka из урока 2). Сначала установи его: «установи склейщика».")


SK = skleyka()
find_root, tools, probe, frame_times, load_audio, mmss = (
    SK.find_root, SK.tools, SK.probe, SK.frame_times, SK.load_audio, SK.mmss)


def run(cmd, **kw):
    return subprocess.run([str(c) for c in cmd], capture_output=True, **kw)


# ---------- время ----------

def t_sec(x) -> float:
    """«12:03.4», «1:02:03», «723.4» или число → секунды."""
    if isinstance(x, (int, float)):
        return float(x)
    s = str(x).strip().replace(",", ".")
    parts = s.split(":")
    v = 0.0
    for p in parts:
        v = v * 60 + float(p)
    return v


def hms(t: float) -> str:
    """Таймкод для YouTube: 0:00, 12:03, 1:02:03."""
    t = int(round(max(t, 0)))
    h, m, s = t // 3600, t % 3600 // 60, t % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


# ---------- расшифровка (одна на видео, общая для всех навыков) ----------

def kesh_dir(root: Path) -> Path:
    d = root / ".montazh" / "rasshifrovki"
    d.mkdir(parents=True, exist_ok=True)
    return d


def kesh_name(src: Path) -> str:
    return f"{src.stem}_{src.stat().st_size}"


def rasshifrovka(root: Path, tl: dict, src: Path, whisper: bool = False) -> tuple[list[dict], np.ndarray, str]:
    """Слова со временем + громкость (16 кГц) для всего видео. Повторно не расшифровывает."""
    f = kesh_dir(root) / (kesh_name(src) + ".json")
    a16 = load_audio(tl["ffmpeg"], src, SK.SR_ASR, 1)[:, 0]
    if f.exists():
        d = json.loads(f.read_text(encoding="utf-8"))
        say(f"• Расшифровка уже есть ({d['engine']}) — беру готовую")
        return d["words"], a16, d["engine"]
    key = None if whisper else SK.read_env_key(root, "DEEPGRAM_API_KEY")
    words, engine = None, ""
    if key:
        try:
            say("• Расшифровываю через Deepgram (nova-3)…")
            words, engine = SK.asr_deepgram(key, a16), "Deepgram nova-3"
        except Exception as e:
            say(f"  Deepgram не ответил ({e}) — расшифрую бесплатно на компьютере.")
    if words is None:
        say("  (длинное видео на компьютере расшифровывается долго: ~1 минута на 3–5 минут записи)")
        words, engine = SK.asr_whisper(tl["modeli"], a16), "faster-whisper small (на компьютере)"
    if not words:
        sys.exit("Речь не найдена — резать по словам нечего.")
    f.write_text(json.dumps({"engine": engine, "words": words}, ensure_ascii=False), encoding="utf-8")
    return words, a16, engine


def frazy(words: list[dict]) -> list[tuple[float, float, str]]:
    """Слова → фразы (по точкам и паузам): [(начало, конец, текст)]."""
    out, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        nxt = words[i + 1] if i + 1 < len(words) else None
        gap = (nxt["s"] - w["e"]) if nxt else 9
        end_sent = w["t"].rstrip().endswith((".", "?", "!", "…"))
        long_ = w["e"] - cur[0]["s"] > 25
        if gap > 0.8 or (end_sent and len(cur) >= 3) or long_ or nxt is None:
            out.append((cur[0]["s"], cur[-1]["e"], " ".join(x["t"] for x in cur)))
            cur = []
    return out


def zapisat_tekst(path: Path, src: Path, words: list[dict], engine: str, dur: float, zagolovok: str) -> None:
    lines = [f"# {zagolovok}: {src.name}", "",
             f"Длина {mmss(dur)}, расшифровка: {engine}. Строка = фраза: [начало–конец] текст.", ""]
    for s, e, t in frazy(words):
        lines.append(f"[{mmss(s)}–{mmss(e)}] {t}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def najti(words: list[dict], fraza: str) -> list[tuple[float, float, str]]:
    """Где в записи сказана фраза (по словам, без учёта регистра и знаков)."""
    q = [SK.norm(x) for x in fraza.split() if SK.norm(x)]
    tok = [SK.norm(w["t"]) for w in words]
    res = []
    for i in range(len(tok) - len(q) + 1):
        if all(tok[i + k].startswith(q[k]) or q[k].startswith(tok[i + k]) and len(tok[i + k]) >= 3
               for k in range(len(q))):
            j = i + len(q) - 1
            ctx = " ".join(w["t"] for w in words[max(0, i - 3): j + 8])
            res.append((words[i]["s"], words[j]["e"], ctx))
    return res


# ---------- лица (где человек в кадре) ----------

def lica(root: Path, tl: dict, src: Path, info: dict) -> list[dict]:
    """Ключевые кадры (~раз в секунду): где лицо, насколько оно резкое, видны ли глаза. С кэшем."""
    f = kesh_dir(root) / (kesh_name(src) + "_lica.json")
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    import cv2
    say("• Ищу лицо в кадре (OpenCV)…")
    r = run([tl["ffprobe"], "-v", "error", "-select_streams", "v:0", "-skip_frame", "nokey",
             "-show_entries", "frame=pts_time", "-of", "csv=p=0", src])
    times = [float(x.split(",")[0]) for x in r.stdout.decode().split() if x.split(",")[0] not in ("", "N/A")]
    sw = 640
    sh = int(round(info["h"] * sw / info["w"] / 2) * 2)
    cmd = [tl["ffmpeg"], "-v", "error", "-skip_frame", "nokey", "-i", src, "-map", "0:v:0",
           "-vf", f"scale={sw}:{sh},format=gray", "-fps_mode", "passthrough", "-f", "rawvideo", "-"]
    p = subprocess.Popen([str(c) for c in cmd], stdout=subprocess.PIPE)
    casc = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    eyes = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_eye_tree_eyeglasses.xml")
    out, k, size = [], 0, sw * sh
    while True:
        buf = p.stdout.read(size)
        if len(buf) < size:
            break
        t = times[k] if k < len(times) else (out[-1]["t"] + 1 if out else 0)
        k += 1
        g = np.frombuffer(buf, np.uint8).reshape(sh, sw)
        faces = casc.detectMultiScale(g, 1.1, 5, minSize=(sw // 20, sw // 20))
        if len(faces) == 0:
            out.append({"t": t, "ok": 0})
            continue
        x, y, w, h = max(faces, key=lambda b: b[2] * b[3])
        roi = g[y:y + h, x:x + w]
        ne = len(eyes.detectMultiScale(roi[: h * 2 // 3], 1.1, 4))
        out.append({"t": t, "ok": 1, "cx": (x + w / 2) / sw, "cy": (y + h / 2) / sh, "fh": h / sh,
                    "rez": float(cv2.Laplacian(roi, cv2.CV_64F).var()), "glaza": int(ne)})
    p.wait()
    f.write_text(json.dumps(out), encoding="utf-8")
    nok = sum(x["ok"] for x in out)
    say(f"  лицо найдено на {nok} из {len(out)} кадров")
    return out


def lico_v(lc: list[dict], a: float, b: float) -> tuple[float, float, float] | None:
    """Медианное положение лица (cx, cy, высота) на отрезке [a, b] (доли кадра)."""
    sel = [x for x in lc if x["ok"] and a - 0.5 <= x["t"] <= b + 0.5]
    if not sel:
        return None
    return (float(np.median([x["cx"] for x in sel])), float(np.median([x["cy"] for x in sel])),
            float(np.median([x["fh"] for x in sel])))


# ---------- куски по кадрам ----------

def kuski_po_kadram(keep: list[tuple[float, float]], ft: np.ndarray) -> list[tuple[int, int]]:
    """Отрезки времени → номера кадров [i0, i1] включительно (каждый кусок — целые кадры)."""
    out = []
    for s, e in keep:
        i0 = int(np.searchsorted(ft, s - 1e-6))
        i1 = int(np.searchsorted(ft, e - 1e-6)) - 1
        if i1 - i0 + 1 >= 3:
            out.append((i0, i1))
    return out


def v_itoge(t: float, segs: list[tuple[int, int]], ft: np.ndarray, fps: float) -> float:
    """Время исходника → время в готовом ролике. Куски могут идти не по порядку (крючок переставлен).
    Момент вырезан — берём начало ближайшего следующего оставленного куска."""
    n, best = 0, None
    for i0, i1 in segs:
        if ft[i0] - 1e-6 <= t <= ft[i1] + 1e-6:
            return (n + int(np.searchsorted(ft, t - 1e-6) - i0)) / fps
        if ft[i0] > t and (best is None or ft[i0] < best[0]):
            best = (float(ft[i0]), n)
        n += i1 - i0 + 1
    return (best[1] if best else n) / fps


# ---------- сборка ----------

def venc(info: dict, bystro: bool) -> list[str]:
    hdr = info["trc"] in ("arib-std-b67", "smpte2084")
    if hdr:  # HDR с iPhone: сохраняем как есть (10 бит HEVC)
        return ["-c:v", "libx265", "-preset", "fast" if bystro else "medium", "-crf", "20",
                "-pix_fmt", "yuv420p10le", "-tag:v", "hvc1", "-x265-params", "log-level=error",
                "-color_primaries", info["prim"], "-color_trc", info["trc"], "-colorspace", info["space"] or "bt2020nc"]
    v = ["-c:v", "libx264", "-preset", "veryfast" if bystro else "fast", "-crf", "18", "-pix_fmt", "yuv420p"]
    if info["prim"] == "bt709":
        v += ["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709"]
    return v


def _chast(ff: str, src: Path, info: dict, ft: np.ndarray, gruppa: dict, ow: int, oh: int, out: Path,
           bystro: bool) -> None:
    """Одна часть ролика: несколько кусков подряд с одной рамкой кадра (кроп статичный, без наезда)."""
    segs = gruppa["segs"]
    eps = 0.25 / info["fps"]
    expr = "+".join(f"between(t,{ft[a] - eps:.4f},{ft[b] + eps:.4f})" for a, b in segs)
    n = sum(b - a + 1 for a, b in segs)
    x, y, w, h = gruppa["krop"]
    vf = (f"select='{expr}',setpts=N/({info['fps_str']})/TB,"
          f"crop={w}:{h}:{x}:{y},scale={ow}:{oh}:flags=lanczos,setsar=1")
    start = max(ft[segs[0][0]] - 1.0, 0)
    base = [ff, "-y", "-hide_banner", "-v", "error"]
    tail = ["-ss", f"{start:.3f}", "-copyts", "-i", src, "-map", "0:v:0", "-vf", vf, "-frames:v", n,
            *venc(info, bystro), "-r", info["fps_str"], "-fps_mode", "cfr", "-an", out]
    r = None
    if sys.platform == "darwin":  # Mac: видеоядро декодирует 4K в разы быстрее
        r = run(base + ["-hwaccel", "videotoolbox"] + tail)
    if r is None or r.returncode != 0:
        r = run(base + tail)
    if r.returncode != 0:
        sys.exit("ffmpeg не собрал часть ролика:\n" + r.stderr.decode("utf-8", "ignore")[-800:])


def _zvuk(ff: str, src: Path, info: dict, ft: np.ndarray, segs: list[tuple[int, int]]) -> np.ndarray:
    """Звук ровно под оставленные кадры, с микро-переходом на склейках (без щелчков)."""
    sr, ch, fps = info["sr"], info["ch"], info["fps"]
    nf = int(SK.FADE * sr)
    ramp = np.linspace(0, 1, nf, dtype=np.float32)[:, None]
    parts = []
    for a, b in segs:
        t0, ln = float(ft[a]), int(round((b - a + 1) / fps * sr))
        r = run([ff, "-v", "error", "-ss", f"{max(t0 - 0.5, 0):.4f}", "-i", src, "-vn", "-map", "0:a:0",
                 "-t", f"{ln / sr + 1.0:.4f}", "-ac", ch, "-ar", sr, "-f", "f32le", "-"])
        buf = np.frombuffer(r.stdout, np.float32).reshape(-1, ch)
        off = int(round((t0 - max(t0 - 0.5, 0)) * sr))
        chunk = buf[off:off + ln].copy()
        if len(chunk) < ln:
            chunk = np.vstack([chunk, np.zeros((ln - len(chunk), ch), np.float32)])
        if len(chunk) > 2 * nf:
            chunk[:nf] *= ramp
            chunk[-nf:] *= ramp[::-1]
        parts.append(chunk)
    return np.vstack(parts)


def sobrat(tl: dict, src: Path, info: dict, ft: np.ndarray, gruppy: list[dict], ow: int, oh: int, out: Path,
           bystro: bool = False, glavy_meta: str | None = None, potokov: int = 3) -> float:
    """Собрать ролик из групп кусков (у каждой группы своя статичная рамка). Возвращает длину, сек."""
    ff = tl["ffmpeg"]
    with tempfile.TemporaryDirectory(prefix="montazh_") as td:
        tmp = Path(td)
        files = [tmp / f"chast_{k:04d}.mp4" for k in range(len(gruppy))]
        with ThreadPoolExecutor(max_workers=potokov) as ex:
            list(ex.map(lambda kg: _chast(ff, src, info, ft, kg[1], ow, oh, files[kg[0]], bystro),
                        enumerate(gruppy)))
        spisok = tmp / "spisok.txt"
        spisok.write_text("".join(f"file '{f.as_posix()}'\n" for f in files), encoding="utf-8")
        all_segs = [s for g in gruppy for s in g["segs"]]
        raw = tmp / "zvuk.f32"
        _zvuk(ff, src, info, ft, all_segs).astype("<f4").tofile(raw)
        af = SK.loudnorm_args(ff, raw, info["sr"], info["ch"]) + f",aresample={info['sr']}"
        cmd = [ff, "-y", "-hide_banner", "-v", "error", "-f", "concat", "-safe", "0", "-i", spisok,
               "-f", "f32le", "-ar", info["sr"], "-ac", info["ch"], "-i", raw]
        # метаданные телефона (место, модель) не переносим; главы — из своего файла (с названиями)
        maps = ["-map", "0:v", "-map", "1:a", "-map_metadata", "-1"]
        if glavy_meta:
            meta = tmp / "glavy.txt"
            meta.write_text(glavy_meta, encoding="utf-8")
            cmd += ["-f", "ffmetadata", "-i", meta]
            maps = ["-map", "0:v", "-map", "1:a", "-map_chapters", "2", "-map_metadata", "2"]
        cmd += [*maps, "-c:v", "copy", "-af", af, "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart", "-shortest", out]
        r = run(cmd)
        if r.returncode != 0:
            sys.exit("ffmpeg не склеил части:\n" + r.stderr.decode("utf-8", "ignore")[-800:])
    return probe(tl["ffprobe"], out)["dur"]


def chistye_kuski(words: list[dict], a16: np.ndarray, a: float, b: float, pauza: float, zapas: float,
                  dubli: bool) -> tuple[list[tuple[float, float]], list, list[dict]]:
    """Склейщик на отрезке [a, b]: паузы, «э-э», дубли. Возвращает оставленные отрезки (время исходника)."""
    lw = [dict(w, s=w["s"] - a, e=w["e"] - a) for w in words if w["s"] >= a - 0.01 and w["e"] <= b + 0.01]
    hop = int(SK.SR_ASR * SK.HOP)
    db = SK.loudness_db(a16[int(a * SK.SR_ASR): int(b * SK.SR_ASR) + hop])
    if not lw or len(db) < 10:
        return [], [], []
    keep, cuts, lw, _ = SK.plan_cuts(lw, db, b - a, pauza, zapas, dubli)
    keep = [(s + a, e + a) for s, e in keep]
    cuts = [(s + a, e + a, r) for s, e, r in cuts]
    for w in lw:
        w["s"] += a
        w["e"] += a
    return keep, cuts, lw


def ochistit_mesto(path: Path) -> None:
    if path.exists():
        path.unlink()


def slug(text: str, n: int = 5) -> str:
    w = re.findall(r"[\wёЁ]+", text.lower())[:n]
    return "_".join(w)[:48] or "rolik"
