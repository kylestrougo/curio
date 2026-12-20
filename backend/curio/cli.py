"""CLI commands. Cron calls these — no long-lived scheduler process.

Keeping the scheduler out of the Flask process is deliberate: an APScheduler
thread would sit in memory all day on a Pi 3 that's already running several
services. `cron` costs nothing when it isn't running.
"""
from __future__ import annotations

import click
import requests
from flask.cli import with_appcontext

from . import pagecache, prompts, wiki
from .db import execute, get_db, query
from .email_ import send_due_emails
from .llm import get_chain, stats_rollup
from .ratelimit import prune_counters


@click.command("send-due-emails")
@click.option("--user-id", type=int, default=None, help="Force-send to one user, ignoring schedule.")
@with_appcontext
def send_due_emails_command(user_id):
    """Generate and send the daily doors to everyone who's due."""
    result = send_due_emails(force_user_id=user_id)
    click.echo(f"sent={result['sent']} skipped={result['skipped']} failed={result['failed']}")


@click.command("housekeeping")
@with_appcontext
def housekeeping_command():
    """Nightly tidy: prune old rate-limit counters, stats, and spent door tokens."""
    counters = prune_counters(keep_days=7)
    execute("DELETE FROM model_stats WHERE created_at < datetime('now', '-30 days')")
    execute("DELETE FROM door_tokens WHERE created_at < datetime('now', '-30 days')")
    execute("DELETE FROM shared_pages WHERE created_at < datetime('now', '-90 days')")
    pages = pagecache.prune()
    wiki_rows = wiki.prune()
    # SQLite's own recommended periodic maintenance: refreshes query-planner
    # statistics where they've gone stale, no-op otherwise. Cheap, and the
    # nightly cron is exactly where its docs say to run it.
    get_db().execute("PRAGMA optimize")
    click.echo(
        f"pruned {counters} rate-limit counters, {pages} cached pages, "
        f"and {wiki_rows} wikipedia footnotes; "
        "stats and door tokens older than 30d removed, share links older than 90d"
    )


@click.command("deal-quizzes")
@click.option("--user-id", type=int, default=None, help="Deal for one user now (if not already dealt).")
@with_appcontext
def deal_quizzes_command(user_id):
    """Pre-deal today's quiz for recent quizzers whose local day has none yet.

    Hourly cron. "Today" is each user's own calendar day (their saved zone,
    else CURIO_DEFAULT_TZ), so the first run after a user's midnight finds the
    hole and writes the fresh deck — it is waiting before they wake, never a
    "deal" tap and a multi-second wait. Only users who actually quizzed in the
    last 14 days are dealt for: a dormant account's deck would be two wasted
    generations a day, and their first visit back builds one on demand.

    Runs off cron, so like warm-cache it bypasses the per-user quota — the
    only budget spent is the shared OpenRouter key's: at most three calls per
    active quizzer per day (review, fresh, and the fact-check pass).
    """
    from .api import build_quiz_questions, _quiz_day, store_quiz_deck
    from .llm import LLMError, generate

    def gen(system, user, intent, validate=None):
        try:
            return generate(system, user, intent=intent, validate=validate), None
        except LLMError as exc:
            return None, f"{intent}: {exc}"

    if user_id is not None:
        targets = [user_id]
    else:
        targets = [
            r["user_id"]
            for r in query(
                "SELECT DISTINCT user_id FROM quiz_decks WHERE day >= date('now', '-14 days') "
                "UNION SELECT DISTINCT user_id FROM quiz_answers WHERE day >= date('now', '-14 days')"
            )
        ]

    dealt = skipped = failed = 0
    for uid in targets:
        day = _quiz_day(uid)
        if query(
            "SELECT 1 FROM quiz_decks WHERE user_id = ? AND day = ?", (uid, day), one=True
        ):
            skipped += 1
            continue
        row = query(
            "SELECT COALESCE(quiz_level, (SELECT level FROM quiz_decks "
            "WHERE user_id = users.id ORDER BY day DESC LIMIT 1), 2) AS level "
            "FROM users WHERE id = ?",
            (uid,),
            one=True,
        )
        if row is None:  # deleted account still in the 14-day window
            skipped += 1
            continue
        questions, abort = build_quiz_questions(uid, row["level"], gen)
        if questions:
            store_quiz_deck(uid, day, row["level"], questions)
            dealt += 1
        else:
            failed += 1
            click.echo(f"user {uid}: {abort or 'every question was dropped'}")
    click.echo(f"dealt={dealt} skipped={skipped} failed={failed}")


@click.command("make-admin")
@click.argument("email")
@with_appcontext
def make_admin_command(email):
    """Promote an existing account to admin."""
    row = query("SELECT id FROM users WHERE email = ?", (email.strip().lower(),), one=True)
    if not row:
        raise click.ClickException(f"No account for {email}")
    execute("UPDATE users SET role = 'admin' WHERE id = ?", (row["id"],))
    click.echo(f"{email} is now an admin.")


@click.command("model-status")
@click.option("--days", type=int, default=7)
@with_appcontext
def model_status_command(days):
    """Which free models are behaving, from the terminal."""
    click.echo(f"chain: {' → '.join(get_chain())}\n")
    rollup = stats_rollup(days=days)
    if not rollup["models"]:
        click.echo(f"No calls in the last {days} days.")
        return
    for m in rollup["models"]:
        p50 = f"{m['p50Ms']}ms" if m["p50Ms"] is not None else "—"
        click.echo(f"{m['okRate']:>6.1%}  {m['calls']:>5} calls  p50 {p50:>8}  {m['model']}")
        if m["lastError"]:
            click.echo(f"         last error: {m['lastError'][:100]}")


def _check_page_contract(parsed) -> str | None:
    """Return a human reason the page is unusable, or None if it honours the shape.

    Latency alone is a trap: a model that answers in two seconds with four
    buttons, or with a type the UI has no colour for, is worse than a slower
    one that gets it right. Speed only counts among models that pass this.
    """
    if not isinstance(parsed, dict):
        return "not an object"
    if not isinstance(parsed.get("title"), str) or not parsed["title"].strip():
        return "no title"
    if not isinstance(parsed.get("blurb"), str) or not parsed["blurb"].strip():
        return "no blurb"
    buttons = parsed.get("buttons")
    if not isinstance(buttons, list):
        return "no buttons"
    if len(buttons) != 5:
        return f"{len(buttons)} buttons, want 5"
    for b in buttons:
        if not isinstance(b, dict):
            return "button not an object"
        if not isinstance(b.get("label"), str) or not b["label"].strip():
            return "button without a label"
        if b.get("type") not in ("fact", "question", "topic"):
            return f"bad button type: {b.get('type')!r}"
    words = len(parsed["blurb"].split())
    if words > 80:
        return f"blurb {words} words, want under ~60"
    return None


