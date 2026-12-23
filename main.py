"""Ishga tushirgich: builder (bot.py) va Jarvis (jarvis.py) ni birga yoqadi.

Har biri alohida jarayonda ishlaydi, yiqilsa avtomatik qayta yoqiladi. Biri yiqilsa ikkinchisiga ta'sir qilmaydi.
Kerakli Railway Variables:
  builder: BUILDER_TOKEN (+ ADMIN_IDS, DATA_DIR)
  Jarvis : TELEGRAM_TOKEN va GEMINI_API_KEY (+ DB_PATH, API_ID, API_HASH)
"""
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE = Path(__file__).resolve().parent
STOP = threading.Event()
PROCS: dict = {}

# (nomi, fayl, fayl topilmasa qidiriladigan andoza, kerakli o'zgaruvchilar)
SERVICES = [
    ("builder", "bot.py", None, ["BUILDER_TOKEN"]),
    ("jarvis", "jarvis.py", "jarvis*.py", ["TELEGRAM_TOKEN", "GEMINI_API_KEY"]),
]


def log(msg: str):
    print(f"[main] {msg}", flush=True)


def find_script(name: str, pattern):
    p = BASE / name
    if p.exists():
        return p
    if pattern:  # masalan "jarvis (1).py" deb yuklangan bo'lsa ham topadi
        found = sorted(BASE.glob(pattern))
        if found:
            return found[0]
    return None


def supervise(name: str, script_name: str, pattern, required: list):
    script = find_script(script_name, pattern)
    if not script:
        log(f"{name}: {script_name} GitHub'da topilmadi, o'tkazib yuborildi")
        return
    missing = [v for v in required if not os.environ.get(v)]
    if missing:
        log(f"{name}: Railway Variables'da yo'q: {', '.join(missing)}. O'tkazib yuborildi")
        return
    env = dict(os.environ, JARVIS_MANAGED="1")  # bot.ichidagi eski Jarvis ulanishi ikkinchi marta yoqmasin
    delay = 5
    while not STOP.is_set():
        started = time.time()
        log(f"{name} yoqilmoqda ({script.name})")
        proc = subprocess.Popen([sys.executable, "-u", str(script)], cwd=str(BASE), env=env)
        PROCS[name] = proc
        while proc.poll() is None and not STOP.is_set():
            time.sleep(1)
        if STOP.is_set():
            break
        log(f"{name} to'xtadi (kod {proc.returncode}). Qayta yoqiladi...")
        delay = 5 if time.time() - started > 60 else min(delay * 2, 120)
        STOP.wait(delay)


def port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return True
    except OSError:
        return False


class _Health(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(b"ok")

    do_HEAD = do_GET

    def log_message(self, *args):
        pass


def fallback_health():
    """Render port ochilmasa deploy'ni "Timed Out" qiladi. Builder veb panelni ochmasa, portni o'zimiz ochamiz."""
    port = os.environ.get("PORT")
    if not port or STOP.wait(int(os.environ.get("HEALTH_WAIT", "45"))):
        return
    if port_open(int(port)):
        return  # builder veb paneli ishlayapti
    try:
        server = ThreadingHTTPServer(("0.0.0.0", int(port)), _Health)
    except OSError as e:
        log(f"zaxira portni ochib bo'lmadi: {e}")
        return
    log(f"DIQQAT: veb panel {port}-portni ochmadi (bot.py yoki web.py eski, yoki BUILDER_TOKEN xato). "
        "Zaxira 'ok' sahifasi yoqildi: botlar ishlaydi, veb panel ishlamaydi.")
    server.serve_forever()


def shutdown(*_):
    log("To'xtatilmoqda...")
    STOP.set()
    for proc in PROCS.values():
        if proc.poll() is None:
            proc.terminate()


def main() -> int:
    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    threading.Thread(target=fallback_health, daemon=True).start()
    threads = []
    for name, script, pattern, required in SERVICES:
        t = threading.Thread(target=supervise, args=(name, script, pattern, required), daemon=True)
        t.start()
        threads.append(t)
    while not STOP.is_set():
        if not any(t.is_alive() for t in threads):
            log("Yoqiladigan hech narsa yo'q: fayllar yoki Variables'ni tekshiring.")
            time.sleep(30)  # konteyner qayta-qayta yiqilib ketmasin
        time.sleep(1)
    for proc in PROCS.values():
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()
    return 0


if __name__ == "__main__":
    sys.exit(main())
