#!/usr/bin/env python3
"""neodev clipping — single CLI for semi-auto clipping business.
Usage: python clip.py new <url> <slug> | moments <slug> | render <slug> | qc <slug> | track | cleanup | learn
ponytail: one file, no abstractions, stdlib + pydantic/yaml/requests only. Add deps only after 2-month avg $400.
"""

import argparse, csv, json, shutil, subprocess, sys, zipfile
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
            return out
    except Exception:
        return None
    return None


def face_track_fallback():
    # ponytail: MediaPipe ~10MB face-track stub — returns center if no model/fail, no hard dep
    return None  # center-crop fallback you picked when face not detected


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


def cmd_render(args):
    """Two-phase render: ffmpeg cuts+audio (NVENC) → HyperFrames overlay (captions/hook/watermark/music)."""
    sys.path.insert(0, str(ROOT))
    from render_template import build_composition, run_hyperframes, load_caption_chunks

    ensure_bin()
    slug = args.slug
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
        _anchor = {"finance-compound": "left", "mortgage-rates": "left"}.get(
            slug, "center"
        )
        crop_v = "crop=ih*9/16:ih:0:0" if _anchor == "left" else "crop=ih*9/16:ih"
        # ---------- PHASE A — ffmpeg: trim + 9:16 crop + loudnorm + whoosh mixing ----------
        ae_root = ROOT / "render-room"
        ae_root.mkdir(exist_ok=True)
        rel_src = ae_root / "assets" / "src.mp4"
        shutil.copy(lib_source, rel_src)
        # seek + crop+scale with hwaccel → base video w/ loudnorm (no subtitles — HFrames owns it)
        audio_filter = (
            f"[0:a]aformat=channel_layouts=stereo,"
            f"silenceremove=stop_periods=-1:stop_duration=0.4:stop_threshold=-35dB,"
            f"loudnorm=I=-16:LRA=11:TP=-1.5[a]"
        )
        cmd = (
            f'"{FFMPEG}" -y -hwaccel cuda -ss {m["start"]} -t {dur} -i "{rel_src}" '
            f'-filter_complex "[0:v]{crop_v},scale=1080:1920:flags=lanczos,setsar=1[v];{audio_filter}" '
            f'-map [v] -map [a] -c:v h264_nvenc -preset p4 -cq 23 -pix_fmt yuv420p -c:a aac -b:a 160k -ar 48000 "{base_mp4}"'
        )
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True)
        if r.returncode != 0 or not base_mp4.exists():
            print(f"[FFMPEG] failed {mid}: {r.stderr[-400:]}")
            okay = False
            continue
        # verify base duration matches moment (±0.5s) — fallback to output-seek if drift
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
                    str(base_mp4),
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
                    f'-filter_complex "[0:v]{crop_v},scale=1080:1920:flags=lanczos,setsar=1[v];{audio_filter}" '
                    f'-map [v] -map [a] -c:v h264_nvenc -preset p4 -cq 23 -pix_fmt yuv420p -c:a aac -b:a 160k -ar 48000 "{base_mp4}"'
                )
                r2 = subprocess.run(cmd2, shell=True, capture_output=True, text=True)
                if r2.returncode != 0 or not base_mp4.exists():
                    print(f"[FFMPEG] retry failed {mid}: {r2.stderr[-400:]}")
                    okay = False
                    continue
        except Exception as e:
            print(f"[FFMPEG] probe skip {mid}: {e}")
        # verify base (must be >100KB; static blackboard encodes tiny — 200KB rejects valid shorts)
        if base_mp4.stat().st_size < 100 * 1024:
            print(f"[FFMPEG] too small {mid}")
            okay = False
            continue

        # ---------- PHASE B — compositing in HyperFrames ----------
        broll_path = get_broll(
            extract_keywords(m.get("text", "")),
            clip_idx=int(mid[1:]) if mid[1:].isdigit() else 0,
        )
        # caption chunks (bigram from transcript words)
        chunks = load_caption_chunks(slug, m["start"], m["end"])
        if not chunks:
            chunks = [{"s": 0.2, "e": min(1.5, dur), "text": (m["text"][:40] + "...")}]

        hook = m.get("hook") or "STOP — this financial trick hides in plain sight."
        music_tracks = sorted(ASSETS.glob("music/track*.mp3"))
        music_path = str(
            (music_tracks[int(mid[1:]) % len(music_tracks)]) if music_tracks else ""
        )
        whoosh_path = str(get_whoosh(int(mid[1:]) if mid[1:].isdigit() else 0) or "")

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
        )
        # HyperFrames needs composition assets under its project root.
        # Keep the base clip inside render-room/assets/clip.mp4 (before render).
        shutil.copy(base_mp4, ae_root / "assets" / "clip.mp4")

        hf_mp4 = render_tmp / f"{slug}_{mid}_hf.mp4"
        ok = run_hyperframes(slug, mid, hf_mp4)
        if not ok:
            okay = False
            continue

        # ---------- PHASE C — audio mix (voice + music 0.18 + whoosh 0.55/1.8s) + final mux
        # HyperFrames video is muted by design; voice lives in base_mp4.
        mixed_mp4 = render_tmp / f"{slug}_{mid}_mixed.mp4"
        use_music = music_path and Path(music_path).exists()
        use_whoosh = whoosh_path and Path(whoosh_path).exists()
        if use_music or use_whoosh:
            ins = f'-i "{base_mp4}"'
            if use_music:
                ins += f' -i "{music_path}"'
            if use_whoosh:
                ins += f' -i "{whoosh_path}"'
            if use_music and use_whoosh:
                fc = (
                    f"[0:a]apad=whole_dur={dur},atrim=duration={dur}[b0];"
                    "[1:a]volume=0.18[mus];[2:a]volume=0.55,atrim=duration=1.8,"
                    "afade=t=out:st=1.5:d=0.3[who];[b0][mus]amix=inputs=2:duration=first:"
                    "dropout_transition=0[mix1];[mix1][who]amix=inputs=2:duration=first:"
                    "dropout_transition=0[out]"
                )
            elif use_music:
                fc = (
                    f"[0:a]apad=whole_dur={dur},atrim=duration={dur}[b0];"
                    "[1:a]volume=0.18[mus];[b0][mus]amix=inputs=2:duration=first:"
                    "dropout_transition=0[out]"
                )
            else:
                fc = (
                    f"[0:a]apad=whole_dur={dur},atrim=duration={dur}[b0];"
                    "[1:a]volume=0.55,atrim=duration=1.8,"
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
                mixed_mp4 = base_mp4
        else:
            mixed_mp4 = base_mp4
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
        shutil.copy(final_mp4, out_mp4)
        for plat in ["tiktok", "instagram", "youtube"]:
            rd = READY / plat / f"{slug}_{mid}.mp4"
            rd.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(final_mp4, rd)
        clips_js_entries.append(
            {
                "slug": slug,
                "mid": mid,
                "video": f"ready_to_post/tiktok/{slug}_{mid}.mp4",
                "tiktok": f"ready_to_post/tiktok/{slug}_{mid}.mp4",
                "instagram": f"ready_to_post/instagram/{slug}_{mid}.mp4",
                "youtube": f"ready_to_post/youtube/{slug}_{mid}.mp4",
                "html_title": m.get("hook", slug),
                "duration": dur,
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