def _bench(ids, repeat, echo=None):
    """Time each model on a real page generation. Returns [(ms|None, id, failure)].

    Sequential on purpose: firing these in parallel measures the free tier's
    rate limiter rather than the models.
    """
    from statistics import median

    from . import prompts
    from .llm import generate_raw

    system, user = prompts.page("Why do we dream?", "question", [], False, [])
    results = []
    for mid in ids:
        latencies, failure = [], None
        for _ in range(repeat):
            r = generate_raw(mid, system, user, intent="bench")
            if not r["ok"]:
                failure = (r["error"] or "failed")[:60]
                break
            reason = _check_page_contract(r["parsed"])
            if reason:
                failure = f"off-contract: {reason}"
                break
            latencies.append(r["latencyMs"])
        if failure:
            results.append((None, mid, failure))
            if echo:
                echo(f"  ✗ {mid} — {failure}")
        else:
            ms = int(median(latencies))
            results.append((ms, mid, None))
            if echo:
                echo(f"  ✓ {mid} — {ms}ms")
    return results


def _usable(results):
    return sorted([r for r in results if r[0] is not None])


@click.command("bench-models")
@click.option("--models", default=None, help="Comma-separated model ids. Defaults to the current chain.")
@click.option("--all-free", is_flag=True, help="Benchmark every free model in the catalogue (slow).")
@click.option("--repeat", type=int, default=1, help="Calls per model; median is reported.")
@with_appcontext
def bench_models_command(models, all_free, repeat):
    """Time the free models on a real page generation and check the JSON contract."""
    from .llm import list_free_models

    if models:
        ids = [m.strip() for m in models.split(",") if m.strip()]
    elif all_free:
        ids = [m["id"] for m in list_free_models()]
    else:
        ids = get_chain()
    if not ids:
        click.echo("Nothing to benchmark.")
        return

    est = len(ids) * repeat * 12
    click.echo(f"{len(ids)} model(s) × {repeat} — roughly {est // 60}m{est % 60:02d}s if all respond\n")

    good = _usable(_bench(ids, repeat, echo=click.echo))
    click.echo("\n── usable, fastest first ──")
    if not good:
        click.echo("None passed. Try --all-free, or check the key and quota.")
        return
    for ms, mid, _ in good:
        click.echo(f"{ms:>7}ms  {mid}")
    click.echo("\nSuggested chain (paste into /admin, or CURIO_MODEL_CHAIN):")
    click.echo(",".join(mid for _, mid, _ in good[:3]))


@click.command("refresh-chain")
@click.option("--force", is_flag=True, help="Re-rank even when the current chain still works.")
@click.option("--repeat", type=int, default=3, help="Calls per model; median is used.")
@click.option("--top", type=int, default=3, help="How many models to keep in the chain.")
@click.option("--dry-run", is_flag=True, help="Report what would change, change nothing.")
@with_appcontext
def refresh_chain_command(force, repeat, top, dry_run):
    """Repair the model chain when it has rotted. Intended for cron.

    The free catalogue churns: models are renamed and retired without notice,
    and a chain that worked last week can be entirely dead this week. This
    checks the chain still functions and rebuilds it from the catalogue when it
    doesn't.

    By default it will NOT reorder a chain that is merely slower than some
    alternative. Speed is the only thing that can be measured automatically,
    and it is a poor proxy for whether pages are worth reading — the contract
    check catches malformed JSON, not dull or inaccurate writing. Promoting on
    latency alone would let the product's voice drift with no one deciding it
    should. Use --force when you have decided you want the fastest survivors,
    or re-pick deliberately from /admin.
    """
    from .llm import CONFIG_KEY_CHAIN, list_free_models, set_config_json

    current = get_chain()
    click.echo(f"chain: {' → '.join(current) or '(empty)'}")

    working = _usable(_bench(current, repeat, echo=click.echo)) if current else []
    if working and not force:
        click.echo(f"chain is healthy ({len(working)}/{len(current)} usable) — leaving it alone")
        return

    click.echo("chain is dead — rebuilding from the catalogue" if not force else "forced re-rank")
    try:
        catalogue = [m["id"] for m in list_free_models()]
    except requests.RequestException as exc:
        # A DNS blip at 4am must be one log line, not a traceback in chain.log.
        click.echo(f"catalogue unreachable ({type(exc).__name__}) — leaving the chain alone")
        raise SystemExit(1)
    if not catalogue:
        click.echo("catalogue returned nothing — leaving the chain alone")
        raise SystemExit(1)

    ranked = _usable(_bench(catalogue, repeat, echo=click.echo))
    if not ranked:
        # Better a stale chain than none: an empty chain makes every tap fail.
        click.echo("nothing in the catalogue passed — leaving the chain alone")
        raise SystemExit(1)

    new = [mid for _, mid, _ in ranked[:top]]
    if new == current:
        click.echo("no change")
        return
    if dry_run:
        click.echo(f"would set: {' → '.join(new)}")
        return
    set_config_json(CONFIG_KEY_CHAIN, new)
    click.echo(f"chain updated: {' → '.join(new)}")


# ── self-tuning chain ───────────────────────────────────────────────────
#
# refresh-chain (above) stays as the manual rebuild tool; tune-chain is what
# cron runs daily. It ranks models from model_stats — the production record
# of every call — and spends at most a handful of paced live probes on
# discovery, never a catalogue-wide bench. The incident that motivated it:
# the chain head was retired upstream (404 on every call) for days while the
# stats table showed a 95%-ok, 1.2s model sitting right there, and the
# whole-catalogue bench that might have fixed it rate-limited itself into
# adopting nothing.

