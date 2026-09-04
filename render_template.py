import html
import json
import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).parent
RENDER_ROOM = ROOT / "render-room"
STYLES_DIR = ROOT / "styles"

# hormozi-clean values = today's proven output; every preset falls back here.
STYLE_DEFAULTS = {
    "name": "hormozi-clean",
    "font": "Anton",
    "captions": {
        "mode": "word",
        "font_size": 88,
        "color": "#ffffff",
        "highlight": "#FFD93D",
        "stroke": 8,
        "top_px": 1150,
        "caps": True,
    },
    "hook": {"font_size": 84, "top_px": 380, "side_px": 60, "duration_sec": 2.0},
    "bg": "native",
    "crop": "auto",
    "motion": "none",
    "audio": {"music": False, "music_vol": 0.18, "whoosh": True, "whoosh_vol": 0.55},
    "open_offset_sec": {"tiktok": 0, "instagram": 0.4, "youtube": 0.8},
}


def _deep_merge(base, over):
    out = dict(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_style(name):
    """Load styles/<name>.yaml over defaults. Unknown name -> hormozi-clean."""
    import yaml

    style = json.loads(json.dumps(STYLE_DEFAULTS))  # deep copy
    if not name:
        name = "hormozi-clean"
    p = STYLES_DIR / f"{name}.yaml"
    if p.exists():
        try:
            style = _deep_merge(
                style, yaml.safe_load(p.read_text(encoding="utf-8")) or {}
            )
        except Exception as e:
            print(f"[style] bad yaml {name}: {e}, using defaults")
    else:
        print(f"[style] unknown '{name}', using hormozi-clean")
    style["name"] = p.stem if p.exists() else "hormozi-clean"
    return style


def list_styles():
    return sorted(p.stem for p in STYLES_DIR.glob("*.yaml") if p.stem != "_schema")


def asset(name, src):
    dest = RENDER_ROOM / "assets" / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(str(src), dest)
    return f"assets/{name}"


def _highlight_hook(hook_text: str, highlight: str = "#ffe53d") -> str:
    """One keyword in yellow. Longest word >=5 chars gets <b>, rest escaped."""
    words = hook_text.split()
    if not words:
        return ""
    idx = max(
        range(len(words)),
        key=lambda i: len(words[i]) if len(words[i]) >= 5 else -1,
        default=0,
    )
    out = []
    for i, w in enumerate(words):
        e = html.escape(w)
        out.append(f"<b>{e}</b>" if i == idx else e)
    return " ".join(out)


# finance keyword grammar (OpenClip Mozi): money/wins green, warnings red.
MONEY_RE = re.compile(
    r"\$|million|billion|profit|revenue|money|rich|dollar|cost|price|pay\b|"
    r"sales|earn|wealth|cash|invest",
    re.IGNORECASE,
)
RISK_RE = re.compile(
    r"\blose\b|loss|debt|fail|mistake|warning|risk|broke|poor|crash|scam|trap",
    re.IGNORECASE,
)

FONTS = ["Anton-Regular.ttf", "ArchivoBlack-Regular.ttf", "Inter-Bold.ttf"]


def _word_class(w):
    if MONEY_RE.search(w):
        return "w-money"
    if RISK_RE.search(w):
        return "w-risk"
    return "w-hot"


def build_word_groups(slug, start, end, max_words=3, pause_split=0.6):
    """Word-timed caption groups (2-3 words) from transcript word timestamps.

    Returns [{s, e, words: [{w, s, e}]}] times relative to moment start.
    Split on pauses > pause_split or max_words cap. Inner word timing is
    preserved — that's what drives the traveling highlight.
    """
    t_path = ROOT / "campaigns" / slug / "transcript.json"
    if not t_path.exists():
        return []
    t = json.loads(t_path.read_text(encoding="utf-8"))
    words = []
    for seg in t.get("segments", []):
        for w in seg.get("words") or []:
            try:
                ws, we = float(w["start"]), float(w["end"])
            except Exception:
                continue
            if we <= start or ws >= end or we - ws <= 0:
                continue
            txt = str(w.get("word", "")).strip()
            if txt:
                words.append({"w": txt, "s": ws - start, "e": we - start})
    groups, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        gap = (words[i + 1]["s"] - w["e"]) if i + 1 < len(words) else 99
        if len(cur) >= max_words or gap > pause_split:
            groups.append(
                {
                    "s": max(cur[0]["s"], 0),
                    "e": min(cur[-1]["e"], end - start),
                    "words": cur,
                }
            )
            cur = []
    if cur:
        groups.append(
            {
                "s": max(cur[0]["s"], 0),
                "e": min(cur[-1]["e"], end - start),
                "words": cur,
            }
        )
    return [g for g in groups if g["e"] - g["s"] >= 0.05]


def _captions_html_words(groups, duration: float):
    parts = []
    for gi, g in enumerate(groups):
        try:
            s = max(float(g["s"]), 0.0)
            e = min(float(g["e"]), float(duration))
        except Exception:
            continue
        if e - s < 0.05 or s >= duration:
            continue
        spans = []
        for wi, w in enumerate(g.get("words", [])):
            try:
                ws = max(float(w["s"]), 0.0)
            except Exception:
                continue
            t = html.escape(str(w.get("w", "")).strip())
            if not t:
                continue
            spans.append(
                f'<span class="w {_word_class(t)}" id="g{gi}w{wi}" '
                f'data-ws="{ws:.3f}">{t}</span>'
            )
        if not spans:
            continue
        parts.append(
            f'<span class="capline clip" data-start="{s:.3f}" '
            f'data-duration="{e - s:.3f}" data-track-index="2">'
            f"{' '.join(spans)}</span>"
        )
    return "\n".join(parts)


def _apply_delay(captions, delay, duration):
    """Shift caption units so none shows before the title fades.

    Word groups keep inner timing (clip words < delay); chunks get
    s/e clamped. Units fully inside the title window are dropped —
    unless that empties the clip, in which case the first unit moves
    just past the title (never a captionless video).
    """
    if delay <= 0:
        return captions
    kept = []
    for c in captions:
        try:
            s, e = float(c.get("s", 0)), float(c.get("e", 0))
        except Exception:
            continue
        if e <= delay:
            continue
        c = dict(c)
        c["s"] = max(s, delay)
        if "words" in c and isinstance(c["words"], list):
            c["words"] = [
                dict(w, s=max(float(w.get("s", 0)), delay)) for w in c["words"]
            ]
        kept.append(c)
    if not kept and captions:
        c = dict(captions[0])
        c["s"] = min(delay, max(duration - 0.6, 0))
        c["e"] = min(float(captions[0].get("e", delay + 0.6)), duration)
        if "words" in c and isinstance(c["words"], list):
            c["words"] = [dict(w) for w in c["words"]]
        kept = [c]
    return kept


def _captions_html(captions, duration: float) -> str:
    parts = []
    for c in captions:
        try:
            s = float(c.get("s", 0))
            e = float(c.get("e", 0))
        except Exception:
            continue
        if e <= 0 or s >= duration:
            continue
        s = max(0.0, s)
        e = min(float(duration), e)
        if e - s < 0.05:
            continue
        d = e - s
        t = html.escape(str(c.get("text", "")).strip())
        if not t:
            continue
        parts.append(
            f'<span class="cap clip" data-start="{s:.3f}" data-duration="{d:.3f}" data-track-index="2">{t}</span>'
        )
    return "\n".join(parts)


def build_composition(
    slug,
    moment_id,
    hook_text,
    captions,
    video_src,
    duration,
    music_path=None,
    whoosh_path=None,
    broll_path=None,
    style=None,
):
    """Parametric video-element composition (bug #1043 fix: loop + data-media-start, muted).

    style: dict from load_style() (or name string). None -> hormozi-clean,
    which reproduces the exact proven output. Audio is mixed in ffmpeg
    outside HyperFrames (clip.py); broll/gameplay arrive as video_src.
    Writes render-room/index.html, returns path.
    """
    st = (
        load_style(style)
        if isinstance(style, str) or style is None
        else _deep_merge(json.loads(json.dumps(STYLE_DEFAULTS)), style)
    )
    cap = st["captions"]
    hk = st["hook"]
    mode = cap.get("mode", "chunk")
    dur = float(duration)
    # Title plays solo 0-1.5s (user-approved); captions begin as it fades.
    hook_dur = min(float(hk.get("duration_sec", 2.0)), 1.5, dur)
    kw_color = cap.get("highlight", "#FFD93D")
    hook_html = _highlight_hook(hook_text or "", kw_color)
    captions = _apply_delay(captions or [], hook_dur, dur)
    if (
        mode == "word"
        and captions
        and isinstance(captions[0], dict)
        and "words" in captions[0]
    ):
        caps_html = _captions_html_words(captions, dur)
        word_js = (
            '\ndocument.querySelectorAll(".capline .w").forEach((w)=>{'
            'const t=parseFloat(w.getAttribute("data-ws"));'
            'tl.call(()=>{w.classList.add("on");},null,t);'
            'tl.fromTo(w,{scale:1},{scale:1.1,duration:0.1,ease:"power2.out"},t);});'
        )
    else:
        if mode == "word":
            print("[style] word mode got chunk input — rendering chunk")
        caps_html = _captions_html(captions or [], dur)
        word_js = (
            '\ndocument.querySelectorAll(".cap").forEach((el)=>{'
            'const t=parseFloat(el.getAttribute("data-start"));'
            "tl.fromTo(el,{scale:0.96,opacity:0},{scale:1,opacity:1,"
            'duration:0.12,ease:"power2.out"},t);});'
        )
    vsrc = html.escape(video_src or "assets/clip.mp4", quote=True)
    fs, cc = int(cap["font_size"]), cap["color"]
    stroke, ctop = int(cap["stroke"]), int(cap["top_px"])
    hfs, htop, hside = int(hk["font_size"]), int(hk["top_px"]), int(hk["side_px"])
    zoom_js = ""
    if st.get("motion") == "zoom":
        zoom_js = (
            f'\ntl.fromTo("#vid-wrap",{{scale:1}},{{scale:1.06,'
            f'duration:{dur:.3f},ease:"none"}},0);'
        )
    fontfam = (
        '"Anton","ArchivoBlack",InterBold,sans-serif'
        if st.get("font", "Anton") == "Anton"
        else "InterBold,Inter,sans-serif"
    )
    upcase = "text-transform:uppercase;" if cap.get("caps", True) else ""
    # dim layer over blurred bg so white text survives bright footage
    _blur = st.get("bg") == "blurfill"
    dim_div = '<div id="dim"></div>' if _blur else ""
    dim_css = (
        "#dim{{position:absolute;inset:0;background:rgba(0,0,0,.35);z-index:2}}"
        if _blur
        else ""
    )
    page = f"""<!doctype html>
<html>
<head>
<meta charset="UTF-8"><meta name="viewport" content="width=1080,height=1920">
<script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>
<style>
  @font-face {{ font-family:"InterBold"; src:url("assets/fonts/Inter-Bold.ttf"); font-weight:700; }}
  @font-face {{ font-family:"Anton"; src:url("assets/fonts/Anton-Regular.ttf"); font-weight:400; }}
  @font-face {{ font-family:"ArchivoBlack"; src:url("assets/fonts/ArchivoBlack-Regular.ttf"); font-weight:400; }}
  *{{margin:0;padding:0;box-sizing:border-box}}
  html,body{{width:1080px;height:1920px;overflow:hidden;background:#000;font-family:{fontfam}}}
  #root{{position:absolute;inset:0;background:#000;}}
  #vid-wrap{{position:absolute;inset:0;z-index:1}}
  #vid-wrap video{{width:100%;height:100%;object-fit:cover}}{dim_css}
  #hook{{position:absolute;top:{htop}px;left:{hside}px;right:{hside}px;font-size:{hfs}px;font-weight:700;color:#fff;
      line-height:1.1;text-wrap:balance;z-index:20;text-shadow:0 6px 0 #000,0 0 40px rgba(0,0,0,.9);}}
  #hook b{{color:{kw_color}}}
  #capLayer{{position:absolute;left:60px;right:60px;top:{ctop}px;text-align:center;z-index:20}}
  .cap,.capline{{display:inline-block;font-family:{fontfam};{upcase}font-size:{fs}px;font-weight:700;color:{cc};
       -webkit-text-stroke:{stroke}px #000;padding:2px 12px;margin:0 1px;
       text-shadow:0 4px 0 #000,0 0 20px rgba(0,0,0,.85),0 0 50px rgba(0,0,0,.5);
       opacity:0;will-change:transform,opacity}}
  .capline .w{{display:inline-block;color:{cc};margin:0 14px;transition:color .06s,transform .06s}}
  .capline .w.on{{transform:scale(1.08)}}
  .capline .w-hot.on{{color:{kw_color}}}
  .capline .w-money.on{{color:#39FF14}}
  .capline .w-risk.on{{color:#FF5252}}
</style>
</head>
<body>
<div id="root" data-composition-id="clip" data-start="0" data-duration="{dur:.3f}" data-width="1080" data-height="1920">
  <div id="vid-wrap"><video id="base" data-start="0" data-duration="{dur:.3f}" data-track-index="0" data-media-start="0" src="{vsrc}" muted playsinline loop></video></div>{dim_div}
  <div id="hook" class="clip" data-start="0" data-duration="{hook_dur:.3f}" data-track-index="3">{hook_html}</div>
  <div id="capLayer">{caps_html}</div>
</div>
<script>
window.__timelines=window.__timelines||{{}};const tl=gsap.timeline({{paused:true}});
tl.fromTo("#hook",{{y:36,opacity:0}},{{y:0,opacity:1,duration:0.45,ease:"power2.out"}},0);
tl.to("#hook",{{opacity:0,duration:0.22}},{max(hook_dur - 0.28, 0.3):.3f});{zoom_js}
document.querySelectorAll(".capline").forEach((el)=>{{const t=parseFloat(el.getAttribute("data-start"));tl.fromTo(el,{{scale:0.96,opacity:0}},{{scale:1,opacity:1,duration:0.12,ease:"power2.out"}},t);}});{word_js}
tl.set({{}},{{}}, {dur:.3f});
window.__timelines["clip"]=tl;
</script>
</body></html>"""
    out = RENDER_ROOM / "index.html"
    out.write_text(page, encoding="utf-8")
    # ensure local fonts present for headless render
    try:
        for _f in FONTS:
            _s, _d = (
                ROOT / "assets" / "fonts" / _f,
                RENDER_ROOM / "assets" / "fonts" / _f,
            )
            if _s.exists() and not _d.exists():
                _d.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(str(_s), str(_d))
    except Exception:
        pass
    return str(out)


def run_hyperframes(slug, moment_id, out_path):
    """Invoke hyperframes CLI from render-room. Returns True/False. No --rotateTo."""
    render_exe = ROOT / "node_modules" / ".bin" / "hyperframes.cmd"
    if not render_exe.exists():
        print("[HyperFrames] missing render exe")
        return False
    out = Path(out_path)
    # lint first (fast fail), never fail hard on lint warnings
    try:
        subprocess.run(
            [str(render_exe), "lint"],
            cwd=str(RENDER_ROOM),
            capture_output=True,
            text=True,
            timeout=60,
        )
    except Exception as e:
        print(f"[HyperFrames] lint skip: {e}")
    res = subprocess.run(
        [str(render_exe), "render", "--output", str(out)],
        cwd=str(RENDER_ROOM),
        capture_output=True,
        text=True,
        timeout=480,
    )
    if res.returncode != 0 or not out.exists():
        err = (res.stderr or res.stdout or "")[-500:]
        print(f"[HyperFrames] {moment_id} failed: {err}")
        return False
    try:
        if out.stat().st_size < 50_000:
            print(f"[HyperFrames] {moment_id} output too small")
            return False
    except Exception:
        return False
    return True


def load_caption_chunks(slug, start, end):
    t_path = ROOT / "campaigns" / slug / "transcript.json"
    if not t_path.exists():
        return []
    t = json.loads(t_path.read_text(encoding="utf-8"))
    chunks = []
    for seg in t.get("segments", []):
        words = seg.get("words") or []
        if not words:
            continue
        in_range = [w for w in words if w["start"] < end and w["end"] > start]
        if not in_range:
            continue
        i = 0
        while i < len(in_range):
            w0 = in_range[i]
            w1 = in_range[i + 1] if i + 1 < len(in_range) else None
            if w1 and (w1["end"] - w0["start"]) <= 0.55:
                chunks.append(
                    {
                        "s": max(w0["start"] - start, 0),
                        "e": min(w1["end"] - start, end - start),
                        "text": (w0["word"].strip() + " " + w1["word"].strip()).strip(),
                    }
                )
                i += 2
            else:
                chunks.append(
                    {
                        "s": max(w0["start"] - start, 0),
                        "e": min(w0["end"] - start, end - start),
                        "text": w0["word"].strip(),
                    }
                )
                i += 1
    return chunks
