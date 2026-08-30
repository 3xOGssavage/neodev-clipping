# neodev clipping — semi-auto clipping business (inside `F:\CD\Opencode\Projects\Clipping`)

**Non-coder guide — you only do 5 things. I do the rest.**

## What you do (5 min/day)

1. **Install ProtonVPN free** → set **New York** (keep on). Create 3 Chrome profiles: `Profile 1 - TikTok`, `Profile 2 - IG`, `Profile 3 - YT`. Create 1 account per platform via ProtonVPN NY (same browser, friend shares same profiles + phone).
2. **Whop** `NeoDev Clipping` → KYC (passport + Stripe, ~1 week) → browse Content Rewards (track both $0.50–$1.50 steady + $3-6 high). Note `rate/min_threshold/max_payout/end_date` per campaign — **first-come budget**.
3. **Write 1 paragraph** → edit `brief.yaml` or `campaigns/<slug>/brief.yaml` (copy `brief.example.yaml`). Must set `source_license` + `owner_permission`.
4. **Daily review** → open `dashboard/index.html` in Chrome (double-click) → 10-15 clips → ✅/❌ per clip. Approved go to `ready_to_post/{tiktok,instagram,youtube}`.
5. **Post** → manual weeks 1-6 (open app, upload). After TikTok API audit (2-6 weeks), Postiz can auto-spread 3 morning / 3 afternoon / 3 evening EST.

**Spending:** $0 for 2-3 months. After **2-month avg $400/mo**, unlock paid: Proton Plus $4 (safety first) → ElevenLabs/CapCut only if needed. You said **decide later** — gate is `unlock: tbd`.

## How I work (agent)

```
python clip.py new <youtube_url> <slug>      # download to library/<slug>/source.*
python clip.py moments <slug> --no-docker    # faster-whisper base int8 (or Docker if up)
python clip.py render <slug>                 # 9:16 crop + hardsub captions
python clip.py qc <slug>                     # license→permission→duration→music WAIT→brand safety
# you review in dashboard/index.html
python clip.py track <slug> tiktok 1234 1.2  # log views/earnings to ledger.csv
python clip.py learn                         # weekly: top 5 by views + $/1K
python clip.py cleanup --days 30             # archive old campaigns to archive/
```

**Folder (self-contained):** `bin/` (ffmpeg/ffprobe/yt-dlp vendor) + `.venv/` + `openshorts/` (cloned MIT 3.7k★) + `docker-compose.yml` (GPU, fallback --no-docker) + `campaigns/` + `library/` + `ready_to_post/` + `archive/` + `profiles/` + `ledger.csv` (your truth) + `dashboard/`.

**GitHub private `neodev clipping`:** Weekly auto-push **code+config only** (`.gitignore` excludes `library/, archive/, .venv/, bin/*.exe, ledger.csv, accounts.json, *.log`). Videos/B-roll stay on PC (your products).

## Recovery

```bash
bash recovery.sh   # rebuild from GitHub + ledger.csv
```

## Risks handled

- **TikTok linked ban:** 3 profiles + 1 Proton NY forever, never switch rapidly, shadowban lifts 1-2 weeks if you stop.
- **IG unoriginal:** Transformative edit required (hook+captions+B-roll+commentary) — copy-paste gets no recommendations (04/30/2026).
- **YouTube reused:** Ignore YPP, monetize via Whop.
- **Docker WSL2 crash:** `clip.py --no-docker` fallback.
- **Whop budget gone:** Track caps before posting.
- **Music:** Gate **waits for your approval** — check `campaigns/<slug>/transcript.json`.

## Your next step

1. Install ProtonVPN free → NY.
2. Tell me a YouTube finance CC URL (or let me pick Khan Academy) for smoke test.

*Build: Phase 1 done (15/15). Phase 2 (hyperframes + autopilot-kit + shotcraft + Sheets + Postiz) after smoke test green.*
