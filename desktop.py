#!/usr/bin/env python3
"""
Kronos Desktop App
Starter FastAPI og åbner som native desktop-vindue via Edge App Mode.
Ingen adresselinje, ingen faner — ser ud som en rigtig app.
"""
import os, sys, subprocess, threading, time, logging
from pathlib import Path

os.environ.setdefault("PYTHONUTF8", "1")

PORT = 7890
URL  = f"http://127.0.0.1:{PORT}"
ROOT = Path(__file__).parent
os.environ["KRONOS_PORT"] = str(PORT)

# Log fejl til fil (pythonw.exe har ingen konsol)
log_file = ROOT / "kronos.log"
logging.basicConfig(
    filename=str(log_file), level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    encoding="utf-8",
)


def _free_port():
    """Dræb en tidligere Kronos-proces der holder porten — ellers binder den
    nye server aldrig, og vinduet åbner mod en gammel server med gammel kode."""
    try:
        r = subprocess.run(["netstat", "-ano"], capture_output=True, text=True, timeout=10)
        my_pid = os.getpid()
        for line in r.stdout.splitlines():
            parts = line.split()
            if len(parts) >= 5 and f":{PORT}" in parts[1] and parts[3] == "LISTENING":
                pid = parts[4]
                if pid.isdigit() and int(pid) != my_pid:
                    logging.info(f"Port {PORT} optaget af PID {pid} — lukker gammel proces")
                    subprocess.run(["taskkill", "/F", "/PID", pid], capture_output=True, timeout=10)
                    time.sleep(1)
    except Exception as e:
        logging.warning(f"_free_port: {e}")


TAILSCALE = r"C:\Program Files\Tailscale\tailscale.exe"


def _start_tunnel():
    """Eksponér KRONOS via Tailscale Funnel — stabil HTTPS-adresse, uafhængig.

    VIGTIGT: KRONOS må ALDRIG ligge på project-stargate.uk (Stargate-domænet) —
    det er et HELT separat projekt. Vi bruger Tailscale Funnel i stedet for
    Cloudflare-tunneler: det giver en stabil HTTPS-URL (maskinens MagicDNS-navn,
    skifter ALDRIG), virker fra hvor som helst, og dit netværk håndterer det fint
    (i modsætning til cloudflared quick-tunneler, der fejlede med DNS-timeouts).

    Funnel kører som en del af tailscaled (starter selv ved boot), så vi skal
    normalt bare bekræfte at den peger på port 7890 og logge adressen. Den aktuelle
    adresse skrives til ~/.cloudflared/kronos-url.txt."""
    import re
    cf_dir = Path.home() / ".cloudflared"
    cf_dir.mkdir(exist_ok=True)
    url_file = cf_dir / "kronos-url.txt"
    if not Path(TAILSCALE).exists():
        logging.warning("Tailscale ikke fundet — springer tunnel over (kun lokal adgang)")
        return

    def _funnel_url() -> str:
        try:
            r = subprocess.run([TAILSCALE, "serve", "status"],
                               capture_output=True, text=True, timeout=15)
            m = re.search(r"https://[a-z0-9.-]+\.ts\.net", r.stdout or "")
            return m.group(0) if m else ""
        except Exception:
            return ""

    try:
        url = _funnel_url()
        # Peger Funnel allerede på KRONOS' port? Hvis ikke, sæt den op.
        try:
            st = subprocess.run([TAILSCALE, "serve", "status"],
                                capture_output=True, text=True, timeout=15)
            points_here = f"127.0.0.1:{PORT}" in (st.stdout or "") or f"localhost:{PORT}" in (st.stdout or "")
        except Exception:
            points_here = False

        if not (url and points_here):
            # Slå Funnel til mod port 7890 (kræver at Funnel er tilladt i tailnet'et)
            subprocess.run([TAILSCALE, "funnel", "--bg", str(PORT)],
                           capture_output=True, text=True, timeout=30)
            url = _funnel_url()

        if url:
            try:
                url_file.write_text(url, encoding="utf-8")
            except Exception:
                pass
            logging.info(f"KRONOS via Tailscale Funnel (uafhængig af Stargate): {url}")
        else:
            logging.warning("Tailscale Funnel-adresse ikke fundet — tjek 'tailscale serve status'")
    except Exception as e:
        logging.warning(f"Tunnel-start (Tailscale) fejlede: {e}")


