#!/usr/bin/env bash
# recovery.sh — rebuild from private GitHub neodev clipping + ledger.csv
# Usage: bash recovery.sh
set -e
echo "Recovering neodev clipping..."
git clone https://github.com/<you>/neodev-clipping.git clipping 2>/dev/null || echo "already cloned or no remote yet"
cd clipping
# restore venv
C:/Python312/python.exe -m venv .venv
./.venv/Scripts/pip install -r requirements.txt
# restore bins (re-vendor from F:/n8n/Addon/Ffmpeg if you kept it)
echo "Done — copy bin/ from backup and docker compose up --build if using openshorts"
echo "ledger.csv is your truth — never commit real ledger.csv, keep local backup"
