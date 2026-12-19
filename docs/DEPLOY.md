# Deploying Curio to the Pi

Target: Pi 3, 1GB RAM, already running OpenClaw, a Flask blog and a
StreetEasy monitor. Public access via Tailscale Funnel. ~$0 running cost.

The whole thing is one Python process plus a directory of static files. Nothing
heavyweight runs locally — the LLM layer is plain HTTPS calls to OpenRouter.

## 1. Get the code onto the Pi

```bash
git clone <this repo> /home/io/curio
cd /home/io/curio
```

## 2. Backend

```bash
cd /home/io/curio/backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# Optional but recommended on a first deploy: run the suite on the real
# hardware before wiring up systemd.
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest tests -q

cp .env.example .env
# Fill in at minimum: OPENROUTER_API_KEY, CURIO_PUBLIC_URL, CURIO_ADMIN_EMAIL.
# For email: CURIO_SMTP_USER + CURIO_SMTP_PASSWORD (Gmail app password).
$EDITOR .env
```

The database is created automatically on first boot. To do it by hand:
`.venv/bin/flask init-db`.

## 3. Frontend

**`frontend/dist/` is committed, so there is nothing to do here.** It is the
one build artifact in the repo, and deliberately so: a Pi 3 with ~250MB free
runs Rollup into swap and thrashes the SD card for several minutes, and `npm
ci` would drop ~200MB of `node_modules` on the same card to produce a 204KB
result. The output is plain JS and CSS with no native code, so a build on any
machine is byte-identical in effect — architecture does not enter into it.

Rebuild it (on a real computer, not the Pi) whenever frontend source changes,
and commit the result:

```bash
cd frontend
npm ci
npm run build          # → frontend/dist
git add -f dist        # -f: dist is gitignored by default
```

Point `CURIO_STATIC_DIR` at that `dist` directory. Flask serves it directly, so
the Pi doesn't need a second web server in front of Curio.

## 4. systemd

```bash
sudo cp /home/io/curio/deploy/curio.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now curio
systemctl status curio
journalctl -u curio -f
```

The unit sets `MemoryMax=200M`. Waitress with 4 threads should sit far below that —
if it doesn't, something is wrong; investigate rather than raising the cap.

## 5. Going public — Tailscale Funnel

The brief assumed a Cloudflare Tunnel. On the actual Pi there is no
`cloudflared`, ngrok is already serving the blog (its free tier allows one
agent), and there is no domain — so Funnel is the fit: `tailscaled` is already
running, so it costs no extra process, and it provides a permanent hostname
with a real certificate for free.

Enable HTTPS and Funnel for the tailnet once, in the admin console under
**DNS → HTTPS Certificates** and **Access Controls**. Then:

```bash
sudo tailscale funnel --bg 5000
tailscale funnel status          # prints the public https:// URL
```

Curio keeps listening on `127.0.0.1:5000`; Funnel terminates TLS and proxies to
it, so nothing about the service or the firewall changes.

Then point the app at that hostname:

```bash
bash deploy/set-public-url.sh https://<your-host>.ts.net
sudo systemctl restart curio
```

`CURIO_PUBLIC_URL` is used for email links and the OpenRouter attribution
header, and `CURIO_COOKIE_SECURE` has to go back to `1` at the same moment. The
script does both together on purpose: a Secure cookie is never sent over plain
http, so changing one without the other yields an app that silently cannot log
anyone in.

Funnel is genuinely public and signup is open, so the abuse guards in `.env`
(`CURIO_DAILY_CAP_*`, `CURIO_SIGNUP_CAP_IP`) are load-bearing from this point
on, not decorative. To take it offline again: `sudo tailscale funnel --https=443 off`.

## 6. Cron

```bash
mkdir -p /home/io/curio/logs /home/io/curio/backups
crontab -e   # paste from deploy/crontab.example
```

The email job runs hourly and decides for itself who is due — a user who picked
07:00 gets it at 07:00 **on their own clock** (the browser reports a timezone
when settings are saved), and nobody receives two in a day. The quiz pre-dealer
(`flask deal-quizzes`, also hourly) works the same way: the quiz "day" runs on
each user's own clock, and the first run after a user's midnight writes their
fresh deck so it's waiting before they wake. Rows saved before
timezones existed fall back to `CURIO_DEFAULT_TZ` — set it in `.env`
(`America/New_York` on the original Pi) or those users stay on UTC hours.

## 7. First run

1. Visit the site and sign up with the address in `CURIO_ADMIN_EMAIL`. That first
   account is promoted to admin automatically. (Missed it? `flask make-admin you@example.com`.)
2. Go to `/admin`. The free-model list loads from OpenRouter.
3. Use **test generation** on a few models against the `page` intent — that's the
   fastest way to see which ones actually respect the JSON contract.
4. Set the fallback chain to ~3 that behaved. Save. It takes effect immediately.
5. Wander a bit, then check `flask model-status` to see real success rates.

## Operating notes

**Which free models are working?**
```bash
cd /home/io/curio/backend && .venv/bin/flask model-status --days 7
```
The free list churns constantly. When one starts failing, reorder the chain from
`/admin` — no restart, no deploy.

**Which free models are *fast*?**
```bash
.venv/bin/flask bench-models              # the current chain
.venv/bin/flask bench-models --all-free   # the whole catalogue, slow
```
Runs a real page generation against each, checks the result actually honours the
page contract, and ranks the survivors by median latency — ending with a chain
you can paste straight into `/admin`. Contract first, speed second: a model that
answers in two seconds with four buttons is worse than a slower one that gets it
right, so off-contract models are excluded from the ranking rather than ranked
badly. Sequential on purpose; parallel benchmarking just measures rate limits.

**Keeping the chain optimal by itself**
```bash
.venv/bin/flask tune-chain --dry-run    # what it would do
.venv/bin/flask set-chain a/x:free,b/y:free   # set it by hand when you know better
```
`crontab.example` runs this daily. It ranks models from `model_stats` — the
production record of every real call — keeping models with a decent success
rate, ordering by median latency, and evicting anything that failed everything
in the last day no matter how good its history looks (the retired-model case).
The current chain gets a latency bonus so the order doesn't churn on noise. At
most ~6 live calls are spent per run, one per model and paced: checking quiet
backups still work, plus a slice of the catalogue that rotates daily so
newcomers and recovered models get discovered within a few weeks. It never
writes a chain with fewer than two working models, and a run where every probe
is rate-limited judges nothing.

A manually set chain (from `/admin`) lasts at most until the next nightly run —
the tuner overwrites it when the evidence disagrees. `flask refresh-chain`
remains as the manual full-rebuild tool (`--force` live-benchmarks the whole
catalogue — expect rate limits; prefer tune-chain).

**Test the email without waiting for cron:**
```bash
.venv/bin/flask send-due-emails --user-id 1     # ignores the schedule
# Set CURIO_MAIL_DRY_RUN=1 first to print instead of send.
```

**Restore a backup:**
```bash
sudo systemctl stop curio
gunzip -c /home/io/curio/backups/curio-YYYYMMDD-HHMMSS.db.gz > /home/io/curio/curio.db
sudo systemctl start curio
```

**Memory check:**
```bash
systemctl show curio -p MemoryCurrent
```

## Things deliberately not done

- **No Postgres.** SQLite in WAL mode is correct at this scale; the brief says so
  and it's right.
- **No Node at runtime.** Vite is a build-time dependency only.
- **No in-process scheduler.** cron, so nothing sits in RAM between runs.
- **No client-side prefetching.** The prototype tried it and hit a rate-limit
  stampede. One LLM call per tap remains law.
