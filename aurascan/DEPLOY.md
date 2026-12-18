# Deploying AuraScan on any computer, server or device

AuraScan has one **server** (the computer that stores the data and does face matching) and any number of **screens**: PCs, laptops, phones, tablets and gate kiosks that open it in a web browser or as an installed app.

| Option | Best for | Section |
|---|---|---|
| 1 PC at the office or school | Small schools and offices | [A](#a-windows) / [B](#b-mac) / [C](#c-linux--raspberry-pi) |
| PC plus phones and tablets on the same Wi-Fi | Teachers taking attendance on a tablet, guards using phones | [D](#d-phones-and-tablets) |
| Always-on box (Raspberry Pi, mini-PC, NAS) | Gates and entrances | [C](#c-linux--raspberry-pi) / [E](#e-docker) |
| Cloud / VPS with a domain name | Several branches, access from anywhere | [F](#f-cloud-server-with-a-real-domain) |

**Needs:** Python 3.9+ (3.10 to 3.14 tested) **or** Docker. 2 GB RAM, about 500 MB disk plus your data. Any webcam or USB camera works. Phones and tablets need no install, only a modern browser (Chrome, Safari, Edge or Firefox).

---

## A. Windows
1. Install Python from <https://www.python.org/downloads/> and **tick "Add python.exe to PATH"**.
2. Unzip **AuraScan.zip** (right-click → *Extract All*).
3. Double-click **`START-AURASCAN.bat`**. The first time, it installs its components (a few minutes); after that it starts in seconds.
4. Your browser opens **http://localhost:8000**. Sign in with `admin` / `admin123` and follow the setup wizard.

For phones and tablets, double-click **`START-AURASCAN-HTTPS.bat`** instead and click **Allow access** when Windows Firewall asks. See [D](#d-phones-and-tablets).

**Start automatically when Windows starts:** press `Win + R`, type `shell:startup`, press Enter, then right-click → *New → Shortcut* pointing to `START-AURASCAN-HTTPS.bat`.

## B. Mac
1. Install Python from <https://www.python.org/downloads/>, or run `brew install python`.
2. Unzip AuraScan and double-click **`start-mac.command`**. The first time, macOS may block it: right-click → **Open** → **Open**.
3. Your browser opens http://localhost:8000. The HTTPS address for phones is printed in the window.

When the browser first asks to use the camera, click **Allow**. If you said no before, go to *System Settings → Privacy & Security → Camera* and allow your browser.

## C. Linux / Raspberry Pi
```bash
sudo apt install python3 python3-venv python3-pip   # Debian, Ubuntu, Raspberry Pi OS
unzip AuraScan.zip && cd AuraScan
./start-linux.sh              # = ./run.sh --https
```
On the first run, `run.sh` creates a private Python environment (`.venv`) and installs everything. Raspberry Pi 4 or 5 (64-bit OS) is recommended; a Pi 3 works but is slow.

**Start on boot (systemd):**
```bash
sudo useradd -r -m aurascan
sudo mv ~/AuraScan /opt/AuraScan && sudo chown -R aurascan /opt/AuraScan
sudo cp /opt/AuraScan/deploy/aurascan.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now aurascan
journalctl -u aurascan -f       # live logs
```
To open the ports on the firewall: `sudo ufw allow 8000,8443/tcp`

## D. Phones and tablets
Browsers allow the **camera** only on secure (`https://`) addresses, except on `localhost`. AuraScan makes its own certificate for your network:

1. On the server, start with **HTTPS**:
   - Windows: `START-AURASCAN-HTTPS.bat`
   - Mac: `start-mac.command`
   - Linux: `./start-linux.sh`
   - Any OS: `python -m app.serve --https`
2. The window prints addresses such as `https://192.168.1.20:8443`. They are also shown in **Settings → System & devices**, with copy buttons.
3. On the phone or tablet, connect to the **same Wi-Fi** and open that address.
4. The browser warns that the certificate is not trusted. This is expected for a private network. Tap **Advanced → Proceed** (Chrome) or **Show details → visit this website** (Safari). You only do this once per device.
5. **Install it as an app:**
   - iPhone/iPad: Safari → Share → **Add to Home Screen**
   - Android: Chrome menu ⋮ → **Install app**
   - PC: install icon ⊕ in the address bar

   It opens full-screen with the AuraScan icon.

Tips:
- Reports, attendance and the access log work over plain `http://IP:8000` too. Only the camera needs HTTPS.
- For a **gate kiosk tablet**, open *Live Recognition* → pick the *Front* or *Back camera* → **Kiosk mode**.
- Pop-up alerts on phones: tap the 🔔 bell → **Phone/PC alerts**.
- The certificate is renewed automatically if the server's IP address changes. To avoid that, give the server a **fixed IP** in your router (DHCP reservation).
- Want no warning at all? Use a real domain and certificate ([F](#f-cloud-server-with-a-real-domain)), or pass your own: `--cert fullchain.pem --key privkey.pem`.

## E. Docker
Works on Linux servers, Windows/Mac with Docker Desktop, Synology/QNAP NAS and Raspberry Pi (arm64).
```bash
cd AuraScan
docker compose up -d            # build and start
docker compose logs -f          # watch
docker compose up -d --build    # update after replacing the files
```
- Web console: `http://SERVER-IP:8000`; phones: `https://SERVER-IP:8443`
- **All data lives in `./data`** next to `docker-compose.yml`. Back up that folder, or use the in-app Backups.
- Set your timezone in `docker-compose.yml` (`TZ=Africa/Nairobi`) so "late" times are correct.

Plain Docker without compose:
```bash
docker build -t aurascan .
docker run -d --name aurascan --restart unless-stopped -p 8000:8000 -p 8443:8443 \
  -e TZ=Africa/Nairobi -e AURASCAN_HTTPS=1 -v "$PWD/data:/data" aurascan
```
Note: in Docker the self-signed certificate only knows the container's address, so phones may show the warning even after you proceed once. For many devices, prefer [F](#f-cloud-server-with-a-real-domain) or pass your own certificate with `AURASCAN_CERT` / `AURASCAN_KEY`.

## F. Cloud server with a real domain
For example `https://attendance.myschool.ac.ke`. You get no browser warnings and access from anywhere.

1. Rent a small VPS (Ubuntu 22.04+, 2 GB RAM) and point your domain's DNS **A record** to its IP.
2. Install AuraScan with Docker ([E](#e-docker)) or systemd ([C](#c-linux--raspberry-pi)). Set `AURASCAN_HTTPS=0` and `AURASCAN_BEHIND_PROXY=1`.
3. Put a reverse proxy in front for a free, auto-renewing certificate:
   - **Caddy (easiest):** edit the domain in `deploy/Caddyfile`, then `sudo caddy run --config deploy/Caddyfile` (or install it as a service).
   - **nginx:** copy `deploy/nginx.conf` to `/etc/nginx/sites-enabled/`, then run `sudo certbot --nginx -d your.domain`.
4. Block direct access to port 8000 from outside: `sudo ufw allow 80,443/tcp && sudo ufw deny 8000/tcp`.

Cameras at each branch then open `https://your.domain` in a browser. Nothing has to be installed at the branches.

## Settings via environment variables
| Variable | Default | Meaning |
|---|---|---|
| `AURASCAN_PORT` | 8000 | http port |
| `AURASCAN_HTTPS` | 0 | 1 = also serve https |
| `AURASCAN_HTTPS_PORT` | 8443 | https port |
| `AURASCAN_CERT` / `AURASCAN_KEY` | (none) | your own certificate files (PEM) |
| `AURASCAN_DATA` | `./data` | where the database, faces and backups live |
| `AURASCAN_BEHIND_PROXY` | 0 | 1 = trust the proxy's X-Forwarded-For (real client IPs in the audit log and lockout) |
| `AURASCAN_NO_BROWSER` | 0 | 1 = don't open a browser on start |
| `FACEREC_ALLOWED_ORIGINS` | `*` | comma-separated websites allowed to call the API from a browser |

## Moving to a new computer / upgrading
1. Old computer: **Settings → Backups → Back up now → Download**.
2. New computer: install AuraScan, sign in, then **Settings → Backups → Restore from file**.

Alternatively, copy the whole `data` folder into the new AuraScan folder before the first start.

**Upgrading AuraScan:** replace every file **except the `data` folder**, then start it again. Database upgrades run automatically.

## Security checklist before going live
- [ ] Changed `admin123` (the wizard forces this; the red banner reminds you)
- [ ] Each staff member has their **own** account with the lowest role they need (Viewer for read-only)
- [ ] Automatic daily backups ON, plus a copy kept off the server (flash drive or cloud) each week
- [ ] HTTPS for anything beyond one PC
- [ ] Alerts set up (webhook or e-mail) for unknown faces at sensitive doors
- [ ] Anti-spoofing is ON (Settings → Recognition shows **Anti-spoof models loaded**). Test it once: hold a phone photo of an enrolled person up to the gate camera. It must show **Fake face detected**
- [ ] Gate camera at face height with even light on faces (no bright window behind people)
- [ ] Consent collected for face data (Kenya Data Protection Act, 2019; parents/guardians for minors)
- [ ] The server is physically secure. The `data` folder holds biometric data

## Troubleshooting
| Problem | Fix |
|---|---|
| `Python is not installed` / `'python' is not recognized` | Reinstall Python and tick **Add python.exe to PATH** |
| `Port 8000 is already in use` | AuraScan is already running (open http://localhost:8000), or start on another port: `--port 8080` |
| Phone: "Camera only works over a secure link" | Use the **https://…:8443** address (start with HTTPS) |
| Phone can't open the address at all | Same Wi-Fi? Firewall allowed (Windows: "Allow access"; Linux: `ufw allow 8443/tcp`)? Guest Wi-Fi often blocks devices from seeing each other |
| "Too many failed sign-in attempts" | Wait 15 minutes, or have another admin reset the password in Settings → Staff & roles |
| Mac: "cannot be opened because it is from an unidentified developer" | Right-click `start-mac.command` → Open → Open |
| `No module named 'app'` | Start from inside the AuraScan folder (the one containing `app`, `static`, `models`) |
| Gate keeps asking people to *turn their head* | Light the faces better (avoid a bright doorway behind them), move the camera closer, or lower *Liveness strictness* to 0.45–0.50 in Settings → Recognition |
| Settings shows *Anti-spoof models missing* | Allow internet access once and restart (the two small models download automatically), or copy the `.onnx` files into the `models` folder |
| Restored the wrong backup | Every restore first makes a *Safety copy before restore*. Restore that one |
