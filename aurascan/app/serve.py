"""
AuraScan launcher: one command for Windows, macOS, Linux, Raspberry Pi and servers.

    python -m app.serve                 # http://localhost:8000
    python -m app.serve --https         # + https://<this-computer-ip>:8443 for phone / tablet cameras
    python -m app.serve --port 9000 --no-browser

Environment variables (handy for Docker / services):
    AURASCAN_PORT=8000  AURASCAN_HTTPS=1  AURASCAN_HTTPS_PORT=8443  AURASCAN_DATA=/data
    AURASCAN_CERT=/path/fullchain.pem  AURASCAN_KEY=/path/privkey.pem   (use your own real certificate)
"""
import argparse
import asyncio
import datetime as dt
import ipaddress
import json
import os

os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")          # hide harmless OpenCV [ WARN ] lines
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
MODELS = BASE / "models"
MODEL_URLS = {
    "face_detection_yunet_2023mar.onnx": "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx",
    "face_recognition_sface_2021dec.onnx": "https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx",
}


def say(msg=""):
    try:
        print(msg, flush=True)
    except UnicodeEncodeError:  # old Windows consoles
        print(msg.encode("ascii", "replace").decode(), flush=True)


# Anti-spoofing models (Silent-Face-Anti-Spoofing, Apache-2.0): name -> (url, sha256)
SPOOF_MODELS = {
    "2.7_80x80_MiniFASNetV2.onnx": ("https://github.com/serengil/deepface_models/releases/download/v1.0/2.7_80x80_MiniFASNetV2.onnx",
                                    "2e0b0bdcdaf2ed0e8ceae7a8588a8b029c0f1bf2b15876eee942b68ce51bbb29"),
    "4_0_0_80x80_MiniFASNetV1SE.onnx": ("https://github.com/serengil/deepface_models/releases/download/v1.0/4_0_0_80x80_MiniFASNetV1SE.onnx",
                                        "1e2645be6e42759714f19ee23641366cf3d86cba5f169964880894a1fc188275"),
}


def ensure_models():
    MODELS.mkdir(exist_ok=True)
    for name, url in MODEL_URLS.items():
        f = MODELS / name
        if f.exists() and f.stat().st_size > 100_000:
            continue
        say(f"  Downloading face model {name} ...")
        tmp = f.with_suffix(".part")
        try:
            urllib.request.urlretrieve(url, tmp)
            tmp.replace(f)
        except Exception as e:
            say(f"  !! Could not download {name}: {e}\n     Download it manually from {url}\n     and put it in {MODELS}")
            sys.exit(1)
    # Anti-spoofing models: optional. If they cannot be fetched AuraScan still runs (liveness shows as unavailable).
    import hashlib
    for name, (url, sha) in SPOOF_MODELS.items():
        f = MODELS / name
        if f.exists() and f.stat().st_size > 1_000_000:
            continue
        say(f"  Downloading anti-spoofing model {name} ...")
        tmp = f.with_suffix(".part")
        try:
            urllib.request.urlretrieve(url, tmp)
            if hashlib.sha256(tmp.read_bytes()).hexdigest() != sha:
                tmp.unlink(missing_ok=True)
                raise RuntimeError("checksum mismatch (download corrupted)")
            tmp.replace(f)
        except Exception as e:
            say(f"  !  Could not download {name}: {e}\n     The entrance-camera liveness check stays OFF until it is in {MODELS}\n     ({url})")


def lan_ips():
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ips.add(s.getsockname()[0])
        s.close()
    except Exception:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except Exception:
        pass
    return sorted(i for i in ips if not i.startswith(("127.", "169.254.")))


