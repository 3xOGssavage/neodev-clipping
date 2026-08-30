"""batch_render.py - batch process 3 sources for 5-clip smoke test
ponytail: one-shot script, no abstractions
"""

import json, shutil, subprocess
from pathlib import Path
from datetime import datetime

ROOT = Path(__file__).parent
BIN = ROOT / "bin"

SOURCES = [
    (
        "mortgage-1",
        "library/vy_pvstdBhg/source.mkv",
        857,
        "Mortgage Interest Rates - Khan Academy",
    ),
    (
        "inflation-1",
        "library/T8-85cZRI9o/source.webm",
        624,
        "Inflation and Bubbles - Crash Course Economics",
    ),
    (
        "compound-1",
        "library/wf91rEGw88Q/source.webm",
        119,
        "Compound Interest - Investopedia",
    ),
]


def setup_campaigns():
    for slug, src, dur, title in SOURCES:
        camp = ROOT / "campaigns" / slug
        camp.mkdir(parents=True, exist_ok=True)
        # copy source to library/<slug>/source.* so clip.py render finds it
        lib_dest = ROOT / "library" / slug
        lib_dest.mkdir(parents=True, exist_ok=True)
        src_suffix = Path(src).suffix
        shutil.copy(ROOT / src, lib_dest / f"source{src_suffix}")
        if dur > 300:
            moments = [
                {
                    "id": "m1",
                    "start": 30.0,
                    "end": 60.0,
                    "text": f"Intro to {title}",
                    "score": 90,
                },
                {
                    "id": "m2",
                    "start": dur * 0.4,
                    "end": dur * 0.4 + 30,
                    "text": f"Key example from {title}",
                    "score": 95,
                },
            ]
        else:
            moments = [
                {
                    "id": "m1",
                    "start": 15.0,
                    "end": min(45.0, dur - 5),
                    "text": title,
                    "score": 92,
                }
            ]
        (camp / "moments.json").write_text(json.dumps(moments, indent=2))
        (camp / "meta.json").write_text(
            json.dumps(
                {
                    "slug": slug,
                    "source": str(ROOT / src),
                    "duration": dur,
                    "title": title,
                    "created": datetime.now().isoformat(),
                },
                indent=2,
            )
        )
        shutil.copy(ROOT / "brief.yaml", camp / "brief.yaml")
        print(f"created {slug}: {len(moments)} moments")


if __name__ == "__main__":
    setup_campaigns()
    print("\nrun: .venv\\Scripts\\python.exe clip.py render mortgage-1")
    print("run: .venv\\Scripts\\python.exe clip.py render inflation-1")
    print("run: .venv\\Scripts\\python.exe clip.py render compound-1")
