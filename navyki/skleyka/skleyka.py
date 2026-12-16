#!/usr/bin/env python3
"""Склейщик: убирает из видео паузы, «э-э» и неудачные дубли, склеивает без щелчков.

Запуск (это делает Claude по навыку skleyka):
    <python из .montazh/venv> skleyka.py "Исходники/видео.mov"
    ... --out "Готовые видео/видео_skleyka.mp4"   куда положить итог
    ... --pauza 0.4      паузы длиннее (сек) убираются
    ... --zapas 0.12     сколько тишины оставить у края слова (сек)
    ... --bez-dubley     не искать дубли
    ... --whisper        расшифровывать бесплатно на компьютере, даже если есть ключ Deepgram
    ... --tolko-plan     только расшифровка и план склеек, без сборки видео

Расшифровка: если в .env папки есть DEEPGRAM_API_KEY — Deepgram (nova-3, русский),
иначе faster-whisper `small` прямо на компьютере (модель в .montazh/modeli).
Рядом с итогом пишется отчёт <имя>_otchet.md: было/стало, что убрано, где склейки, текст итога.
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
import time
import urllib.request
from pathlib import Path

import numpy as np

SR_ASR = 16000          # частота для расшифровки и анализа громкости
HOP = 0.01              # шаг анализа громкости, сек
FADE = 0.012            # микро-переход по звуку на каждой склейке, сек
DUBL_OKNO = 20.0        # дубль ищем в пределах стольких секунд
FILLER_RE = re.compile(r"^(э+м*|м+|хм+|ээм+)$")
SVYAZKI = {"так", "ну", "вот", "и", "короче", "значит", "типа", "а"}


# ---------- где что лежит ----------

def find_root() -> Path:
    """Папка ученика: та, где лежит .montazh/instrumenty.json (ищем от текущей и от скрипта)."""
    starts = [Path.cwd(), Path(__file__).resolve().parent]
    for s in starts:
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
    if not fp:
        sys.exit("Не нашёл ffprobe рядом с ffmpeg.")
    return {"ffmpeg": ff, "ffprobe": fp, "modeli": info.get("modeli_whisper") or str(root / ".montazh" / "modeli")}


def read_env_key(root: Path, name: str) -> str | None:
    if os.environ.get(name):
        return os.environ[name].strip()
    env = root / ".env"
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


def say(msg: str) -> None:
    print(msg, flush=True)


# ---------- исходник ----------

def probe(fp: str, src: Path) -> dict:
    r = run([fp, "-v", "error", "-show_streams", "-show_format", "-of", "json", src])
    d = json.loads(r.stdout.decode("utf-8", "ignore"))
    v = next((s for s in d["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in d["streams"] if s["codec_type"] == "audio"), None)
    if v is None or a is None:
        sys.exit("В файле нет видео или звука — склеивать нечего.")
    num, den = (int(x) for x in v.get("r_frame_rate", "30/1").split("/"))
    fps = num / den if den else 30.0
    if fps > 120 or fps < 10:
        num, den = (int(x) for x in v.get("avg_frame_rate", "30/1").split("/"))
        fps = num / den
    return {
        "dur": float(d["format"]["duration"]),
        "fps": fps, "fps_str": f"{num}/{den}",
        "w": int(v["width"]), "h": int(v["height"]),
        "trc": v.get("color_transfer", ""), "prim": v.get("color_primaries", ""),
        "space": v.get("color_space", ""), "pix": v.get("pix_fmt", ""),
        "sr": int(a.get("sample_rate", 48000)), "ch": min(int(a.get("channels", 2)), 2),
    }


def frame_times(fp: str, src: Path) -> np.ndarray:
    """Время каждого кадра (по пакетам, без декодирования — быстро)."""
    r = run([fp, "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time",
             "-of", "csv=p=0", src])
    t = [float(x) for x in r.stdout.decode().split() if x.strip() not in ("", "N/A")]
    return np.array(sorted(t))


def load_audio(ff: str, src: Path, sr: int, ch: int) -> np.ndarray:
    r = run([ff, "-v", "error", "-i", src, "-vn", "-map", "0:a:0", "-ac", ch, "-ar", sr, "-f", "f32le", "-"])
    if r.returncode != 0:
        sys.exit("ffmpeg не смог прочитать звук:\n" + r.stderr.decode("utf-8", "ignore")[-800:])
    return np.frombuffer(r.stdout, np.float32).reshape(-1, ch)


# ---------- расшифровка ----------

def norm(w: str) -> str:
    w = w.lower().replace("ё", "е")
    return re.sub(r"[^\w]", "", w)


def asr_deepgram(key: str, audio16: np.ndarray) -> list[dict]:
    pcm = (np.clip(audio16, -1, 1) * 32767).astype("<i2").tobytes()
    url = ("https://api.deepgram.com/v1/listen?model=nova-3&language=ru&punctuate=true"
           "&filler_words=true&encoding=linear16&sample_rate=16000&channels=1")
    req = urllib.request.Request(url, data=pcm, method="POST",
                                 headers={"Authorization": f"Token {key}", "Content-Type": "audio/raw"})
    with urllib.request.urlopen(req, timeout=600) as resp:
        d = json.loads(resp.read().decode("utf-8"))
    words = d["results"]["channels"][0]["alternatives"][0].get("words", [])
    return [{"s": float(w["start"]), "e": float(w["end"]),
             "t": w.get("punctuated_word") or w["word"]} for w in words]


def asr_whisper(modeli: str, audio16: np.ndarray) -> list[dict]:
    os.environ.setdefault("HF_HOME", modeli)
    from faster_whisper import WhisperModel
    say("• Расшифровываю речь на компьютере (faster-whisper small)… первый раз скачается модель ~500 МБ")
    # Whisper (на faster-whisper 1.2 + PyAV 19) не умеет сам читать файлы — даём ему готовый звук массивом
    variants = [("cpu", "int8")]
    if sys.platform == "darwin" and os.environ.get("SKLEYKA_MPS", "1") == "1":
        variants.insert(0, ("mps", "float16"))  # Mac на Apple Silicon: видеоядро, в 2+ раза быстрее
    for k, (dev, ct) in enumerate(variants):
        try:
            model = WhisperModel("small", device=dev, compute_type=ct)
            # подсказка с «э-э» заставляет Whisper записывать слова-паразиты, а не проглатывать их
            segs, _ = model.transcribe(audio16, language="ru", word_timestamps=True,
                                       condition_on_previous_text=False,
                                       initial_prompt="Ээ, ну, значит... Эм, так, мм, давайте начнём.")
            out = []
            for s in segs:
                for w in s.words or []:
                    if w.word.strip():
                        out.append({"s": float(w.start), "e": float(w.end), "t": w.word.strip()})
            return out
        except Exception as e:
            if k == len(variants) - 1:
                raise
            say(f"  ({dev} не сработал: {e} — считаю на процессоре)")
    return []


# ---------- что вырезать ----------

def loudness_db(a16: np.ndarray) -> np.ndarray:
    hop = int(SR_ASR * HOP)
    n = len(a16) // hop
    fr = a16[: n * hop].reshape(n, hop)
    rms = np.sqrt((fr ** 2).mean(axis=1) + 1e-12)
    return 20 * np.log10(rms + 1e-9)


def same_word(a: str, b: str) -> bool:
    if a == b:
        return True
    if len(a) >= 4 and len(b) >= 4:
        k = 0
        for x, y in zip(a, b):
            if x != y:
                break
            k += 1
        return k >= max(4, min(len(a), len(b)) - 2)
    return False


def find_dubli(words: list[dict], idx: list[int]) -> list[tuple[int, int]]:
    """Повтор начала фразы: слова i..j-1 — неудачная попытка, с j — дубль, который оставляем.
    Лучший дубль = последний полный: все более ранние попытки человек сам оборвал, начав заново
    («э-э» внутри оставленного дубля вырезаются отдельно). Ищем в окне ~20 с. Условие строгое, чтобы не резать перечисления
    («если у вас Windows… если у вас Mac…»): совпадение ≥2 слов и оно покрывает почти всю попытку."""
    tok = [norm(words[i]["t"]) for i in idx]
    n = len(idx)
    res = []
    i = 0
    while i < n:
        best = None
        for j in range(i + 1, n):
            if words[idx[j]]["s"] - words[idx[i]]["s"] > DUBL_OKNO:
                break
            k = 0
            while j + k < n and i + k < j and same_word(tok[i + k], tok[j + k]):
                k += 1
            if k < 2:
                continue
            chars = sum(len(tok[i + m]) for m in range(k))
            frag = j - i
            if chars < 5:
                continue
            # 1) чистый повтор: «установи агента, установи агента по монтажу»
            # 2) повтор + оборванный хвост: «мы заходим в, мы заходим в код»
            # 3) длинный повтор, покрывающий почти всю попытку
            # «если у вас Mac, если у вас Linux» — не дубль: хвост «Mac» целое слово
            if (frag == k or (frag == k + 1 and len(tok[j - 1]) <= 2)
                    or (k >= 4 and k >= 0.75 * frag)):
                best = j
        if best is not None:
            res.append((i, best))
            i = best
        else:
            i += 1
    return res


def plan_cuts(words: list[dict], db: np.ndarray, dur: float, pauza: float, zapas: float, dubli: bool):
    """Возвращает (куски, которые оставляем; вырезы с причиной; слова с пометками)."""
    for w in words:
        w["n"] = norm(w["t"])
        w["why"] = "filler" if FILLER_RE.match(w["n"] or "x") else None
    real = [i for i, w in enumerate(words) if w["why"] is None and w["n"]]
    dub_groups = []
    if dubli:
        # связки («так», «ну», «вот», «и») при сравнении дублей пропускаем:
        # «создаём новую папку, называем её…» = «Так, создаём новую папку и называем её…»
        core = [i for i in real if words[i]["n"] not in SVYAZKI]
        for a, b in find_dubli(words, core):
            ids = [r for r in real if core[a] <= r < core[b]]
            for i in ids:
                words[i]["why"] = "dubl"
            dub_groups.append(ids)
    keep_ids = [i for i in real if words[i]["why"] is None]

    floor = np.percentile(db, 10)
    speech = np.percentile(db, 95)
    thr = floor + 0.4 * (speech - floor)  # тише этого — тишина, вдох, шум комнаты
    voiced = db > thr
    nfr = len(db)

    def fr(t):
        return int(min(max(t / HOP, 0), nfr - 1))

    # продлить край слова, пока звучит голос (Whisper часто ставит край раньше).
    # Короткие провалы до 0,12 с внутри слова («пожалуйс-та») перешагиваем.
    GAP = 12

    def ext_end(t, limit):
        lim, k = min(t + 0.4, limit), fr(t)
        end = t
        while k * HOP < lim and k < nfr:
            if voiced[k]:
                end = (k + 1) * HOP
                k += 1
            elif voiced[k:min(k + GAP, fr(lim) + 1)].any():
                k += 1
            else:
                break
        return max(t, min(end, lim))

    def ext_start(t, limit):
        lim, k = max(t - 0.4, limit), fr(t) - 1
        start = t
        while k >= 0 and k * HOP > lim:
            if voiced[k]:
                start = k * HOP
                k -= 1
            elif voiced[max(fr(lim), k - GAP + 1):k + 1].any():
                k -= 1
            else:
                break
        return min(t, max(start, lim))

    cuts = []  # (start, end, причина)
    # 1) между соседними оставленными словами
    prev_end = 0.0
    for n_, i in enumerate(keep_ids):
        w = words[i]
        if n_ == 0:
            s = ext_start(w["s"], 0.0)
            if s - zapas > 0.05:
                cuts.append((0.0, s - zapas, "pause"))
            prev_end = None
        else:
            p = words[keep_ids[n_ - 1]]
            between = [words[k] for k in range(keep_ids[n_ - 1] + 1, i)]
            removed = [b for b in between if b["why"]]
            lim_a = removed[0]["s"] if removed else w["s"]
            lim_b = removed[-1]["e"] if removed else p["e"]
            a = ext_end(p["e"], lim_a)
            b = ext_start(w["s"], lim_b)
            if removed:
                why = "dubl" if any(x["why"] == "dubl" for x in removed) else "filler"
                # край выреза — в стыке между оставленным и вырезанным словом, не глубже:
                # при быстрой речи (тишины нет) запас уходил в чужое слово — слышался обрывок
                r0, r1 = removed[0]["s"], removed[-1]["e"]
                cs = (a + r0) / 2 if r0 - a < 2 * zapas else a + zapas
                ce = (r1 + b) / 2 if b - r1 < 2 * zapas else b - zapas
                if ce - cs > 0.1:
                    cuts.append((cs, ce, why))
            elif b - a > pauza:
                cuts.append((a + zapas, b - zapas, "pause"))
        prev_end = w["e"]
    if keep_ids:
        e = ext_end(words[keep_ids[-1]]["e"], dur)
        if dur - (e + zapas) > 0.05:
            cuts.append((e + zapas, dur, "pause"))
    else:
        return [], [], words, dub_groups

    # 2) тишина внутри «растянутых» слов (Whisper иногда тянет слово через паузу)
    run_start = None
    for k in range(nfr + 1):
        v = voiced[k] if k < nfr else True
        if not v and run_start is None:
            run_start = k
        elif v and run_start is not None:
            s, e = run_start * HOP, k * HOP
            if e - s > pauza + 0.1:
                cuts.append((s + zapas, e - zapas, "pause"))
            run_start = None

    # объединяем пересечения; причина: дубль > паразит > пауза
    rank = {"dubl": 3, "filler": 2, "pause": 1}
    cuts = sorted((max(0.0, s), min(dur, e), r) for s, e, r in cuts if e - s > 0.03)
    merged = []
    for s, e, r in cuts:
        if merged and s <= merged[-1][1] + 0.08:
            ps, pe, pr = merged[-1]
            merged[-1] = (ps, max(pe, e), pr if rank[pr] >= rank[r] else r)
        else:
            merged.append((s, e, r))

    # край выреза не должен попадать в звучащий звук (хвост слова, вдох): двигаем его в тишину,
    # не дальше 0,3 с. Для дублей и паразитов край не двигаем — иначе вернётся вырезанное.
    def quiet_after(t, lim):
        k, lim = fr(t), min(lim, t + 0.3)
        while k * HOP < lim:
            if not voiced[k:k + 3].any():
                return k * HOP + 0.03
            k += 1
        return None

    def quiet_before(t, lim):
        k, lim = fr(t), max(lim, t - 0.3)
        while k * HOP > lim:
            if not voiced[max(k - 3, 0):k].any():
                return k * HOP - 0.03
            k -= 1
        return None

    def softest(t, span=0.03):  # самый тихий момент рядом — там и режем
        a_, b_ = fr(t - span), fr(t + span) + 1
        return (a_ + int(np.argmin(db[a_:b_]))) * HOP if b_ > a_ else t

    fixed = []
    for s, e, r in merged:
        if r == "pause":
            if s > 0 and voiced[fr(s)]:
                q = quiet_after(s, e - 0.1)
                s = q if q is not None else s
            if e < dur and voiced[fr(e)]:
                q = quiet_before(e, s + 0.1)
                e = q if q is not None else e
        s2 = softest(s) if s > 0 else s
        e2 = softest(e) if e < dur else e
        if e2 - s2 > 0.05:
            s, e = s2, e2
        if e - s > 0.1:
            fixed.append((s, e, r))
    merged = fixed

    keep = []
    t = 0.0
    for s, e, _ in merged:
        if s - t > 0.06:
            keep.append((t, s))
        t = e
    if dur - t > 0.06:
        keep.append((t, dur))
    return keep, merged, words, dub_groups


# ---------- сборка ----------

def snap_to_frames(keep, ft: np.ndarray, fps: float):
    """Каждый кусок — целое число кадров; звук берём ровно под эти кадры, чтобы не уплыла синхронизация."""
    out = []
    for s, e in keep:
        sel = np.where((ft >= s) & (ft < e))[0]
        if len(sel) < 3:
            continue
        out.append((float(ft[sel[0]]), float(ft[sel[-1]]), len(sel)))
    return out


def build_audio(audio: np.ndarray, sr: int, segs, fps: float) -> np.ndarray:
    parts = []
    nf = int(FADE * sr)
    ramp = np.linspace(0, 1, nf, dtype=np.float32)[:, None]
    for first, _last, n in segs:
        a0 = int(round(first * sr))
        ln = int(round(n / fps * sr))
        chunk = audio[a0:a0 + ln].copy()
        if len(chunk) < ln:
            chunk = np.vstack([chunk, np.zeros((ln - len(chunk), audio.shape[1]), np.float32)])
        if len(chunk) > 2 * nf:
            chunk[:nf] *= ramp
            chunk[-nf:] *= ramp[::-1]
        parts.append(chunk)
    return np.vstack(parts)


def loudnorm_args(ff: str, raw: Path, sr: int, ch: int) -> str:
    r = run([ff, "-hide_banner", "-f", "f32le", "-ar", sr, "-ac", ch, "-i", raw,
             "-af", "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"])
    txt = r.stderr.decode("utf-8", "ignore")
    m = json.loads(txt[txt.rfind("{"): txt.rfind("}") + 1])
    return ("loudnorm=I=-14:TP=-1.5:LRA=11:linear=true:"
            f"measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}:"
            f"measured_thresh={m['input_thresh']}:offset={m['target_offset']}")


def encode(ff: str, src: Path, raw: Path, info: dict, segs, out: Path, tmp: Path, bystro: bool) -> None:
    eps = 0.25 / info["fps"]
    expr = "+".join(f"between(t,{f - eps:.4f},{l + eps:.4f})" for f, l, _ in segs)
    graph = (f"[0:v:0]select='{expr}',setpts=N/({info['fps_str']})/TB[v];"
             f"[1:a]{loudnorm_args(ff, raw, info['sr'], info['ch'])},aresample={info['sr']}[a]")
    gfile = tmp / "graph.txt"
    gfile.write_text(graph, encoding="utf-8")
    hdr = info["trc"] in ("arib-std-b67", "smpte2084")
    if hdr:  # HDR с iPhone: сохраняем как есть (10 бит HEVC), без «выцветания»
        venc = ["-c:v", "libx265", "-preset", "fast" if bystro else "medium", "-crf", "20",
                "-pix_fmt", "yuv420p10le", "-tag:v", "hvc1",
                "-color_primaries", info["prim"], "-color_trc", info["trc"], "-colorspace", info["space"] or "bt2020nc"]
    else:
        venc = ["-c:v", "libx264", "-preset", "veryfast" if bystro else "fast", "-crf", "18",
                "-pix_fmt", "yuv420p"]
        if info["prim"] == "bt709":
            venc += ["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709"]
    # ffmpeg 7+ читает граф из файла через «-/filter_complex», старые версии — через «-filter_complex_script»
    ver = run([ff, "-hide_banner", "-version"]).stdout.decode("utf-8", "ignore")
    mv = re.search(r"version\s+n?(\d+)", ver)
    graf_opt = "-/filter_complex" if (mv and int(mv.group(1)) >= 7) else "-filter_complex_script"
    cmd = [ff, "-y", "-hide_banner", "-v", "error", "-stats",
           "-i", src, "-f", "f32le", "-ar", info["sr"], "-ac", info["ch"], "-i", raw,
           graf_opt, gfile, "-map", "[v]", "-map", "[a]",
           *venc, "-r", info["fps_str"], "-fps_mode", "cfr",
           "-c:a", "aac", "-b:a", "192k", "-map_metadata", "-1", "-movflags", "+faststart", "-shortest", out]
    r = subprocess.run([str(c) for c in cmd])
    if r.returncode != 0:
        sys.exit("ffmpeg не собрал видео — пришли Claude текст ошибки выше.")


def measure_lufs(ff: str, path: Path) -> float | None:
    r = run([ff, "-hide_banner", "-i", path, "-vn", "-af", "loudnorm=print_format=json", "-f", "null", "-"])
    txt = r.stderr.decode("utf-8", "ignore")
    try:
        return float(json.loads(txt[txt.rfind("{"): txt.rfind("}") + 1])["input_i"])
    except Exception:
        return None


# ---------- отчёт ----------

def mmss(t: float) -> str:
    return f"{int(t // 60)}:{t % 60:04.1f}"


def report(path: Path, src: Path, out: Path, engine: str, info: dict, segs, cuts, words, dub_groups,
           out_dur: float, lufs: float | None, pauza: float, zapas: float) -> str:
    n_p = sum(1 for c in cuts if c[2] == "pause")
    t_p = sum(e - s for s, e, r in cuts if r == "pause")
    fillers = [w for w in words if w["why"] == "filler"]
    kept_text = " ".join(w["t"] for w in words if w["why"] is None and w.get("n"))
    lines = [
        f"# Склейка: {src.name}",
        "",
        f"- Итог: `{out.name}`",
        f"- Расшифровка: {engine}",
        f"- Было: **{mmss(info['dur'])}** → стало: **{mmss(out_dur)}** "
        f"(минус {mmss(info['dur'] - out_dur)}, {100 * (1 - out_dur / info['dur']):.0f}%)",
        f"- Убрано пауз длиннее {pauza:g} с: **{n_p}** (≈{t_p:.0f} с тишины); у края слов оставлено по {zapas:g} с",
        f"- Убрано слов-паразитов («э», «ээ», «эм», «мм»): **{len(fillers)}**",
        f"- Убрано неудачных дублей (оставлен последний): **{len(dub_groups)}**",
        f"- Склеек: {max(len(segs) - 1, 0)}, на каждой микро-переход звука {int(FADE * 1000)} мс (без щелчков)",
        f"- Видео: {info['w']}×{info['h']}, {info['fps']:.2f} к/с — как в исходнике",
        f"- Громкость: {lufs:.1f} LUFS (цель −14)" if lufs is not None else "- Громкость: выровнена к −14 LUFS",
        "",
    ]
    if dub_groups:
        lines += ["## Вырезанные дубли (неудачная попытка → что осталось)", ""]
        for ids in dub_groups:
            tail = " ".join(w["t"] for w in words[ids[-1] + 1:] if w["why"] is None and w.get("n"))
            tail = " ".join(tail.split()[:6])
            lines.append(f"- {mmss(words[ids[0]]['s'])}: ~~{' '.join(words[i]['t'] for i in ids)}~~ → {tail}…")
        lines.append("")
    if fillers:
        lines += ["## Слова-паразиты", "", ", ".join(f"{mmss(w['s'])} «{w['t']}»" for w in fillers), ""]
    lines += ["## Склейки — где послушать", "",
              "| В итоге | В исходнике вырезано | Что убрано |", "|---|---|---|"]
    names = {"pause": "пауза", "filler": "паразит", "dubl": "дубль"}
    t_out = 0.0
    cut_iter = iter(cuts)
    for k, (f, l, n) in enumerate(segs):
        t_out += n / info["fps"]
        if k < len(segs) - 1:
            nxt_first = segs[k + 1][0]
            inside = [c for c in cuts if c[0] < nxt_first and c[1] > l]
            what = ", ".join(sorted({names[c[2]] for c in inside})) or "пауза"
            lines.append(f"| {mmss(t_out)} | {mmss(l)}–{mmss(nxt_first)} ({nxt_first - l:.1f} с) | {what} |")
    lines += ["", "## Текст итога (автоматическая расшифровка, возможны ошибки в словах)", "", kept_text, ""]
    txt = "\n".join(x for x in lines if x is not None)
    path.write_text(txt, encoding="utf-8")
    return txt


# ---------- главное ----------

def main() -> None:
    ap = argparse.ArgumentParser(description="Склейщик: убирает паузы, «э-э» и дубли.")
    ap.add_argument("video")
    ap.add_argument("--out")
    ap.add_argument("--pauza", type=float, default=0.4)
    ap.add_argument("--zapas", type=float, default=0.12)
    ap.add_argument("--bez-dubley", action="store_true")
    ap.add_argument("--whisper", action="store_true")
    ap.add_argument("--bystro", action="store_true", help="быстрее собрать, чуть хуже качество")
    ap.add_argument("--tolko-plan", action="store_true")
    a = ap.parse_args()

    root = find_root()
    tl = tools(root)
    src = Path(a.video).expanduser().resolve()
    if not src.exists():
        sys.exit(f"Нет файла: {src}")
    if a.out:
        out = Path(a.out).expanduser().resolve()
    else:
        gotovo = root / "Готовые видео"
        gotovo.mkdir(exist_ok=True)
        out = gotovo / f"{src.stem}_skleyka.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)
    rep = out.with_name(out.stem + "_otchet.md")
    t0 = time.time()

    info = probe(tl["ffprobe"], src)
    say(f"• Исходник: {src.name}, {mmss(info['dur'])}, {info['w']}×{info['h']}")
    a16 = load_audio(tl["ffmpeg"], src, SR_ASR, 1)[:, 0]

    key = None if a.whisper else read_env_key(root, "DEEPGRAM_API_KEY")
    words, engine = None, ""
    if key:
        try:
            say("• Расшифровываю через Deepgram (nova-3)…")
            words, engine = asr_deepgram(key, a16), "Deepgram nova-3"
        except Exception as e:
            say(f"  Deepgram не ответил ({e}) — расшифрую бесплатно на компьютере.")
    if words is None:
        words, engine = asr_whisper(tl["modeli"], a16), "faster-whisper small (на компьютере)"
    if not words:
        sys.exit("Речь не найдена — склеивать по словам нечего.")

    db = loudness_db(a16)
    keep, cuts, words, dub_groups = plan_cuts(words, db, info["dur"], a.pauza, a.zapas, not a.bez_dubley)
    segs = snap_to_frames(keep, frame_times(tl["ffprobe"], src), info["fps"])
    out_dur = sum(n for *_, n in segs) / info["fps"]
    say(f"• План: {len(segs)} кусков, {mmss(info['dur'])} → {mmss(out_dur)}")

    if a.tolko_plan:
        plan = out.with_name(out.stem + "_plan.json")
        plan.write_text(json.dumps({"segs": segs, "cuts": cuts, "words": words}, ensure_ascii=False, indent=1),
                        encoding="utf-8")
        say(f"• План записан: {plan}")
        return

    with tempfile.TemporaryDirectory(prefix="skleyka_") as td:
        tmp = Path(td)
        audio = load_audio(tl["ffmpeg"], src, info["sr"], info["ch"])
        raw = tmp / "zvuk.f32"
        build_audio(audio, info["sr"], segs, info["fps"]).astype("<f4").tofile(raw)
        del audio
        say("• Собираю видео (для 4K это может занять несколько минут)…")
        encode(tl["ffmpeg"], src, raw, info, segs, out, tmp, a.bystro)

    lufs = measure_lufs(tl["ffmpeg"], out)
    real_dur = probe(tl["ffprobe"], out)["dur"]
    report(rep, src, out, engine, info, segs, cuts, words, dub_groups, real_dur, lufs, a.pauza, a.zapas)
    n_f = sum(1 for w in words if w["why"] == "filler")
    say("")
    say(f"Готово за {int(time.time() - t0)} с: {mmss(info['dur'])} → {mmss(real_dur)}")
    say(f"  пауз убрано: {sum(1 for c in cuts if c[2] == 'pause')}, паразитов: {n_f}, дублей: {len(dub_groups)}")
    say(f"  видео: {out}")
    say(f"  отчёт: {rep}")


if __name__ == "__main__":
    main()
