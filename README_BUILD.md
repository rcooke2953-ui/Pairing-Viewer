# 740 Misfits Race Manager — Desktop App Build Guide

## What you get
A single `740 Misfits Race Manager.exe` that anyone can run on Windows
with no Python, no installs, no command prompt. Double-click → browser
opens → race.

---

## One-time setup (your build machine only)

1. Install Python from https://python.org  
   ✅ Check "Add Python to PATH" during install

2. Put these files all in the same folder:
   ```
   app_desktop.py       ← patched backend (rename to app.py before building)
   launcher.py          ← entry point
   740misfits.spec      ← PyInstaller config
   build.bat            ← build script
   templates/           ← folder containing all your .html files:
       event_edit.html
       pairing.html
       results.html
       round.html
       rounds_current.html
       signups.html
       signups_tv.html
       timer.html
       tv.html
   ```

3. Double-click **build.bat**  
   It installs PyInstaller, builds the .exe, and drops it in `dist\`

---

## Folder structure before building

```
your-project-folder\
├── app_desktop.py
├── launcher.py
├── 740misfits.spec
├── build.bat
├── rc.sqlite              (optional — your existing race data)
└── templates\
    ├── event_edit.html
    ├── pairing.html
    ├── results.html
    ├── round.html
    ├── rounds_current.html
    ├── signups.html
    ├── signups_tv.html
    ├── timer.html
    └── tv.html
```

---

## Distributing to others

After a successful build, your `dist\` folder contains:

```
dist\
└── 740 Misfits Race Manager.exe
```

**To share with someone:**
1. Copy the `dist\` folder to a USB drive (or zip it up)
2. They drag it anywhere on their PC — Desktop, Documents, doesn't matter
3. Double-click the .exe
4. Windows may show a SmartScreen warning the first time → click "More info" → "Run anyway"
5. Their default browser opens to the app automatically

> ⚠️ The `rc.sqlite` database file lives **next to the .exe** (not inside it).
> This is intentional — it means race data persists between sessions and you
> can back it up by just copying that file.

---

## Keeping data when you update the app

1. Build the new .exe
2. Copy just the `.exe` into the existing folder (where `rc.sqlite` already lives)
3. The database carries over automatically — no data lost

---

## Troubleshooting

| Symptom | Fix |
|---|---|
| SmartScreen blocks it | Click "More info" → "Run anyway" |
| Browser doesn't open | Manually go to http://localhost:5000 |
| Port 5000 already in use | Close any other running instance first (use stop_server.bat) |
| Build fails with UPX error | Open 740misfits.spec and set `upx=False` |
| App is slow to start | Normal — first launch takes 3-5s while Python unpacks |

---

## File sizes (approximate)

| | Size |
|---|---|
| .exe (compressed) | ~15-25 MB |
| rc.sqlite (empty) | ~20 KB |

---

*Built with Flask + PyInstaller. 100% free, no subscriptions.*

---

# Cloud Deployment (Railway)

Deploying to Railway lets anyone access the Live Signups and Live Matchups
views from their phone over the internet — no WiFi hotspot or local network needed.

## First-time setup

### 1. Push the project to GitHub
Create a GitHub repo and push this entire folder to it.

### 2. Create a Railway project
1. Go to https://railway.app and sign in with GitHub
2. Click **New Project → Deploy from GitHub repo**
3. Select your repo — Railway will detect Python automatically

### 3. Add a Persistent Volume (for the database)
1. In your Railway project, click **+ New → Volume**
2. Mount path: `/data`
3. That's it — the database will survive redeploys and restarts

### 4. Set environment variables
In the Railway dashboard, go to your service → **Variables** tab and add:

| Variable | Value |
|---|---|
| `ADMIN_PASSWORD` | A password you choose (protects the management UI) |
| `SECRET_KEY` | A long random string — generate with `python -c "import secrets; print(secrets.token_hex(32))"` |
| `RACE_DATABASE` | `/data/rc.sqlite` |
| `PUBLIC_URL` | Your Railway URL, e.g. `https://your-app.railway.app` |

### 5. Deploy
Railway deploys automatically on every push to your repo. The first deploy
takes about a minute. After that it's live at your Railway URL.

## Using the cloud app

- **Management (race operator):** go to your Railway URL, enter the admin password
- **Spectators (any phone):** no login needed — just share the TV links:
  - `https://your-app.railway.app/event/1/tv` — Live Matchups
  - `https://your-app.railway.app/event/1/signups/tv` — Live Signups
- **QR codes:** click **📱 Mobile** in the nav bar to get scannable QR codes

## Local LAN mode vs Cloud mode

The same app works for both. The difference is just environment variables:

| Setting | Local / Desktop | Cloud (Railway) |
|---|---|---|
| `ADMIN_PASSWORD` | Not set (open access) | Set to your password |
| `RACE_DATABASE` | `rc.sqlite` (next to .exe) | `/data/rc.sqlite` (volume) |
| `PUBLIC_URL` | Not needed | Set to your Railway URL |

---

*Built with Flask + PyInstaller. 100% free, no subscriptions.*
