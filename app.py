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
import logging
import time
from urllib.parse import urlparse

from flask import Flask, jsonify, render_template, request, send_file
from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError

app = Flask(__name__)
logging.basicConfig(level=logging.INFO)
log = logging.getLogger("anylinkdownload")

# --- Settings (override with environment variables) -------------------------
# "*" (default) allows every public site yt-dlp supports (1000+). To lock it down, set e.g.
# ALLOWED_DOMAINS=youtube.com,youtu.be,instagram.com,x.com,twitter.com,facebook.com,fb.watch
ALLOWED_DOMAINS = [d.strip().lower() for d in os.environ.get("ALLOWED_DOMAINS", "*").split(",") if d.strip()]
MAX_FILESIZE_MB = int(os.environ.get("MAX_FILESIZE_MB", "500"))
MAX_PARALLEL_DOWNLOADS = int(os.environ.get("MAX_PARALLEL_DOWNLOADS", "3"))
# Optional: send downloads through a proxy (e.g. a residential proxy) if a site blocks your server's IP.
YTDLP_PROXY = os.environ.get("YTDLP_PROXY", "").strip()
# YouTube player clients to try, in order, when the default one fails. Each is a comma-separated set.
YOUTUBE_FALLBACK_CLIENTS = [
    c.split(",") for c in os.environ.get("YOUTUBE_FALLBACK_CLIENTS", "tv,web_safari;mweb;android").split(";") if c.strip()
]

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
        **({"proxy": YTDLP_PROXY} if YTDLP_PROXY else {}),
    }


def is_youtube(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host in ("youtu.be",) or host == "youtube.com" or host.endswith(".youtube.com")


def run_ytdlp(url: str, opts: dict, download: bool):
    """Run yt-dlp; for YouTube, retry with other player clients if the default one is blocked."""
    attempts = [opts]
    if is_youtube(url):
        attempts += [{**opts, "extractor_args": {"youtube": {"player_client": c}}} for c in YOUTUBE_FALLBACK_CLIENTS]
    last_err = None
    for i, attempt in enumerate(attempts):
        try:
            with YoutubeDL(attempt) as ydl:
                return ydl.extract_info(url, download=download)
        except DownloadError as e:
            last_err = e
            log.warning("yt-dlp attempt %d failed for %s: %s", i + 1, url, e)
            low = str(e).lower()
            # These won't be fixed by another client, so stop early.
            if any(k in low for k in ("private video", "unsupported url", "max_filesize", "larger than max", "video unavailable")):
                break
    raise last_err


def friendly_error(err: Exception) -> str:
    """Turn yt-dlp's technical errors into a short message. The full error goes to the server log."""
    low = re.sub(r"\x1b\[[0-9;]*m", "", str(err)).lower()
    if "max_filesize" in low or "larger than max" in low:
        return f"This file is bigger than the {MAX_FILESIZE_MB} MB limit."
    if "unsupported url" in low or "no video formats" in low or "no video could be found" in low:
        return "No video or audio was found at this link."
    if "private" in low:
        return "This post is private, so it can't be downloaded. Only public posts work."
    if "video unavailable" in low or "has been removed" in low or "404" in low:
        return "This video is unavailable. It may have been deleted or blocked in the server's region."
    if "youtube" in low and any(
        k in low for k in ("player response", "not a bot", "sign in to confirm", "403", "429", "po token", "rate-limit", "rate limit")
    ):
        return ("YouTube is blocking downloads from this server right now. Please try again in a while, "
                "or try a link from another site.")
    if any(k in low for k in ("login", "log in", "sign in", "cookies", "authentication", "rate-limit", "rate limit")):
        return ("This site wants a login to show this post, so it can't be downloaded here. "
                "This often happens with Instagram and Facebook. Try again later or try another public post.")
    if "timed out" in low or "timeout" in low or "connection" in low:
        return "The site took too long to respond. Please try again."
    return "Sorry, this link couldn't be downloaded. The site may have changed or blocked the request. Please try again later."


def safe_filename(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", name or "download").strip()
    return (name[:120] or "download")


def error_response(err: Exception):
    raw = re.sub(r"\x1b\[[0-9;]*m", "", str(err))
    raw = raw.split("; please report this issue")[0].replace("ERROR: ", "")[:300]
    log.warning("download failed: %s", raw)
    # "detail" is not shown on the page; it's there to help when troubleshooting.
    return jsonify(error=friendly_error(err), detail=raw), 422


@app.get("/api/status")
def status():
    import yt_dlp.version
    return jsonify(ok=True, yt_dlp=yt_dlp.version.__version__, commit=os.environ.get("RENDER_GIT_COMMIT", "")[:7],
                   js_runtime=bool(shutil.which("deno")))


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
        data = run_ytdlp(url, {**base_opts(), "skip_download": True}, download=False)
    except DownloadError as e:
        return error_response(e)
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
            format="bestaudio[acodec!=none]/bestaudio/best",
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
        try:
            data = run_ytdlp(url, opts, download=True)
        except DownloadError as e:
            if kind != "audio" or "postprocessing" not in str(e).lower():
                raise
            # Some sites (e.g. Instagram) label a silent video stream as "audio". Fetch a small
            # video with its sound instead, then turn that into MP3.
            log.info("audio-only stream unusable, retrying via video for %s", url)
            for f in os.listdir(workdir):
                os.remove(os.path.join(workdir, f))
            data = run_ytdlp(url, {**opts, "format": "b[height<=720]/b/bv*+ba"}, download=True)
        files = [f for f in os.listdir(workdir) if not f.endswith((".part", ".ytdl"))]
        if not files:
            raise DownloadError("No file was produced (it may be over the size limit).")
        path = os.path.join(workdir, max(files, key=lambda f: os.path.getsize(os.path.join(workdir, f))))
    except DownloadError as e:
        shutil.rmtree(workdir, ignore_errors=True)
        return error_response(e)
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