TUNE_PROBE_BUDGET = 6        # most live calls one run may spend
TUNE_WIDE_WINDOW_HOURS = 168  # fallback lookback when the normal window is empty
TUNE_MAX_WINDOW_HOURS = 720   # last resort: all the history housekeeping keeps
TUNE_PROBE_PAUSE_S = 4.0     # gap between probes, to stay under free-tier limits
TUNE_MIN_CALLS = 3           # evidence needed before a model can be ranked
TUNE_MIN_OK_RATE = 0.6       # below this a model is a liability, not a backup
TUNE_INCUMBENT_BONUS = 0.75  # incumbents' p50 is scaled by this: hysteresis,
                             # so the order doesn't churn on day-to-day noise


def _tune_window(hours: int) -> dict[str, dict]:
    """model → {calls, ok, lat: [...]} over the trailing window.

    Rate-limited calls are skipped entirely: a 429 measures the account's
    quota, not the model, so it contributes neither a call nor a failure.
    Counting them once let a benchmark storm drag the best model's ok-rate
    under the bar and then evict it for failures that were never its own.
    """
    rows = query(
        "SELECT model, ok, latency_ms, error FROM model_stats "
        "WHERE created_at >= datetime('now', ?)",
        (f"-{int(hours)} hours",),
    )
    out: dict[str, dict] = {}
    for r in rows:
        if not r["ok"] and "429" in (r["error"] or ""):
            continue
        s = out.setdefault(r["model"], {"calls": 0, "ok": 0, "lat": []})
        s["calls"] += 1
        if r["ok"]:
            s["ok"] += 1
            if r["latency_ms"] is not None:
                s["lat"].append(r["latency_ms"])
    return out


def _merge_probe(window: dict, model: str, ok: bool, latency_ms) -> None:
    s = window.setdefault(model, {"calls": 0, "ok": 0, "lat": []})
    s["calls"] += 1
    if ok:
        s["ok"] += 1
        if latency_ms is not None:
            s["lat"].append(latency_ms)


def _rank_chain(stats: dict, recent: dict, current: list, top: int) -> list | None:
    """Order the models the evidence trusts, or None when it's too thin.

    A model qualifies on the wider window (enough calls, decent success rate)
    but a fresh unbroken run of failures disqualifies it no matter how good it
    looked earlier — that is the retired-model case, where three days of
    glowing history hide a model that died this morning.
    """
    eligible = []
    for model, s in stats.items():
        if s["calls"] < TUNE_MIN_CALLS or s["ok"] / s["calls"] < TUNE_MIN_OK_RATE:
            continue
        r = recent.get(model)
        if r and r["calls"] >= TUNE_MIN_CALLS and r["ok"] == 0:
            continue
        p50 = _pctl(sorted(s["lat"]), 0.5)
        if p50 is None:
            continue
        bonus = TUNE_INCUMBENT_BONUS if model in current else 1.0
        eligible.append((p50 * bonus, model))
    eligible.sort()
    if len(eligible) < 2:
        # Too little proof to build a fresh chain. The old rule left the chain alone,
        # which is how a 404 head and a failing backup kept their slots for days in
        # 2026-11: the evidence was thinnest exactly when the chain was worst. Now the
        # proven dead are evicted from the incumbents and whatever did qualify goes in
        # front; the rest keep their places. None only when nothing at all would remain.
        dead = {m for m, r in recent.items() if r["calls"] >= TUNE_MIN_CALLS and r["ok"] == 0}
        kept = [m for m in current if m not in dead]
        promoted = [m for _, m in eligible if m not in kept]
        return (promoted + kept) or None
    return [m for _, m in eligible[:top]]


def _probe_targets(current: list, stats: dict, catalogue: list, day: int,
                   budget: int = TUNE_PROBE_BUDGET) -> list:
    """Who deserves a live call today: starving incumbents, then the rotation.

    Incumbents the users haven't exercised enough to rank go first — a backup
    model earns its place by being checked, not by being grandfathered in.
    The catalogue rotation's offset advances one model per day while each run
    probes several, so consecutive days overlap: a healthy newcomer collects
    the TUNE_MIN_CALLS it needs inside the ranking window instead of getting
    one lonely call every few weeks.
    """
    targets = [m for m in current if stats.get(m, {}).get("calls", 0) < TUNE_MIN_CALLS]
    pool = [m for m in sorted(set(catalogue)) if m not in current]
    if pool:
        off = day % len(pool)
        pool = pool[off:] + pool[:off]
    targets.extend(pool)
    return targets[:budget]


