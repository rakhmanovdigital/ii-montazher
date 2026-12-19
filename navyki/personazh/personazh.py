#!/usr/bin/env python3
"""Свой персонаж: рисуем героя кодом (SVG), показываем все эмоции и позы, даём ему голос, вставляем в ролик.

Как работает (это делает Claude по навыку personazh):
    python personazh.py eskiz [Референсы/geroy.json]        → лист «5 эмоций + позы» в «Готовые видео/geroy_<имя>_eskiz.png»
    python personazh.py golosa                               → голоса ElevenLabs (нужен ключ ELEVENLABS_API_KEY в .env)
    python personazh.py golos "Текст реплики" --golos <id> [--out Исходники/replika-1.mp3]
                                                             → реплика героя голосом ElevenLabs (тратит ~1 кредит на знак)
    Вставить в ролик — навык «moushn» (урок 7): в план добавить блок "geroy" и собрать moushn.py sobrat.

Ничего платного, кроме реплик ElevenLabs (по желанию). Mac, Windows, Linux.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent


def find_root() -> Path:
    for s in [Path.cwd(), HERE]:
        for p in [s, *s.parents]:
            if (p / ".montazh" / "instrumenty.json").exists():
                return p
    return Path.cwd()


ROOT = find_root()


def say(m: str = "") -> None:
    print(m, flush=True)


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


KADRY = [
    {"emocia": "spokoen", "podpis": "спокоен"},
    {"emocia": "radost", "podpis": "радость"},
    {"emocia": "udivlenie", "podpis": "удивление"},
    {"emocia": "dumaet", "ruka": "dumaet", "podpis": "думает"},
    {"emocia": "grust", "podpis": "грусть"},
    {"emocia": "spokoen", "talk": 0.8, "podpis": "говорит"},
    {"emocia": "radost", "ruka": "mashet", "podpis": "машет"},
    {"emocia": "spokoen", "ruka": "pokazyvaet", "podpis": "показывает"},
    {"emocia": "radost", "beg": True, "podpis": "бежит"},
    {"emocia": "radost", "prizhok": True, "podpis": "прыгает"},
]


def cmd_eskiz(a) -> None:
    f = Path(a.geroy)
    f = f if f.is_absolute() else ROOT / f
    if not f.exists():
        sys.exit(f"Нет файла героя: {f}. Сначала опиши героя — Claude запишет его в Референсы/geroy.json.")
    vid = json.loads(f.read_text(encoding="utf-8"))
    imya = vid.get("imya", "geroy")
    work = ROOT / ".montazh" / "rabota" / "personazh"
    work.mkdir(parents=True, exist_ok=True)
    data = {"vid": vid, "kadry": KADRY, "cols": 5, "W": 2000, "fon": a.fon}
    page = work / "eskiz.html"
    page.write_text("<!DOCTYPE html><html><head><meta charset='utf-8'></head><body>"
                    f"<script>window.GEROY_LIST={json.dumps(data, ensure_ascii=False)};</script>"
                    f"<script>{(HERE / 'geroy.js').read_text(encoding='utf-8')}</script></body></html>", encoding="utf-8")
    from playwright.sync_api import sync_playwright
    gotovo = ROOT / "Готовые видео"
    gotovo.mkdir(exist_ok=True)
    slug = "".join(c if c.isalnum() else "_" for c in imya).strip("_") or "geroy"
    out = gotovo / f"geroy_{slug}_eskiz.png"
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 2000, "height": 1240})
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(page.resolve().as_uri())
        pg.wait_for_function("window.LIST_GOTOV === true", timeout=15000)
        pg.screenshot(path=str(out), full_page=True)
        b.close()
    if errs:
        say("Ошибки на странице: " + " | ".join(errs[:3]))
    say(f"Эскиз героя «{imya}»: {out}")
    say("10 кадров: спокоен, радость, удивление, думает, грусть, говорит, машет, показывает, бежит, прыгает.")


def eleven(path: str, key: str, body: dict | None = None, raw: bool = False):
    req = urllib.request.Request("https://api.elevenlabs.io/v1" + path, method="POST" if body else "GET",
                                 data=json.dumps(body).encode() if body else None,
                                 headers={"xi-api-key": key, "Content-Type": "application/json", "Accept": "audio/mpeg" if raw else "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            d = r.read()
    except urllib.error.HTTPError as e:
        sys.exit(f"ElevenLabs ответил ошибкой {e.code}: {e.read().decode('utf-8', 'ignore')[:300]}")
    return d if raw else json.loads(d.decode("utf-8"))


def need_key() -> str:
    k = read_env_key("ELEVENLABS_API_KEY")
    if not k:
        sys.exit("Нет ключа ElevenLabs. Его подключали в уроке про видео без съёмки: строка ELEVENLABS_API_KEY=… в файле .env.\n"
                 "Без голоса герой всё равно работает: может говорить вашим голосом из ролика или молча показывать.")
    return k


def cmd_golosa(a) -> None:
    d = eleven("/voices", need_key())
    for v in d.get("voices", []):
        lab = v.get("labels") or {}
        say(f"{v['voice_id']}  {v.get('name', '')}  ({', '.join(x for x in [lab.get('gender'), lab.get('age'), lab.get('accent')] if x)})")


def cmd_golos(a) -> None:
    key = need_key()
    out = Path(a.out) if a.out else None
    if out is None:
        src = ROOT / "Исходники"
        src.mkdir(exist_ok=True)
        i = 1
        while (src / f"replika-{i}.mp3").exists():
            i += 1
        out = src / f"replika-{i}.mp3"
    out = out if out.is_absolute() else ROOT / out
    body = {"text": a.tekst, "model_id": a.model, "voice_settings": {"stability": 0.45, "similarity_boost": 0.75, "style": 0.2}}
    if a.model.startswith("eleven_v3") or a.model.startswith("eleven_flash") or a.model.startswith("eleven_turbo"):
        body["language_code"] = "ru"
    audio = eleven(f"/text-to-speech/{a.golos}?output_format=mp3_44100_128", key, body, raw=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(audio)
    say(f"Реплика: {out} ({len(a.tekst)} знаков ≈ {len(a.tekst)} кредитов ElevenLabs)")


def main() -> None:
    ap = argparse.ArgumentParser(description="Свой персонаж: эскиз, голос.")
    sp = ap.add_subparsers(dest="cmd", required=True)
    s1 = sp.add_parser("eskiz")
    s1.add_argument("geroy", nargs="?", default="Референсы/geroy.json")
    s1.add_argument("--fon", default="#F3F1EC")
    sp.add_parser("golosa")
    s3 = sp.add_parser("golos")
    s3.add_argument("tekst")
    s3.add_argument("--golos", required=True, help="voice_id из списка «golosa»")
    s3.add_argument("--model", default="eleven_multilingual_v2")
    s3.add_argument("--out")
    a = ap.parse_args()
    {"eskiz": cmd_eskiz, "golosa": cmd_golosa, "golos": cmd_golos}[a.cmd](a)


if __name__ == "__main__":
    main()
