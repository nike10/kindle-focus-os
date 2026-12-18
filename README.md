# Kindle Focus OS — Health, Goal & Vision Board

Turn an old Wi-Fi Kindle into an always-on, productive E-Ink dashboard synced periodically from your **iPhone + Amazfit Watch (Zepp App)**.

## What It Displays (800×600 Glanceable Landscape Table Layout)
1. **Today's Activity:** Steps vs daily goal, Distance (`km`), Cycling (`km`), Workouts, and Sleep.
2. **This Week / Month Activity:** Side-by-side Total Steps, Total Distance, Cycling Distance, and Workouts.
3. **Goal & Vision:** Lead North Star statement + top measurable Goal Board progress bars.
4. **Time, Date, Temperature & Important News:** Live local clock, Open-Meteo weather, and RSS headlines cached & refreshed every 2.5 hours.

## Endpoints
| Path | Purpose |
| --- | --- |
| `/` | Auto-refreshing Kindle dashboard (renders crisp grayscale PNG inside ultra-compatible HTML) |
| `/board.png` | Direct E-Ink PNG (`?preset=basic\|pw\|pw3\|pw5&landscape=0\|1&density=glance\|detailed&rotate=0\|90\|180\|270`) |
| `/lite` | Pure HTML/CSS 2.1 fallback view for older Kindles |
| `/manage` | Mobile-first iPhone Safari manager (Add to Home Screen!) |
| `/api/health` | `POST` JSON from iPhone Shortcuts to sync Zepp / Apple Health metrics |
| `/api/intel/refresh` | `POST` to force-refresh weather & news headlines immediately |
| `/healthz` | Health check (`{"ok": true}`) |

---

## 1. Run Locally (Windows)
```powershell
.\.venv\Scripts\python.exe app.py
```
Then open:
- Manager UI: `http://localhost:8080/manage` (default dev key: `dev-kindle-key`)
- Kindle View: `http://localhost:8080/`

---

## 2. Free Cloud Hosting Options

### Option A: PythonAnywhere (Easiest Free Option — Persistent SQLite!)
1. Create a free account at [pythonanywhere.com](https://www.pythonanywhere.com/).
2. Upload this project folder (or `git clone` into `/home/<username>/kindle-board`).
3. Open a Bash console:
   ```bash
   mkvirtualenv --python=/usr/bin/python3.11 kindle
   pip install flask pillow
   ```
4. In **Web** tab → **Add a new web app** → **Manual configuration** → Python 3.11:
   - Point **WSGI configuration file** to import `application` from `wsgi.py` and set `os.environ["API_KEY"]` & `os.environ["KINDLE_TOKEN"]`.
   - Set **Virtualenv** path to `/home/<username>/.virtualenvs/kindle`.
   - Click **Reload**.
5. Your dashboard stays live at `https://<username>.pythonanywhere.com` with persistent SQLite storage!

#### Quick Redeploy on PythonAnywhere (after pushing updates to GitHub)
PythonAnywhere uWSGI caches `app.py` in memory until the WSGI file is touched and woken by a request. Run:
```bash
cd ~/kindle-focus && git pull && touch /var/www/nike1302_pythonanywhere_com_wsgi.py && curl -s https://nike1302.pythonanywhere.com/healthz
```
Or run the included [`deploy_pa.sh`](deploy_pa.sh) script:
```bash
bash ~/kindle-focus/deploy_pa.sh
```

### Option B: Render (Free Web Service) + Neon (Free Postgres)
Render's free web tier wipes local disk on restarts/redeploys, so pair it with a free PostgreSQL database from [neon.tech](https://neon.tech/) (or Supabase):
1. Push this repo to GitHub.
2. Create a free database on Neon and copy the `DATABASE_URL` (`postgresql://...`).
3. In Render → **New Blueprint** (uses `render.yaml`) or **New Web Service**:
   - Build Command: `pip install -r requirements.txt`
   - Start Command: `gunicorn app:app --bind 0.0.0.0:$PORT --workers 2`
   - Environment Variables:
     - `API_KEY`: your secret password for `/manage` and `/api/*`
     - `KINDLE_TOKEN`: secret read token for Kindle URL (`/?token=...`)
     - `DATABASE_URL`: your Neon Postgres connection string

---

## 3. Sync Amazfit Watch (Zepp) → iPhone → Kindle
1. **Zepp → Apple Health**: In Zepp app, go to **Profile → Add accounts → Apple Health** and enable Steps, Workouts, Distance, and Sleep.
2. **iPhone Shortcuts Automation**:
   - Open **Shortcuts** → **Automation** → **+** → **Time of Day** (e.g., 9:00 AM, 2:00 PM, 7:00 PM, 10:00 PM — set to *Run Immediately*).
   - Add **Find Health Samples** actions:
     1. *Steps*, Start Date is *Today* → **Calculate Statistics** (`Sum`)
     2. *Steps*, Start Date is *1 day ago* (filter Yesterday) → **Calculate Statistics** (`Sum`)
     3. *Walking + Running Distance* (or Running Workouts) for *This Week* in `km` → **Calculate Statistics** (`Sum`)
     4. *Sleep Analysis* (Last 24h) → duration in hours
   - Add **Get Contents of URL**:
     - URL: `https://<your-cloud-url>/api/health`
     - Method: `POST`
     - Headers: `X-API-Key: <your API_KEY>`
     - Request Body (JSON):
       ```json
       {
         "steps_today": 5200,
         "steps_yesterday": 8100,
         "run_week_km": 4.0,
         "sleep_hours": 7.4,
         "workouts_week": 2,
         "source": "iPhone Zepp + Apple Health"
       }
       ```

---

## 4. Kindle Setup
1. Open **Experimental Browser** on your Kindle and go to:
   `https://<your-cloud-url>/?token=<YOUR_KINDLE_TOKEN>`
2. Bookmark the page. It auto-refreshes every 10 minutes (`600s`, configurable in `/manage`).
3. **Keep screen awake (on supported Kindles)**: On the Kindle home screen search bar, type `~ds` (or `;debugOn` then `~ds`) and press Enter to disable auto-sleep. Restart the Kindle anytime to re-enable sleep.
4. *(Note for very old Kindles pre-2015)*: If an ancient Kindle firmware rejects modern cloud HTTPS certificates, either try `/lite` or run a tiny local HTTP relay on your PC/Pi pointing to the cloud URL.
