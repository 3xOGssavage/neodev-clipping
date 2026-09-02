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
    words = [w.lower() for w in re.findall(r"[A-Za-z]{3,}", text) if w.lower() not in stops]
    # bigrams
    bigrams = [f"{words[i]} {words[i+1]}" for i in range(len(words) - 1)]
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
            params={"query": q, "per_page": 3, "orientation": "portrait", "size": "medium"},
            timeout=10,
        )
        if r.status_code != 200 or not r.json().get("videos"):
            r = requests.get(
                "https://api.pexels.com/videos/search",
                headers={"Authorization": key},
                params={"query": q, "per_page": 3, "orientation": "landscape", "size": "medium"},
                timeout=10,
            )
        if r.status_code != 200:
            return None
        vids = r.json().get("videos", [])
        if not vids:
            return None
        # pick best width
        best = max(vids, key=lambda v: max((f.get("width", 0) for f in v.get("video_files", [])), default=0))
        # pick largest file
        files = sorted(best.get("video_files", []), key=lambda f: f.get("width", 0), reverse=True)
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
        segments, info = model.transcribe(str(lib_source), vad_filter=True, word_timestamps=True)
        transcript = []
        for s in segments:
            # keep words if available for per-word SRT
            words = []
            try:
                if getattr(s, "words", None):
                    words = [{"word": w.word, "start": w.start, "end": w.end} for w in s.words]
            except Exception:
                words = []
            transcript.append({"start": s.start, "end": s.end, "text": s.text.strip(), "words": words})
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
    """Render moments to 9:16 with hardsub captions (AI length already chosen)."""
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
    # build srt from transcript segments for each moment window
    for m in moments:
        srt_path = out_dir / f"{m['id']}.srt"
        # filter segments within moment
        segs = [
            s
            for s in transcript["segments"]
            if s["start"] >= m["start"] - 0.5 and s["end"] <= m["end"] + 0.5
        ]
        if not segs:
            segs = [{"start": m["start"], "end": m["end"], "text": m["text"]}]
        with open(srt_path, "w", encoding="utf-8") as f:
            for i, s in enumerate(segs, 1):

                def fmt(t):
                    h = int(t // 3600)
                    m2 = int((t % 3600) // 60)
                    sec = int(t % 60)
                    ms = int((t - int(t)) * 1000)
                    return f"{h:02}:{m2:02}:{sec:02},{ms:03}"

                # rebase to 0
                s0 = s["start"] - m["start"]
                e0 = s["end"] - m["start"]
                f.write(f"{i}\n{fmt(s0)} --> {fmt(e0)}\n{s['text']}\n\n")
        # ffmpeg: trim, crop 9:16 center, scale 1080x1920, hardsub (burned in) — Phase2 polish v6.2
        out_mp4 = out_dir / f"{m['id']}.mp4"
        dur = m["end"] - m["start"]
        # ponytail: Phase2 polish — fontsdir assets/fonts (inside project you required), per-word 36pt top-third, B-roll + bubble, loudnorm, whoosh pool 5
        import os, shutil, subprocess, time

        # --- fontsdir: use inside project assets/fonts as you required (commit) — copy to C:\AE to avoid colon bug ---
        fonts_opt = ""
        try:
            if (FONTS / "Inter-Bold.ttf").exists():
                shutil.copy(FONTS / "Inter-Bold.ttf", ae_root / "Inter-Bold.ttf")
                fonts_opt = ":fontsdir=."
            elif FONTS.exists():
                fonts_opt = f":fontsdir={FONTS}"  # fallback may have colon but try
        except Exception:
            fonts_opt = ""
        # force_style: yellow 42pt lower-middle third safe zone 960x1386 — fix cyan 00FFFF00 -> yellow 0000FFFF, MarginV 400 for lower-middle third Y=1200-1550 (bottom 350 dead) per blitzcutai + vision re-check
        force_style = "FontName=Inter,FontSize=42,PrimaryColour=&H0000FFFF,OutlineColour=&H000000,Outline=3,BackColour=&HCC000000,Bold=1,Alignment=2,MarginV=400,MarginL=60,MarginR=164,Spacing=1.3"
        # ponytail: 5 whooshes pool rotate per clip (you picked 5 now reuse, not single)
        whoosh_path = get_whoosh(int(m['id'][1:]) if m['id'][1:].isdigit() else 0)
        # ponytail: B-roll auto keywords money/stock/office (you picked auto finance) — 3 picks via Pexels .env
        keywords = extract_keywords(m.get("text", "") + " " + " ".join([s.get("text", "") for s in segs]))
        # prefer vertical-native portrait B-roll 1080x1920 to avoid 40% crop loss (opus.pro rule 5)
        broll_path = get_broll(keywords, int(m['id'][1:]) if m['id'][1:].isdigit() else 0)
        # if B-roll is landscape, keep but will be cropped; vertical-native is attempted first in get_broll
        # face-track fallback center (you picked small bubble top-center 25%, fallback center if no face)
        _ = face_track_fallback()

        ae_root = Path(r"C:\AE")
        ae_root.mkdir(parents=True, exist_ok=True)
        ae_id = f"{slug}_{m['id']}"
        ae_src = ae_root / f"{ae_id}_src{lib_source.suffix}"
        ae_srt = ae_root / f"{ae_id}.srt"
        ae_out = ae_root / f"{ae_id}.mp4"
        shutil.copy(lib_source, ae_src)
        shutil.copy(srt_path, ae_srt)
        # per-word srt overwrite if words available (you picked yes per-word)
        try:
            has_words = any(s.get("words") for s in segs)
            if has_words:
                with open(ae_srt, "w", encoding="utf-8") as wf:
                    idx = 1
                    for s in segs:
                        if s.get("words"):
                            for w in s["words"]:
                                if w["start"] < m["start"] or w["end"] > m["end"]:
                                    continue
                                def fmt2(t):
                                    h = int(t // 3600)
                                    mm = int((t % 3600) // 60)
                                    sec = int(t % 60)
                                    ms = int((t - int(t)) * 1000)
                                    return f"{h:02}:{mm:02}:{sec:02},{ms:03}"

                                s0 = w["start"] - m["start"]
                                e0 = w["end"] - m["start"]
                                # chunk bigrams 0.4-0.6s to avoid 0.25s flicker per opus.pro lower-middle third
                                if e0 - s0 < 0.35:
                                    # look ahead to next word for bigram chunk
                                    try:
                                        nxt = s["words"][s["words"].index(w)+1] if w in s.get("words",[]) else None
                                    except Exception:
                                        nxt = None
                                    if nxt and nxt["end"] - s0 <= 0.6:
                                        e0 = nxt["end"] - m["start"]
                                        wf.write(f"{idx}\n{fmt2(s0)} --> {fmt2(e0)}\n{w['word']} {nxt['word']}\n\n")
                                        idx += 1
                                        continue
                                    else:
                                        e0 = s0 + 0.4
                                wf.write(f"{idx}\n{fmt2(s0)} --> {fmt2(e0)}\n{w['word']}\n\n")
                                idx += 1
                        else:
                            # fallback segment
                            def fmt3(t):
                                h = int(t // 3600)
                                mm = int((t % 3600) // 60)
                                sec = int(t % 60)
                                ms = int((t - int(t)) * 1000)
                                return f"{h:02}:{mm:02}:{sec:02},{ms:03}"

                            s0 = s["start"] - m["start"]
                            e0 = s["end"] - m["start"]
                            wf.write(f"{idx}\n{fmt3(s0)} --> {fmt3(e0)}\n{s['text']}\n\n")
                            idx += 1
                shutil.copy(ae_srt, srt_path)
        except Exception:
            pass
        probe_r = subprocess.run(
            [
                str(FFPROBE),
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height",
                "-of",
                "csv=p=0",
                str(ae_src),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        w, h = probe_r.stdout.strip().split(",")
        rel_src = ae_src.name
        rel_srt = ae_srt.name
        rel_out = ae_out.name
        # B-roll handling: if broll exists, add -stream_loop -1 -i broll and overlay; else just crop
        broll_input = ""
        broll_filter = ""
        broll_map = ""
        ae_broll = None
        if broll_path and broll_path.exists():
            ae_broll = ae_root / f"{ae_id}_broll{broll_path.suffix}"
            shutil.copy(broll_path, ae_broll)
            rel_broll = ae_broll.name
            # broll fullscreen 1080x1920 crop no blur, speaker bubble 25% top-center over broll (you picked small bubble top-center 25% + B-roll fullscreen)
            broll_input = f'-stream_loop -1 -i "{rel_broll}"'
            # broll -> 9:16, main -> 9:16 with bubble overlay
            broll_filter = f"[1:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1[b];[0:v]crop=ih*9/16:ih,scale=1080:1920:flags=lanczos,scale=270:480:flags=lanczos[small];[b][small]overlay=(W-w)/2:40[ov];"
            broll_map = "[ov]"
        else:
            broll_filter = ""
            broll_map = "[0:v]crop=ih*9/16:ih,scale=1080:1920:flags=lanczos"
            # will be handled below
        # whoosh handling: add -i whoosh if exists, mix first 2s vol 0.3
        whoosh_input = ""
        whoosh_filter = ""
        ae_whoosh = None
        if whoosh_path and whoosh_path.exists():
            ae_whoosh = ae_root / f"{ae_id}_whoosh{whoosh_path.suffix}"
            shutil.copy(whoosh_path, ae_whoosh)
            rel_whoosh = ae_whoosh.name
            # determine whoosh idx: last input
            whoosh_input = f'-i "{rel_whoosh}"'
        # build filter_complex
        if broll_path and broll_path.exists():
            # broll + whoosh aware filter
            base_v = f"{broll_filter}[ov]subtitles={rel_srt}{fonts_opt}:force_style='{force_style}'[out]"
        else:
            base_v = f"[0:v]crop=ih*9/16:ih,scale=1080:1920:flags=lanczos[v];[v]subtitles={rel_srt}{fonts_opt}:force_style='{force_style}'[out]"
        # audio: silenceremove + loudnorm on main, whoosh mix 2s if present
        if whoosh_path and whoosh_path.exists():
            # whoosh is last input, need to map correctly: [0:a] -> [a0], [1:a] or [2:a] for whoosh
            # when broll exists, inputs: 0 main, 1 broll, 2 whoosh; else 0 main, 1 whoosh
            whoosh_idx = 2 if (broll_path and broll_path.exists()) else 1
            audio_filter = f"[0:a]aformat=channel_layouts=stereo,silenceremove=stop_periods=-1:stop_duration=0.4:stop_threshold=-35dB,loudnorm=I=-16:LRA=11:TP=-1.5[a0];[{whoosh_idx}:a]aformat=channel_layouts=stereo,volume=0.35,atrim=duration=2[wa];[a0][wa]amix=inputs=2:duration=first:dropout_transition=0[aout]"
            audio_map = '[aout]'
        else:
            audio_filter = "[0:a]aformat=channel_layouts=stereo,silenceremove=stop_periods=-1:stop_duration=0.4:stop_threshold=-35dB,loudnorm=I=-16:LRA=11:TP=-1.5[aout]"
            audio_map = '[aout]'
        filter_complex = f"{base_v};{audio_filter}"
        # construct cmds with dynamic inputs
        gpu_inputs = f'-ss {m["start"]} -t {dur} -i "{rel_src}" {broll_input} {whoosh_input}'.strip()
        gpu_filter = f'-filter_complex "{filter_complex}" -map "[out]" -map "{audio_map}" -c:v h264_nvenc -preset p4 -cq 23 -c:a aac -b:a 128k'
        cpu_inputs = gpu_inputs
        cpu_filter = f'-filter_complex "{filter_complex}" -map "[out]" -map "{audio_map}" -c:v libx264 -preset fast -crf 23 -c:a aac -b:a 128k'
        gpu_cmd = f'cd /d "{ae_root}" && "{FFMPEG}" -y {gpu_inputs} {gpu_filter} "{rel_out}"'
        cpu_cmd = f'cd /d "{ae_root}" && "{FFMPEG}" -y {cpu_inputs} {cpu_filter} "{rel_out}"'
        t0 = time.time()
        print(f"$ {gpu_cmd[:120]}...")
        r = subprocess.run(gpu_cmd, shell=True)
        used = "NVENC"
        if r.returncode != 0:
            print("NVENC failed, falling back to libx264 CPU...")
            r = subprocess.run(cpu_cmd, shell=True)
            used = "libx264"
        dt = time.time() - t0
        print(f"Rendered in {dt:.1f}s using {used}")
        if r.returncode == 0 and ae_out.exists():
            shutil.copy(ae_out, out_mp4)
            for plat in ["tiktok", "instagram", "youtube"]:
                plat_dir = READY / plat
                plat_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy(out_mp4, plat_dir / f"{slug}_{m['id']}.mp4")
                shutil.copy(srt_path, plat_dir / f"{slug}_{m['id']}.srt")
            try:
                ae_src.unlink()
                ae_srt.unlink()
                ae_out.unlink()
                if ae_broll and ae_broll.exists():
                    ae_broll.unlink()
                if ae_whoosh and ae_whoosh.exists():
                    ae_whoosh.unlink()
                # also clean font copy if we placed it
                try:
                    (ae_root / "Inter-Bold.ttf").unlink()
                except Exception:
                    pass
            except Exception:
                pass
            print(
                f"Rendered {out_mp4} + variants in {READY}/{{tiktok,instagram,youtube}}"
            )
        else:
            print(f"ffmpeg failed for {m['id']}")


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
