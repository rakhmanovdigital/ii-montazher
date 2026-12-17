#!/usr/bin/env python3
"""Субтитры в стиле ученика: расшифровка по словам → надписи в стиле из файла → готовое видео.

Запуск (это делает Claude по навыку subtitry):
    <python из .montazh/venv> subtitry.py "Готовые видео/ролик.mp4"
    ... --stil "Референсы/stil-subtitrov.json"   какой стиль (по умолчанию этот файл; нет его — базовый)
    ... --proba          только картинка-проба: 4 кадра с субтитрами, без сборки видео (секунды)
    ... --out "Готовые видео/ролик_subtitry.mp4"
    ... --whisper        расшифровать бесплатно на компьютере, даже если есть ключ Deepgram
    ... --yazyk ru       язык речи (ru, en, es, …)
    ... --zanovo         расшифровать заново (иначе берётся сохранённая расшифровка)

Как рисуется: каждое состояние надписи рисует браузер (Playwright, шрифты Google Fonts) в прозрачную картинку,
ffmpeg кладёт картинки поверх видео точно по времени слов. Libass/drawtext не нужны — одинаково на Mac, Windows, Linux.
Надписи всегда внутри безопасной зоны: вертикальное видео — между y=300 и y=1550 из 1920, по бокам отступ 6 %.
Рядом с итогом: отчёт <имя>_otchet.md и лист кадров <имя>_kadry.jpg (красные линии — границы безопасной зоны).
"""
from __future__ import annotations

import argparse
import base64
import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np

SR_ASR = 16000
FILLER_RE = re.compile(r"^(э+м*|м+|хм+|ээм+|uh+|um+)$")
# короткие слова, которые не оставляем висеть в конце надписи — уходят в начало следующей
VISYACHIE = {"и", "а", "но", "в", "во", "с", "со", "к", "ко", "у", "о", "об", "на", "за", "из", "по", "до", "от",
             "не", "ни", "что", "как", "the", "a", "an", "and", "to", "of", "in", "y", "e", "de", "la", "el"}

# Базовый стиль: им пользуемся, пока ученик не дал образец. Все поля — в SKILL.md.
BAZOVYJ = {
    "nazvanie": "Базовый: белый жирный, по 3 слова, подсветка текущего",
    "shrift": {"semeystvo": "Montserrat", "ves": 800, "kursiv": False, "registr": "kak_est",
               "razmer": 72, "razmer_gorizont": None, "mezhbukv": 0.0, "mezhstrok": 1.1},
    "cvet": "#FFFFFF",
    "obvodka": {"tolschina": 0, "cvet": "#000000"},
    "ten": {"vkl": True, "cvet": "rgba(0,0,0,0.55)", "razmytie": 14, "sdvig_y": 4},
    "plashka": {"rezhim": "net", "cvet": "#000000", "prozrachnost": 0.6, "skruglenie": 18, "otstup": [8, 18]},
    "poziciya": {"y": 0.70, "y_gorizont": 0.84, "vyravnivanie": "center", "shirina_max": 0.84},
    "slova": {"za_raz": 3, "strok_max": 2, "simvolov_v_stroke": 18, "budushie": "vidny"},
    "podsvetka": {"vkl": True, "cvet": "#FFE14D", "plashka": None, "tekst_na_plashke": None, "masshtab": 1.0},
    "akcent": {"vkl": False, "cvet": "#DDF25A", "plashka": None, "tekst_na_plashke": None, "avto": "chisla"},
    "poyavlenie": {"tip": "pop", "dlitelnost": 0.12, "kazhdoe_slovo": False},
    "punktuaciya": "ubrat",
}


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


def mmss(t: float) -> str:
    return f"{int(t // 60)}:{t % 60:04.1f}"


def merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = merge(out[k], v)
        else:
            out[k] = v
    return out


# ---------- видео ----------

