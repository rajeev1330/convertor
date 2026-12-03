# AnyLinkDownload: simple video & audio downloader

Paste a public link, choose **Video (MP4)** or **Audio (MP3)**, press **Download**.

Works with YouTube, Instagram, X/Twitter, Facebook, TikTok, Vimeo, Reddit, SoundCloud and the
[1,000+ other sites yt-dlp supports](https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md).
Only **public** content works: there is no login, no private accounts and no DRM bypass.
Please only download content you have the right to save.

## Run on your computer

You need **Python 3.10+** and **ffmpeg**.

Install ffmpeg:
- Windows: `winget install ffmpeg`
- macOS: `brew install ffmpeg`
- Ubuntu/Debian: `sudo apt install ffmpeg`

Then:

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate     macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Open http://localhost:5000 in your browser.

## Run with Docker (no Python/ffmpeg install needed)

```bash
docker build -t anylinkdownload .
docker run -p 8000:8000 anylinkdownload
```

Open http://localhost:8000.

## Put it online

One click on Render (free plan):

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/rajeev1330/convertor)

Sign in with GitHub, press **Apply**, and after a few minutes the site is live at
`https://anylinkdownload.onrender.com` (or a similar name if that one is taken). Settings come from `render.yaml`.
The free plan sleeps after 15 minutes without visitors, so the first visit after that takes about a minute.

Any host that runs a Dockerfile works. Other options:

- **Render**: New → Web Service → connect this GitHub repo → it detects the Dockerfile → Create.
- **Railway**: New Project → Deploy from GitHub repo → pick this repo. It uses the Dockerfile automatically.

A VPS (DigitalOcean, Hetzner, etc.) with `docker run -d -p 80:8000 --restart unless-stopped anylinkdownload` also works.

**Heads up:** the Docker image includes Deno (a JavaScript runtime YouTube now requires) and updates yt-dlp
every time the server starts. If YouTube still fails, the app automatically retries with other YouTube clients.
Even so, YouTube often blocks downloads from cloud/datacenter servers ("Sign in to confirm you're not a bot").
It works reliably when run on your own computer or home network. Instagram and Facebook sometimes require a
login even for posts that look public; those links will show a friendly error.

## Settings (environment variables)

| Variable | Default | What it does |
|---|---|---|
| `PORT` | `5000` (`8000` in Docker) | Port to listen on |
| `ALLOWED_DOMAINS` | `*` (all sites) | Comma-separated list to restrict sites, e.g. `youtube.com,youtu.be,instagram.com,x.com,twitter.com,facebook.com,fb.watch` |
| `MAX_FILESIZE_MB` | `500` | Largest file allowed |
| `MAX_PARALLEL_DOWNLOADS` | `3` | How many downloads run at the same time |
| `YTDLP_PROXY` | (none) | Optional proxy for downloads, e.g. `http://user:pass@host:port`. A residential proxy is the most reliable fix when YouTube blocks your server. |

## Keep it working

Sites change often. If downloads start failing, update yt-dlp:

```bash
pip install -U yt-dlp      # or rebuild the Docker image
```

## How it works

- `app.py`: Flask server. `/api/info` reads the title/thumbnail, `/api/download` runs yt-dlp, converts with ffmpeg
  (MP4 for video, MP3 for audio), sends the file and deletes it from the server.
- `templates/index.html`, `static/`: the single-page interface.
- Links to private/local network addresses are refused so the server can't be used to reach its own network.