# ----------------------------------------------------------------------------- HTTPS
def make_cert(cert_dir: Path):
    """Self-signed certificate covering localhost, this computer's name and all its LAN IPs.
    Regenerated automatically when the computer's IP address changes."""
    cert_dir.mkdir(parents=True, exist_ok=True)
    crt, key, meta = cert_dir / "aurascan.crt", cert_dir / "aurascan.key", cert_dir / "aurascan.json"
    host = socket.gethostname()
    names = sorted({"localhost", host, host.split(".")[0] + ".local"})
    ips = sorted({"127.0.0.1", *lan_ips()})
    want = {"names": names, "ips": ips}
    if crt.exists() and key.exists() and meta.exists():
        try:
            m = json.loads(meta.read_text())
            if m.get("names") == names and set(ips) <= set(m.get("ips", [])) and m.get("expires", "") > dt.date.today().isoformat():
                return str(crt), str(key)
        except Exception:
            pass
    say("  Creating a security certificate for this computer ...")
    expires = dt.date.today() + dt.timedelta(days=825)
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

        k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        subj = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"AuraScan ({host})"), x509.NameAttribute(NameOID.ORGANIZATION_NAME, "AuraScan")])
        san = [x509.DNSName(n) for n in names] + [x509.IPAddress(ipaddress.ip_address(i)) for i in ips]
        now = dt.datetime.now(dt.timezone.utc)
        c = (x509.CertificateBuilder().subject_name(subj).issuer_name(subj).public_key(k.public_key())
             .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(days=1))
             .not_valid_after(now + dt.timedelta(days=825))
             .add_extension(x509.SubjectAlternativeName(san), critical=False)
             .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
             .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
             .sign(k, hashes.SHA256()))
        key.write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()))
        crt.write_bytes(c.public_bytes(serialization.Encoding.PEM))
    except ImportError:
        if not shutil.which("openssl"):
            say("  !! HTTPS needs the 'cryptography' package:  python -m pip install cryptography")
            return None
        san = ",".join([f"DNS:{n}" for n in names] + [f"IP:{i}" for i in ips])
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-sha256", "-days", "825",
                        "-keyout", str(key), "-out", str(crt), "-subj", f"/CN=AuraScan ({host})/O=AuraScan",
                        "-addext", f"subjectAltName={san}"], check=True, capture_output=True)
    try:
        os.chmod(key, 0o600)
    except Exception:
        pass
    meta.write_text(json.dumps({**want, "expires": expires.isoformat()}))
    return str(crt), str(key)


# ----------------------------------------------------------------------------- main
def _fold_journal(data):
    """On a clean stop, fold the journal (facerec.db-wal) into facerec.db so the file is complete on its own
    (safer when the folder is copied, synced or committed to git)."""
    try:
        import sqlite3 as _sq
        _c = _sq.connect(str(data / "facerec.db"), timeout=5)
        _c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        _c.close()
    except Exception:
        pass


