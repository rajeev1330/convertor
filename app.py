"""Simple video & audio downloader for public links (YouTube, Instagram, X/Twitter, Facebook, ...).

Backed by yt-dlp (+ ffmpeg for merging video/audio and making MP3s).
"""
import os
import ipaddress
import re
import socket
import shutil
import tempfile
import threading
import time
from urllib.parse import urlparse

from flask import Flask, jsonify, render_template, request, send_file
from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError

app = Flask(__name__)

# --- Settings (override with environment variables) -------------------------
# "*" (default) allows every public site yt-dlp supports (1000+). To lock it down, set e.g.
# ALLOWED_DOMAINS=youtube.com,youtu.be,instagram.com,x.com,twitter.com,facebook.com,fb.watch
ALLOWED_DOMAINS = [d.strip().lower() for d in os.environ.get("ALLOWED_DOMAINS", "*").split(",") if d.strip()]
MAX_FILESIZE_MB = int(os.environ.get("MAX_FILESIZE_MB", "500"))
MAX_PARALLEL_DOWNLOADS = int(os.environ.get("MAX_PARALLEL_DOWNLOADS", "3"))

_slots = threading.BoundedSemaphore(MAX_PARALLEL_DOWNLOADS)
WORK_ROOT = os.path.join(tempfile.gettempdir(), "anylinkdownload")
os.makedirs(WORK_ROOT, exist_ok=True)


def sweep_old_files(max_age_s: int = 3600) -> None:
    """Safety net: remove leftover download folders older than an hour."""
    now = time.time()
    for name in os.listdir(WORK_ROOT):
        path = os.path.join(WORK_ROOT, name)
        try:
            if now - os.path.getmtime(path) > max_age_s:
                shutil.rmtree(path, ignore_errors=True)
        except OSError:
            pass

VIDEO_QUALITIES = {"best": None, "1080": 1080, "720": 720, "480": 480, "360": 360}
AUDIO_BITRATES = {"320", "192", "128"}


class BadRequest(Exception):
    pass


def check_url(url: str) -> str:
    url = (url or "").strip()
    if not url:
        raise BadRequest("Please paste a link.")
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise BadRequest("That doesn't look like a valid web link (it should start with https://).")
    host = parsed.hostname.lower()
    if is_private_host(host):
        raise BadRequest("Only public internet links are allowed.")
    if "*" not in ALLOWED_DOMAINS:
        if not any(host == d or host.endswith("." + d) for d in ALLOWED_DOMAINS):
            raise BadRequest("This site isn't enabled on this server.")
    return url


def is_private_host(host: str) -> bool:
    """Stop the server being used to reach its own network (localhost, 10.x, 192.168.x, cloud metadata...)."""
    if host == "localhost" or host.endswith((".local", ".internal", ".localhost")):
        return True
    try:
        addrs = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except socket.gaierror:
        return False  # can't resolve here (e.g. behind a proxy); yt-dlp will report a bad host itself
    for a in addrs:
        ip = ipaddress.ip_address(a.split("%")[0])
        if not ip.is_global:
            return True
    return False


def base_opts() -> dict:
    return {
        "quiet": True,
        "noprogress": True,
        "no_warnings": True,
        "noplaylist": True,  # one video per link, never a whole playlist/channel
        "max_filesize": MAX_FILESIZE_MB * 1024 * 1024,
        "socket_timeout": 30,
    }


def friendly_error(err: Exception) -> str:
    msg = re.sub(r"\x1b\[[0-9;]*m", "", str(err)).replace("ERROR: ", "")
    low = msg.lower()
    if "private" in low or "login" in low or "sign in" in low or "cookies" in low:
        return "This content is private or needs a login, so it can't be downloaded here. Only public posts work."
    if "unsupported url" in low:
        return "No video or audio was found at this link."
    if "max_filesize" in low or "larger than max" in low:
        return f"This file is bigger than the {MAX_FILESIZE_MB} MB limit."
    return "Download failed: " + msg[:300]


def safe_filename(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", name or "download").strip()
    return (name[:120] or "download")


@app.errorhandler(BadRequest)
def handle_bad_request(e):
    return jsonify(error=str(e)), 400


@app.get("/")
def index():
    return render_template("index.html")


@app.post("/api/info")
def info():
    url = check_url((request.get_json(silent=True) or {}).get("url"))
    try:
        with YoutubeDL({**base_opts(), "skip_download": True}) as ydl:
            data = ydl.extract_info(url, download=False)
    except DownloadError as e:
        return jsonify(error=friendly_error(e)), 422
    if data.get("_type") == "playlist" and data.get("entries"):
        data = next((e for e in data["entries"] if e), data)
    return jsonify(
        title=data.get("title") or "Untitled",
        uploader=data.get("uploader") or data.get("channel") or "",
        duration=data.get("duration"),
        thumbnail=data.get("thumbnail"),
        site=data.get("extractor_key") or "",
    )


@app.get("/api/download")
def download():
    url = check_url(request.args.get("url"))
    kind = request.args.get("type", "video")
    quality = request.args.get("quality", "best")

    opts = base_opts()
    if kind == "audio":
        bitrate = quality if quality in AUDIO_BITRATES else "192"
        opts.update(
            format="bestaudio/best",
            postprocessors=[{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": bitrate}],
        )
    elif kind == "video":
        h = VIDEO_QUALITIES.get(quality)
        lim = f"[height<={h}]" if h else ""
        opts.update(
            format=f"bv*{lim}[ext=mp4]+ba[ext=m4a]/b{lim}[ext=mp4]/bv*{lim}+ba/b{lim}/b",
            merge_output_format="mp4",
        )
    else:
        raise BadRequest("Choose video or audio.")

    if not _slots.acquire(timeout=60):
        return jsonify(error="The server is busy right now. Please try again in a minute."), 503

    sweep_old_files()
    workdir = tempfile.mkdtemp(prefix="dl_", dir=WORK_ROOT)
    try:
        opts["outtmpl"] = os.path.join(workdir, "%(title).100B [%(id)s].%(ext)s")
        with YoutubeDL(opts) as ydl:
            data = ydl.extract_info(url, download=True)
        files = [f for f in os.listdir(workdir) if not f.endswith((".part", ".ytdl"))]
        if not files:
            raise DownloadError("No file was produced (it may be over the size limit).")
        path = os.path.join(workdir, max(files, key=lambda f: os.path.getsize(os.path.join(workdir, f))))
    except DownloadError as e:
        shutil.rmtree(workdir, ignore_errors=True)
        return jsonify(error=friendly_error(e)), 422
    except Exception:
        shutil.rmtree(workdir, ignore_errors=True)
        raise
    finally:
        _slots.release()

    ext = os.path.splitext(path)[1]
    title = data.get("title") if isinstance(data, dict) else None
    fh = open(path, "rb")
    # On Linux/macOS the open handle keeps the data readable after the folder is removed.
    # (On Windows this removal fails quietly and the hourly sweep cleans up instead.)
    shutil.rmtree(workdir, ignore_errors=True)
    mimetype = "audio/mpeg" if ext == ".mp3" else None
    return send_file(fh, as_attachment=True, download_name=safe_filename(title) + ext, mimetype=mimetype)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")), debug=False)
