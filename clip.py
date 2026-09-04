#!/usr/bin/env python3
"""neodev clipping — single CLI for semi-auto clipping business.
Usage: python clip.py new <url> <slug> | moments <slug> | render <slug> | qc <slug> | track | cleanup | learn
ponytail: one file, no abstractions, stdlib + pydantic/yaml/requests only. Add deps only after 2-month avg $400.
"""

import argparse, csv, json, re, shutil, subprocess, sys, zipfile
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).parent
BIN = ROOT / "bin"
LIB = ROOT / "library"
CAMPAIGNS = ROOT / "campaigns"
READY = ROOT / "ready_to_post"
LEDGER = ROOT / "ledger.csv"
BRIEF_EXAMPLE = ROOT / "brief.example.yaml"
ASSETS = ROOT / "assets"
FONTS = ASSETS / "fonts"
SFX = ASSETS / "sfx"
# ponytail: Phase2 polish helpers — stdlib only, per-clip variety via pool

FFMPEG = BIN / "ffmpeg.exe"
FFPROBE = BIN / "ffprobe.exe"
YTDLP = BIN / "yt-dlp.exe"


def run(cmd, **kw):
    print(f"$ {' '.join(map(str, cmd))}")
    return subprocess.run(cmd, **kw)


def ensure_bin():
    for p in [FFMPEG, FFPROBE, YTDLP]:
        if not p.exists():
            sys.exit(f"missing {p} — Step 1 incomplete")


def load_dotenv():
    # ponytail: stdlib dotenv — no dep, .env ignored
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                import os

                os.environ.setdefault(k.strip(), v.strip())


def get_pexels_key():
    load_dotenv()
    import os

    return os.getenv("PEXELS_API_KEY", "").strip()


def extract_keywords(text, n=3):
    # ponytail: stdlib longest bigrams fallback — no LLM, B-roll categories
    import re

    stops = {
        "the",
        "a",
        "an",
        "and",
        "or",
        "in",
        "on",
        "of",
        "to",
        "for",
        "with",
        "is",
        "are",
        "you",
        "this",
        "that",
    }
    words = [
        w.lower() for w in re.findall(r"[A-Za-z]{3,}", text) if w.lower() not in stops
    ]
    # bigrams
    bigrams = [f"{words[i]} {words[i + 1]}" for i in range(len(words) - 1)]
    scored = sorted(bigrams, key=len, reverse=True)
    uniq = []
    for b in scored:
        if b not in uniq:
            uniq.append(b)
        if len(uniq) >= n:
            break
    if not uniq and words:
        uniq = words[:n]
    # finance fallback
    if not uniq:
        uniq = ["money", "stock-chart", "calculator"]
    return uniq[:n]


def get_whoosh(clip_idx=0):
    # ponytail: pool 5 whooshes, rotate per clip — variety you picked
    if SFX.exists():
        wavs = sorted(SFX.glob("whoosh*.mp3"))
        if wavs:
            return wavs[clip_idx % len(wavs)]
    # single fallback
    fb = SFX / "whoosh.mp3"
    return fb if fb.exists() else None


def get_broll(keywords, clip_idx=0):
    # ponytail: Pexels fetch 3 picks, choose best HD landscape, 0% if no key — no hard fail
    key = get_pexels_key()
    if not key:
        return None
    import requests

    # cache per slug
    cache = ASSETS / "broll_cache"
    cache.mkdir(exist_ok=True)
    q = keywords[clip_idx % len(keywords)] if keywords else "money"
    # fetch 3 — prefer vertical-native portrait 1080x1920 to avoid 40% crop loss (opus.pro rule 5), fallback landscape
    try:
        # try portrait first
        r = requests.get(
            "https://api.pexels.com/videos/search",
            headers={"Authorization": key},
            params={
                "query": q,
                "per_page": 3,
                "orientation": "portrait",
                "size": "medium",
            },
            timeout=10,
        )
        if r.status_code != 200 or not r.json().get("videos"):
            r = requests.get(
                "https://api.pexels.com/videos/search",
                headers={"Authorization": key},
                params={
                    "query": q,
                    "per_page": 3,
                    "orientation": "landscape",
                    "size": "medium",
                },
                timeout=10,
            )
        if r.status_code != 200:
            return None
        vids = r.json().get("videos", [])
        if not vids:
            return None
        # pick best width
        best = max(
            vids,
            key=lambda v: max(
                (f.get("width", 0) for f in v.get("video_files", [])), default=0
            ),
        )
        # pick largest file
        files = sorted(
            best.get("video_files", []), key=lambda f: f.get("width", 0), reverse=True
        )
        if not files:
            return None
        url = files[0]["link"]
        out = cache / f"broll_{q.replace(' ', '_')}_{clip_idx}.mp4"
        if out.exists() and out.stat().st_size > 10000:
            return out
        rr = requests.get(url, timeout=30)
        if rr.status_code == 200 and len(rr.content) > 10000:
            out.write_bytes(rr.content)
            _log_asset("broll", q, url, str(out))
            return out
    except Exception:
        return None
    return None