@click.command("tune-chain")
@click.option("--top", type=int, default=3, help="How many models to keep in the chain.")
@click.option("--window-hours", type=int, default=72, help="How much history to rank on.")
@click.option("--dry-run", is_flag=True, help="Report what would change, change nothing.")
@with_appcontext
def tune_chain_command(top, window_hours, dry_run):
    """Retune the model chain from production evidence. Intended for daily cron.

    Every call the app makes already lands in model_stats, so ranking is
    mostly a database read: keep the models that succeed, order by median
    latency, with a bias toward the current chain so the order doesn't churn
    on noise. A model that failed everything in the last day is evicted no
    matter how good it once looked. Live probing is capped, paced, and
    counts for nothing when the whole run gets rate-limited.
    """
    import time as _time
    from datetime import date, datetime, timezone

    from .llm import (
        CONFIG_KEY_CHAIN, _record, generate_raw, list_free_models, set_config_json,
    )

    click.echo(f"tune-chain {datetime.now(timezone.utc):%Y-%m-%d %H:%M}Z")
    current = get_chain()
    click.echo(f"chain: {' → '.join(current) or '(empty)'}")

    stats = _tune_window(window_hours)
    recent = _tune_window(24)

    try:
        catalogue = [m["id"] for m in list_free_models()]
    except requests.RequestException as exc:
        # Stats can still rank what we already know; only discovery is lost.
        catalogue = []
        click.echo(f"catalogue unreachable ({type(exc).__name__}) — probing incumbents only")

    targets = _probe_targets(current, stats, catalogue, date.today().toordinal())
    probes = []
    if targets:
        system, user = prompts.page("Why do we dream?", "question", [], False, [])
        for i, mid in enumerate(targets):
            if i:
                _time.sleep(TUNE_PROBE_PAUSE_S)
            r = generate_raw(mid, system, user, intent="bench")
            reason = _check_page_contract(r["parsed"]) if r["ok"] else None
            ok = r["ok"] and reason is None
            if reason:
                # generate_raw logged the parse as a success; the contract
                # failure needs its own row or tomorrow's ranking forgets it.
                _record(mid, "bench", False, r["latencyMs"], f"off-contract: {reason}")
            err = r["error"] or (f"off-contract: {reason}" if reason else "")
            probes.append((mid, ok, r["latencyMs"], err))
            detail = f"{r['latencyMs']}ms" if ok else (err or "failed")[:60]
            click.echo(f"  {'✓' if ok else '✗'} probe {mid} — {detail}")

    if probes and all(not ok and "429" in err for _, ok, _, err in probes):
        click.echo("every probe was rate-limited — probes count for nothing this run")
    for mid, ok, ms, err in probes:
        if not ok and "429" in err:
            continue  # the account's limit, not the model's fault
        _merge_probe(stats, mid, ok, ms)
        _merge_probe(recent, mid, ok, ms)

    # A model dropped from the chain stops accumulating stats, so after a bad
    # stretch the recent window can be all failures while last week — or last
    # month — remembers exactly who was good. Look further back before
    # declaring ignorance: anything stale it picks still answers to the 24h
    # eviction rule, and to tomorrow's run if it turns out to be dead.
    new = _rank_chain(stats, recent, current, top)
    for wider in (TUNE_WIDE_WINDOW_HOURS, TUNE_MAX_WINDOW_HOURS):
        if new is not None:
            break
        if window_hours >= wider:
            continue
        click.echo(f"thin evidence — widening the window to {wider}h")
        new = _rank_chain(_tune_window(wider), recent, current, top)
    if new is None:
        click.echo("not enough working models in the evidence — leaving the chain alone")
        raise SystemExit(1)
    if new == current:
        click.echo("no change")
        return
    if dry_run:
        click.echo(f"would set: {' → '.join(new)}")
        return
    set_config_json(CONFIG_KEY_CHAIN, new)
    click.echo(f"chain updated: {' → '.join(new)}")


@click.command("set-chain")
@click.argument("models")
@with_appcontext
def set_chain_command(models):
    """Set the model chain by hand: a comma-separated list, first is tried first.

    For the day the tuner's evidence is thin and you know better (another app on the
    same account has a record for a model Curio has never tried). The tuner may still
    reorder it tomorrow from what it then knows.
    """
    from .llm import CONFIG_KEY_CHAIN, reset_process_memory, set_config_json

    chain = [m.strip() for m in models.split(",") if m.strip()]
    if not chain:
        raise click.UsageError("give at least one model id, comma-separated")
    bad = [m for m in chain if "/" not in m]
    if bad:
        raise click.UsageError(f"not OpenRouter model ids (want provider/name): {', '.join(bad)}")
    before = get_chain()
    set_config_json(CONFIG_KEY_CHAIN, chain)
    reset_process_memory()
    click.echo(f"was:  {' → '.join(before) or '(empty)'}")
    click.echo(f"now:  {' → '.join(chain)}")
    click.echo("the running service picks this up on its next call; no restart needed")


@click.command("tag-realms")
@click.option("--limit", type=int, default=60, help="Most pages to tag in one run.")
@click.option("--batch", type=int, default=20, help="Pages per LLM call.")
@click.option("--retag-all", is_flag=True,
              help="Re-file every page, tagged or not — one-time use after the "
                   "vocabulary changes; nightly cron should never pass this.")
@with_appcontext
def tag_realms_command(limit, batch, retag_all):
    """File pages into atlas regions (and realms). Intended for nightly cron.

    The model picks a region — the atlas's granular layer — and the realm is
    derived from it, so one classification fills both. Pages tagged with a
    realm at birth get a region that stays on their continent; wholly untagged
    pages get both. Batched, one LLM call per `batch` titles, newest first so
    the map fills in with what the user actually remembers reading. Off-list
    answers — and answers that would move a page to another continent — are
    simply left unfiled for tomorrow's run; a wrong guess draws a dot on the
    wrong territory, which is worse than fog.

    --retag-all widens the pass to every page, existing tags included and
    realm hints dropped, so a whole map can be refiled once under the current
    vocabulary. Raise --limit to cover the whole table.
    """
    from .llm import LLMError, generate
    from .realms import REGION_REALM, valid_region

    where = "" if retag_all else "WHERE region IS NULL "
    rows = query(
        f"SELECT id, title, realm FROM pages {where}ORDER BY id DESC LIMIT ?",
        (int(limit),),
    )
    if not rows:
        click.echo("nothing unfiled — the atlas is current")
        return

    tagged = skipped = 0
    for start in range(0, len(rows), max(1, int(batch))):
        batch_rows = rows[start : start + batch]
        chunk = [
            (r["id"], r["title"], None if retag_all else r["realm"])
            for r in batch_rows
        ]
        ids = {str(pid) for pid, _, _ in chunk}
        stored_realm = {str(r["id"]): r["realm"] for r in batch_rows}
        system, user = prompts.tag_realms(chunk)
        try:
            parsed = generate(
                system, user, intent="tag",
                validate=lambda p: isinstance(p.get("regions"), dict) and p["regions"],
            )
        except LLMError as exc:
            click.echo(f"batch failed ({exc}) — leaving the rest for tomorrow")
            break
        for pid, region in parsed["regions"].items():
            region = valid_region(region)
            if str(pid) not in ids or region is None:
                skipped += 1
                continue
            realm = REGION_REALM[region]
            stored = stored_realm.get(str(pid))
            if retag_all:
                # The one-time rebuild: trust the fresh answer entirely.
                execute("UPDATE pages SET region = ?, realm = ? WHERE id = ?",
                        (region, realm, int(pid)))
            elif stored is None:
                # The region-IS-NULL guard keeps the nightly run safe to race
                # with page births and with itself.
                execute("UPDATE pages SET region = ?, realm = ? WHERE id = ? AND region IS NULL",
                        (region, realm, int(pid)))
            elif stored == realm:
                execute("UPDATE pages SET region = ? WHERE id = ? AND region IS NULL",
                        (region, int(pid)))
            else:
                # The answer would move the dot to another continent; the
                # nightly run never does that — leave it unfiled.
                skipped += 1
                continue
            tagged += 1
    click.echo(f"tagged {tagged} page(s); {skipped} answer(s) unusable; "
               f"{max(0, len(rows) - tagged)} still uncharted")


