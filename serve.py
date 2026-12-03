"""Run the site with a production server that works on Windows, macOS and Linux."""
import os

from waitress import serve

from app import app

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    print(f"AnyLinkDownload is running at http://localhost:{port}")
    serve(app, host="0.0.0.0", port=port, threads=8, channel_timeout=600)