def face_track_fallback():
    # ponytail: MediaPipe ~10MB face-track stub — returns center if no model/fail, no hard dep
    return None  # center-crop fallback you picked when face not detected


_FACE_MODEL = ASSETS / "models" / "blaze_face_short_range.tflite"
_face_detector = None


def _get_face_detector():
    """Lazy BlazeFace (vendored model, offline). None if unavailable."""
    global _face_detector
    if _face_detector is False:
        return None
    if _face_detector is not None:
        return _face_detector
    try:
        import mediapipe as mp
        from mediapipe.tasks import python
        from mediapipe.tasks.python import vision

        base = python.BaseOptions(model_asset_path=str(_FACE_MODEL))
        opts = vision.FaceDetectorOptions(
            base_options=base, min_detection_confidence=0.25
        )
        _face_detector = vision.FaceDetector.create_from_options(opts)
    except Exception as e:
        print(f"[face] detector unavailable: {e}")
        _face_detector = False
        return None
    return _face_detector


def face_anchor_for_moment(src, t_mid, timeout=60):
    """Largest-face center-x as 0..1 fraction (3 probes), else None.

    One static anchor per moment — never chases (ClipSpeed: hold position).
    Frames via ffmpeg rawvideo (no cv2 needed); numpy only.
    """
    import numpy as np

    det = _get_face_detector()
    if det is None:
        return None
    best = None  # (area, cx)
    for dt in (-2.0, 0.0, 2.0):
        t = max(float(t_mid) + dt, 0.0)
        try:
            pr = subprocess.run(
                [
                    str(FFMPEG),
                    "-y",
                    "-v",
                    "error",
                    "-ss",
                    str(t),
                    "-i",
                    str(src),
                    "-frames:v",
                    "1",
                    "-vf",
                    "scale=512:-2",
                    "-f",
                    "rawvideo",
                    "-pix_fmt",
                    "rgb24",
                    "-",
                ],
                capture_output=True,
                timeout=timeout,
            )
            if not pr.stdout:
                continue
            import mediapipe as mp

            n = len(pr.stdout) // 3
            w = 512
            h = n // w
            if h <= 0:
                continue
            rgb = np.frombuffer(pr.stdout[: w * h * 3], dtype=np.uint8).reshape(h, w, 3)
            img = mp.Image(
                image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb)
            )
            res = det.detect(img)
            for d in res.detections or []:
                bb = d.bounding_box
                area = max(bb.width, 0) * max(bb.height, 0)
                cx = (bb.origin_x + bb.width / 2) / w
                if best is None or area > best[0]:
                    best = (area, min(max(cx, 0.0), 1.0))
        except Exception:
            continue
    return best[1] if best else None


def _log_asset(kind, query, url, path):
    """Dispute-proof log: every downloaded asset's source URL (Content ID claims)."""
    try:
        lp = ASSETS / "asset_log.csv"
        if not lp.exists():
            lp.write_text("date,kind,query,url,path\n", encoding="utf-8")
        with lp.open("a", encoding="utf-8") as f:
            f.write(
                f"{datetime.now().isoformat(timespec='seconds')},{kind},{query},{url},{path}\n"
            )
    except Exception:
        pass


# Blackboard sources drown in dead black space — blur-fill keeps all ink.
SOURCE_BG = {
    "finance-compound": "blurfill",
    "mortgage-rates": "blurfill",
}