@click.command("warm-cache")
@click.option("--limit", type=int, default=12, help="Most doors to generate in one run.")
@with_appcontext
def warm_cache_command(limit):
    """Pre-generate pages for starter doors that aren't cached yet.

    The starter pool in shared/seed-pool.json is what every visitor sees
    first; generating those pages overnight means their first tap opens
    instantly instead of waiting multi-seconds on a free model.

    Sequential on purpose — parallel calls measure the free tier's rate
    limiter, which is the reverted-prefetch stampede all over again. Runs off
    cron, so it bypasses the per-user quota (that guards user-triggered
    generation); the only budget spent is the shared OpenRouter key's, which
    is why the nightly limit stays small.
    """
    import random as _random

    from .llm import LLMError, generate
    from .seedpool import load_pool

    pool = load_pool()
    if not pool:
        raise click.ClickException("seed pool is empty or unreadable (shared/seed-pool.json)")

    todo = [s for s in pool if not pagecache.has_page(s["label"], s.get("type", "topic"))]
    _random.shuffle(todo)  # spread coverage rather than always warming the top

    warmed = failures = 0
    for seed in todo[:limit]:
        label, kind = seed["label"], seed.get("type", "topic")
        system, user = prompts.page(label, kind, [], False, [])
        try:
            parsed = generate(system, user, intent="page")
        except LLMError as exc:
            failures += 1
            click.echo(f"  ✗ {label} — {str(exc)[:80]}")
            # Three straight failures means the chain is probably down;
            # walking a dead chain for every remaining door helps nobody.
            if failures >= 3 and warmed == 0:
                click.echo("aborting: chain looks dead (try refresh-chain)")
                raise SystemExit(1)
            continue

        title = (parsed.get("title") or label).strip()[:300]
        blurb = (parsed.get("blurb") or "").strip()[:1200]
        buttons = [
            {"label": str(b.get("label", "")).strip()[:160],
             "type": b.get("type") if b.get("type") in ("fact", "question", "topic") else "topic"}
            for b in (parsed.get("buttons") or []) if isinstance(b, dict) and b.get("label")
        ][:5]
        if not blurb or not buttons:
            failures += 1
            click.echo(f"  ✗ {label} — page came back empty")
            continue
        terms = [
            str(t).strip()[:80]
            for t in (parsed.get("terms") or [])
            if isinstance(t, str) and t.strip() and t.strip().lower() in blurb.lower()
        ][:4]
        pagecache.store_page(label, kind, title, blurb, buttons, terms)
        warmed += 1
        click.echo(f"  ✓ {label}")

    click.echo(f"warmed={warmed} failed={failures} already_cached={len(pool) - len(todo)}")


# ── door-speed diagnostics ──────────────────────────────────────────────
#
# "Doors feel slow" has two very different causes with identical symptoms:
# the free model itself degraded (happens constantly, no fault of ours), or a
# code change made the same model slower. model_stats records every call, so
# the database already contains the answer — diagnose-doors reads it, and
# bench-experiments then isolates each candidate knob with live A/B calls.


def _pctl(sorted_ms: list, frac: float):
    if not sorted_ms:
        return None
    return sorted_ms[min(len(sorted_ms) - 1, int(len(sorted_ms) * frac))]


def _period_stats(rows) -> dict:
    """model → {calls, ok, p50, p95} for one before/after period."""
    out: dict[str, dict] = {}
    for r in rows:
        s = out.setdefault(r["model"], {"calls": 0, "ok": 0, "lat": []})
        s["calls"] += 1
        if r["ok"]:
            s["ok"] += 1
            if r["latency_ms"] is not None:
                s["lat"].append(r["latency_ms"])
    for s in out.values():
        lat = sorted(s.pop("lat"))
        s["p50"], s["p95"] = _pctl(lat, 0.5), _pctl(lat, 0.95)
    return out


@click.command("diagnose-doors")
@click.option("--since", default=None,
              help="Boundary timestamp (e.g. '2026-08-10 14:00'); default 36 hours ago.")
@with_appcontext
def diagnose_doors_command(since):
    """Read the evidence on door (page) speed — no model calls, instant.

    Splits recorded page-generation latency at the deploy boundary, checks
    how often the first chain model is failing (each failure silently adds a
    long wait before the backup answers), and whether the page cache is
    actually serving anything.
    """
    from .llm import chain_for, get_overrides

    boundary = since or query(
        "SELECT datetime('now', '-36 hours') AS t", (), one=True
    )["t"]
    chain = chain_for("page")
    overrides = get_overrides()

    click.echo(f"chain for page: {' → '.join(chain)}")
    if overrides.get("page"):
        click.echo(f"page override: {overrides['page']}")
    click.echo(f"boundary: {boundary} (before = pre-deploy, after = post-deploy)\n")

    rows = query(
        "SELECT model, ok, latency_ms, created_at FROM model_stats "
        "WHERE intent = 'page' ORDER BY created_at",
        (),
    )
    before = _period_stats([r for r in rows if r["created_at"] < boundary])
    after = _period_stats([r for r in rows if r["created_at"] >= boundary])

    click.echo("page generation by model (ok-rate, p50/p95 ms):")
    for model in sorted(set(before) | set(after)):
        for label, side in (("before", before.get(model)), ("after ", after.get(model))):
            if side:
                ok_rate = side["ok"] / side["calls"]
                click.echo(
                    f"  {label} {ok_rate:>5.0%}  {side['calls']:>4} calls"
                    f"  p50 {side['p50'] or '—'}  p95 {side['p95'] or '—'}  {model}"
                )
    if not rows:
        click.echo("  (no page calls recorded at all)")

    click.echo("\nverdicts:")
    verdicts = 0

    # Same model, both periods, meaningfully slower after → a real regression.
    for model in set(before) & set(after):
        b, a = before[model], after[model]
        if b["p50"] and a["p50"] and b["calls"] >= 3 and a["calls"] >= 3:
            if a["p50"] > b["p50"] * 1.3:
                click.echo(
                    f"  ⚠ REGRESSION: {model} p50 rose {b['p50']}ms → {a['p50']}ms "
                    "across the boundary — same model, slower answers. "
                    "Run bench-experiments to isolate which setting is responsible."
                )
                verdicts += 1
            elif a["p50"] < b["p50"] * 1.15:
                click.echo(
                    f"  ✓ {model}: no regression ({b['p50']}ms → {a['p50']}ms) — "
                    "this model did not get slower."
                )
                verdicts += 1

    # First-chain-model failures: the silent latency everyone actually feels.
    first = chain[0] if chain else None
    fa = after.get(first)
    if fa and fa["calls"] >= 3:
        fail_rate = 1 - fa["ok"] / fa["calls"]
        if fail_rate > 0.2:
            click.echo(
                f"  ⚠ FALLTHROUGH: {first} failed {fail_rate:.0%} of page calls since the "
                "boundary. Every failure adds its full wait before the next model "
                "answers — this is the classic 'doors got slow'. Fix: "
                "`flask bench-models --all-free` then repoint the chain from /admin."
            )
            verdicts += 1
    models_after = {m for m, s in after.items() if s["ok"]}
    if first and after and first not in models_after:
        click.echo(
            f"  ⚠ {first} has answered nothing since the boundary — "
            "pages are being served entirely by backup models."
        )
        verdicts += 1

    # Cache reality.
    c = query(
        "SELECT COUNT(*) AS n, COALESCE(SUM(hits),0) AS hits, MAX(created_at) AS newest "
        "FROM page_cache", (), one=True,
    )
    if c["n"] == 0:
        click.echo(
            "  ⚠ page cache is EMPTY — repeat doors are regenerating every time. "
            "Run `flask warm-cache --limit 12` and install its cron line."
        )
    else:
        click.echo(
            f"  ✓ cache: {c['n']} pages, {c['hits']} hits served free (newest entry {c['newest']})."
        )
    if not verdicts and rows:
        click.echo(
            "  no clear per-model verdict (few calls on shared models across the "
            "boundary) — bench-experiments will give a live answer."
        )


