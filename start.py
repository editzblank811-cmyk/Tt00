"""Runs a health port, the Local Bot API server and the (unchanged) bot in one container."""
import gc
import os
import subprocess
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class Health(BaseHTTPRequestHandler):
    def _reply(self, body=True):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", "2")
        self.end_headers()
        if body:
            self.wfile.write(b"OK")

    def do_GET(self):
        self._reply()

    def do_HEAD(self):          # uptime monitors often use HEAD
        self._reply(body=False)

    def log_message(self, *args):
        pass


server = ThreadingHTTPServer(("0.0.0.0", int(os.getenv("PORT", "10000"))), Health)
threading.Thread(target=server.serve_forever, daemon=True).start()

for key in ("BOT_TOKEN", "TELEGRAM_API_ID", "TELEGRAM_API_HASH"):
    if not os.getenv(key):
        raise SystemExit(f"Missing environment variable: {key}")

# The API server reads TELEGRAM_API_ID / TELEGRAM_API_HASH from the environment.
os.makedirs("/var/lib/telegram-bot-api", exist_ok=True)


def keep_api_running():
    """Start the Local Bot API and restart it if it ever stops."""
    while True:
        code = subprocess.call([
            "telegram-bot-api", "--local",
            "--http-ip-address=127.0.0.1", "--http-port=8081",
            "--dir=/var/lib/telegram-bot-api", "--temp-dir=/tmp",
        ])
        print(f"Local Bot API exited with code {code}; restarting in 5s.", flush=True)
        time.sleep(5)


def self_ping():
    """Call our own public URL so the free instance is not put to sleep."""
    url = os.getenv("RENDER_EXTERNAL_URL")      # set by Render
    while url:
        time.sleep(300)
        try:
            urllib.request.urlopen(url, timeout=30).close()
        except Exception as exc:
            print(f"Self-ping failed: {exc}", flush=True)


threading.Thread(target=keep_api_running, daemon=True).start()
threading.Thread(target=self_ping, daemon=True).start()

# This container always runs the Local Bot API, so force the matching settings
# before bot.py reads them (wrong dashboard variables can no longer break this).
os.environ.update({
    "LOCAL_BOT_API": "1",
    "LOCAL_BOT_API_URL": "http://127.0.0.1:8081",
    "SEND_PART_MB": "1800",
    "MAX_PART_HOURS": "1000000",
    "BATCH_CHUNKS": "2400000000000",
})
os.environ.pop("MAX_UPLOAD_MB", None)
os.environ.pop("MAX_INPUT_MB", None)

import bot  # noqa: E402
from telegram.ext import ExtBot  # noqa: E402

_send_audio = ExtBot.send_audio


async def send_audio_by_path(self, chat_id, audio, *args, filename=None, **kwargs):
    """Hand the local server a file path, so large mp3s are never loaded into RAM."""
    source = getattr(audio, "name", None)
    if not (filename and isinstance(source, str) and os.path.isfile(source)):
        return await _send_audio(self, chat_id, audio, *args, filename=filename, **kwargs)
    source = Path(source)
    link = source.parent / filename          # the server uses the file's own name
    if link != source:
        link.unlink(missing_ok=True)
        os.link(source, link)
    try:
        return await _send_audio(self, chat_id, link, *args, **kwargs)
    finally:
        if link != source:
            link.unlink(missing_ok=True)


ExtBot.send_audio = send_audio_by_path
_run_job = bot.run_job


def free_resources():
    """Release the finished job's memory; when idle, delete the server's downloaded files."""
    gc.collect()
    if len(bot.CURRENT) > 1 or any(bot.QUEUES.values()):
        return                    # another job may still need its file
    for f in Path("/var/lib/telegram-bot-api").glob("*/documents/*"):
        try:
            f.unlink()
        except OSError:
            pass


async def run_job_then_free(*args, **kwargs):
    try:
        await _run_job(*args, **kwargs)
    finally:
        free_resources()


bot.run_job = run_job_then_free
bot.main()
