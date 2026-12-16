"""Runs a health port, the Local Bot API server and the (unchanged) bot in one container."""
import gc
import os
import subprocess
import threading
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
api = subprocess.Popen([
    "telegram-bot-api", "--local",
    "--http-ip-address=127.0.0.1", "--http-port=8081",
    "--dir=/var/lib/telegram-bot-api", "--temp-dir=/tmp",
])


def watch_api():
    code = api.wait()
    print(f"Local Bot API exited with code {code}; stopping so Render restarts.", flush=True)
    os._exit(1)


threading.Thread(target=watch_api, daemon=True).start()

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