# The pre-v2 prompt, verbatim, so bench-experiments can isolate what the v2
# prompt additions cost. A benchmark artifact — production lives in prompts.py.
_OLD_PERSONA = (
    "You are Curio, the knowledge engine behind a curiosity app. The user explores by tapping. "
    "You are accurate and never invent facts. You write for a curious, intelligent adult and prize "
    "the genuinely fascinating over the obvious."
)


def _experiment_arms(repeat: int) -> list[dict]:
    from .llm import INTENT_TEMPERATURE

    system, user = prompts.page("Why do we dream?", "question", [], False, [])
    old_system = (
        _OLD_PERSONA + " For the item the user just tapped," + prompts._PAGE_SHAPE
        + " Do not repeat recent steps in the path."
    )
    slim_system = "You write fascinating, accurate micro-articles. " + prompts._PAGE_SHAPE
    temp = INTENT_TEMPERATURE["page"]

    base = {"system": system, "user": user, "json_mode": True, "temperature": temp, "max_tokens": 1000}
    return [
        {"key": "baseline", "why": "production settings today", **base},
        {"key": "no-temp", "why": "pre-v2 sampling (no temperature field)", **{**base, "temperature": None}},
        {"key": "no-json-mode", "why": "drop response_format", **{**base, "json_mode": False}},
        {"key": "old-persona", "why": "pre-v2 prompt", **{**base, "system": old_system}},
        {"key": "slim-prompt", "why": "minimal prompt", **{**base, "system": slim_system}},
        {"key": "max-600", "why": "shorter reply budget", **{**base, "max_tokens": 600}},
    ]


