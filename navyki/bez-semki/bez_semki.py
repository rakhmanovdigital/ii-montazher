#!/usr/bin/env python3
"""Видео без съёмки: продающий ролик целиком из кода. Сценарий по фразам → озвучка ElevenLabs → под каждую фразу
сцена, которую рисует браузер (телефон с лентой, переписка, календарь записи, цифры, шаги, чек, призыв) →
субтитры, музыка тише голоса, проверка каждого кадра. Ни камеры, ни записи экрана, ни генерации видео.

Запуск (это делает Claude по навыку bez-semki):
    <python> bez_semki.py golosa                     голоса аккаунта ElevenLabs (свой клон — первым)
    <python> bez_semki.py balans                     сколько кредитов ElevenLabs осталось
    <python> bez_semki.py obzor                      что лежит в «Исходниках» (фото работ ученика): лист превью
    <python> bez_semki.py klon "Мой голос" запись.m4a  быстрый клон СВОЕГО голоса из записи 1–2 мин (тариф Starter)
    <python> bez_semki.py golos  plan.json           только озвучка (проверить голос и длину)
    <python> bez_semki.py proba  plan.json           озвучка + пробные кадры каждой сцены (лист) + проверка, без видео
    <python> bez_semki.py sborka plan.json           озвучка (если ещё нет) + сборка ролика
        --bez-titrov   без субтитров (их потом сделает навык subtitry в стиле ученика)
        --zanovo-golos озвучить заново, даже если текст не менялся (тратит кредиты)
        --itog-lufs N  громкость всего ролика (по умолчанию −14 — норма площадок; соотношение голос/музыка то же)

Ключ: строка ELEVENLABS_API_KEY=... в .env папки ученика (или переменная окружения). Голос — "golos": {"voice_id"}
в plan.json или ELEVENLABS_VOICE_ID=... в .env. Ключ нигде не печатается.
Наружу уходит только текст сценария (и запись голоса — только командой klon) — на api.elevenlabs.io.
Кадры рисует браузер площадки (playwright, ставится в уроке 1). Звук: голос −16 LUFS, музыка на 18 дБ тише,
весь ролик −14. Mac, Windows, Linux.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

FPS = 30
LEAD = 0.35        # тишина перед первой фразой, сек
TAIL = 1.4         # картинка держится после последнего слова (призыв дочитывают), сек
GOLOS_LUFS = -16.0  # голос выравниваем отдельно, музыку ставим на 18 дБ тише голоса
ITOG_LUFS = -14.0   # потом весь ролик одним усилением — к норме Instagram/YouTube (0 = не трогать)
API_HOST = "api.elevenlabs.io"
API = f"https://{API_HOST}/v1"
MODELI = ["eleven_v4", "eleven_v3", "eleven_multilingual_v2"]
FOTO = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".bmp", ".tif", ".tiff"}
VIDEO = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"}
ZVUK = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}
FORMATY = {"9:16": (1080, 1920), "16:9": (1920, 1080), "4:5": (1080, 1350), "1:1": (1080, 1080)}
SHRIFTY = [
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/Library/Fonts/Arial Bold.ttf",
    "/System/Library/Fonts/Supplemental/Verdana Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/verdanab.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
]
SCENY = ["kryuchok", "lenta", "direkt", "kalendar", "schetchik", "shagi", "chek", "prizyv", "tekst", "foto"]

# темы: тёмная (как реклама с жёлтым) и светлая (салоны, кафе). Любой цвет можно переписать в "stil" плана.
TEMY = {
    "temnaya": {"fon": "#0E0F12", "karta": "#1B1D23", "tekst": "#F5F5F2", "akcent": "#FFD60A", "akcent_tekst": "#111111",
                "ok": "#45D483", "stop": "#FF5A5F", "setka": "rgba(255,255,255,.05)", "svechenie": "rgba(255,214,10,.16)",
                "ramka": "#2A2C33", "ekran": "#121318", "ekran_tekst": "#F2F2F2", "skelet": "#262830",
                "knopka": "#1F3B66", "knopka_tekst": "#FFFFFF", "pustoj": "#5B5E68",
                "sub_fon": "rgba(10,10,12,.82)", "sub_tekst": "#FFFFFF", "ten": ".5"},
    "svetlaya": {"fon": "#FFF4F6", "karta": "#FFFFFF", "tekst": "#2B1B22", "akcent": "#E5487F", "akcent_tekst": "#FFFFFF",
                 "ok": "#3DCB8A", "stop": "#E5484D", "setka": "rgba(229,72,127,.07)", "svechenie": "rgba(229,72,127,.14)",
                 "ramka": "#2B1B22", "ekran": "#FFFFFF", "ekran_tekst": "#2B1B22", "skelet": "#F1E4E9",
                 "knopka": "#E5487F", "knopka_tekst": "#FFFFFF", "pustoj": "#C9B9C0",
                 "sub_fon": "rgba(43,27,34,.86)", "sub_tekst": "#FFFFFF", "ten": ".18"},
}

def say(msg: str) -> None:
    print(msg, flush=True)


def run(cmd, **kw):
    return subprocess.run([str(c) for c in cmd], capture_output=True, **kw)


# ---------- где что лежит ----------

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
    if not ff or not Path(ff).exists():
        sys.exit("Не нашёл ffmpeg. Сначала поставь площадку монтажа (ii-montazher).")
    fp = info.get("ffprobe") or shutil.which("ffprobe")
    if not fp or not Path(fp).exists():
        cand = Path(ff).with_name("ffprobe" + (".exe" if os.name == "nt" else ""))
        fp = str(cand) if cand.exists() else None
    if not fp:
        sys.exit("Не нашёл ffprobe рядом с ffmpeg.")
    return {"ffmpeg": ff, "ffprobe": fp}


def read_env(root: Path, name: str) -> str | None:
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


def isxodniki(root: Path) -> Path:
    return root / "Исходники"


def najti(root: Path, name: str) -> Path:
    """Файл кадра/музыки: как написан, или в «Исходниках», или по имени без расширения."""
    for base in [Path(name).expanduser(), root / name, isxodniki(root) / name]:
        if base.exists():
            return base.resolve()
    stem = Path(name).stem.lower()
    for p in sorted(isxodniki(root).rglob("*")):
        if p.is_file() and p.stem.lower() == stem:
            return p.resolve()
    sys.exit(f"Не нашёл файл «{name}» — проверь имя в plan.json (список: команда obzor).")


# ---------- ElevenLabs ----------

def el_key(root: Path) -> str:
    k = read_env(root, "ELEVENLABS_API_KEY")
    if not k:
        sys.exit("Нет ключа ElevenLabs. В файле .env папки должна быть строка ELEVENLABS_API_KEY=ваш_ключ "
                 "(как получить — в материалах урока «Видео без съёмки»).")
    return k


def el_call(path: str, key: str, body=None, query=None, raw=False, data=None, ctype="application/json",
            timeout=300):
    url = API + path + ("?" + urllib.parse.urlencode(query) if query else "")
    if urllib.parse.urlparse(url).hostname != API_HOST:
        sys.exit("Адрес не ElevenLabs — отправка остановлена.")
    if body is not None:
        data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST" if data is not None else "GET",
                                 headers={"xi-api-key": key, "Content-Type": ctype})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            payload = r.read()
            return payload if raw else json.loads(payload.decode("utf-8"))
    except urllib.error.HTTPError as e:
        det = e.read().decode("utf-8", "replace")[:400]
        if e.code == 401:
            sys.exit("ElevenLabs не принял ключ (401). Проверь строку ELEVENLABS_API_KEY в .env "
                     "и что у ключа есть доступ к Text to Speech и Voices.")
        if e.code in (402, 429) and ("quota" in det.lower() or "credit" in det.lower()):
            sys.exit("Кончились кредиты ElevenLabs — проверь balans или тариф на elevenlabs.io.")
        if "can_not_use_instant_voice_cloning" in det or ("clon" in det.lower() and e.code in (401, 403)):
            sys.exit("Клон голоса на этом тарифе недоступен: быстрый клон открывается с тарифа Starter.")
        sys.exit(f"ElevenLabs ответил ошибкой {e.code}: {det}")
    except urllib.error.URLError as e:
        sys.exit(f"Не достучался до ElevenLabs: {e.reason}. Проверь интернет и повтори.")


def el_model(key: str, want: str | None) -> str:
    if want:
        return want
    try:
        ids = [m.get("model_id") for m in el_call("/models", key) if m.get("can_do_text_to_speech", True)]
    except SystemExit:
        ids = []
    for m in MODELI:
        if m in ids:
            return m
    return "eleven_multilingual_v2"


def cmd_golosa(root: Path) -> None:
    key = el_key(root)
    vs = el_call("/voices", key).get("voices", [])
    def own(v):  # свой клон: быстрый (cloned) или профессиональный, сделанный в этом аккаунте
        return v.get("is_owner", v.get("category") == "cloned") and v.get("category") in ("cloned", "professional")
    vs.sort(key=lambda v: (0 if own(v) else 1, v.get("name", "")))
    default = read_env(root, "ELEVENLABS_VOICE_ID")
    say("Голоса аккаунта (свои клоны — сверху):")
    for v in vs:
        lab = v.get("labels") or {}
        mark = "  ← голос по умолчанию" if v["voice_id"] == default else ""
        kind = ("мой клон" + (" (проф.)" if v.get("category") == "professional" else "")) if own(v) else \
            {"premade": "готовый голос", "professional": "из библиотеки", "generated": "сгенерирован"}.get(
                v.get("category"), v.get("category"))
        say(f"  {v['voice_id']}  {v.get('name')}  · {kind} · {lab.get('gender', '')} {lab.get('language', '')}{mark}")


def cmd_balans(root: Path) -> None:
    s = el_call("/user/subscription", el_key(root))
    used, lim = s.get("character_count", 0), s.get("character_limit", 0)
    say(f"Тариф: {s.get('tier')} · потрачено {used} из {lim} кредитов · осталось {lim - used} "
        f"(≈{(lim - used) / 1000:.0f} мин озвучки)")


def cmd_klon(root: Path, tl: dict, name: str, files: list[str]) -> None:
    key = el_key(root)
    with tempfile.TemporaryDirectory(prefix="klon_") as td:
        parts = []
        boundary = uuid.uuid4().hex
        for k, v in {"name": name, "remove_background_noise": "true",
                     "description": "Мой голос (быстрый клон)"}.items():
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
        total = 0.0
        for i, f in enumerate(files):
            src = najti(root, f)
            mp3 = Path(td) / f"golos-{i}.mp3"
            r = run([tl["ffmpeg"], "-y", "-v", "error", "-i", src, "-vn", "-ac", "1", "-ar", "44100",
                     "-b:a", "192k", mp3])
            if r.returncode != 0:
                sys.exit(f"Не смог достать звук из {src.name}.")
            total += probe_dur(tl, mp3)
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="files"; filename="{mp3.name}"'
                         f'\r\nContent-Type: audio/mpeg\r\n\r\n'.encode() + mp3.read_bytes() + b"\r\n")
        parts.append(f"--{boundary}--\r\n".encode())
        if total < 10:
            sys.exit(f"Записи всего {total:.0f} с — для клона нужно минимум 10 с, лучше 1–2 минуты.")
        say(f"• Отправляю в ElevenLabs запись голоса ({total:.0f} с) для клона «{name}»…")
        res = el_call("/voices/add", key, data=b"".join(parts),
                      ctype=f"multipart/form-data; boundary={boundary}")
    vid = res.get("voice_id")
    say(f"Готово: клон «{name}», voice_id {vid}")
    say(f"Чтобы ролики шли этим голосом по умолчанию, добавь в .env строку: ELEVENLABS_VOICE_ID={vid}")


# ---------- план ----------

def load_plan(path: Path) -> dict:
    if not path.exists():
        sys.exit(f"Нет файла плана: {path}")
    plan = json.loads(path.read_text(encoding="utf-8"))
    if not plan.get("frazy"):
        sys.exit("В плане нет фраз (поле \"frazy\").")
    plan.setdefault("nazvanie", path.stem)
    plan.setdefault("format", "9:16")
    if plan["format"] not in FORMATY:
        sys.exit(f"Формат {plan['format']} не знаю. Можно: {', '.join(FORMATY)}.")
    return plan


# ---------- озвучка ----------

TAG_RE = re.compile(r"\[[^\]]*\]")


def golos(root: Path, tl: dict, plan: dict, zanovo: bool = False) -> dict:
    g = plan.get("golos") or {}
    voice = g.get("voice_id") or plan.get("voice_id") or read_env(root, "ELEVENLABS_VOICE_ID")
    if not voice:
        sys.exit("Не выбран голос. Запусти команду golosa, выбери voice_id и впиши его в plan.json "
                 "(\"golos\": {\"voice_id\": \"…\"}) или строкой ELEVENLABS_VOICE_ID=… в .env.")
    texts = [f["tekst"].strip() for f in plan["frazy"]]
    text, spans = "", []
    for t in texts:
        if text:
            text += " "
        spans.append((len(text), len(text) + len(t)))
        text += t
    settings = {"stability": g.get("stability", 0.5), "similarity_boost": g.get("similarity", 0.75),
                "style": g.get("style", 0.0), "speed": g.get("speed", 1.0)}
    wd = root / ".montazh" / "bez-semki" / "golosa"   # озвучки по тексту+голосу: другое имя ролика — не тратим
    wd.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha1(json.dumps([text, voice, settings, g.get("model"), g.get("yazyk", "ru")],
                                ensure_ascii=False).encode()).hexdigest()[:12]
    mp3, js = wd / f"{h}.mp3", wd / f"{h}.json"
    if not zanovo and js.exists() and mp3.exists():
        old = json.loads(js.read_text(encoding="utf-8"))
        say(f"• Озвучка уже есть (текст не менялся) — кредиты не трачу. Длина {old['dlina']:.1f} с")
        return old
    key = el_key(root)
    model = el_model(key, g.get("model"))
    body = {"text": text, "model_id": model, "voice_settings": settings}
    if g.get("yazyk", "ru"):
        body["language_code"] = g.get("yazyk", "ru")
    say(f"• Озвучиваю в ElevenLabs: {len(text)} знаков ≈ {len(text)} кредитов · модель {model}")
    res = el_call(f"/text-to-speech/{voice}/with-timestamps", key, body=body,
                  query={"output_format": "mp3_44100_128"})
    mp3.write_bytes(base64.b64decode(res["audio_base64"]))
    al = res.get("alignment") or res.get("normalized_alignment")
    chars = al["characters"]
    st, en = al["character_start_times_seconds"], al["character_end_times_seconds"]
    if len(chars) != len(text):  # сервис переписал текст (цифры словами и т.п.) — растягиваем по пропорции
        k = len(chars) / max(len(text), 1)
        spans_al = [(int(a * k), max(int(b * k), int(a * k) + 1)) for a, b in spans]
    else:
        spans_al = spans
    in_tag = [False] * len(chars)
    depth = False
    for i, c in enumerate(chars):
        if c == "[":
            depth = True
        in_tag[i] = depth
        if c == "]":
            depth = False
    words, cur = [], None
    for i, (c, a, b) in enumerate(zip(chars, st, en)):
        if c.isspace() or in_tag[i]:
            if cur:
                words.append(cur)
                cur = None
            continue
        if cur is None:
            cur = {"w": c, "s": float(a), "e": float(b), "i": i}
        else:
            cur["w"] += c
            cur["e"] = float(b)
    if cur:
        words.append(cur)
    # слова без букв (тире) оставляем: по ним титры понимают, где пауза в мысли
    frazy = []
    for k, (a, b) in enumerate(spans_al):
        ws = [w for w in words if a <= w["i"] < b]
        if not ws:
            sys.exit(f"Фраза {k + 1} не прозвучала в озвучке — проверь её текст.")
        for w in ws:
            w["f"] = k
        wl = [w for w in ws if re.search(r"\w", w["w"])] or ws
        frazy.append({"s": wl[0]["s"], "e": wl[-1]["e"], "tekst": TAG_RE.sub("", texts[k]).strip()})
    dlina = probe_dur(tl, mp3)
    out = {"hash": h, "mp3": str(mp3), "voice_id": voice, "model": model, "znakov": len(text), "dlina": dlina,
           "frazy": frazy, "slova": words}
    js.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    say(f"• Озвучка готова: {dlina:.1f} с, {len(frazy)} фраз")
    return out

# ---------- исходники ----------

def probe_dur(tl: dict, path: Path) -> float:
    r = run([tl["ffprobe"], "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path])
    try:
        return float(r.stdout.decode().strip().splitlines()[0])
    except Exception:
        return 0.0


def open_image(tl: dict, path: Path) -> Image.Image:
    try:
        im = Image.open(path)
        im = ImageOps.exif_transpose(im)
        return im.convert("RGB")
    except Exception:  # HEIC и редкие форматы — через ffmpeg
        with tempfile.TemporaryDirectory() as td:
            png = Path(td) / "k.png"
            r = run([tl["ffmpeg"], "-y", "-v", "error", "-i", path, "-frames:v", "1", png])
            if r.returncode != 0 or not png.exists():
                sys.exit(f"Не смог открыть картинку {path.name} — пересохрани её как JPG.")
            return Image.open(png).convert("RGB")


def media_list(root: Path) -> list[Path]:
    src = isxodniki(root)
    if not src.exists():
        sys.exit("Нет папки «Исходники». Положи туда фото и видео для ролика.")
    return [p for p in sorted(src.rglob("*")) if p.is_file() and not p.name.startswith(".")
            and p.suffix.lower() in FOTO | VIDEO | ZVUK]


def est_kirillica(ft) -> bool:
    """Шрифт правда рисует русские буквы (а не квадратики)?"""
    def pic(t):
        im = Image.new("L", (120, 60))
        ImageDraw.Draw(im).text((4, 4), t, font=ft, fill=255)
        return im.tobytes()
    return pic("ЖЯ") != pic("\uE000\uE000")


def font(size: int, path: str | None = None):
    for f in ([path] if path else []) + SHRIFTY:
        idx = 0
        if f and "#" in f:
            f, n = f.rsplit("#", 1)
            idx = int(n) if n.isdigit() else 0
        if f and Path(f).exists():
            try:
                ft = ImageFont.truetype(f, size, index=idx)
            except Exception:
                continue
            if est_kirillica(ft):
                return ft
    return ImageFont.load_default(size=size)


def cmd_obzor(root: Path, tl: dict) -> None:
    files = media_list(root)
    if not files:
        sys.exit("В «Исходниках» пусто. Положи туда фото и видео (и музыку, если нужна).")
    od = root / ".montazh" / "bez-semki" / "obzor"
    od.mkdir(parents=True, exist_ok=True)
    for old in od.glob("obzor-*.jpg"):
        old.unlink()
    TW, TH, COLS = 300, 300, 4
    kart = [p for p in files if p.suffix.lower() in FOTO | VIDEO]
    rows = []
    tiles = []
    for n, p in enumerate(files, 1):
        ext = p.suffix.lower()
        rel = p.relative_to(isxodniki(root)).as_posix()
        if ext in ZVUK:
            rows.append(f"  {n:>2}. {rel} — музыка/звук, {probe_dur(tl, p):.0f} с")
            continue
        if ext in VIDEO:
            info = probe_video(tl, p)
            with tempfile.TemporaryDirectory() as td:
                jp = Path(td) / "k.jpg"
                run([tl["ffmpeg"], "-y", "-v", "error", "-ss", f"{info['dur'] / 2:.2f}", "-i", p,
                     "-frames:v", "1", jp])
                im = Image.open(jp).convert("RGB") if jp.exists() else Image.new("RGB", (TW, TH))
            kind = f"видео {info['dur']:.1f} с"
            w, h = info["w"], info["h"]
        else:
            im = open_image(tl, p)
            w, h = im.size
            kind = "фото"
        ori = "вертикальное" if h > w * 1.1 else ("горизонтальное" if w > h * 1.1 else "квадратное")
        rows.append(f"  {n:>2}. {rel} — {kind}, {w}×{h}, {ori}")
        im.thumbnail((TW, TH - 34))
        tile = Image.new("RGB", (TW, TH), (24, 24, 24))
        tile.paste(im, ((TW - im.width) // 2, 34 + (TH - 34 - im.height) // 2))
        d = ImageDraw.Draw(tile)
        d.text((8, 6), f"{n}. {rel[:26]}" + (" ▶" if ext in VIDEO else ""), fill=(255, 230, 80), font=font(20))
        tiles.append(tile)
    per = COLS * 3
    for s in range(0, len(tiles), per):
        chunk = tiles[s:s + per]
        sheet = Image.new("RGB", (COLS * TW, math.ceil(len(chunk) / COLS) * TH), (0, 0, 0))
        for i, t in enumerate(chunk):
            sheet.paste(t, ((i % COLS) * TW, (i // COLS) * TH))
        sheet.save(od / f"obzor-{s // per + 1}.jpg", quality=85)
    say(f"Исходники: {len(kart)} кадров (фото и видео), {len(files) - len(kart)} звуковых файлов")
    say("\n".join(rows))
    say("Листы с превью (посмотри их, прежде чем раскладывать кадры по фразам):")
    for p in sorted(od.glob("obzor-*.jpg")):
        say(f"  {p}")


# ---------- субтитры ----------

SLUZHEBNYE = {"и", "а", "но", "в", "во", "на", "с", "со", "к", "ко", "у", "о", "об", "от", "до", "по", "за", "из",
              "для", "не", "ни", "что", "как", "это", "я", "мы", "вы", "он", "она", "его", "мой", "моим", "под", "над",
              "при", "про", "без", "через", "или", "же", "бы", "ли", "все", "весь", "каждый", "каждую", "свой",
              "the", "a", "an", "to", "of", "and", "in", "on", "for", "with", "my", "is"}


def zamenit_v_titrah(slova: list[dict], zamena: dict) -> list[dict]:
    """Голос читает словами, а в титрах — цифры и бренд: {"Утро плюс": "Утро+", "восьми": "8"}.
    Несколько слов подряд склеиваются в одно (время — от первого до последнего).
    Замена из нескольких слов («с 8 до 11») идёт отдельным титром — не рвётся и не тянет соседей."""
    if not zamena:
        return slova
    def n(t):
        return re.sub(r"[^\w]", "", t.lower().replace("ё", "е"))
    pravila = sorted(((k.split(), v) for k, v in zamena.items()), key=lambda x: -len(x[0]))
    out, i = [], 0
    while i < len(slova):
        for kl, v in pravila:
            m = len(kl)
            if [n(w["w"]) for w in slova[i:i + m]] == [n(x) for x in kl]:
                hvost = re.search(r"[^\w»]+$", slova[i + m - 1]["w"])
                out.append(dict(slova[i], w=v + (hvost.group(0) if hvost else ""), e=slova[i + m - 1]["e"],
                                z=len(v.split()) > 1))
                i += m
                break
        else:
            out.append(slova[i])
            i += 1
    return out


def titry_kuski(g: dict, vert: bool, zamena: dict | None = None) -> list[dict]:
    """Режем текст на короткие кусочки для титров: по знакам препинания, не больше 3 слов (в горизонтальном — 5),
    кусок не заканчивается на «и», «в», «на», «я»… — такое слово уходит в следующий кусок."""
    maxw, maxc = (3, 20) if vert else (5, 34)
    slova = zamenit_v_titrah([w for w in g["slova"] if re.search(r"\w", w["w"])], zamena or {})
    out, cur = [], []

    def flush():
        if cur:
            out.append({"s": LEAD + cur[0]["s"], "e": LEAD + cur[-1]["e"], "t": " ".join(w["w"] for w in cur)})
            cur.clear()
    for k, w in enumerate(slova):
        if cur and (cur[-1].get("f") != w.get("f") or len(cur) >= maxw or w.get("z") or cur[-1].get("z")
                    or len(" ".join(x["w"] for x in cur + [w])) > maxc):
            tail = []
            while len(cur) > 1 and cur[-1]["w"].lower().strip(",.") in SLUZHEBNYE \
                    and not re.search(r"[.!?…,:;]$", cur[-1]["w"]):
                tail.insert(0, cur.pop())
            flush()
            cur.extend(tail)
        cur.append(w)
        nxt = slova[k + 1] if k + 1 < len(slova) else None
        dash = nxt is not None and any(x["w"] in ("—", "–", "-") for x in g["slova"]
                                       if w["i"] < x["i"] < nxt["i"])
        if re.search(r"[.!?…:;]$", w["w"]) or dash or (w["w"].endswith(",") and len(cur) >= 2):
            flush()
    flush()
    for i, c in enumerate(out):
        nxt = out[i + 1]["s"] if i + 1 < len(out) else c["e"] + 0.6
        c["e"] = min(nxt, c["e"] + 0.6)
        c["t"] = re.sub(r"[,.;:]+$", "", c["t"]).replace("«", "").replace("»", "")
    return out


def write_srt(kuski: list[dict], path: Path) -> None:
    def ts(t):
        ms = int(round(t * 1000))
        return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"
    path.write_text("\n".join(f"{i}\n{ts(c['s'])} --> {ts(c['e'])}\n{c['t']}\n"
                              for i, c in enumerate(kuski, 1)), encoding="utf-8")


# ---------- звук ----------

def loudnorm_2pass(ff: str, src: Path, out: Path, target: float, extra_in: list | None = None,
                   pre: str = "") -> None:
    pre = (pre + ",") if pre else ""
    r = run([ff, "-hide_banner", *(extra_in or []), "-i", src, "-vn", "-af",
             f"{pre}loudnorm=I={target}:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"])
    txt = r.stderr.decode("utf-8", "ignore")
    m = json.loads(txt[txt.rfind("{"): txt.rfind("}") + 1])
    af = (f"{pre}loudnorm=I={target}:TP=-1.5:LRA=11:linear=true:measured_I={m['input_i']}:"
          f"measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:"
          f"offset={m['target_offset']},aresample=48000")
    r = run([ff, "-y", "-v", "error", *(extra_in or []), "-i", src, "-vn", "-af", af, "-ac", "2",
             "-c:a", "pcm_s16le", out])
    if r.returncode != 0:
        sys.exit("ffmpeg не выровнял громкость:\n" + r.stderr.decode("utf-8", "ignore")[-600:])


def measure_lufs(ff: str, path: Path) -> float | None:
    r = run([ff, "-hide_banner", "-i", path, "-vn", "-af", "loudnorm=print_format=json", "-f", "null", "-"])
    txt = r.stderr.decode("utf-8", "ignore")
    try:
        return float(json.loads(txt[txt.rfind("{"): txt.rfind("}") + 1])["input_i"])
    except Exception:
        return None


def najti_muzyku(root: Path, plan: dict) -> Path | None:
    m = plan.get("muzyka", "auto")
    if not m:
        return None
    if m != "auto":
        return najti(root, m)
    for d in [root / "Музыка", isxodniki(root)]:
        if d.exists():
            for p in sorted(d.rglob("*")):
                if p.is_file() and p.suffix.lower() in ZVUK:
                    return p
    return None


def zvuk(tl: dict, g: dict, mp3: Path, muz: Path | None, tishe: float, total: float, tmp: Path) -> Path:
    ff = tl["ffmpeg"]
    v = tmp / "golos.wav"
    loudnorm_2pass(ff, mp3, v, GOLOS_LUFS)
    out = tmp / "zvuk.wav"
    d = int(LEAD * 1000)
    if muz is None:
        r = run([ff, "-y", "-v", "error", "-i", v, "-af", f"adelay={d}|{d},apad", "-t", f"{total:.3f}",
                 "-c:a", "pcm_s16le", out])
    else:
        m = tmp / "muzyka.wav"
        loudnorm_2pass(ff, muz, m, GOLOS_LUFS - tishe, extra_in=["-stream_loop", "-1", "-t", f"{total:.3f}"])
        fo = max(total - 1.5, 0)
        r = run([ff, "-y", "-v", "error", "-i", v, "-i", m, "-filter_complex",
                 f"[0:a]adelay={d}|{d},apad[g];[1:a]afade=t=in:d=0.4,afade=t=out:st={fo:.2f}:d=1.5[m];"
                 f"[g][m]amix=inputs=2:duration=longest:normalize=0,alimiter=limit=0.9:level=false",
                 "-t", f"{total:.3f}", "-c:a", "pcm_s16le", out])
    if r.returncode != 0:
        sys.exit("ffmpeg не собрал звук:\n" + r.stderr.decode("utf-8", "ignore")[-600:])
    return out


# ---------- сборка ----------

def slova_dlya_subtitrov(root: Path, out: Path, g: dict) -> None:
    """Точный текст озвучки со временем слов — в общую папку расшифровок площадки.
    Навык subtitry берёт расшифровку оттуда: субтитры к этому ролику без Deepgram и без ошибок в словах."""
    try:
        st = out.stat()
        tag = hashlib.md5(f"{out.resolve()}|{st.st_size}|{int(st.st_mtime)}".encode("utf-8")).hexdigest()[:8]
        words = [{"s": round(LEAD + w["s"], 3), "e": round(LEAD + w["e"], 3), "t": w["w"]}
                 for w in g["slova"] if re.search(r"\w", w["w"])]
        d = root / ".montazh" / "rasshifrovki"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{out.stem}_{tag}.json").write_text(json.dumps(
            {"video": out.name, "engine": "текст озвучки ElevenLabs (точный)", "words": words},
            ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:
        pass


def mmss(t: float) -> str:
    return f"{int(t // 60)}:{t % 60:04.1f}"



# ---------- сцены ----------

def stil(plan: dict, root: Path) -> dict:
    st = plan.get("stil") or {}
    tema = st.get("tema") or "temnaya"
    if tema not in TEMY:
        sys.exit(f"Тема «{tema}» не знаю. Есть: {', '.join(TEMY)} (а цвета можно задать сами в \"stil\").")
    s = dict(TEMY[tema])
    s.update({k: v for k, v in st.items() if k != "tema" and v})
    if st.get("akcent") and not st.get("svechenie"):
        a = st["akcent"].lstrip("#")
        s["svechenie"] = f"rgba({int(a[0:2], 16)},{int(a[2:4], 16)},{int(a[4:6], 16)},.15)"
    if s.get("shrift_fayl"):
        s["shrift_fayl"] = najti(root, s["shrift_fayl"]).as_uri()
    return s


def foto_url(root: Path, tl: dict, name: str, tmp: Path) -> str:
    """Фото ученика → JPG во временной папке (HEIC, повороты с телефона) → адрес для браузера."""
    src = najti(root, name)
    out = tmp / f"foto-{hashlib.md5(str(src).encode()).hexdigest()[:8]}.jpg"
    if not out.exists():
        im = open_image(tl, src)
        im.thumbnail((1600, 1600))
        im.save(out, quality=92)
    return out.as_uri()


def dannye(root: Path, tl: dict, plan: dict, g: dict, W: int, H: int, tmp: Path, titry: bool) -> dict:
    fr = g["frazy"]
    total = LEAD + max(g["dlina"], fr[-1]["e"]) + TAIL
    gr = [0.0]
    for k in range(1, len(fr)):
        gr.append(LEAD + max((fr[k - 1]["e"] + fr[k]["s"]) / 2, fr[k]["s"] - 0.15))
    gr.append(total)
    sceny = []
    for k, f in enumerate(plan["frazy"]):
        sc = dict(f.get("scena") or {})
        if not sc.get("tip"):
            sys.exit(f"У фразы {k + 1} нет сцены (\"scena\": {{\"tip\": …}}). Типы: {', '.join(SCENY)}.")
        if sc["tip"] not in SCENY:
            sys.exit(f"Фраза {k + 1}: тип сцены «{sc['tip']}» не знаю. Есть: {', '.join(SCENY)}.")
        if sc.get("foto"):
            sc["foto"] = foto_url(root, tl, sc["foto"], tmp)
        sc["a"], sc["b"] = round(gr[k], 3), round(gr[k + 1], 3)
        sceny.append(sc)
    slova = [{"w": w["w"], "s": round(LEAD + w["s"], 3), "e": round(LEAD + w["e"], 3)}
             for w in g["slova"] if re.search(r"\w", w["w"])]
    sub = []
    if titry:
        for c in titry_kuski(g, True, plan.get("titry_zamena")):
            sub.append({"s": round(c["s"], 3), "e": round(c["e"], 3), "t": c["t"]})
    vert = H > W
    return {"W": W, "H": H, "stil": stil(plan, root), "sceny": sceny, "slova": slova, "sub": sub,
            "sub_y": 1390, "zona": [270, 1570] if vert else [0, 1920], "metka": plan.get("metka"), "total": total}


class Brauzer:
    """Страница sceny.html в браузере площадки: render(t) → кадр JPEG."""

    def __init__(self, D: dict):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            sys.exit("Нет playwright — его ставит площадка (урок 1). Поставь: <python площадки> -m pip install playwright "
                     "и <python площадки> -m playwright install chromium")
        self.pw = sync_playwright().start()
        try:
            self.b = self.pw.chromium.launch(args=["--allow-file-access-from-files"])
        except Exception as e:
            self.pw.stop()
            sys.exit(f"Не запустился браузер ({e}).\nПоставь его: <python площадки> -m playwright install chromium")
        self.p = self.b.new_page(viewport={"width": D["W"], "height": D["H"]}, device_scale_factor=1)
        self.p.add_init_script("window.D = " + json.dumps(D, ensure_ascii=False) + ";")
        self.p.goto((Path(__file__).resolve().parent / "sceny.html").as_uri())
        self.p.wait_for_function("window.GOTOVO === true", timeout=20000)
        self.p.evaluate("document.fonts.ready.then(() => true)")
        self.p.evaluate("window.render(0)")

    def oshibki(self) -> list[str]:
        return self.p.evaluate("window.OSHIBKI")

    def kadr(self, t: float, fmt: str = "jpeg") -> bytes:
        self.p.evaluate(f"window.render({t:.4f})")
        return self.p.screenshot(type=fmt, quality=92) if fmt == "jpeg" else self.p.screenshot(type=fmt)

    def otk(self, t: float) -> list[str]:
        self.p.evaluate(f"window.render({t:.4f})")
        return self.p.evaluate("window.OTK()")

    def close(self):
        try:
            self.b.close()
            self.pw.stop()
        except Exception:
            pass


def proverki(D: dict) -> list[float]:
    """Когда смотреть кадр: середина и конец каждой сцены, плюс момент после каждого появления."""
    ts = []
    for sc in D["sceny"]:
        a, b = sc["a"], sc["b"]
        ts += [a + 0.9, (a + b) / 2, b - 0.12]
    return sorted({round(min(max(t, 0.05), D["total"] - 0.05), 2) for t in ts})


def proverit(br: Brauzer, D: dict) -> list[str]:
    bad = [f"сцены: {m}" for m in br.oshibki()]
    for t in proverki(D):
        for m in br.otk(t):
            bad.append(f"{mmss(t)} — {m}")
    return list(dict.fromkeys(bad))


def podgotovka(root: Path, tl: dict, plan_path: Path, zanovo: bool, bez_titrov: bool, tmp: Path):
    plan = load_plan(plan_path)
    W, H = FORMATY[plan["format"]]
    g = golos(root, tl, plan, zanovo)
    titry = not (bez_titrov or plan.get("titry") is False)
    D = dannye(root, tl, plan, g, W, H, tmp, titry)
    return plan, g, D, W, H


def cmd_proba(root: Path, tl: dict, plan_path: Path, zanovo: bool) -> None:
    with tempfile.TemporaryDirectory(prefix="bez_semki_") as td:
        plan, g, D, W, H = podgotovka(root, tl, plan_path, zanovo, False, Path(td))
        name = re.sub(r"[^\w\-]+", "_", plan["nazvanie"])
        pd = root / ".montazh" / "bez-semki" / "proba" / name
        pd.mkdir(parents=True, exist_ok=True)
        for old in pd.glob("*.jpg"):
            old.unlink()
        br = Brauzer(D)
        try:
            bad = proverit(br, D)
            tiles = []
            for k, sc in enumerate(D["sceny"]):
                t = min(sc["b"] - 0.15, sc["a"] + max(2.2, (sc["b"] - sc["a"]) * 0.8))
                f = pd / f"scena-{k + 1:02}.jpg"
                f.write_bytes(br.kadr(t))
                tiles.append(f)
        finally:
            br.close()
        TW = 270
        ims = [Image.open(f).convert("RGB") for f in tiles]
        th = round(TW * ims[0].height / ims[0].width)
        cols = min(len(ims), 6)
        sheet = Image.new("RGB", (cols * TW, math.ceil(len(ims) / cols) * th), (0, 0, 0))
        for i, im in enumerate(ims):
            sheet.paste(im.resize((TW, th)), ((i % cols) * TW, (i // cols) * th))
        sheet.save(pd / "list.jpg", quality=88)
    say(f"Проба: {len(tiles)} сцен, длина {mmss(D['total'])}. Лист: {pd / 'list.jpg'} (по кадру на сцену: {pd})")
    say("Проверка кадров: " + ("чисто" if not bad else f"{len(bad)} замечаний:\n  " + "\n  ".join(bad[:25])))


def cmd_sborka(root: Path, tl: dict, plan_path: Path, bez_titrov: bool, zanovo: bool,
               itog_lufs: float | None = None) -> None:
    t0 = time.time()
    with tempfile.TemporaryDirectory(prefix="bez_semki_") as td:
        tmp = Path(td)
        plan, g, D, W, H = podgotovka(root, tl, plan_path, zanovo, bez_titrov, tmp)
        total = D["total"]
        nfr = int(round(total * FPS))
        gotovo = root / "Готовые видео"
        gotovo.mkdir(exist_ok=True)
        name = re.sub(r"[^\w\-]+", "_", plan["nazvanie"])
        suf = "" if plan["format"] == "9:16" else "_" + plan["format"].replace(":", "x")
        out = gotovo / f"{name}_bez_semki{suf}.mp4"
        say(f"• Сцен: {len(D['sceny'])}, длина {mmss(total)}, формат {plan['format']} ({W}×{H}), "
            f"субтитры: {'да' if D['sub'] else 'нет'}")
        br = Brauzer(D)
        try:
            bad = proverit(br, D)
            if bad and not plan.get("otk_propustit"):
                say("Проверка кадров нашла ошибки — ролик не собираю, поправь план (короче текст, другая сцена) и запусти снова:")
                say("  " + "\n  ".join(bad[:30]))
                sys.exit(2)
            muz = najti_muzyku(root, plan)
            say("• Сводим звук: голос −16 LUFS" + (f", музыка «{muz.name}» на {plan.get('muzyka_tishe', 18)} дБ тише"
                                                    if muz else ", без музыки"))
            zv = zvuk(tl, g, Path(g["mp3"]), muz, float(plan.get("muzyka_tishe", 18)), total, tmp)
            itog_lufs = itog_lufs if itog_lufs is not None else plan.get("itog_lufs", ITOG_LUFS)
            if itog_lufs:
                zv2 = tmp / "zvuk-itog.wav"
                loudnorm_2pass(tl["ffmpeg"], zv, zv2, float(itog_lufs))
                zv = zv2
            vid = tmp / "video.mp4"
            enc = subprocess.Popen(
                [str(tl["ffmpeg"]), "-y", "-v", "error", "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "mjpeg",
                 "-i", "-", "-c:v", "libx264", "-preset", "fast", "-crf", "17", "-pix_fmt", "yuv420p",
                 "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-r", str(FPS), str(vid)],
                stdin=subprocess.PIPE)
            say("• Рисую кадры…")
            last = -1
            for j in range(nfr):
                enc.stdin.write(br.kadr(j / FPS))
                pct = int(100 * j / nfr) // 20 * 20
                if pct != last:
                    say(f"  {pct}%")
                    last = pct
            enc.stdin.close()
            enc.wait()
        finally:
            br.close()
        if enc.returncode != 0:
            sys.exit("ffmpeg не собрал видео — пришли Claude текст ошибки выше.")
        r = run([tl["ffmpeg"], "-y", "-v", "error", "-i", vid, "-i", zv, "-map", "0:v", "-map", "1:a",
                 "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", "-map_metadata", "-1",
                 "-movflags", "+faststart", out])
        if r.returncode != 0:
            sys.exit("ffmpeg не соединил видео и звук:\n" + r.stderr.decode("utf-8", "ignore")[-600:])
    if D["sub"]:
        write_srt(D["sub"], out.with_suffix(".srt"))
    slova_dlya_subtitrov(root, out, g)
    lufs = measure_lufs(tl["ffmpeg"], out)
    rep = out.with_name(out.stem + "_otchet.md")
    lines = [f"# Видео без съёмки: {plan['nazvanie']}", "",
             f"- Итог: `{out.name}` — {mmss(total)}, {plan['format']} ({W}×{H}), {FPS} к/с; всё в кадре нарисовано кодом",
             f"- Голос: ElevenLabs, voice_id `{g['voice_id']}`, модель {g['model']}, {g['znakov']} знаков "
             f"≈ {g['znakov']} кредитов",
             f"- Звук: голос −16 LUFS отдельно" + (f", музыка «{muz.name}» на {plan.get('muzyka_tishe', 18)} дБ тише"
                                                   if muz else ", без музыки")
             + (f"; громкость ролика {lufs:.1f} LUFS" if lufs is not None else ""),
             f"- Проверка кадров: " + ("чисто" if not bad else f"{len(bad)} замечаний (собрано по otk_propustit)"),
             f"- Субтитры: " + ("нет (сделает навык subtitry)" if not D["sub"] else f"да, файл `{out.with_suffix('.srt').name}`"),
             "", "## Фразы и сцены", "", "| Время | Фраза | Сцена |", "|---|---|---|"]
    for k, sc in enumerate(D["sceny"]):
        lines.append(f"| {mmss(sc['a'])}–{mmss(sc['b'])} | {g['frazy'][k]['tekst']} | {sc['tip']} |")
    rep.write_text("\n".join(lines) + "\n", encoding="utf-8")
    say("")
    say(f"Готово за {int(time.time() - t0)} с: ролик {mmss(total)}, {len(D['sceny'])} сцен, проверка кадров: "
        + ("чисто" if not bad else "есть замечания"))
    say(f"  видео: {out}")
    say(f"  отчёт: {rep}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Видео без съёмки: сценарий + озвучка + сцены кодом.")
    ap.add_argument("komanda", choices=["obzor", "golosa", "balans", "klon", "golos", "proba", "sborka"])
    ap.add_argument("args", nargs="*")
    ap.add_argument("--bez-titrov", action="store_true")
    ap.add_argument("--zanovo-golos", action="store_true")
    ap.add_argument("--itog-lufs", type=float, help="громкость всего ролика (по умолчанию -14; 0 — оставить как свёл)")
    a = ap.parse_args()
    root = find_root()
    if a.komanda == "golosa":
        return cmd_golosa(root)
    if a.komanda == "balans":
        return cmd_balans(root)
    tl = tools(root)
    if a.komanda == "obzor":
        return cmd_obzor(root, tl)
    if a.komanda == "klon":
        if len(a.args) < 2:
            sys.exit('Нужно: klon "Имя голоса" запись.m4a [ещё записи]')
        return cmd_klon(root, tl, a.args[0], a.args[1:])
    if not a.args:
        sys.exit("Нужен файл плана: … golos plan.json, … proba plan.json или … sborka plan.json")
    plan_path = Path(a.args[0]).expanduser()
    if not plan_path.is_absolute():
        plan_path = (Path.cwd() / plan_path) if (Path.cwd() / plan_path).exists() else root / plan_path
    if a.komanda == "golos":
        g = golos(root, tl, load_plan(plan_path), a.zanovo_golos)
        for k, f in enumerate(g["frazy"], 1):
            say(f"  {k}. {mmss(f['s'])}–{mmss(f['e'])}  {f['tekst']}")
        return
    if a.komanda == "proba":
        return cmd_proba(root, tl, plan_path, a.zanovo_golos)
    cmd_sborka(root, tl, plan_path, a.bez_titrov, a.zanovo_golos, a.itog_lufs)


if __name__ == "__main__":
    main()