def probe(fp: str, src: Path) -> dict:
    r = run([fp, "-v", "error", "-show_streams", "-show_format", "-of", "json", src])
    d = json.loads(r.stdout.decode("utf-8", "ignore"))
    v = next((s for s in d["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in d["streams"] if s["codec_type"] == "audio"), None)
    if v is None:
        sys.exit("В файле нет видео.")
    num, den = (int(x) for x in v.get("r_frame_rate", "30/1").split("/"))
    if not den or num / den > 120 or num / den < 10:
        num, den = (int(x) for x in v.get("avg_frame_rate", "30/1").split("/"))
    w, h = int(v["width"]), int(v["height"])
    rot = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = int(float(sd["rotation"]))
    if abs(rot) in (90, 270):  # телефонное видео с поворотом: на экране оно вертикальное
        w, h = h, w
    return {"dur": float(d["format"]["duration"]), "fps": num / den, "fps_str": f"{num}/{den}",
            "w": w, "h": h, "audio": a is not None,
            "trc": v.get("color_transfer", ""), "prim": v.get("color_primaries", ""),
            "space": v.get("color_space", "")}


def load_audio16(ff: str, src: Path) -> np.ndarray:
    r = run([ff, "-v", "error", "-i", src, "-vn", "-map", "0:a:0", "-ac", 1, "-ar", SR_ASR, "-f", "f32le", "-"])
    if r.returncode != 0 or not r.stdout:
        sys.exit("В видео нет звука — субтитры делать не из чего.")
    return np.frombuffer(r.stdout, np.float32)


# ---------- расшифровка (как у склейщика) ----------

def asr_deepgram(key: str, audio16: np.ndarray, yazyk: str) -> list[dict]:
    pcm = (np.clip(audio16, -1, 1) * 32767).astype("<i2").tobytes()
    url = ("https://api.deepgram.com/v1/listen?model=nova-3&punctuate=true&smart_format=true"
           f"&language={urllib.parse.quote(yazyk)}&encoding=linear16&sample_rate=16000&channels=1")
    req = urllib.request.Request(url, data=pcm, method="POST",
                                 headers={"Authorization": f"Token {key}", "Content-Type": "audio/raw"})
    with urllib.request.urlopen(req, timeout=600) as resp:
        d = json.loads(resp.read().decode("utf-8"))
    words = d["results"]["channels"][0]["alternatives"][0].get("words", [])
    return [{"s": round(float(w["start"]), 3), "e": round(float(w["end"]), 3),
             "t": w.get("punctuated_word") or w["word"]} for w in words]


def asr_whisper(modeli: str, audio16: np.ndarray, yazyk: str) -> list[dict]:
    os.environ.setdefault("HF_HOME", modeli)
    from faster_whisper import WhisperModel
    say("• Расшифровываю речь на компьютере (faster-whisper small)… первый раз скачается модель ~500 МБ")
    variants = [("cpu", "int8")]
    if sys.platform == "darwin" and os.environ.get("SKLEYKA_MPS", "1") == "1":
        variants.insert(0, ("mps", "float16"))  # Mac на Apple Silicon: видеоядро, в 2+ раза быстрее
    for k, (dev, ct) in enumerate(variants):
        try:
            model = WhisperModel("small", device=dev, compute_type=ct)
            segs, _ = model.transcribe(audio16, language=yazyk, word_timestamps=True,
                                       condition_on_previous_text=False)
            out = []
            for s in segs:
                for w in s.words or []:
                    if w.word.strip():
                        out.append({"s": round(float(w.start), 3), "e": round(float(w.end), 3), "t": w.word.strip()})
            return out
        except Exception as e:
            if k == len(variants) - 1:
                raise
            say(f"  ({dev} не сработал: {e} — считаю на процессоре)")
    return []


def get_words(root: Path, tl: dict, src: Path, yazyk: str, whisper: bool, zanovo: bool) -> tuple[list[dict], str, Path]:
    """Расшифровка сохраняется в .montazh/rasshifrovki — правки стиля не тратят Deepgram второй раз.
    Ошибку в слове можно поправить прямо в этом файле (поле "t") и запустить ещё раз."""
    st = src.stat()
    tag = hashlib.md5(f"{src.resolve()}|{st.st_size}|{int(st.st_mtime)}".encode("utf-8")).hexdigest()[:8]
    cache = root / ".montazh" / "rasshifrovki" / f"{src.stem}_{tag}.json"
    if cache.exists() and not zanovo:
        d = json.loads(cache.read_text(encoding="utf-8"))
        return d["words"], d["engine"] + " (сохранённая)", cache
    a16 = load_audio16(tl["ffmpeg"], src)
    key = None if whisper else read_env_key(root, "DEEPGRAM_API_KEY")
    words, engine = None, ""
    if key:
        try:
            say("• Расшифровываю через Deepgram (nova-3)…")
            words, engine = asr_deepgram(key, a16, yazyk), "Deepgram nova-3"
        except Exception as e:
            say(f"  Deepgram не ответил ({e}) — расшифрую бесплатно на компьютере.")
    if words is None:
        words, engine = asr_whisper(tl["modeli"], a16, yazyk), "faster-whisper small (на компьютере)"
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps({"video": src.name, "engine": engine, "words": words}, ensure_ascii=False, indent=1),
                     encoding="utf-8")
    return words, engine, cache


# ---------- текст и группы слов ----------

def show_text(t: str, st: dict) -> str:
    p = st.get("punktuaciya", "ubrat")
    if p == "ubrat":
        t = re.sub(r"[.,;:…]+$", "", t)
    elif p == "ubrat_vse":
        t = re.sub(r"[.,;:…!?«»\"]+", "", t)
    reg = st["shrift"].get("registr", "kak_est")
    if reg == "upper":
        t = t.upper()
    elif reg == "lower":
        t = t.lower()
    return t


def mark_accents(words: list[dict], st: dict, spisok: str | None) -> int:
    """Акцентные слова (другим цветом): отмеченные "akc": true в файле расшифровки, из --akcenty и, если
    в стиле avto = chisla, — все числа и суммы."""
    ak = st.get("akcent", {})
    if not ak.get("vkl"):
        for w in words:
            w["akc"] = False
        return 0
    want = {re.sub(r"[^\w]", "", x.lower().replace("ё", "е")) for x in (spisok or "").split(",") if x.strip()}
    n = 0
    for w in words:
        key = re.sub(r"[^\w]", "", w["t"].lower().replace("ё", "е"))
        if key in want or (ak.get("avto") == "chisla" and re.search(r"\d", w["t"])) or w.get("akc"):
            w["akc"] = True
            n += 1
    return n


def group_words(words: list[dict], st: dict, dur: float) -> list[dict]:
    sl = st["slova"]
    n_max = max(1, int(sl.get("za_raz", 3)))
    ch_max = int(sl.get("simvolov_v_stroke", 18)) * max(1, int(sl.get("strok_max", 2)))
    ws = [w for w in words if w["t"].strip() and not FILLER_RE.match(re.sub(r"[^\w]", "", w["t"].lower()) or "x")]
    caps, cur = [], []
    for i, w in enumerate(ws):
        if cur:
            prev = cur[-1]
            text_len = sum(len(x["t"]) + 1 for x in cur) + len(w["t"])
            end_sent = bool(re.search(r"[.!?…]$", prev["t"]))
            comma = prev["t"].endswith(",") and len(cur) >= max(2, (n_max + 1) // 2)
            if len(cur) >= n_max or text_len > ch_max or w["s"] - prev["e"] > 0.6 or end_sent or comma:
                carry = []
                tail = re.sub(r"[^\w]", "", prev["t"].lower())
                if (len(cur) > 1 and tail in VISYACHIE and not end_sent and not comma
                        and w["s"] - prev["e"] <= 0.6 and len(cur) < n_max + 1):
                    carry = [cur.pop()]
                caps.append(cur)
                cur = carry
        cur.append(w)
    if cur:
        caps.append(cur)
    out = []
    for k, c in enumerate(caps):
        start = c[0]["s"]
        nxt = caps[k + 1][0]["s"] if k + 1 < len(caps) else dur
        end = min(c[-1]["e"] + 0.4, nxt)
        if nxt - c[-1]["e"] < 0.3:
            end = nxt
        out.append({"start": start, "end": max(end, start + 0.2), "words": c,
                    "text": [show_text(w["t"], st) for w in c],
                    "ak": [i for i, w in enumerate(c) if w.get("akc")]})
    return out


# ---------- шрифт ----------

def font_css(root: Path, family: str, weight: int, italic: bool) -> tuple[str, str]:
    """Скачивает шрифт Google Fonts один раз в .montazh/shrifty (кириллица + латиница), встраивает в страницу.
    Нет интернета и нет копии — рисуем похожим системным, честно пишем об этом."""
    safe = re.sub(r"[^\w]+", "_", family)
    cache = root / ".montazh" / "shrifty" / f"{safe}_{weight}{'i' if italic else ''}.css"
    if cache.exists():
        return cache.read_text(encoding="utf-8"), f"{family} {weight} (Google Fonts)"
    ua = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
          "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
    fam = urllib.parse.quote_plus(family)
    tries = [f"{fam}:ital,wght@{1 if italic else 0},{weight}", f"{fam}:wght@{weight}", fam]
    css = None
    for q in tries:
        try:
            req = urllib.request.Request(f"https://fonts.googleapis.com/css2?family={q}&display=block",
                                         headers={"User-Agent": ua})
            css = urllib.request.urlopen(req, timeout=30).read().decode("utf-8")
            break
        except Exception:
            continue
    if not css:
        return "", f"{family} — не скачался (нет интернета или нет такого шрифта в Google Fonts), нарисовано похожим системным"
    blocks = re.findall(r"/\*\s*([\w-]+)\s*\*/\s*(@font-face\s*{[^}]*})", css)
    if not blocks:
        blocks = [("all", b) for b in re.findall(r"@font-face\s*{[^}]*}", css)]
    keep = {"cyrillic", "cyrillic-ext", "latin", "latin-ext", "all"}
    out = []
    for subset, block in blocks:
        if subset not in keep:
            continue
        m = re.search(r"url\((https://[^)]+)\)", block)
        if not m:
            continue
        data = urllib.request.urlopen(urllib.request.Request(m.group(1), headers={"User-Agent": ua}), timeout=60).read()
        fmt = "woff2" if m.group(1).endswith("woff2") else "truetype"
        b64 = base64.b64encode(data).decode("ascii")
        block = block.replace(m.group(0), f"url(data:font/{fmt};base64,{b64})")
        block = re.sub(r"font-family:\s*'[^']*'", "font-family: 'SubFont'", block)
        out.append(block)
    if not out:
        return "", f"{family} — не нашёл кириллицу в Google Fonts, нарисовано похожим системным"
    txt = "\n".join(out)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(txt, encoding="utf-8")
    return txt, f"{family} {weight} (Google Fonts)"


# ---------- рисовалка ----------

HTML = r"""<!doctype html><html><head><meta charset="utf-8"><style>
__FONTCSS__
html,body{margin:0;padding:0;background:transparent;width:__VW__px;height:__VH__px;overflow:hidden}
#box{position:absolute;left:0;right:0;margin:0 auto;width:fit-content;box-sizing:border-box;
  font-family:'SubFont',__FALLBACK__;font-weight:__W__;font-style:__ITAL__;line-height:__LH__;
  letter-spacing:__LS__em;color:__COLOR__;text-align:__ALIGN__;text-wrap:balance;transform-origin:50% 50%;
  __BOXCSS__}
#in{__INCSS__}
.w{display:inline-block;white-space:pre;transform-origin:50% 60%;__WCSS__}
.w.ak{__AKCSS__}
.w.on{__ONCSS__}
.w.fut{__FUTCSS__}
</style></head><body><div id="box"><span id="in"></span></div><script>
const VW=__VW__, VH=__VH__, Z=__ZONE__, BASE=__SIZE__, MAXW=__MAXW__, CY=__CY__, CH=__CHARS__;
const lay={};
function backOut(p){const c1=1.70158,c3=c1+1;return 1+c3*Math.pow(p-1,3)+c1*Math.pow(p-1,2);}
function fill(words, active, shown, ak){
  const inn=document.getElementById('in'); inn.innerHTML='';
  words.forEach((t,i)=>{ if(i) inn.appendChild(document.createTextNode(' '));
    const s=document.createElement('span'); s.className='w'; s.textContent=t;
    if(ak && ak.indexOf(i)>=0) s.classList.add('ak'); if(i===active) s.classList.add('on'); if(i>=shown) s.classList.add('fut'); inn.appendChild(s); });
}
function layout(id, words){
  if(lay[id]) return lay[id];
  const box=document.getElementById('box');
  let size=BASE; box.style.transform='none';
  for(let k=0;k<40;k++){
    box.style.fontSize=size+'px'; box.style.maxWidth=Math.min(MAXW, CH*size*0.72)+'px';
    fill(words, words.length-1, words.length, []); box.style.top='0px';
    const r=box.getBoundingClientRect();
    if(r.width<=Z.r-Z.l && r.height<=Z.b-Z.t) break;
    size*=0.94;
  }
  const r=box.getBoundingClientRect();
  let top=CY-r.height/2; top=Math.max(Z.t, Math.min(top, Z.b-r.height));
  lay[id]={size:size,top:top,h:r.height}; return lay[id];
}
window.draw=function(s){
  const L=layout(s.id, s.words), box=document.getElementById('box');
  box.style.fontSize=L.size+'px'; box.style.maxWidth=Math.min(MAXW, CH*L.size*0.72)+'px'; box.style.top=L.top+'px';
  fill(s.words, s.active, s.shown, s.ak);
  const p=s.p, A=s.anim; let tr='none', op=1;
  if(p<1){ if(A==='pop'){tr='scale('+(0.6+0.4*backOut(p))+')'; op=Math.min(1,p*2);}
    else if(A==='fade'){op=p;} else if(A==='slide'){tr='translateY('+((1-p)*0.035*VH)+'px)'; op=p;} }
  box.style.transform=tr; box.style.opacity=op;
  if(s.active>=0){ const on=document.querySelectorAll('.w')[s.active];
    let sc=__HLSCALE__; if(s.wp<1){ sc=sc*(0.7+0.3*backOut(s.wp)); }
    if(sc!==1) on.style.transform='scale('+sc+')'; }
  const r=box.getBoundingClientRect();
  return {l:r.left,t:r.top,r:r.right,b:r.bottom};
};
</script></body></html>"""


def rgba(color: str, alpha: float) -> str:
    c = color.strip()
    if c.startswith("#") and len(c) in (4, 7):
        if len(c) == 4:
            c = "#" + "".join(x * 2 for x in c[1:])
        r, g, b = int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)
        return f"rgba({r},{g},{b},{alpha})"
    return c


def build_html(st: dict, fontcss: str, vw: int, vh: int, vertical: bool) -> tuple[str, dict]:
    sh, pz, pl, hl = st["shrift"], st["poziciya"], st["plashka"], st["podsvetka"]
    size = sh.get("razmer", 72) if vertical else (sh.get("razmer_gorizont") or sh.get("razmer", 72) * 0.75)
    cy = (pz.get("y", 0.7) if vertical else pz.get("y_gorizont", 0.84)) * vh
    if vertical:  # безопасная зона рилсов: y 300…1550 из 1920, по бокам 6 %
        zone = {"t": vh * 300 / 1920, "b": vh * 1550 / 1920, "l": vw * 0.06, "r": vw * 0.94}
    else:
        zone = {"t": vh * 0.08, "b": vh * 0.92, "l": vw * 0.06, "r": vw * 0.94}
    maxw = min(pz.get("shirina_max", 0.84) * vw, zone["r"] - zone["l"])
    shadow = []
    t = st.get("ten", {})
    if t.get("vkl"):
        shadow.append(f"0 {t.get('sdvig_y', 3)}px {t.get('razmytie', 12)}px {t.get('cvet', 'rgba(0,0,0,.5)')}")
    ob = st.get("obvodka", {})
    stroke = ""
    if ob.get("tolschina", 0) > 0:
        stroke = (f"-webkit-text-stroke:{2 * ob['tolschina']}px {ob.get('cvet', '#000')};"
                  "paint-order:stroke fill;")
    pad = pl.get("otstup", [8, 18])
    bg = rgba(pl.get("cvet", "#000"), pl.get("prozrachnost", 0.6))
    rad = pl.get("skruglenie", 16)
    boxcss = incss = wcss = ""
    mode = pl.get("rezhim", "net")
    if mode == "fraza":
        boxcss = f"background:{bg};border-radius:{rad}px;padding:{pad[0]}px {pad[1]}px;"
    elif mode == "stroka":
        incss = (f"background:{bg};border-radius:{rad}px;padding:{pad[0]}px {pad[1]}px;"
                 "-webkit-box-decoration-break:clone;box-decoration-break:clone;")
    elif mode == "slovo":
        wcss = f"background:{bg};border-radius:{rad}px;padding:{pad[0]}px {pad[1] * 0.6}px;margin:2px 0;"
    if hl.get("plashka") and mode != "slovo":
        # у каждого слова тот же отступ, что у подсвеченного — строка не прыгает, когда плашка переезжает
        wcss += f"padding:{pad[0] * 0.5}px {pad[1] * 0.5}px;border-radius:{rad}px;"
    wcss += stroke + (f"text-shadow:{','.join(shadow)};" if shadow else "")
    oncss = ""
    if hl.get("vkl"):
        oncss += f"color:{hl.get('cvet', '#FFE14D')};"
        if hl.get("plashka"):
            oncss += f"background:{hl['plashka']};text-shadow:none;"
            if hl.get("tekst_na_plashke"):
                oncss += f"color:{hl['tekst_na_plashke']};"
    ak = st.get("akcent", {})
    akcss = ""
    if ak.get("vkl"):
        akcss = f"color:{ak.get('cvet', '#DDF25A')};"
        if ak.get("plashka"):
            akcss += f"background:{ak['plashka']};text-shadow:none;border-radius:{rad}px;padding:0 {pad[1] * 0.4}px;"
            if ak.get("tekst_na_plashke"):
                akcss += f"color:{ak['tekst_na_plashke']};"
    fut = st["slova"].get("budushie", "vidny")
    futcss = {"skryty": "visibility:hidden;", "tusklye": "opacity:0.35;"}.get(fut, "")
    fallback = ("Georgia,'Times New Roman',serif" if re.search(r"serif|playfair|cormorant|lora|merriweather|pt serif",
                                                                sh.get("semeystvo", ""), re.I) and "sans" not in sh.get("semeystvo", "").lower()
                else "'Arial Black',Arial,'Helvetica Neue',sans-serif")
    rep = {
        "__FONTCSS__": fontcss, "__VW__": str(vw), "__VH__": str(vh), "__FALLBACK__": fallback,
        "__W__": str(sh.get("ves", 800)), "__ITAL__": "italic" if sh.get("kursiv") else "normal",
        "__LH__": str(sh.get("mezhstrok", 1.1)), "__LS__": str(sh.get("mezhbukv", 0)),
        "__COLOR__": st.get("cvet", "#FFFFFF"), "__ALIGN__": pz.get("vyravnivanie", "center"),
        "__BOXCSS__": boxcss, "__INCSS__": incss, "__WCSS__": wcss, "__ONCSS__": oncss or "color:inherit;", "__AKCSS__": akcss or "color:inherit;",
        "__FUTCSS__": futcss or "opacity:1;", "__ZONE__": json.dumps(zone), "__SIZE__": f"{size:.1f}",
        "__MAXW__": f"{maxw:.1f}", "__CY__": f"{cy:.1f}", "__CHARS__": str(st["slova"].get("simvolov_v_stroke", 18)),
        "__HLSCALE__": str(hl.get("masshtab", 1.0) if hl.get("vkl") else 1.0),
    }
    html = HTML
    for k, v in rep.items():
        html = html.replace(k, v)
    return html, zone


def plan_states(caps: list[dict], st: dict, fps: float, dur: float) -> list[tuple]:
    """Список (кадр_с, кадр_по, состояние | None). Состояние: id подписи, слова, активное слово, сколько видно, анимация."""
    hl_on = st["podsvetka"].get("vkl", False)
    fut = st["slova"].get("budushie", "vidny")
    pv = st.get("poyavlenie", {})
    anim, adur, each = pv.get("tip", "net"), float(pv.get("dlitelnost", 0.12)), bool(pv.get("kazhdoe_slovo", False))
    na = max(1, min(8, round(adur * fps))) if anim != "net" else 0
    per_word = hl_on or fut != "vidny" or each
    total = int(round(dur * fps))
    out = []
    last = 0  # слова у расшифровки бывают внахлёст: кадры идут строго подряд, иначе уедет синхронизация
    for ci, c in enumerate(caps):
        ws = c["words"]
        n = len(ws)
        segs = []
        if per_word:
            for k in range(n):
                t0 = c["start"] if k == 0 else ws[k]["s"]
                t1 = ws[k + 1]["s"] if k + 1 < n else c["end"]
                segs.append((t0, t1, k if hl_on else -1, k + 1 if fut != "vidny" else n, k))
        else:
            segs.append((c["start"], c["end"], -1, n, 0))
        for t0, t1, act, shown, k in segs:
            f0, f1 = max(int(round(t0 * fps)), last), min(int(round(t1 * fps)), total)
            if f1 <= f0:
                continue
            base = {"id": ci, "words": c["text"], "ak": c["ak"], "active": act, "shown": shown, "anim": anim,
                    "p": 1, "wp": 1}
            f = f0
            if na and k == 0:
                for i in range(min(na, f1 - f0)):
                    out.append((f, f + 1, dict(base, p=(i + 1) / (na + 1))))
                    f += 1
            elif na and each and k > 0:
                for i in range(min(na, f1 - f0)):
                    out.append((f, f + 1, dict(base, wp=(i + 1) / (na + 1))))
                    f += 1
            if f1 > f:
                out.append((f, f1, base))
            last = max(last, f1)
    return out


def render_pngs(html: str, states: list[tuple], vw: int, vh: int, dpr: float, tmp: Path):
    from playwright.sync_api import sync_playwright
    page_file = tmp / "scena.html"
    page_file.write_text(html, encoding="utf-8")
    files, boxes, seen = [], [], {}
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": vw, "height": vh}, device_scale_factor=dpr)
        pg.goto(page_file.as_uri())
        pg.evaluate("document.fonts.ready.then(()=>1)")
        pg.wait_for_timeout(200)
        for n, (f0, f1, s) in enumerate(states):
            if s is None:
                files.append(None)
                continue
            key = json.dumps([s["id"], s["active"], s["shown"], round(s["p"], 3), round(s["wp"], 3)])
            if key in seen:
                files.append(seen[key])
                continue
            box = pg.evaluate("s => window.draw(s)", s)
            if s["p"] >= 1 and s["wp"] >= 1:
                boxes.append(box)
            out = tmp / f"s{len(seen):05d}.png"
            pg.screenshot(path=str(out), omit_background=True)
            seen[key] = out
            files.append(out)
            if len(seen) % 50 == 0:
                say(f"  нарисовано надписей: {len(seen)}")
        b.close()
    return files, boxes, len(seen)


def blank_png(path: Path, w: int, h: int) -> None:
    from PIL import Image
    Image.new("RGBA", (w, h), (0, 0, 0, 0)).save(path)


def write_concat(states, files, total: int, fps_num: float, blank: Path, out: Path) -> None:
    """Склеивает картинки во временную ленту: каждой — своё число кадров, пустая — между фразами."""
    seq = []
    cur = 0
    for (f0, f1, _), fpath in zip(states, files):
        if f1 <= cur:
            continue
        f0 = max(f0, cur)
        if f0 > cur:
            seq.append([blank, f0 - cur])
        seq.append([fpath or blank, f1 - f0])
        cur = f1
    if total > cur:
        seq.append([blank, total - cur])
    merged = []
    for p, n in seq:
        if merged and merged[-1][0] == p:
            merged[-1][1] += n
        else:
            merged.append([p, n])
    lines = ["ffconcat version 1.0"]
    for p, n in merged:
        q = Path(p).as_posix().replace("'", "'\\''")
        lines += [f"file '{q}'", f"duration {n / fps_num:.6f}"]
    q = Path(merged[-1][0]).as_posix().replace("'", "'\\''")
    lines.append(f"file '{q}'")
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")


def encode(ff: str, src: Path, concat: Path, info: dict, out: Path) -> None:
    hdr = info["trc"] in ("arib-std-b67", "smpte2084")
    if hdr:
        venc = ["-c:v", "libx265", "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p10le", "-tag:v", "hvc1",
                "-color_primaries", info["prim"], "-color_trc", info["trc"], "-colorspace", info["space"] or "bt2020nc"]
    else:
        big = min(info["w"], info["h"]) >= 2000  # 4K сжимаем быстрее: разница в качестве на глаз не видна
        venc = ["-c:v", "libx264", "-preset", "veryfast" if big else "fast", "-crf", "18", "-pix_fmt", "yuv420p"]
        if info["prim"] == "bt709":
            venc += ["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709"]
    graph = (f"[1:v]fps={info['fps_str']},scale={info['w']}:{info['h']}:flags=lanczos,format=rgba[s];"
             f"[0:v][s]overlay=0:0:eof_action=pass:format=auto[v]")
    cmd = [ff, "-y", "-hide_banner", "-v", "error", "-stats", "-i", src,
           "-f", "concat", "-safe", "0", "-i", concat, "-filter_complex", graph,
           "-map", "[v]", "-map", "0:a?", *venc, "-r", info["fps_str"], "-c:a", "copy",
           "-map_metadata", "-1", "-movflags", "+faststart", out]
    r = subprocess.run([str(c) for c in cmd])
    if r.returncode != 0:
        sys.exit("ffmpeg не собрал видео — пришли Claude текст ошибки выше.")


# ---------- проверка глазами ----------

def contact_sheet(ff: str, frames: list[tuple[float, Path | None]], src: Path, info: dict, vertical: bool,
                  out: Path, tmp: Path, title: str) -> None:
    """Лист кадров: кадр видео (+ надпись, если она ещё не вшита) и красные линии безопасной зоны."""
    from PIL import Image, ImageDraw
    tiles = []
    tw = 360 if vertical else 640
    th = round(tw * info["h"] / info["w"])
    for i, (t, overlay) in enumerate(frames):
        fp = tmp / f"k{i}.png"
        run([ff, "-y", "-v", "error", "-ss", f"{t:.3f}", "-i", src, "-frames:v", 1,
             "-vf", f"scale={info['w']}:{info['h']}", fp])
        if not fp.exists():
            continue
        im = Image.open(fp).convert("RGBA")
        if overlay is not None:
            ov = Image.open(overlay).convert("RGBA").resize(im.size, Image.LANCZOS)
            im = Image.alpha_composite(im, ov)
        im = im.convert("RGB").resize((tw, th), Image.LANCZOS)
        d = ImageDraw.Draw(im)
        if vertical:
            for y in (300, 1550):
                yy = round(th * y / 1920)
                d.line([(0, yy), (tw, yy)], fill=(255, 40, 40), width=2)
        else:
            for fy in (0.08, 0.92):
                d.line([(0, round(th * fy)), (tw, round(th * fy))], fill=(255, 40, 40), width=2)
        for fx in (0.06, 0.94):
            d.line([(round(tw * fx), 0), (round(tw * fx), th)], fill=(255, 40, 40), width=1)
        d.rectangle([0, 0, 70, 22], fill=(0, 0, 0))
        d.text((5, 5), mmss(t), fill=(255, 255, 255))
        tiles.append(im)
    if not tiles:
        return
    cols = min(len(tiles), 4 if vertical else 3)
    rows = (len(tiles) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * tw + (cols + 1) * 8, rows * th + (rows + 1) * 8 + 30), (24, 24, 24))
    ImageDraw.Draw(sheet).text((10, 9), title, fill=(255, 255, 255))
    for i, im in enumerate(tiles):
        sheet.paste(im, (8 + (i % cols) * (tw + 8), 38 + (i // cols) * (th + 8)))
    sheet.save(out, quality=88)


# ---------- главное ----------

def main() -> None:
    ap = argparse.ArgumentParser(description="Субтитры в стиле ученика.")
    ap.add_argument("video")
    ap.add_argument("--stil")
    ap.add_argument("--out")
    ap.add_argument("--proba", action="store_true", help="только картинка-проба, без сборки")
    ap.add_argument("--whisper", action="store_true")
    ap.add_argument("--yazyk", default="ru")
    ap.add_argument("--zanovo", action="store_true", help="расшифровать заново")
    ap.add_argument("--akcenty", help="слова через запятую, которые выделить акцентом")
    a = ap.parse_args()

    root = find_root()
    tl = tools(root)
    src = Path(a.video).expanduser().resolve()
    if not src.exists():
        sys.exit(f"Нет файла: {src}")
    stil_path = Path(a.stil).expanduser() if a.stil else root / "Референсы" / "stil-subtitrov.json"
    if not stil_path.is_absolute():
        stil_path = (Path.cwd() / stil_path).resolve()
    if stil_path.exists():
        st = merge(BAZOVYJ, json.loads(stil_path.read_text(encoding="utf-8")))
        stil_name = f"{st.get('nazvanie', stil_path.stem)} (`{stil_path.name}`)"
    else:
        if a.stil:
            sys.exit(f"Нет файла стиля: {stil_path}")
        st = copy.deepcopy(BAZOVYJ)
        stil_name = st["nazvanie"] + " — образца ещё нет"
    if a.out:
        out = Path(a.out).expanduser().resolve()
    else:
        out = root / "Готовые видео" / f"{src.stem}_subtitry.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()

    info = probe(tl["ffprobe"], src)
    vertical = info["h"] > info["w"]
    say(f"• Видео: {src.name}, {mmss(info['dur'])}, {info['w']}×{info['h']} ({'вертикальное' if vertical else 'горизонтальное'})")
    say(f"• Стиль: {stil_name}")
    if not info["audio"]:
        sys.exit("В видео нет звука — субтитры делать не из чего.")
    words, engine, cache = get_words(root, tl, src, a.yazyk, a.whisper, a.zanovo)
    if not words:
        sys.exit("Речь не найдена — субтитры делать не из чего.")
    n_ak = mark_accents(words, st, a.akcenty)
    if a.akcenty and st["akcent"].get("vkl"):  # запоминаем акценты в расшифровке — правки стиля их не потеряют
        d = json.loads(cache.read_text(encoding="utf-8"))
        d["words"] = words
        cache.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    caps = group_words(words, st, info["dur"])
    say(f"• Слов: {len(words)}, надписей: {len(caps)}")

    short = min(info["w"], info["h"])
    k = 1080 / short
    vw, vh = round(info["w"] * k), round(info["h"] * k)
    dpr = max(1.0, min(2.0, short / 1080))
    fontcss, font_note = font_css(root, st["shrift"]["semeystvo"], int(st["shrift"].get("ves", 800)),
                                  bool(st["shrift"].get("kursiv")))
    html, zone = build_html(st, fontcss, vw, vh, vertical)
    fps = info["fps"]
    states = plan_states(caps, st, fps, info["dur"])

    with tempfile.TemporaryDirectory(prefix="subtitry_") as td:
        tmp = Path(td)
        if a.proba:
            idx = [i for i, (_, _, s) in enumerate(states) if s and s["p"] >= 1 and s["wp"] >= 1]
            pick = [idx[round(j * (len(idx) - 1) / 3)] for j in range(4)] if len(idx) >= 4 else idx
            sub = [states[i] for i in pick]
            files, boxes, _ = render_pngs(html, sub, vw, vh, dpr, tmp)
            proba = out.with_name(out.stem.replace("_subtitry", "") + "_proba.jpg")
            frames = [((f0 + f1) / 2 / fps, fp) for (f0, f1, _), fp in zip(sub, files)]
            contact_sheet(tl["ffmpeg"], frames, src, info, vertical, proba, tmp, "proba")
            say(f"\nПроба готова: {proba}")
            say("Посмотри картинку. Красные линии — граница безопасной зоны, текст должен быть внутри.")
            return
        say("• Рисую надписи…")
        files, boxes, n_png = render_pngs(html, states, vw, vh, dpr, tmp)
        ow, oh = round(vw * dpr), round(vh * dpr)
        blank = tmp / "pusto.png"
        blank_png(blank, ow, oh)
        concat = tmp / "lenta.txt"
        write_concat(states, files, int(round(info["dur"] * fps)), fps, blank, concat)
        say("• Собираю видео" + (" (4K — пара минут)…" if short >= 2000 else "…"))
        encode(tl["ffmpeg"], src, concat, info, out)
        real = probe(tl["ffprobe"], out)
        kadry = out.with_name(out.stem + "_kadry.jpg")
        full = [s for s in states if s[2] and s[2]["p"] >= 1 and s[2]["wp"] >= 1]
        step = max(1, len(full) // 8)
        frames = [((f0 + f1) / 2 / fps, None) for f0, f1, _ in full[::step][:8]]
        contact_sheet(tl["ffmpeg"], frames, out, real, vertical, kadry, tmp, "subtitry")

    # безопасная зона: проверяем по настоящим рамкам надписей, которые измерил браузер
    if boxes:
        top, bot = min(b["t"] for b in boxes), max(b["b"] for b in boxes)
        lef, rig = min(b["l"] for b in boxes), max(b["r"] for b in boxes)
        ok = top >= zone["t"] - 1 and bot <= zone["b"] + 1 and lef >= zone["l"] - 1 and rig <= zone["r"] + 1
        if vertical:
            zone_txt = (f"{'да' if ok else 'НЕТ'} — текст от y={top * 1920 / vh:.0f} до y={bot * 1920 / vh:.0f} "
                        f"(граница 300…1550 из 1920), по бокам от {lef / vw * 100:.0f}% до {rig / vw * 100:.0f}% ширины")
        else:
            zone_txt = (f"{'да' if ok else 'НЕТ'} — текст от {top / vh * 100:.0f}% до {bot / vh * 100:.0f}% высоты "
                        f"(граница 8…92 %), по бокам от {lef / vw * 100:.0f}% до {rig / vw * 100:.0f}%")
    else:
        zone_txt = "надписей нет"
    sh = st["shrift"]
    rep = out.with_name(out.stem + "_otchet.md")
    lines = [
        f"# Субтитры: {src.name}", "",
        f"- Итог: `{out.name}`, {real['w']}×{real['h']}, {mmss(real['dur'])} — длина и звук как в исходнике",
        f"- Стиль: {stil_name}",
        f"- Шрифт: {font_note}, размер {sh.get('razmer')}, цвет {st.get('cvet')}",
        f"- Слов за раз: до {st['slova'].get('za_raz')}, строк до {st['slova'].get('strok_max')}; "
        f"подсветка текущего слова: {'да, ' + str(st['podsvetka'].get('cvet')) if st['podsvetka'].get('vkl') else 'нет'}; "
        f"появление: {st.get('poyavlenie', {}).get('tip')}; акцентных слов: {n_ak}",
        f"- Надписей: {len(caps)}, нарисовано картинок: {n_png}",
        f"- В безопасной зоне: {zone_txt}",
        f"- Расшифровка: {engine}. Ошибка в слове — поправь в `{cache.relative_to(root) if cache.is_relative_to(root) else cache}` и запусти ещё раз",
        f"- Лист кадров для проверки глазами: `{kadry.name}`",
        "", "## Надписи", "", "| Время | Текст |", "|---|---|",
    ]
    for c in caps:
        lines.append(f"| {mmss(c['start'])}–{mmss(c['end'])} | {' '.join(c['text'])} |")
    rep.write_text("\n".join(lines) + "\n", encoding="utf-8")
    say("")
    say(f"Готово за {int(time.time() - t0)} с: {len(caps)} надписей, {mmss(real['dur'])}")
    say(f"  безопасная зона: {zone_txt}")
    say(f"  видео: {out}")
    say(f"  кадры: {kadry}")
    say(f"  отчёт: {rep}")


if __name__ == "__main__":
    main()