def _crop_expr(master, anchor, lib_source, t_mid):
    """9:16 crop expr for a full-frame master. Face x wins, else anchor.

    Returns (expr, note). No-face / blackboard -> anchor (left x=0 exact).
    """
    W, H = 1920, 1080
    try:
        pr = subprocess.run(
            [
                str(FFPROBE),
                "-v",
                "error",
                "-show_entries",
                "stream=width,height",
                "-of",
                "csv=p=0",
                str(master),
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        dims = (pr.stdout or "").strip().splitlines()
        if dims:
            W, H = [int(x) for x in dims[0].split(",")[:2]]
    except Exception:
        pass
    cw = max(H * 9 // 16, 2)
    if anchor == "left":
        return f"crop={cw}:{H}:0:0", "anchor-left"
    fx = None
    try:
        fx = face_anchor_for_moment(lib_source, t_mid)
    except Exception as e:
        print(f"[face] skip: {e}")
    if fx is None:
        x = (W - cw) // 2
        return f"crop={cw}:{H}:{x}:0", "anchor-center"
    x = int(min(max(fx * W - cw / 2, 0), W - cw))
    return f"crop={cw}:{H}:{x}:0", f"face@{fx:.2f}"


def _derive_visual(slug, mid, dur, style, anchor, master, visual, m, lib_source):
    """Style visual from full-frame master (cached). Returns True/False."""
    bg = style.get("bg", "native")
    if bg == "native" and slug in SOURCE_BG:
        bg = SOURCE_BG[slug]
    if visual.exists() and visual.stat().st_size > 100 * 1024:
        return True
    crop_fg, note = _crop_expr(master, anchor, lib_source, m["start"] + dur / 2)
    print(f"[visual] {mid} {bg} ({note})")
    if bg == "native":
        fc = f"[0:v]{crop_fg},scale=1080:1920:flags=lanczos,setsar=1[v]"
        cmd = (
            f'"{FFMPEG}" -y -hwaccel cuda -i "{master}" -filter_complex "{fc}" '
            f'-map "[v]" -c:v h264_nvenc -preset p4 -cq 23 -pix_fmt yuv420p -an "{visual}"'
        )
    elif bg == "blurfill":
        # ponytail: ffmpeg-baked blur bg + sharp fg — one decode in render, no CSS blur flake
        fc = (
            f"[0:v]split[a][b];[a]{crop_fg},scale=1080:1920:flags=lanczos,setsar=1[fg];"
            f"[b]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
            f"gblur=sigma=40[bg];[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[v]"
        )
        cmd = (
            f'"{FFMPEG}" -y -hwaccel cuda -i "{master}" -filter_complex "{fc}" '
            f'-map "[v]" -c:v h264_nvenc -preset p4 -cq 23 -pix_fmt yuv420p -an "{visual}"'
        )
    elif bg in ("broll", "gameplay"):
        q = style.get("broll_query") or "money"
        broll = get_broll([q], clip_idx=int(mid[1:]) if mid[1:].isdigit() else 0)
        if not broll or not Path(broll).exists():
            print(f"[visual] no {bg} for {mid}, fallback native")
            fc = f"[0:v]{crop_fg},scale=1080:1920:flags=lanczos,setsar=1[v]"
            cmd = (
                f'"{FFMPEG}" -y -hwaccel cuda -i "{master}" -filter_complex "{fc}" '
                f'-map "[v]" -c:v h264_nvenc -preset p4 -cq 23 -pix_fmt yuv420p -an "{visual}"'
            )
        else:
            _log_asset(bg, q, "pexels-cache", str(broll))
            cmd = (
                f'"{FFMPEG}" -y -stream_loop -1 -i "{broll}" -t {dur} '
                f'-vf "scale=1080:1920:force_original_aspect_ratio=increase,'
                f'crop=1080:1920,setsar=1" -c:v h264_nvenc -preset p4 -cq 23 '
                f'-pix_fmt yuv420p -an "{visual}"'
            )
    else:
        print(f"[visual] unknown bg '{bg}', fallback native")
        fc = f"[0:v]{crop_fg},scale=1080:1920:flags=lanczos,setsar=1[v]"
        cmd = (
            f'"{FFMPEG}" -y -hwaccel cuda -i "{master}" -filter_complex "{fc}" '
            f'-map "[v]" -c:v h264_nvenc -preset p4 -cq 23 -pix_fmt yuv420p -an "{visual}"'
        )
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    if r.returncode != 0 or not visual.exists():
        print(f"[visual] failed {mid}: {r.stderr[-300:]}")
        return False
    return True


def cmd_new(args):
    """Download source via yt-dlp to library/<slug>/source.mp4 and scaffold campaign."""
    ensure_bin()
    slug, url = args.slug, args.url
    dest = LIB / slug
    dest.mkdir(parents=True, exist_ok=True)
    camp = CAMPAIGNS / slug
    camp.mkdir(parents=True, exist_ok=True)
    # download
    out = dest / "source.%(ext)s"
    print(f"Downloading {url} -> {dest}")
    r = run([str(YTDLP), "--no-playlist", "-o", str(out), url])
    if r.returncode != 0:
        sys.exit(
            "yt-dlp failed — check URL / try --no-docker fallback not needed for download"
        )
    # copy brief template
    brief_src = ROOT / "brief.yaml"
    if brief_src.exists():
        shutil.copy(brief_src, camp / "brief.yaml")
    # write meta
    meta = {
        "slug": slug,
        "url": url,
        "created": datetime.now().isoformat(),
        "source_file": str(next(dest.glob("source.*"), "")),
    }
    (camp / "meta.json").write_text(json.dumps(meta, indent=2))
    print(
        f"Created {camp} — edit {camp / 'brief.yaml'} then: python clip.py moments {slug}"
    )


def cmd_moments(args):
    """Find moments via openshorts Docker if up, else faster-whisper --no-docker fallback."""
    slug = args.slug
    no_docker = args.no_docker
    camp = CAMPAIGNS / slug
    lib_source = next((LIB / slug).glob("source.*"), None)
    if not lib_source:
        sys.exit(f"no source in {LIB / slug}")
    if not no_docker:
        # try docker
        try:
            r = run(["docker", "ps"], capture_output=True, text=True)
            if "openshorts-backend" not in r.stdout:
                print(
                    "openshorts-backend not running — try: docker compose up -d --build  (or --no-docker)"
                )
                print("Falling back to --no-docker")
                no_docker = True
            else:
                print(
                    "Calling openshorts API on :8000 (if available) — stub, use --no-docker for now"
                )
                no_docker = True
        except FileNotFoundError:
            no_docker = True
    if no_docker:
        # faster-whisper fallback: transcribe and slice by silence / naive moments
        from faster_whisper import WhisperModel

        print("Loading faster-whisper base (int8) — first run downloads ~150MB...")
        model = WhisperModel(
            "base", device="cuda" if args.cuda else "cpu", compute_type="int8"
        )
        # ponytail: word_timestamps=True for per-word yellow captions (you picked yes per-word, 2-3x slower ~6s total, ~0.9s vs 0.3s per 30s)
        segments, info = model.transcribe(
            str(lib_source), vad_filter=True, word_timestamps=True
        )
        transcript = []
        for s in segments:
            # keep words if available for per-word SRT
            words = []
            try:
                if getattr(s, "words", None):
                    words = [
                        {"word": w.word, "start": w.start, "end": w.end}
                        for w in s.words
                    ]
            except Exception:
                words = []
            transcript.append(
                {"start": s.start, "end": s.end, "text": s.text.strip(), "words": words}
            )
        out = camp / "transcript.json"
        out.write_text(
            json.dumps(
                {
                    "language": info.language,
                    "duration": info.duration,
                    "segments": transcript,
                },
                indent=2,
            )
        )
        # naive moments: top 3 longest segments as candidates
        cands = sorted(transcript, key=lambda x: len(x["text"]), reverse=True)[:5]
        moments = []
        for i, c in enumerate(cands):
            dur = c["end"] - c["start"]
            if 15 <= dur <= 90:
                moments.append(
                    {
                        "id": f"m{i + 1}",
                        "start": c["start"],
                        "end": c["end"],
                        "text": c["text"],
                        "score": len(c["text"]),
                    }
                )
        # if none in 15-90, take first 3 and clamp to 30s windows
        if not moments and transcript:
            for i, c in enumerate(transcript[:3]):
                end = min(c["start"] + 30, c["end"] + 5)
                moments.append(
                    {
                        "id": f"m{i + 1}",
                        "start": c["start"],
                        "end": end,
                        "text": c["text"],
                        "score": len(c["text"]),
                    }
                )
        (camp / "moments.json").write_text(json.dumps(moments, indent=2))
        print(
            f"Wrote {out} ({len(transcript)} segments) + {camp / 'moments.json'} ({len(moments)} moments)"
        )


def _hook_variants(slug, mid):
    """Per-platform hook lines from campaigns/<slug>/hooks.yaml ({mid: {main,tiktok,..}})."""
    try:
        import yaml as _y

        hp = CAMPAIGNS / slug / "hooks.yaml"
        if hp.exists():
            h = (_y.safe_load(hp.read_text(encoding="utf-8")) or {}).get(mid)
            if isinstance(h, dict):
                return {k: v for k, v in h.items() if isinstance(v, str)}
            if isinstance(h, str):
                return {"main": h}
    except Exception:
        pass
    return {}


def cmd_render(args):
    """Two-phase render: ffmpeg cuts+audio (NVENC) → HyperFrames overlay (captions/hook/watermark/music)."""
    sys.path.insert(0, str(ROOT))
    from render_template import (
        build_composition,
        run_hyperframes,
        load_caption_chunks,
        load_style,
        build_word_groups,
    )

    ensure_bin()
    slug = args.slug
    # style: --style flag wins, else per-campaign map, else hormozi-clean
    _style_name = getattr(args, "style", None) or {
        "crash-inflation": "hormozi-clean",
    }.get(slug, "hormozi-clean")
    style = load_style(_style_name)
    print(f"[style] {_style_name} (bg={style['bg']} motion={style.get('motion')})")
    camp = CAMPAIGNS / slug
    lib_source = next((LIB / slug).glob("source.*"), None)
    moments = (
        json.loads((camp / "moments.json").read_text())
        if (camp / "moments.json").exists()
        else []
    )
    transcript = (
        json.loads((camp / "transcript.json").read_text())
        if (camp / "transcript.json").exists()
        else {"segments": []}
    )
    if not lib_source or not moments:
        sys.exit("need source + moments.json — run moments first")
    out_dir = camp / "renders"
    out_dir.mkdir(exist_ok=True)
    render_tmp = ROOT / ".render_tmp"
    render_tmp.mkdir(exist_ok=True)

    clips_js_entries = []
    okay = True

    for m in moments:
        mid = m["id"]
        out_mp4 = out_dir / f"{mid}.mp4"
        base_mp4 = render_tmp / f"{slug}_{mid}_base.mp4"
        final_mp4 = render_tmp / f"{slug}_{mid}_final.mp4"
        dur = m["end"] - m["start"]
        if dur < 5:
            print(f"skip {mid}: too short ({dur:.1f}s)")
            continue
        if dur > 92:
            dur = 92

        # ponytail: fixed 9:16 slice anchor per source layout (vision-checked):
        # Khan blackboard writing lives in LEFT third, hosts/presenters CENTER.
        # Style crop: auto -> this map; explicit left|center in preset wins.
        # Face detection (largest face) overrides both inside _derive_visual.
        _anchor = {"finance-compound": "left", "mortgage-rates": "left"}.get(
            slug, "center"
        )
        if style.get("crop", "auto") in ("left", "center"):
            _anchor = style["crop"]
        # ---------- PHASE A — ffmpeg: full-frame MASTER (no crop) + style visual
        # Master keeps the whole frame so blurfill/broll styles never lose data.
        ae_root = ROOT / "render-room"
        ae_root.mkdir(exist_ok=True)
        rel_src = ae_root / "assets" / "src.mp4"
        shutil.copy(lib_source, rel_src)
        master_mp4 = render_tmp / f"{slug}_{mid}_master.mp4"
        _eff_bg = style.get("bg", "native")
        if _eff_bg == "native" and slug in SOURCE_BG:
            _eff_bg = SOURCE_BG[slug]
        _bg_tag = re.sub(r"[^a-z0-9]+", "", _eff_bg.lower())
        visual_mp4 = render_tmp / f"{slug}_{mid}_{_style_name}_{_bg_tag}_visual.mp4"
        base_mp4 = visual_mp4  # downstream (mix/mux/gates) uses the visual
        # seek + full-frame trim with hwaccel → master w/ loudnorm voice (HFrames owns captions)
        audio_filter = (
            f"[0:a]aformat=channel_layouts=stereo,"
            f"silenceremove=stop_periods=-1:stop_duration=0.4:stop_threshold=-35dB,"
            f"loudnorm=I=-16:LRA=11:TP=-1.5[a]"
        )
        cmd = (
            f'"{FFMPEG}" -y -hwaccel cuda -ss {m["start"]} -t {dur} -i "{rel_src}" '
            f'-filter_complex "[0:v]scale=-2:1080,setsar=1[v];{audio_filter}" '
            f'-map [v] -map [a] -c:v h264_nvenc -preset p4 -cq 23 -pix_fmt yuv420p -c:a aac -b:a 160k -ar 48000 "{master_mp4}"'
        )
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True)
        if r.returncode != 0 or not master_mp4.exists():
            print(f"[FFMPEG] failed {mid}: {r.stderr[-400:]}")
            okay = False
            continue
        # verify master duration matches moment (±0.5s) — fallback to output-seek if drift
        try:
            pr = subprocess.run(
                [
                    str(FFPROBE),
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "default=noprint_wrappers=1:nokey=1",
                    str(master_mp4),
                ],
                capture_output=True,
                text=True,
                timeout=30,
            )
            got = float((pr.stdout or "0").strip())
            if abs(got - dur) > 0.5:
                print(
                    f"[FFMPEG] {mid} drift {got:.2f}s vs {dur:.2f}s — retry output-seek"
                )
                cmd2 = (
                    f'"{FFMPEG}" -y -hwaccel cuda -i "{rel_src}" -ss {m["start"]} -t {dur} '
                    f'-filter_complex "[0:v]scale=-2:1080,setsar=1[v];{audio_filter}" '
                    f'-map [v] -map [a] -c:v h264_nvenc -preset p4 -cq 23 -pix_fmt yuv420p -c:a aac -b:a 160k -ar 48000 "{master_mp4}"'
                )
                r2 = subprocess.run(cmd2, shell=True, capture_output=True, text=True)
                if r2.returncode != 0 or not master_mp4.exists():
                    print(f"[FFMPEG] retry failed {mid}: {r2.stderr[-400:]}")
                    okay = False
                    continue
        except Exception as e:
            print(f"[FFMPEG] probe skip {mid}: {e}")
        # ---------- PHASE A2 — style visual derivation (cached per slug_mid_style)
        if not _derive_visual(
            slug, mid, dur, style, _anchor, master_mp4, visual_mp4, m, lib_source
        ):
            okay = False
            continue
        # verify visual: valid video stream + duration match (video-only file,
        # so no size gate — static blackboard encodes tiny; 20KB floor vs 0-byte)
        if visual_mp4.stat().st_size < 20 * 1024:
            print(f"[FFMPEG] too small {mid}")
            okay = False
            continue
        try:
            _pv = subprocess.run(
                [
                    str(FFPROBE),
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration:stream=codec_type",
                    "-of",
                    "default=noprint_wrappers=1",
                    str(visual_mp4),
                ],
                capture_output=True,
                text=True,
                timeout=30,
            )
            _vdur = 0.0
            for _line in (_pv.stdout or "").splitlines():
                if _line.startswith("duration="):
                    try:
                        _vdur = float(_line.split("=", 1)[1])
                    except ValueError:
                        pass
            if abs(_vdur - dur) > 0.6:
                print(f"[visual] duration drift {mid}: {_vdur:.2f}s vs {dur:.2f}s")
                okay = False
                continue
        except Exception as e:
            print(f"[visual] probe skip {mid}: {e}")

        # ---------- PHASE B — compositing in HyperFrames ----------
        broll_path = get_broll(
            extract_keywords(m.get("text", "")),
            clip_idx=int(mid[1:]) if mid[1:].isdigit() else 0,
        )
        # caption units: word groups (traveling highlight) or bigram chunks
        if style.get("captions", {}).get("mode") == "word":
            chunks = build_word_groups(slug, m["start"], m["end"])
        else:
            chunks = load_caption_chunks(slug, m["start"], m["end"])
        if not chunks:
            chunks = [{"s": 0.2, "e": min(1.5, dur), "text": (m["text"][:40] + "...")}]

        # hooks.yaml (S2) wins, else moment hook, else generic fallback
        hook = m.get("hook") or "STOP — this financial trick hides in plain sight."
        try:
            _hp = camp / "hooks.yaml"
            if _hp.exists():
                import yaml as _y

                _hooks = _y.safe_load(_hp.read_text(encoding="utf-8")) or {}
                _h = _hooks.get(mid)
                if isinstance(_h, str) and _h.strip():
                    hook = _h
                elif isinstance(_h, dict):
                    hook = _h.get("main") or _h.get("tiktok") or hook
        except Exception:
            pass
        au = style.get("audio", {})
        music_tracks = sorted(ASSETS.glob("music/track*.mp3"))
        music_path = (
            str(
                (music_tracks[int(mid[1:]) % len(music_tracks)]) if music_tracks else ""
            )
            if au.get("music")
            else ""
        )
        whoosh_path = (
            str(get_whoosh(int(mid[1:]) if mid[1:].isdigit() else 0) or "")
            if au.get("whoosh", True)
            else ""
        )

        # effective bg (blur-fill map) must reach the template for the dim layer
        if style.get("bg", "native") == "native" and slug in SOURCE_BG:
            style = dict(style)
            style["bg"] = SOURCE_BG[slug]
        build_composition(
            slug=slug,
            moment_id=mid,
            hook_text=hook,
            captions=chunks,
            video_src="assets/clip.mp4",
            duration=dur,
            music_path=music_path,
            whoosh_path=whoosh_path,
            broll_path=str(broll_path)
            if broll_path and Path(broll_path).exists()
            else None,
            style=style,
        )
        # HyperFrames needs composition assets under its project root.
        # Keep the base clip inside render-room/assets/clip.mp4 (before render).
        shutil.copy(base_mp4, ae_root / "assets" / "clip.mp4")

        hf_mp4 = render_tmp / f"{slug}_{mid}_hf.mp4"
        ok = run_hyperframes(slug, mid, hf_mp4)
        if not ok:
            okay = False
            continue

        # ---------- PHASE C — audio mix (voice + style music/whoosh) + final mux
        # HyperFrames video is muted by design; voice lives in master_mp4.
        mixed_mp4 = render_tmp / f"{slug}_{mid}_mixed.mp4"
        use_music = music_path and Path(music_path).exists()
        use_whoosh = whoosh_path and Path(whoosh_path).exists()
        _mv, _wv = float(au.get("music_vol", 0.18)), float(au.get("whoosh_vol", 0.55))
        if use_music or use_whoosh:
            ins = f'-i "{master_mp4}"'
            if use_music:
                ins += f' -i "{music_path}"'
            if use_whoosh:
                ins += f' -i "{whoosh_path}"'
            if use_music and use_whoosh:
                fc = (
                    f"[0:a]apad=whole_dur={dur},atrim=duration={dur}[b0];"
                    f"[1:a]volume={_mv}[mus];[2:a]volume={_wv},atrim=duration=1.8,"
                    "afade=t=out:st=1.5:d=0.3[who];[b0][mus]amix=inputs=2:duration=first:"
                    "dropout_transition=0[mix1];[mix1][who]amix=inputs=2:duration=first:"
                    "dropout_transition=0[out]"
                )
            elif use_music:
                fc = (
                    f"[0:a]apad=whole_dur={dur},atrim=duration={dur}[b0];"
                    f"[1:a]volume={_mv}[mus];[b0][mus]amix=inputs=2:duration=first:"
                    "dropout_transition=0[out]"
                )
            else:
                fc = (
                    f"[0:a]apad=whole_dur={dur},atrim=duration={dur}[b0];"
                    f"[1:a]volume={_wv},atrim=duration=1.8,"
                    "afade=t=out:st=1.5:d=0.3[who];[b0][who]amix=inputs=2:duration=first:"
                    "dropout_transition=0[out]"
                )
            rmx = subprocess.run(
                f'"{FFMPEG}" -y {ins} -filter_complex "{fc}" -map "[out]" '
                f'-ar 48000 -c:a aac -b:a 192k "{mixed_mp4}"',
                shell=True,
                capture_output=True,
                text=True,
            )
            if rmx.returncode != 0 or not mixed_mp4.exists():
                print(
                    f"[AUDIO] mix failed {mid}, using base audio: {rmx.stderr[-300:]}"
                )
                mixed_mp4 = master_mp4
        else:
            mixed_mp4 = master_mp4
        rm = subprocess.run(
            f'"{FFMPEG}" -y -i "{hf_mp4}" -i "{mixed_mp4}" -map 0:v -map 1:a '
            f'-c:v copy -c:a aac -b:a 192k -ar 48000 -movflags +faststart -shortest "{final_mp4}"',
            shell=True,
            capture_output=True,
            text=True,
        )
        if rm.returncode != 0 or not final_mp4.exists():
            print(f"[MUX] failed {mid}: {rm.stderr[-300:]}")
            okay = False
            continue

        # ---------- Move final to campaigns + ready_to_post + clips.js entry ----------
        # Per-platform opening-frame variance (Round 8): re-trim shifts the window
        # so the 3 uploads aren't fingerprint-identical. Offsets from preset.
        shutil.copy(final_mp4, out_mp4)
        _offs = style.get("open_offset_sec", {}) or {}
        for plat in ["tiktok", "instagram", "youtube"]:
            rd = READY / plat / f"{slug}_{mid}.mp4"
            rd.parent.mkdir(parents=True, exist_ok=True)
            _off = float(_offs.get(plat, 0) or 0)
            if _off > 0 and dur - _off >= 5:
                _ro = subprocess.run(
                    f'"{FFMPEG}" -y -ss {_off} -t {dur - _off} -i "{final_mp4}" '
                    f"-c:v h264_nvenc -preset p4 -cq 23 -pix_fmt yuv420p "
                    f'-c:a aac -b:a 192k -ar 48000 -movflags +faststart "{rd}"',
                    shell=True,
                    capture_output=True,
                    text=True,
                )
                if _ro.returncode != 0 or not rd.exists():
                    shutil.copy(final_mp4, rd)
            else:
                shutil.copy(final_mp4, rd)
        clips_js_entries.append(
            {
                "slug": slug,
                "mid": mid,
                "video": f"ready_to_post/tiktok/{slug}_{mid}.mp4",
                "tiktok": f"ready_to_post/tiktok/{slug}_{mid}.mp4",
                "instagram": f"ready_to_post/instagram/{slug}_{mid}.mp4",
                "youtube": f"ready_to_post/youtube/{slug}_{mid}.mp4",
                "html_title": hook,
                "duration": dur,
                "style": _style_name,
                "hook": hook,
                "hook_variants": _hook_variants(slug, mid),
            }
        )

    # write clips.js for dashboard (merge across slugs; reruns replace same slug+mid)
    _clips_path = ROOT / "dashboard" / "clips.js"
    _merged = {}
    if _clips_path.exists():
        try:
            _raw = _clips_path.read_text(encoding="utf-8").strip()
            if _raw.startswith("window.CLIPS="):
                _raw = _raw[len("window.CLIPS=") :].rstrip().rstrip(";")
                for _e in json.loads(_raw):
                    _merged[(_e.get("slug"), _e.get("mid"))] = _e
        except Exception as e:
            print(f"[clips.js] re-read skip: {e}")
    for _e in clips_js_entries:
        _merged[(_e.get("slug"), _e.get("mid"))] = _e
    _clips_path.write_text(
        "window.CLIPS="
        + json.dumps(
            sorted(
                _merged.values(), key=lambda e: (e.get("slug", ""), e.get("mid", ""))
            ),
            indent=2,
        )
        + ";\n",
        encoding="utf-8",
    )
    print(f"done {len(clips_js_entries)} clips -> {out_dir} + ready_to_post/*")
    if not okay:
        sys.exit(1)


def cmd_qc(args):
    """QC gate: license → permission → duration → music wait → brand safety. Returns 0 pass, 1 fail."""
    import yaml

    slug = args.slug
    camp = CAMPAIGNS / slug
    brief_path = (
        camp / "brief.yaml" if (camp / "brief.yaml").exists() else ROOT / "brief.yaml"
    )
    if not brief_path.exists():
        sys.exit("no brief.yaml")
    brief = yaml.safe_load(brief_path.read_text())
    fails = []
    # 1 license
    lic = brief.get("source_license", "unknown")
    if lic == "unknown":
        fails.append(
            "source_license is unknown — set cc-by/cc0/permission-letter/twitch-clip-safe"
        )
    # 2 permission
    if not brief.get("owner_permission", False) and lic not in ["cc-by", "cc0"]:
        fails.append("owner_permission false and not CC — need permission letter or CC")
    # 3 duration
    dur_min = brief.get("duration_min", 15)
    dur_max = brief.get("duration_max", 90)
    moments = (
        json.loads((camp / "moments.json").read_text())
        if (camp / "moments.json").exists()
        else []
    )
    for m in moments:
        d = m["end"] - m["start"]
        if not (dur_min <= d <= dur_max):
            fails.append(f"{m['id']} duration {d:.1f}s out of {dur_min}-{dur_max}")
    # 4 music wait — per your choice: WAIT for approval, don't auto-strip
    if brief.get("music_policy", "wait") == "wait":
        print(
            "MUSIC CHECK: If source has intro music, you must approve stripping. Waiting for your OK."
        )
        print(
            " -> Check camp/transcript.json for music-like segments (long silence + [Music] hints)."
        )
        print(
            " -> If you approve, re-run with music approved flag in brief.yaml: music_approved: true"
        )
        if not brief.get("music_approved", False):
            fails.append("music_approved false — approve or set to true if no music")
    # 5 brand safety — finance disclaimer
    if brief.get("niche") == "finance/business" and not brief.get(
        "disclaimer_source", False
    ):
        print(
            "FINANCE: Copy source disclaimer if present — brief.yaml disclaimer_source: true/false"
        )
    # 6 whop caps
    if not brief.get("whop_mode"):
        fails.append("whop_mode not set — confirm you target Whop Content Rewards")
    if fails:
        print("QC FAIL:\n - " + "\n - ".join(fails))
        (camp / "qc.json").write_text(
            json.dumps(
                {"pass": False, "fails": fails, "at": datetime.now().isoformat()},
                indent=2,
            )
        )
        sys.exit(1)
    else:
        print("QC PASS")
        (camp / "qc.json").write_text(
            json.dumps({"pass": True, "at": datetime.now().isoformat()}, indent=2)
        )


def cmd_track(args):
    """Append or update ledger.csv. Usage: track <slug> <platform> <views> <earnings>"""
    slug = args.slug
    plat = args.platform
    views = args.views
    earn = args.earnings
    LEDGER.parent.mkdir(exist_ok=True)
    is_new = not LEDGER.exists()
    with open(LEDGER, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if is_new:
            w.writerow(["date", "slug", "platform", "views", "earnings_usd", "status"])
        w.writerow(
            [datetime.now().date().isoformat(), slug, plat, views, earn, "tracked"]
        )
    print(f"Tracked {slug} {plat} {views} views ${earn} in {LEDGER}")


def cmd_cleanup(args):
    """Archive campaigns older than --days (default 30) to archive/<year>-<month>.zip"""
    days = args.days
    cutoff = datetime.now() - timedelta(days=days)
    archived = 0
    for camp in CAMPAIGNS.iterdir():
        if not camp.is_dir():
            continue
        meta_path = camp / "meta.json"
        if not meta_path.exists():
            continue
        meta = json.loads(meta_path.read_text())
        created = datetime.fromisoformat(meta["created"])
        if created < cutoff:
            # zip campaign renders
            zip_path = ROOT / "archive" / f"{created.strftime('%Y-%m')}.zip"
            zip_path.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(zip_path, "a", zipfile.ZIP_DEFLATED) as z:
                for p in camp.rglob("*"):
                    if p.is_file():
                        z.write(p, p.relative_to(ROOT))
            print(f"Archived {camp} -> {zip_path}")
            archived += 1
    print(f"Cleanup done: {archived} campaigns archived (older than {days}d)")


def cmd_learn(args):
    """Study ledger.csv top performers (weekly check-in)."""
    if not LEDGER.exists():
        print(
            "No ledger yet — add rows via: python clip.py track <slug> <platform> <views> <earnings>"
        )
        return
    rows = list(csv.DictReader(open(LEDGER, encoding="utf-8")))
    if not rows:
        print("Ledger empty")
        return
    # sort by views
    top = sorted(rows, key=lambda r: int(r["views"]), reverse=True)[:5]
    print("Top 5 by views:")
    for r in top:
        print(
            f"  {r['date']} {r['slug']} {r['platform']} {r['views']} views ${r['earnings_usd']}"
        )
    # also by earnings per view
    for r in rows:
        r["epv"] = float(r["earnings_usd"]) / max(int(r["views"]), 1) * 1000
    top_epv = sorted(rows, key=lambda r: r["epv"], reverse=True)[:3]
    print("Top 3 by $/1K:")
    for r in top_epv:
        print(f"  {r['slug']} {r['platform']} ${r['epv']:.2f}/1K")
    # save learn report
    (ROOT / "learn.json").write_text(
        json.dumps(
            {"top_views": top, "top_epv": top_epv, "at": datetime.now().isoformat()},
            indent=2,
        )
    )


def main():
    p = argparse.ArgumentParser(prog="clip.py")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("new", help="Download source")
    s.add_argument("url")
    s.add_argument("slug")
    s.set_defaults(func=cmd_new)
    s = sub.add_parser("moments", help="Find moments (Docker or --no-docker)")
    s.add_argument("slug")
    s.add_argument(
        "--no-docker", action="store_true", help="Use faster-whisper directly"
    )
    s.add_argument("--cuda", action="store_true")
    s.set_defaults(func=cmd_moments)
    s = sub.add_parser("render", help="Render 9:16 clips")
    s.add_argument("slug")
    s.add_argument(
        "--style",
        default=None,
        help="Preset from styles/ (default: campaign map, else hormozi-clean)",
    )
    s.set_defaults(func=cmd_render)
    s = sub.add_parser("qc", help="QC gate")
    s.add_argument("slug")
    s.set_defaults(func=cmd_qc)
    s = sub.add_parser("track", help="Log earnings")
    s.add_argument("slug")
    s.add_argument("platform", choices=["tiktok", "instagram", "youtube"])
    s.add_argument("views", type=int)
    s.add_argument("earnings", type=float)
    s.set_defaults(func=cmd_track)
    s = sub.add_parser("cleanup", help="Archive old campaigns")
    s.add_argument("--days", type=int, default=30)
    s.set_defaults(func=cmd_cleanup)
    s = sub.add_parser("learn", help="Study top performers")
    s.set_defaults(func=cmd_learn)
    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