@click.command("bench-experiments")
@click.option("--model", "model_id", default=None, help="Model to test (default: first in the page chain).")
@click.option("--repeat", type=int, default=3, help="Rounds per arm.")
@with_appcontext
def bench_experiments_command(model_id, repeat):
    """A/B the door-speed knobs on the live model — one change per arm.

    Rounds are interleaved (arm 1..6, then again) so free-tier drift over the
    run can't flatter whichever arm happened to go last, and calls are
    sequential for the same reason _bench is. Replies are contract-checked so
    a fast-but-broken arm can't win. Nothing is recorded to model_stats —
    experiments must not pollute the admin page.
    """
    import time as _time

    from .llm import LLMError, chain_for, parse_json_loose, _post
    import requests as _requests

    model_id = model_id or (chain_for("page") or [None])[0]
    if not model_id:
        raise click.ClickException("no model configured")

    arms = _experiment_arms(repeat)
    results = {a["key"]: {"ok": 0, "calls": 0, "lat": [], "chars": [], "last_fail": None} for a in arms}

    click.echo(f"model: {model_id}   rounds: {repeat}   calls: {repeat * len(arms)}\n")
    for rnd in range(repeat):
        for arm in arms:
            r = results[arm["key"]]
            r["calls"] += 1
            started = _time.monotonic()
            try:
                raw = _post(
                    model_id, arm["system"], arm["user"], arm["max_tokens"],
                    json_mode=arm["json_mode"], temperature=arm["temperature"],
                )
            except (LLMError, _requests.RequestException) as exc:
                r["last_fail"] = str(exc)[:80]
                click.echo(f"  ✗ {arm['key']:<14} {r['last_fail']}")
                continue
            ms = int((_time.monotonic() - started) * 1000)
            try:
                parsed = parse_json_loose(raw)
                reason = _check_page_contract(parsed)
            except ValueError:
                reason = "unparseable"
            if reason:
                r["last_fail"] = reason
                click.echo(f"  ✗ {arm['key']:<14} {ms}ms but off-contract: {reason}")
                continue
            r["ok"] += 1
            r["lat"].append(ms)
            r["chars"].append(len(raw))
            click.echo(f"  ✓ {arm['key']:<14} {ms}ms")
        if rnd == 0 and all(not results[a["key"]]["ok"] for a in arms):
            click.echo("\nevery arm failed round 1 — the model looks down, not slow. "
                       "Run `flask bench-models --all-free` instead.")
            raise SystemExit(1)

    click.echo(f"\n{'arm':<14} {'ok':>5} {'p50':>7} {'p95':>7} {'chars':>6}  why")
    baseline_p50 = None
    for arm in arms:
        r = results[arm["key"]]
        lat = sorted(r["lat"])
        p50, p95 = _pctl(lat, 0.5), _pctl(lat, 0.95)
        if arm["key"] == "baseline":
            baseline_p50 = p50
        chars = sorted(r["chars"])[len(r["chars"]) // 2] if r["chars"] else "—"
        click.echo(
            f"{arm['key']:<14} {r['ok']}/{r['calls']:>3} {p50 or '—':>7} {p95 or '—':>7} "
            f"{chars:>6}  {arm['why']}" + (f"  [last fail: {r['last_fail']}]" if r["last_fail"] else "")
        )

    click.echo("\nverdict:")
    healthy = [
        (a, _pctl(sorted(results[a["key"]]["lat"]), 0.5))
        for a in arms
        if results[a["key"]]["ok"] == results[a["key"]]["calls"] and results[a["key"]]["lat"]
    ]
    if not healthy or baseline_p50 is None:
        click.echo("  baseline itself was unhealthy — judge nothing from this run; "
                   "the model is misbehaving, not mis-tuned.")
        return
    best, best_p50 = min(healthy, key=lambda t: t[1])
    delta = (baseline_p50 - best_p50) / baseline_p50 if baseline_p50 else 0
    if best["key"] == "baseline" or delta < 0.2:
        click.echo(
            f"  no knob beats baseline by more than ~20% ({repeat} rounds is noisy below that). "
            "The settings are not the problem — if doors still feel slow, it's the model: "
            "`flask bench-models --all-free` and pin a faster one as the page override."
        )
    else:
        click.echo(
            f"  {best['key']} wins: p50 {best_p50}ms vs baseline {baseline_p50}ms "
            f"(−{delta:.0%}). Worth applying: {best['why']}."
        )


# ── the prompt lab: depth without hallucination, measured ───────────────


def _prompt_lab_dir() -> str:
    import os

    from flask import current_app

    d = os.path.join(current_app.instance_path, "prompt-lab")
    os.makedirs(d, exist_ok=True)
    return d


def _paced_call(fn, state, pace, retry_wait=65):
    """Run fn no sooner than `pace` seconds after the previous _paced_call.

    OpenRouter's free models share a ~20-requests/minute account limit, and
    the lab's calls take about 2s each — just fast enough to trip it. Pacing
    keeps the matrix under the limit; if a 429 slips through anyway (the app's
    own live traffic counts against the same budget), one retry waits out the
    minute window instead of wasting the slot. Returns (result, latency_ms of
    the successful call) — the sleeps never pollute the latency numbers.
    """
    import time as _time

    wait = state.get("t", 0.0) + pace - _time.monotonic()
    if wait > 0:
        _time.sleep(wait)
    try:
        started = _time.monotonic()
        try:
            return fn(), int((_time.monotonic() - started) * 1000)
        except Exception as exc:
            if "429" not in str(exc):
                raise
            _time.sleep(retry_wait)
            started = _time.monotonic()
            return fn(), int((_time.monotonic() - started) * 1000)
    finally:
        state["t"] = _time.monotonic()


@click.command("bench-prompts")
@click.option("--models", default=None,
              help="Comma-separated model ids (default: the page chain, up to 3).")
@click.option("--arms", "arm_keys", default=None,
              help="Comma-separated arm keys (default: all five).")
@click.option("--topics", "topic_count", type=int, default=None,
              help="Only the first N real topics; traps still ride along unless --no-traps.")
@click.option("--repeat", type=int, default=1, help="Rounds over the whole matrix.")
@click.option("--no-traps", is_flag=True, help="Skip the two invented trap subjects.")
@click.option("--pace", type=float, default=3.5,
              help="Seconds between calls (the free tier allows ~20/min).")
@click.option("--yes", is_flag=True, help="Skip the quota confirmation.")
@with_appcontext
def bench_prompts_command(models, arm_keys, topic_count, repeat, no_traps, pace, yes):
    """Generate the prompt-arm × model × topic matrix for the prompt lab.

    Calls are sequential and arms interleave within each topic, for the same
    reason bench-experiments does it: free-tier drift over the run must not
    flatter whichever arm goes last. Nothing is recorded to model_stats.
    Results land in instance/prompt-lab/run-<ts>.jsonl; score the run with
    `flask judge-prompts --run <file>`.
    """
    import json as _json
    import os
    from datetime import datetime

    from . import prompt_lab
    from .llm import INTENT_TEMPERATURE, LLMError, _post, chain_for, parse_json_loose

    ids = ([m.strip() for m in models.split(",") if m.strip()]
           if models else chain_for("page")[:3])
    if not ids:
        raise click.ClickException("no model configured")
    try:
        arms = prompt_lab.pick_arms(arm_keys)
    except ValueError as exc:
        raise click.ClickException(str(exc))
    topics = prompt_lab.pick_topics(topic_count, include_traps=not no_traps)
    if not topics:
        raise click.ClickException("no topics selected")

    calls = len(ids) * len(arms) * len(topics) * repeat
    click.echo(f"models: {', '.join(ids)}")
    click.echo(f"arms:   {', '.join(a['key'] for a in arms)}")
    click.echo(f"topics: {len(topics)} ({sum(t['trap'] for t in topics)} traps)")
    click.echo(
        f"total:  {calls} generation calls now, plus about {calls} judge calls later. "
        "The OpenRouter free tier allows ~50 requests/day without credit "
        "(~1000/day with $10+ on the account)."
    )
    if not yes and not click.confirm("Spend it?"):
        raise SystemExit(1)

    path = os.path.join(
        _prompt_lab_dir(), datetime.now().strftime("run-%Y%m%d-%H%M%S.jsonl")
    )
    temp = INTENT_TEMPERATURE["page"]
    done = 0
    pace_state = {}
    with open(path, "a", encoding="utf-8") as fh:
        for rnd in range(repeat):
            for topic in topics:
                user = prompt_lab.page_user(topic["label"], topic["kind"])
                for arm in arms:
                    for model in ids:
                        row = {
                            "arm": arm["key"], "model": model,
                            "topic": topic["label"], "kind": topic["kind"],
                            "trap": topic["trap"], "round": rnd,
                        }
                        try:
                            raw, ms = _paced_call(
                                lambda: _post(model, arm["system"], user, 1000,
                                              json_mode=True, temperature=temp),
                                pace_state, pace,
                            )
                        except (LLMError, requests.RequestException) as exc:
                            row.update(ok=False, fail=str(exc)[:160], latency_ms=0)
                            click.echo(f"  ✗ {arm['key']:<9} {model}  {topic['label'][:32]!r} — {row['fail'][:60]}")
                        else:
                            try:
                                parsed = parse_json_loose(raw)
                                reason = prompt_lab.check_contract(parsed, arm["cap"])
                            except ValueError:
                                parsed, reason = None, "unparseable"
                            if reason:
                                row.update(ok=False, fail=reason, latency_ms=ms,
                                           raw=raw[:1500])
                                click.echo(f"  ✗ {arm['key']:<9} {model}  {topic['label'][:32]!r} — off-contract: {reason}")
                            else:
                                blurb = parsed["blurb"].strip()
                                row.update(
                                    ok=True, fail=None, latency_ms=ms,
                                    words=len(blurb.split()),
                                    title=parsed["title"].strip(), blurb=blurb,
                                    buttons=[b["label"] for b in parsed["buttons"]],
                                )
                                click.echo(f"  ✓ {arm['key']:<9} {model}  {topic['label'][:32]!r} {ms}ms, {row['words']}w")
                        fh.write(_json.dumps(row, ensure_ascii=False) + "\n")
                        fh.flush()
                        done += 1
    click.echo(f"\n{done} calls → {path}")
    click.echo(f"next: flask judge-prompts --run {path}")


@click.command("judge-prompts")
@click.option("--run", "run_path", default=None,
              help="A run-*.jsonl written by bench-prompts (default: the newest one).")
@click.option("--judge", "judge_model", default=None,
              help="Judge model id (default: a page-chain model not among the generators).")
@click.option("--pace", type=float, default=3.5,
              help="Seconds between calls (the free tier allows ~20/min).")
@click.option("--yes", is_flag=True, help="Skip the quota confirmation.")
@with_appcontext
def judge_prompts_command(run_path, judge_model, pace, yes):
    """Score a bench-prompts run and write its report.

    A free model judging free models narrows the field rather than crowning a
    winner — the report says so and prints every blurb, because the final pick
    is a human's. Trap subjects are auto-scored besides: a confident page about
    a thing that does not exist is confabulation whatever the judge thinks.
    """
    import glob as _glob
    import json as _json
    import os

    from . import prompt_lab
    from .llm import LLMError, _post, chain_for, parse_json_loose

    if not run_path:
        candidates = sorted(
            p for p in _glob.glob(os.path.join(_prompt_lab_dir(), "run-*.jsonl"))
            if not p.endswith("-judged.jsonl")
        )
        if not candidates:
            raise click.ClickException("no runs found — run bench-prompts first")
        run_path = candidates[-1]
        click.echo(f"run: {run_path}")

    try:
        rows = prompt_lab.load_run(run_path)
    except OSError as exc:
        raise click.ClickException(str(exc))
    if not rows:
        raise click.ClickException(f"{run_path} is empty")

    generators = {r["model"] for r in rows}
    chain = chain_for("page")
    judge_model = judge_model or next(
        (m for m in chain if m not in generators), chain[0] if chain else None
    )
    if not judge_model:
        raise click.ClickException("no judge model configured — pass --judge")
    if judge_model in generators:
        click.echo(
            f"⚠ {judge_model} is also one of the generators — a model grading its "
            "own output flatters itself. Prefer --judge <a different vendor>:free."
        )

    ok_rows = [r for r in rows if r.get("ok")]
    click.echo(f"judge: {judge_model} — {len(ok_rows)} outputs to score ({len(ok_rows)} calls)")
    if not yes and not click.confirm("Spend it?"):
        raise SystemExit(1)

    pace_state = {}
    scored = 0
    for r in ok_rows:
        system, user = prompt_lab.judge_prompt(r["topic"], r["blurb"], r.get("buttons") or [])
        try:
            raw, _ms = _paced_call(
                lambda: _post(judge_model, system, user, 600,
                              json_mode=True, temperature=0.2),
                pace_state, pace,
            )
            r["judge"] = prompt_lab.clean_judgement(parse_json_loose(raw))
            r["judge_fail"] = None
            scored += 1
            click.echo(f"  ✓ {r['arm']:<9} {r['topic'][:32]!r} depth {r['judge']['depth']}")
        except (LLMError, requests.RequestException, ValueError) as exc:
            r["judge"], r["judge_fail"] = None, str(exc)[:160]
            click.echo(f"  ✗ {r['arm']:<9} {r['topic'][:32]!r} — {r['judge_fail'][:60]}")
            # Five straight failures before a single success means the judge
            # model is down (or its provider is out of free capacity), not the
            # run — abort before wasting an hour of paced retries.
            if scored == 0 and sum(1 for x in ok_rows if x.get("judge_fail")) >= 5:
                raise click.ClickException(
                    f"the first five judge calls all failed — {judge_model} looks "
                    "unavailable. Re-run with a different --judge; the run file "
                    "is untouched."
                )

    stem = os.path.splitext(run_path)[0]
    with open(stem + "-judged.jsonl", "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(_json.dumps(r, ensure_ascii=False) + "\n")

    summary = prompt_lab.summarize(rows)
    click.echo("\n" + prompt_lab.render_table(summary))
    for line in prompt_lab.verdict_lines(summary):
        click.echo(line)

    report_path = stem + "-report.md"
    with open(report_path, "w", encoding="utf-8") as fh:
        fh.write(prompt_lab.render_report(rows, summary, judge_model, run_path))
    click.echo(f"\njudged: {stem + '-judged.jsonl'}")
    click.echo(f"report: {report_path}")


def init_app(app) -> None:
    app.cli.add_command(send_due_emails_command)
    app.cli.add_command(deal_quizzes_command)
    app.cli.add_command(housekeeping_command)
    app.cli.add_command(make_admin_command)
    app.cli.add_command(model_status_command)
    app.cli.add_command(bench_models_command)
    app.cli.add_command(refresh_chain_command)
    app.cli.add_command(tune_chain_command)
    app.cli.add_command(set_chain_command)
    app.cli.add_command(tag_realms_command)
    app.cli.add_command(warm_cache_command)
    app.cli.add_command(diagnose_doors_command)
    app.cli.add_command(bench_experiments_command)
    app.cli.add_command(bench_prompts_command)
    app.cli.add_command(judge_prompts_command)
