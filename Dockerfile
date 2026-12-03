FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg ca-certificates && rm -rf /var/lib/apt/lists/*
# YouTube needs a JavaScript runtime to solve its player challenges. yt-dlp uses Deno.
COPY --from=denoland/deno:bin /deno /usr/local/bin/deno
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -U -r requirements.txt
COPY . .
ENV PORT=8000 PYTHONUNBUFFERED=1
EXPOSE 8000
# Sites change often, so grab the newest yt-dlp every time the server starts, then run the app.
CMD pip install --no-cache-dir -q -U "yt-dlp[default]" || true; \
    gunicorn --bind 0.0.0.0:$PORT --workers 2 --threads 4 --timeout 600 app:app
