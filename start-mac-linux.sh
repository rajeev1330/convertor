#!/usr/bin/env bash
# AnyLinkDownload: start on macOS/Linux. Needs python3, ffmpeg, deno (and cloudflared for a public link).
# Usage: ./start-mac-linux.sh            (public link)
#        ./start-mac-linux.sh --local    (this computer only)
set -e
cd "$(dirname "$0")"
PORT="${PORT:-5000}"
for t in python3 ffmpeg deno; do command -v $t >/dev/null || { echo "Please install $t first (macOS: brew install $t)"; exit 1; }; done
[ -x .venv/bin/python ] || python3 -m venv .venv
.venv/bin/pip install -q -U -r requirements.txt
PORT=$PORT .venv/bin/python serve.py &
SERVER=$!
trap "kill $SERVER 2>/dev/null" EXIT
sleep 2
echo "On this computer: http://localhost:$PORT"
if [ "$1" = "--local" ]; then wait $SERVER; else
  command -v cloudflared >/dev/null || { echo "Install cloudflared for a public link (macOS: brew install cloudflared)"; wait $SERVER; exit; }
  echo "Share the https://....trycloudflare.com address shown below."
  cloudflared tunnel --no-autoupdate --url "http://localhost:$PORT"
fi
