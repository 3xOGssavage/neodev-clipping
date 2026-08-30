#!/usr/bin/env python3
"""Wrapper for clip.py cleanup — run weekly via Task Scheduler or: python cleanup.py --days 30"""
import subprocess, sys
from pathlib import Path
ROOT = Path(__file__).parent
sys.exit(subprocess.call([str(ROOT / ".venv/Scripts/python.exe"), str(ROOT / "clip.py"), "cleanup"] + sys.argv[1:]))