def _start_server():
    try:
        from webui.app import run
        run(host="0.0.0.0", port=PORT)
    except Exception as e:
        logging.error(f"Server fejl: {e}")


def _wait(timeout=40) -> bool:
    import urllib.request
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            urllib.request.urlopen(URL, timeout=1)
            return True
        except:
            time.sleep(0.3)
    return False


def _find_edge() -> str | None:
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    for c in candidates:
        if Path(c).exists():
            return c
    # Prøv via where
    try:
        r = subprocess.run(["where", "msedge"], capture_output=True, text=True)
        if r.returncode == 0:
            return r.stdout.strip().splitlines()[0]
    except:
        pass
    return None


def _find_chrome() -> str | None:
    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        str(Path.home() / "AppData/Local/Google/Chrome/Application/chrome.exe"),
    ]
    for c in candidates:
        if Path(c).exists():
            return c
    return None


def main():
    logging.info("Kronos starter...")
    browser_mode = "--browser" in sys.argv

    _free_port()

    # Start server
    t = threading.Thread(target=_start_server, daemon=True)
    t.start()
    logging.info("Server-tråd startet")

    if not _wait():
        logging.error("Server timeout!")
        sys.exit(1)

    logging.info(f"Server klar på {URL}")
    _start_tunnel()
    try:
        import socket
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        local_ip = s.getsockname()[0]
        s.close()
        logging.info(f"Mobil-adresse: http://{local_ip}:{PORT}")
    except Exception:
        pass

    if browser_mode:
        import webbrowser
        webbrowser.open(URL)
        try:
            while True: time.sleep(1)
        except KeyboardInterrupt:
            pass
        return

    # ── Forsøg 1: Edge App Mode (bedste native-oplevelse) ────────
    edge = _find_edge()
    if edge:
        logging.info(f"Starter Edge app-mode: {edge}")
        user_data = str(ROOT / ".edge_profile")
        subprocess.Popen([
            edge,
            f"--app={URL}",
            f"--user-data-dir={user_data}",
            "--window-size=1440,920",
            "--no-first-run",
            "--disable-extensions",
        ])
        # Edge's launcher-proces afslutter med det samme efter at have
        # spawnet selve browser-vinduet — proc.wait() ville derfor lukke
        # serveren ned efter få sekunder. Hold processen (og serveren) i
        # live i baggrunden i stedet.
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
        return

    # ── Forsøg 2: Chrome App Mode ─────────────────────────────────
    chrome = _find_chrome()
    if chrome:
        logging.info(f"Starter Chrome app-mode: {chrome}")
        user_data = str(ROOT / ".chrome_profile")
        proc = subprocess.Popen([
            chrome,
            f"--app={URL}",
            f"--user-data-dir={user_data}",
            "--window-size=1440,920",
            "--no-first-run",
        ])
        proc.wait()
        return

    # ── Forsøg 3: PyWebView ───────────────────────────────────────
    try:
        import webview
        logging.info("Starter PyWebView")
        icon = str(ROOT / "webui" / "static" / "icon.png")
        webview.create_window(
            "KRONOS 33 — Multi-Agent Command Center",
            URL, width=1440, height=920,
            min_size=(960, 640), background_color="#070710",
        )
        try:
            webview.start(debug=False, icon=icon)
        except TypeError:
            webview.start(debug=False)
        return
    except Exception as e:
        logging.warning(f"PyWebView fejlede: {e}")

    # ── Fallback: Standard browser ────────────────────────────────
    logging.info("Fallback: åbner i standard browser")
    import webbrowser
    webbrowser.open(URL)
    try:
        while True: time.sleep(1)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
