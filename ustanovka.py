#!/usr/bin/env python3
"""Площадка для ИИ-монтажа: ставит всё нужное в папку .montazh внутри текущей папки.

Без пароля и прав администратора. Mac, Windows, Linux.
Запуск (это делает Claude, ученику руками ничего не нужно):
    uv run --python 3.12 --no-project ustanovka.py            установить
    uv run --python 3.12 --no-project ustanovka.py --check    только проверить
Переменная UV_BIN — путь к uv (ставит install.sh / install.ps1).
"""
from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path.cwd()
M = ROOT / ".montazh"
VENV = M / "venv"
BIN = M / "bin"
IS_WIN = os.name == "nt"
OS_NAME = {"Darwin": "Mac", "Windows": "Windows", "Linux": "Linux"}.get(platform.system(), platform.system())
PY = VENV / ("Scripts/python.exe" if IS_WIN else "bin/python")
UV = os.environ.get("UV_BIN") or shutil.which("uv") or "uv"

FOLDERS = ["Исходники", "Референсы", "Готовые видео"]

# Основа монтажа. Каждая строка — зачем она нужна (это же печатается ученику).
PAKETY = [
    ("numpy", "числа для кадров и звука"),
    ("opencv-python-headless", "кадры: лица, крупность, раскадровка"),
    ("pillow", "картинки и обложки"),
    ("faster-whisper", "расшифровка речи прямо на компьютере, бесплатно"),
    ("yt-dlp", "скачать ролик-референс по ссылке"),
    ("playwright", "рисует титры, плашки и графику через браузер"),
    ("static-ffmpeg", "ffmpeg — резка, склейка, звук, экспорт"),
]
# Совместимые версии. faster-whisper 1.2 читает файлы через PyAV, а PyAV 19 убрал нужный ему
# параметр (metadata_errors) — расшифровка падала. Держим PyAV ниже 19, пока faster-whisper не обновится.
ZAMKI = ["av<19"]

PAKETY_DOP = [
    ("mediapipe", "вырезать человека из кадра (текст за спиной)"),
]

rows: list[tuple[str, str, str]] = []  # (статус, что, комментарий)


def say(msg: str) -> None:
    print(msg, flush=True)


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run([str(c) for c in cmd], capture_output=True, text=True, **kw)


def mark(ok: bool | None, what: str, note: str = "") -> None:
    rows.append(("✓" if ok else ("·" if ok is None else "⚠"), what, note))


def make_folders() -> None:
    for f in FOLDERS:
        (ROOT / f).mkdir(exist_ok=True)
    mark(True, "Папки", ", ".join(FOLDERS))


def make_venv() -> bool:
    if PY.exists():
        return True
    say("• Ставлю Python 3.12 в папку .montazh (1–2 минуты)…")
    r = run([UV, "venv", VENV, "--python", "3.12", "--seed"])
    if r.returncode != 0:
        say(r.stderr[-800:])
        return False
    return PY.exists()


def pip_install(pkgs: list[str]) -> subprocess.CompletedProcess:
    return run([UV, "pip", "install", "--python", PY, *pkgs])


def install_packages() -> None:
    say("• Ставлю программы для монтажа (3–10 минут, это нормально)…")
    r = pip_install([p for p, _ in PAKETY] + ZAMKI)
    if r.returncode != 0:
        say(r.stderr[-1500:])
    for p, why in PAKETY_DOP:
        r2 = pip_install([p])
        if r2.returncode != 0:
            say(f"  (по желанию) {p} не встал на этот компьютер — монтажу не мешает")


def fix_versions() -> bool:
    """Проверить совместимость PyAV для расшифровки; несовместимая — поставить нужную (и при --check)."""
    code = "import av,sys; sys.exit(0 if int(av.__version__.split('.')[0]) < 19 else 3)"
    r = run([PY, "-c", code])
    if r.returncode == 3:
        say("• Чиню версию PyAV для расшифровки речи…")
        pip_install(ZAMKI)
        r = run([PY, "-c", code])
    return r.returncode == 0


def has(module: str) -> bool:
    return run([PY, "-c", f"import {module}"]).returncode == 0


def setup_ffmpeg() -> dict:
    say("• Достаю ffmpeg…")
    code = (
        "import json,static_ffmpeg.run as r;"
        "f,p=r.get_or_fetch_platform_executables_else_raise();"
        "print(json.dumps([f,p]))"
    )
    r = run([PY, "-c", code])
    if r.returncode != 0:
        sys_ff = shutil.which("ffmpeg")
        if sys_ff:
            return {"ffmpeg": sys_ff, "ffprobe": shutil.which("ffprobe") or ""}
        say(r.stderr[-800:])
        return {}
    ff, fp = json.loads(r.stdout.strip().splitlines()[-1])
    BIN.mkdir(parents=True, exist_ok=True)
    for src in (ff, fp):
        dst = BIN / Path(src).name
        if not dst.exists():
            shutil.copy2(src, dst)
    ext = ".exe" if IS_WIN else ""
    return {"ffmpeg": str(BIN / f"ffmpeg{ext}"), "ffprobe": str(BIN / f"ffprobe{ext}")}


def setup_browser() -> bool:
    say("• Ставлю браузер для графики (1–3 минуты)…")
    r = run([PY, "-m", "playwright", "install", "chromium"])
    if r.returncode != 0:
        say(r.stderr[-800:])
        return False
    return True


