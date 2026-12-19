# Curio

*A curiosity engine. Tap a door, land on a page, tap wherever curiosity pulls — and
wander a tree of your own choosing.*

### [▶ Try the live demo](https://kylestrougo.github.io/curio/)

A 90-second guided tour, right in your browser — no account, no install. It is the
real frontend running on sample content, so everything you tap is the actual app.
The production instance runs end-to-end on a Raspberry Pi 3.

| The doors | A page, mid-wander | The atlas |
|:--:|:--:|:--:|
| <img src="docs/img/ui-home.png" width="250" alt="Home: a Door of the Day up top, kind chips (Facts, Questions, Rabbit holes), and a mosaic of door cards above the Doors / Trail / Atlas tab bar"> | <img src="docs/img/ui-page.png" width="250" alt="A generated page: the Scholar reading beside the title, a blurb with tappable underlined terms, Tell me more and Wiki pills, and lenses to see it another way"> | <img src="docs/img/ui-atlas.png" width="250" alt="The atlas: hand-drawn territories with explored ones outlined and dotted with opened doors, the rest under dashed fog, with a Panorama / Roam toggle and door search"> |

Curio sits deliberately between two things. Social media is pure **push**: the
algorithm decides, optimising for time-on-app. A search box is pure **pull**: all the
intentionality is yours, including the hard part of knowing where to start.

Curio's principle is **push to ignite, pull to explore** — the app supplies the spark,
you steer everything after, both the direction and the depth.

There are no streaks, no notifications, no engagement dark patterns, and nothing in
here is designed to keep you here longer than you want to be.

---

## What it does

- **Doors.** Home deals a Door of the Day and a hand of tappable hooks — facts,
  questions and rabbit holes, filterable by kind — plus a wildcard and a free-text
  box if you'd rather start somewhere of your own. A door you've opened never
  comes back: the app remembers every walked door, in the browser and on the
  server, and deals fresh ones instead.
- **Pages.** Each tap opens a short blurb whose key terms are themselves doors,
  lenses that retell the idea another way, a Wikipedia panel, and a handful of
  next steps. The Scholar — a small hand-inked companion — reads along; the same
  LLM call that writes the page picks his mood, so he costs nothing extra.
- **Depth on demand.** "Tell me more" goes a level deeper, as many times as you like.
  An always-in-reach ask bar answers anything the page raised.
- **A daily quiz.** Five questions dealt fresh each morning from the doors you
  actually opened — a quiet test of what stuck, not a streak to keep.
- **A trail, and a map.** The Trail tab holds the tree of every branch you walked;
  the Atlas settles each opened door into hand-drawn territories you can survey as
  a panorama or roam like a star map. Your map, not an algorithm's.
- **Closing the wander.** When *you* decide you're done, Curio names the thread that
  connected the walk and hands you one open question to carry into tomorrow.
- **A guided tour.** Settings → "Watch the demo tour" spotlights each feature over
  sample content, without touching your account. The same demo mode, built
  standalone, is the public showcase linked above — tour steps live next to the
  features they describe, and `npm run check:tour` fails the build if a step points
  at UI that no longer exists.
- **Installable.** On a phone, Share → "Add to Home Screen" runs Curio full-screen
  as its own app — no browser chrome, just doors.

## Architecture

```
frontend/   Vite + React, built to static files. Fat client — all UI state lives here.
backend/    One small Flask service. SQLite (WAL). Talks to OpenRouter over HTTPS.
deploy/     systemd unit, cron jobs, SQLite backup script.
docs/       API contract, deployment guide, product brief, original prototype.
site/       The public demo — the frontend built with canned fixtures standing in
            for the backend (npm run build:demo), shipped to GitHub Pages by CI.
```

Deliberately small: no ORM, no agent framework, no Node at runtime, no Postgres, no
in-process scheduler. It targets a Raspberry Pi 3 with 1GB of RAM that is already
running several other services, at ~$0/month.

**One LLM call per tap is law.** An earlier prototype tried prefetching the next five
pages and hit an immediate rate-limit stampede. See `docs/handoff-v2.md` for the
other things tried and reverted.

### The free-model problem

Generation runs on OpenRouter's free models, which churn constantly, have daily caps,
and vary wildly in JSON discipline and latency. The backend is built around that:

- An **ordered fallback chain** — on a transport error, a rate limit, or two
  consecutive unparseable responses, it falls through to the next model.
- **Tolerant parsing** that recovers JSON from code fences, chatty preambles,
  trailing commas, smart quotes, and unescaped newlines.
- **Per-model stats** logged on every call, so `/admin` can show which free models
  are actually behaving this week — and the chain is reorderable live, no restart.

## Running it locally

**Backend**
```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env      # set OPENROUTER_API_KEY; CURIO_COOKIE_SECURE=0 for http
.venv/bin/python wsgi.py  # → http://127.0.0.1:5000
```

**Frontend**
```bash
cd frontend
npm install
npm run dev               # → http://localhost:5173, proxies /api to Flask
```

**Tests**
```bash
cd backend
.venv/bin/pip install -r requirements-dev.txt   # pytest is not a runtime dep
.venv/bin/python -m pytest tests -q
```

Deployment to the Pi is in [`docs/DEPLOY.md`](docs/DEPLOY.md), and
[`docs/RUNBOOK.md`](docs/RUNBOOK.md) covers living with it once deployed — what
is running where, what to check, and what to do when generation or email stops
working. The API contract — including one deliberate deviation from the original
brief and why — is in [`docs/API.md`](docs/API.md).

## Privacy

Your wanders are yours. There is no analytics, no tracking pixel in the daily email,
no click tracking on its links, and no third party gets your trail. The only outbound
call is the generation request to OpenRouter, which sees the prompt but not your
identity.

## License

Source-available for portfolio review — **all rights reserved**. You're welcome
to read the code; using, copying, or deploying it requires written permission.
See [LICENSE](LICENSE).
