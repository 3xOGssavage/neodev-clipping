import html
import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).parent
RENDER_ROOM = ROOT / "render-room"


def asset(name, src):
    dest = RENDER_ROOM / "assets" / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(str(src), dest)
    return f"assets/{name}"


def _highlight_hook(hook_text: str) -> str:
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
):
    """Video-element composition (bug #1043 fix: loop + data-media-start, muted).

    Audio is mixed in ffmpeg outside HyperFrames (clip.py), so music/whoosh
    paths are accepted but intentionally not embedded — keeps render deterministic.
    broll_path reserved for later transformative pass; pilot uses base video only.
    Writes render-room/index.html, returns path.
    """
    dur = float(duration)
    hook_html = _highlight_hook(hook_text or "")
    caps_html = _captions_html(captions or [], dur)
    vsrc = html.escape(video_src or "assets/clip.mp4", quote=True)
    page = f"""<!doctype html>
<html>
<head>
<meta charset="UTF-8"><meta name="viewport" content="width=1080,height=1920">
<script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>
<style>
  @font-face {{ font-family:"InterBold"; src:url("assets/fonts/Inter-Bold.ttf"); font-weight:700; }}
  *{{margin:0;padding:0;box-sizing:border-box}}
  html,body{{width:1080px;height:1920px;overflow:hidden;background:#000;font-family:InterBold,Inter,sans-serif}}
  #root{{position:absolute;inset:0;background:#000;}}
  #vid-wrap{{position:absolute;inset:0;z-index:1}}
  #vid-wrap video{{width:100%;height:100%;object-fit:cover}}
  #wm{{position:absolute;top:180px;right:150px;font-size:26px;color:rgba(255,255,255,.75);z-index:20;font-weight:700}}
  #hook{{position:absolute;top:380px;left:60px;right:60px;font-size:84px;font-weight:700;color:#fff;
      line-height:1.1;text-wrap:balance;z-index:20;text-shadow:0 6px 0 #000,0 0 40px rgba(0,0,0,.9);}}
  #hook b{{color:#ffe53d}}
  #capLayer{{position:absolute;left:60px;right:60px;top:1250px;text-align:center;z-index:20}}
  .cap{{display:inline-block;font-size:84px;font-weight:700;color:#ffe53d;
       -webkit-text-stroke:4px #000;padding:2px 12px;margin:0 1px;
       text-shadow:0 4px 0 #000,0 0 20px rgba(0,0,0,.85),0 0 50px rgba(0,0,0,.5);
       opacity:0;will-change:transform,opacity}}
</style>
</head>
<body>
<div id="root" data-composition-id="clip" data-start="0" data-duration="{dur:.3f}" data-width="1080" data-height="1920">
  <div id="vid-wrap"><video id="base" data-start="0" data-duration="{dur:.3f}" data-track-index="0" data-media-start="0" src="{vsrc}" muted playsinline loop></video></div>
  <div id="wm" class="clip" data-start="0" data-duration="{dur:.3f}" data-track-index="3">neodev clipping</div>
  <div id="hook" class="clip" data-start="0" data-duration="2" data-track-index="3">{hook_html}</div>
  <div id="capLayer">{caps_html}</div>
</div>
<script>
window.__timelines=window.__timelines||{{}};const tl=gsap.timeline({{paused:true}});
tl.fromTo("#hook",{{y:36,opacity:0}},{{y:0,opacity:1,duration:0.45,ease:"power2.out"}},0);
tl.to("#hook",{{opacity:0,duration:0.22}},1.72);
document.querySelectorAll(".cap").forEach((el)=>{{const t=parseFloat(el.getAttribute("data-start"));tl.fromTo(el,{{scale:0.8,opacity:0,y:28}},{{scale:1,opacity:1,y:0,duration:0.22,ease:"back.out(1.7)"}},t);}});
tl.set({{}},{{}}, {dur:.3f});
window.__timelines["clip"]=tl;
</script>
</body></html>"""
    out = RENDER_ROOM / "index.html"
    out.write_text(page, encoding="utf-8")
    # ensure local font present for headless render
    try:
        src_font = ROOT / "assets" / "fonts" / "Inter-Bold.ttf"
        dst_font = RENDER_ROOM / "assets" / "fonts" / "Inter-Bold.ttf"
        if src_font.exists() and not dst_font.exists():
            dst_font.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(str(src_font), str(dst_font))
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