def setup_whisper(skip: bool) -> bool | None:
    if skip:
        return None
    say("• Скачиваю модель расшифровки речи (~500 МБ, один раз)…")
    code = "from faster_whisper import WhisperModel; WhisperModel('small', device='cpu', compute_type='int8')"
    env = dict(os.environ, HF_HOME=str(M / "modeli"))
    return run([PY, "-c", code], env=env).returncode == 0


def test_ffmpeg(paths: dict) -> bool:
    ff = paths.get("ffmpeg")
    if not ff:
        return False
    out = M / "test" / "test.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)
    r = run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0x1e1e1e:s=1080x1920:d=2",
             "-f", "lavfi", "-i", "sine=f=440:d=2", "-shortest", "-pix_fmt", "yuv420p", out])
    return r.returncode == 0 and out.exists() and out.stat().st_size > 0


def test_render() -> bool:
    out = M / "test" / "titr.png"
    code = f"""
from playwright.sync_api import sync_playwright
html='<body style="margin:0;background:#111;display:flex;align-items:center;justify-content:center;height:100vh">'\\
     '<div style="font:800 90px sans-serif;color:#fff;background:#ff5a1f;padding:20px 40px;border-radius:24px">Монтаж готов</div></body>'
with sync_playwright() as p:
    b=p.chromium.launch(); pg=b.new_page(viewport={{'width':1080,'height':1920}})
    pg.set_content(html); pg.screenshot(path=r'{out}'); b.close()
"""
    r = run([PY, "-c", code])
    return r.returncode == 0 and out.exists()


def write_notes(paths: dict) -> None:
    py = str(PY)
    info = {
        "os": OS_NAME, "python": py, "ffmpeg": paths.get("ffmpeg", ""), "ffprobe": paths.get("ffprobe", ""),
        "modeli_whisper": str(M / "modeli"), "papki": FOLDERS,
    }
    (M / "instrumenty.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    block = (
        "\n## Площадка монтажа (поставлено ii-montazher)\n"
        f"- Компьютер: {OS_NAME}. Инструменты лежат в `.montazh/`, пути — `.montazh/instrumenty.json`.\n"
        f"- Python для монтажа: `{py}` (numpy, OpenCV, Pillow, faster-whisper, yt-dlp, Playwright).\n"
        f"- ffmpeg: `{paths.get('ffmpeg', '')}`, ffprobe: `{paths.get('ffprobe', '')}`.\n"
        "- Расшифровка речи: faster-whisper, модель `small`, кэш `.montazh/modeli` (HF_HOME).\n"
        "- Исходники ученика — `Исходники/`, образцы — `Референсы/`, готовое — `Готовые видео/`.\n"
        "- Проверить или доставить недостающее: `uv run --python 3.12 --no-project .montazh/ustanovka.py --check`.\n"
    )
    cm = ROOT / "CLAUDE.md"
    old = cm.read_text(encoding="utf-8") if cm.exists() else "# ИИ-отдел\n"
    if "## Площадка монтажа" not in old:
        cm.write_text(old.rstrip() + "\n" + block, encoding="utf-8")


def table() -> None:
    say("\n" + "=" * 56)
    say(f"  Площадка монтажа · {OS_NAME}")
    say("=" * 56)
    for s, what, note in rows:
        say(f"  {s}  {what:<22} {note}")
    say("=" * 56)
    bad = [w for s, w, _ in rows if s == "⚠"]
    if bad:
        say("  Не хватает: " + ", ".join(bad) + ". Напиши Claude: «доставь недостающее».")
    else:
        say("  Всё готово. Можно монтировать.")
    if OS_NAME == "Linux":
        say("  Linux: если графика не рисуется, один раз выполни в терминале сам:")
        say(f"    sudo {PY} -m playwright install-deps chromium")


def main() -> None:
    check_only = "--check" in sys.argv
    skip_model = "--bez-modeli" in sys.argv
    say(f"Площадка монтажа: {OS_NAME}, папка {ROOT}")
    M.mkdir(exist_ok=True)
    me = Path(__file__).resolve()
    if me.parent != M.resolve():
        shutil.copy2(me, M / "ustanovka.py")
    make_folders()

    if not check_only:
        if not make_venv():
            mark(False, "Python 3.12", "не встал — пришли Claude текст ошибки выше")
            table(); sys.exit(1)
        install_packages()
    mark(PY.exists(), "Python 3.12", str(PY) if PY.exists() else "нет")
    if not PY.exists():
        table(); sys.exit(1)

    for mod, (pkg, why) in zip(["numpy", "cv2", "PIL", "faster_whisper", "yt_dlp", "playwright"], PAKETY):
        mark(has(mod), pkg, why)
    mark(fix_versions(), "PyAV < 19", "совместим с faster-whisper (расшифровка не падает)")
    mark(True if has("mediapipe") else None, "mediapipe", PAKETY_DOP[0][1] + " (по желанию)")

    paths = setup_ffmpeg() if not check_only else json.loads((M / "instrumenty.json").read_text("utf-8")) if (M / "instrumenty.json").exists() else setup_ffmpeg()
    mark(test_ffmpeg(paths), "ffmpeg", "пробный ролик собран" if paths else "не найден")

    if not check_only:
        setup_browser()
    mark(test_render(), "Графика (браузер)", "пробный титр нарисован")

    if not check_only:
        w = setup_whisper(skip_model)
        mark(w, "Модель расшифровки", "small, скачана" if w else ("пропущена" if w is None else "не скачалась"))

    write_notes(paths)
    table()


if __name__ == "__main__":
    main()