def main():
    env = os.environ
    ap = argparse.ArgumentParser(prog="aurascan", description="Start AuraScan")
    ap.add_argument("--host", default=env.get("AURASCAN_HOST", "0.0.0.0"))
    ap.add_argument("--port", type=int, default=int(env.get("AURASCAN_PORT", 8000)))
    ap.add_argument("--https", action="store_true", default=env.get("AURASCAN_HTTPS", "0") in ("1", "true", "yes"),
                    help="also serve HTTPS so phone and tablet cameras work over the network")
    ap.add_argument("--https-port", type=int, default=int(env.get("AURASCAN_HTTPS_PORT", 8443)))
    ap.add_argument("--https-only", action="store_true", help="serve only HTTPS (on --port)")
    ap.add_argument("--cert", default=env.get("AURASCAN_CERT", ""))
    ap.add_argument("--key", default=env.get("AURASCAN_KEY", ""))
    ap.add_argument("--no-browser", action="store_true", default=env.get("AURASCAN_NO_BROWSER", "0") == "1")
    ap.add_argument("--proxy", action="store_true", default=env.get("AURASCAN_BEHIND_PROXY", "0") == "1",
                    help="trust X-Forwarded-* headers (behind nginx / Caddy / a cloud load balancer)")
    a = ap.parse_args()

    os.chdir(BASE)
    sys.path.insert(0, str(BASE))
    ensure_models()
    import uvicorn

    data = Path(env.get("AURASCAN_DATA") or BASE / "data")
    cert = key = None
    if a.https or a.https_only:
        if a.cert and a.key:
            cert, key = a.cert, a.key
        else:
            ck = make_cert(data / "certs")
            if ck:
                cert, key = ck
    https_port = a.port if a.https_only else a.https_port
    if cert:
        env["AURASCAN_HTTPS_PORT"] = str(https_port)
    if not (a.https_only and cert):
        env["AURASCAN_HTTP_PORT"] = str(a.port)       # shown on the Face Devices page (terminals call this)

    try:                                    # a damaged database: offer the rescue instead of crashing in a loop
        from app import repair as _repair
        if not _repair.startup_check(data):
            sys.exit(1)
    except SystemExit:
        raise
    except Exception as e:                  # the check itself must never stop AuraScan
        say(f"  (database check skipped: {e})")

    from app.main import app  # noqa: E402  (after env is ready)
    try:
        (data / "aurascan.running").write_text(f"{os.getpid()} {a.port}", encoding="utf-8")
    except Exception:
        pass

    common = dict(app=app, host=a.host, log_level="warning", proxy_headers=a.proxy, forwarded_allow_ips="*" if a.proxy else None,
                  timeout_keep_alive=30)
    servers = []
    if not a.https_only or not cert:
        servers.append(uvicorn.Server(uvicorn.Config(port=a.port, **common)))
    if cert:
        servers.append(uvicorn.Server(uvicorn.Config(port=https_port, ssl_certfile=cert, ssl_keyfile=key,
                                                     lifespan="off" if servers else "on", **common)))
    for s in servers:
        s.install_signal_handlers = lambda: None

    restarted = env.get("AURASCAN_RESTARTED") == "1"      # set when AuraScan restarts itself after an update

    import logging
    _last_error = [""]

    class _Remember(logging.Handler):
        def emit(self, record):
            try:
                _last_error[0] = (record.getMessage() + " " + (self.format(record) if record.exc_info else "")).lower()
            except Exception:
                pass
    _h = _Remember(level=logging.ERROR)
    _h.setFormatter(logging.Formatter("%(message)s"))
    logging.getLogger("uvicorn.error").addHandler(_h)

    def _probe():
        sk = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if os.name != "nt":   # like uvicorn: ignore old closed connections (TIME_WAIT); a running server still blocks
            sk.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        return sk
    for s_ in servers:
        port = s_.config.port
        for attempt in range(40 if restarted else 1):    # after a restart, wait up to 20 s for the old process to let go
            probe = _probe()
            try:
                probe.bind((a.host, port))
                probe.close()
                break
            except OSError:
                probe.close()
                if attempt < (39 if restarted else 0):
                    time.sleep(0.5)
                    continue
        else:
            pass
        probe = _probe()
        try:
            probe.bind((a.host, port))
        except OSError:
            say(f"\n  !! Port {port} is already in use. AuraScan may already be running: open http://localhost:{a.port}\n"
                f"     Or start it on another port, e.g.  --port 8080")
            sys.exit(1)
        finally:
            probe.close()

    ips = lan_ips()
    line = "=" * 64
    say(f"\n  {line}\n   AuraScan is running\n  {line}")
    if not a.https_only or not cert:
        say(f"   On this computer : http://localhost:{a.port}")
        for ip in ips:
            say(f"   Other PCs        : http://{ip}:{a.port}")
    if cert:
        for ip in ips or ["<this-computer-ip>"]:
            say(f"   Phones & tablets : https://{ip}:{https_port}   (camera works)")
        say("   First visit on each phone: tap 'Advanced' then 'Proceed'.")
    elif ips:
        say("   Phone/tablet cameras need HTTPS: start with  --https")
    say(f"   Sign in: admin / admin123 (change it on first sign-in)")
    say(f"   Data folder: {data}")
    say(f"   Stop: press Ctrl+C or close this window\n  {line}\n")

    if not a.no_browser and not restarted:
        url = f"http://localhost:{a.port}" if (not a.https_only or not cert) else f"https://localhost:{https_port}"
        threading.Timer(2.5, lambda: webbrowser.open(url)).start()

    async def run_all():
        tasks = [asyncio.create_task(servers[0].serve())]
        if len(servers) > 1:
            while not servers[0].started and not tasks[0].done():   # start-up events run once, on the first server
                await asyncio.sleep(0.1)
            tasks.append(asyncio.create_task(servers[1].serve()))
        try:
            await asyncio.gather(*tasks)
        except asyncio.CancelledError:
            pass

    try:
        asyncio.run(run_all())
    except KeyboardInterrupt:
        say("\n  AuraScan stopped.")
        _fold_journal(data)
    except SystemExit as e:
        # uvicorn exits with 3 when start-up fails. 3 also means "restart after an update" to START-AURASCAN.bat,
        # which then retried forever. Report the problem once and stop instead (updates use os._exit(3)).
        if e.code == 3:
            say("\n  !! AuraScan could not start (the reason is in the lines above).")
            if "malformed" in _last_error[0] or "not a database" in _last_error[0]:
                say("     The database is damaged: double-click REPAIR-DATABASE.bat, then start AuraScan again.")
            sys.exit(1)
        raise
    else:
        if not any(getattr(s, "started", True) for s in servers):    # older uvicorn: start-up failed without exiting
            say("\n  !! AuraScan could not start (the reason is in the lines above).")
            if "malformed" in _last_error[0] or "not a database" in _last_error[0]:
                say("     The database is damaged: double-click REPAIR-DATABASE.bat, then start AuraScan again.")
            sys.exit(1)
        _fold_journal(data)
    finally:
        try:                                # only remove our own note (a second copy that failed must not)
            _rf = data / "aurascan.running"
            if _rf.read_text(encoding="utf-8").split()[0] == str(os.getpid()):
                _rf.unlink()
        except Exception:
            pass


if __name__ == "__main__":
    main()
