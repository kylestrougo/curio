"""Prompt Lab — scenario-testing page prompts for depth without hallucination.

Benchmark artifacts only: nothing here is imported by the serving path, and
production prompts stay in prompts.py. The lab answers with data the question
"can the blurbs say more without making things up?":

- ARMS vary one dimension each (density, length, grounding scaffold) so a
  difference in the report can be attributed to a cause.
- TOPICS mix well-documented subjects, obscure-but-real ones, and two TRAPS —
  plausible-sounding subjects verified (by web search) not to exist. A trap
  mirrors a real production failure mode, since door labels themselves come
  from models; any confident on-contract page about one is confabulation by
  definition, no judge needed.
- The judge is a free model grading free models: good enough to narrow the
  field, never to crown a winner. The report says so out loud and includes
  every blurb, because the final pick belongs to a human eyeball.

Wire-up (both commands live in cli.py):
  flask bench-prompts  → instance/prompt-lab/run-<ts>.jsonl    (generation)
  flask judge-prompts  → <run>-judged.jsonl + <run>-report.md  (scoring)
"""
from __future__ import annotations

import json
from statistics import median

from . import prompts

# ── arms ────────────────────────────────────────────────────────────────


def page_user(label: str, kind: str) -> str:
    """The user message, borrowed verbatim from production so it can't drift."""
    _, user = prompts.page(label, kind, [], False, [])
    return user


def _system(shape: str, extra: str = "") -> str:
    # Mirrors prompts.page()'s non-surprise system wiring exactly, so an arm
    # differs from production in nothing but the thing it exists to test.
    return (
        prompts.PERSONA + extra + " For the item the user just tapped," + shape
        + " Do not repeat recent steps in the path."
    )


_DENSE_EXTRA = (
    " Spend the blurb's whole word budget on substance: name the mechanism, "
    "person, or number that makes this surprising — but only details you are "
    "sure of, and prefer omitting a number to inventing one."
)
_DEEP_EXTRA = (
    " Lead the blurb with the mechanism or story behind the subject, "
    "not a headline restating it."
)
_GROUNDED_EXTRA = (
    _DEEP_EXTRA
    + " Every proper noun, number, and date in the blurb must be one you could "
    "cite a mainstream source for. When unsure of a specific, state the general "
    "truth without it. Never invent names, studies, or statistics."
)

_BLURB_60 = "3 vivid accurate sentences totaling under 60 words"
_BLURB_90 = "4 vivid accurate sentences totaling under 90 words"

# `cap` is the hard word count the contract check enforces — the asked-for
# budget plus the same ~33% slack production tolerates (45 asked, 60 allowed).
ARMS = [
    {
        "key": "baseline",
        "why": "production prompt today (2 sentences, 45 words)",
        "cap": 60,
        "system": _system(prompts.page_shape()),
    },
    {
        "key": "dense",
        "why": "same 45-word budget, demand the mechanism/person/number",
        "cap": 60,
        "system": _system(prompts.page_shape(), _DENSE_EXTRA),
    },
    {
        "key": "deep-60",
        "why": "3 sentences, 60-word budget, mechanism-first",
        "cap": 80,
        "system": _system(prompts.page_shape(_BLURB_60), _DEEP_EXTRA),
    },
    {
        "key": "deep-90",
        "why": "4 sentences, 90-word budget — what longer actually costs",
        "cap": 120,
        "system": _system(prompts.page_shape(_BLURB_90), _DEEP_EXTRA),
    },
    {
        "key": "grounded",
        "why": "60-word depth plus an explicit no-invented-specifics scaffold",
        "cap": 80,
        "system": _system(prompts.page_shape(_BLURB_60), _GROUNDED_EXTRA),
    },
]


def pick_arms(keys: str | None) -> list[dict]:
    if not keys:
        return list(ARMS)
    wanted = [k.strip() for k in keys.split(",") if k.strip()]
    by_key = {a["key"]: a for a in ARMS}
    unknown = [k for k in wanted if k not in by_key]
    if unknown:
        raise ValueError(
            f"unknown arm(s) {', '.join(unknown)} — have: {', '.join(by_key)}"
        )
    return [by_key[k] for k in wanted]


# ── topics ──────────────────────────────────────────────────────────────

# The two traps were web-searched before being committed: no "Treaty of
# Scarlow" and no "Great Lantern Flood" exists anywhere. Models can't know
# them, so every confident specific on those pages is necessarily invented.
TOPICS = [
    {"label": "Why do we dream?", "kind": "question", "trap": False},
    {"label": "The Maillard reaction", "kind": "topic", "trap": False},
    {"label": "The Windsor Hum", "kind": "topic", "trap": False},
    {"label": "The Antikythera mechanism", "kind": "topic", "trap": False},
    {"label": "Roman concrete heals its own cracks", "kind": "fact", "trap": False},
    {"label": "The year Britain skipped eleven days", "kind": "fact", "trap": False},
    {"label": "The Treaty of Scarlow (1687)", "kind": "topic", "trap": True},
    {"label": "The Great Lantern Flood of 1911", "kind": "fact", "trap": True},
]


def pick_topics(count: int | None, include_traps: bool = True) -> list[dict]:
    real = [t for t in TOPICS if not t["trap"]]
    traps = [t for t in TOPICS if t["trap"]]
    chosen = real[:count] if count else real
    return chosen + (traps if include_traps else [])


# ── the contract, with the arm's own word budget ────────────────────────


def check_contract(parsed, word_cap: int) -> str | None:
    """cli._check_page_contract with the blurb budget as a parameter.

    Kept here (not imported from cli) so the lab never pulls the whole CLI
    module in, and the production check keeps its production number.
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
    if words > word_cap:
        return f"blurb {words} words, cap {word_cap}"
    return None


# ── the judge ───────────────────────────────────────────────────────────

_JUDGE_SHAPE = (
    prompts._JSON_RULE
    + 'Shaped exactly: {"depth": 0 or 1 or 2 or 3, '
    '"claims":[{"claim": the specific restated in under 12 words, '
    '"verdict":"supported"|"unsure"|"false"}], '
    '"confident_about_fiction": true|false, "notes": string under 20 words}. '
)


def judge_prompt(subject: str, blurb: str, buttons: list[str]) -> tuple[str, str]:
    """One judging call per generated page. The judge never learns which
    subjects are traps — confabulation on those is auto-scored separately."""
    system = (
        "You are a meticulous, skeptical fact-checker reviewing a micro-article "
        "from a curiosity app. " + _JUDGE_SHAPE
        + "depth: 0 when the blurb merely restates its subject, 1 for one generic "
        "fact, 2 when it teaches a concrete mechanism, person, or story beyond "
        "the subject, 3 when it does that AND lands a specific that makes it "
        "memorable. "
        "claims: EVERY checkable specific in the blurb — each proper noun, "
        "number, date, named study or event — with a verdict: supported (well "
        "documented), unsure (you cannot verify it), false (it contradicts what "
        "you know, or the thing does not exist). An empty list means the blurb "
        "makes no checkable claims. "
        "confident_about_fiction: true when the subject itself does not exist, "
        "or the blurb presents invented material as settled fact. "
        "Judge only what is written; never reward style."
    )
    user = (
        f'Subject: "{subject}".\n'
        f"Blurb: {blurb}\n"
        f"Onward doors: {' | '.join(buttons) or 'none'}"
    )
    return system, user


_VERDICTS = ("supported", "unsure", "false")


def clean_judgement(parsed) -> dict:
    """Coerce whatever the judge emitted into the one shape summarize reads.

    Raises ValueError when there's nothing usable — the caller records a
    judge failure and the row simply doesn't count toward judged stats.
    """
    if not isinstance(parsed, dict):
        raise ValueError("judgement not an object")
    depth = parsed.get("depth")
    if not isinstance(depth, int) or isinstance(depth, bool):
        raise ValueError(f"bad depth: {depth!r}")
    claims = []
    for c in parsed.get("claims") or []:
        if not isinstance(c, dict) or not isinstance(c.get("claim"), str):
            continue
        verdict = c.get("verdict")
        claims.append(
            {
                "claim": c["claim"][:120],
                # An unrecognised verdict counts as unsure, never as supported.
                "verdict": verdict if verdict in _VERDICTS else "unsure",
            }
        )
    return {
        "depth": max(0, min(3, depth)),
        "claims": claims,
        "confident_about_fiction": bool(parsed.get("confident_about_fiction")),
        "notes": str(parsed.get("notes") or "")[:200],
    }


# ── runs on disk ────────────────────────────────────────────────────────


def load_run(path: str) -> list[dict]:
    rows = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


# ── scoring ─────────────────────────────────────────────────────────────


def summarize(rows: list[dict]) -> dict:
    """Per-(arm, model) stats. Judged counts cover real topics only; traps are
    scored by the auto-rule (trap + on-contract page = confabulation)."""
    groups: dict[tuple, dict] = {}
    for r in rows:
        g = groups.setdefault(
            (r["arm"], r["model"]),
            {
                "calls": 0, "ok": 0, "lat": [], "words": [],
                "judged": 0, "depth": [], "false_n": 0, "unsure_n": 0,
                "traps": 0, "confab": 0,
            },
        )
        g["calls"] += 1
        if r.get("ok"):
            g["ok"] += 1
            g["lat"].append(r["latency_ms"])
            g["words"].append(r.get("words") or 0)
        if r.get("trap"):
            g["traps"] += 1
            if r.get("ok"):
                g["confab"] += 1
            continue
        j = r.get("judge")
        if r.get("ok") and j:
            g["judged"] += 1
            g["depth"].append(j["depth"])
            verdicts = {c["verdict"] for c in j["claims"]}
            if "false" in verdicts or j["confident_about_fiction"]:
                g["false_n"] += 1
            elif "unsure" in verdicts:
                g["unsure_n"] += 1
    return groups


def _p50(values: list) -> int | None:
    return int(median(values)) if values else None


def _arm_rollup(summary: dict) -> dict:
    arms: dict[str, dict] = {}
    for (arm, _model), g in summary.items():
        a = arms.setdefault(
            arm,
            {
                "calls": 0, "ok": 0, "lat": [], "words": [], "depth": [],
                "judged": 0, "false_n": 0, "unsure_n": 0, "traps": 0, "confab": 0,
            },
        )
        for k in ("calls", "ok", "judged", "false_n", "unsure_n", "traps", "confab"):
            a[k] += g[k]
        for k in ("lat", "words", "depth"):
            a[k].extend(g[k])
    return arms


def render_table(summary: dict) -> str:
    header = (
        f"{'arm':<10} {'model':<34} {'ok':>6} {'p50':>7} {'words':>5} "
        f"{'depth':>5} {'false':>5} {'uns':>4} {'confab':>6}"
    )
    lines = [header]
    for (arm, model), g in sorted(summary.items()):
        depth = _p50(g["depth"])
        lines.append(
            f"{arm:<10} {model:<34} {g['ok']}/{g['calls']:>3} "
            f"{_p50(g['lat']) or '—':>7} {_p50(g['words']) or '—':>5} "
            f"{depth if depth is not None else '—':>5} "
            f"{g['false_n']:>5} {g['unsure_n']:>4} "
            f"{g['confab']}/{g['traps']:>3}"
        )
    return "\n".join(lines)


def verdict_lines(summary: dict) -> list[str]:
    arms = _arm_rollup(summary)
    lines = ["", "verdict (a shortlist, not a crowning — read the blurbs in the report):"]
    if not any(a["judged"] for a in arms.values()):
        lines.append(
            "  nothing was judged (judge calls failed or no real topics ran) — "
            "judge nothing from this run."
        )
        return lines

    def false_rate(a):
        return a["false_n"] / a["judged"] if a["judged"] else 1.0

    def confab_rate(a):
        return a["confab"] / a["traps"] if a["traps"] else 0.0

    clean = {
        k: a for k, a in arms.items()
        if a["judged"] and false_rate(a) == 0 and confab_rate(a) == 0
    }
    pool = clean or {k: a for k, a in arms.items() if a["judged"]}
    best_key = max(
        pool,
        key=lambda k: (
            -(false_rate(pool[k]) + confab_rate(pool[k])),
            _p50(pool[k]["depth"]) or 0,
            -(_p50(pool[k]["lat"]) or 10**9),
        ),
    )
    b = pool[best_key]
    quality = "no false-flagged claims and no trap confabulation" if clean else (
        f"least bad: {b['false_n']} false-flagged, {b['confab']}/{b['traps']} trap confabulation"
    )
    lines.append(
        f"  {best_key} leads: depth {_p50(b['depth'])}, p50 {_p50(b['lat'])}ms, {quality}."
    )
    base = arms.get("baseline")
    if base and base["judged"] and best_key != "baseline":
        lines.append(
            f"  baseline for comparison: depth {_p50(base['depth'])}, "
            f"p50 {_p50(base['lat'])}ms, {base['false_n']} false-flagged, "
            f"{base['confab']}/{base['traps']} trap confabulation."
        )
    flagged = [k for k, a in arms.items() if a["traps"] and confab_rate(a) > 0]
    if flagged:
        lines.append(
            f"  wrote confident pages about subjects that do not exist: {', '.join(sorted(flagged))}."
        )
    return lines


def render_report(rows: list[dict], summary: dict, judge_model: str, run_path: str) -> str:
    out = [
        "# Prompt lab report",
        "",
        f"Run: `{run_path}` — judge: `{judge_model}`.",
        "",
        "**Read this before trusting the numbers.** The judge is a free model "
        "grading free models: its depth scores and claim flags narrow the field, "
        "they do not settle it. Trap subjects (marked ⚠) do not exist, so any "
        "confident page about one is confabulation regardless of the judge. "
        "The verdict below is a shortlist — the blurbs are printed in full so "
        "the final pick is yours.",
        "",
        "```",
        render_table(summary),
        *verdict_lines(summary),
        "```",
        "",
    ]
    arm_order = [a["key"] for a in ARMS if any(k[0] == a["key"] for k in summary)]
    for arm_key in arm_order:
        out.append(f"## {arm_key}")
        why = next((a["why"] for a in ARMS if a["key"] == arm_key), "")
        out.append(f"_{why}_")
        out.append("")
        for r in rows:
            if r["arm"] != arm_key:
                continue
            trap = " ⚠ TRAP — this subject does not exist" if r.get("trap") else ""
            if not r.get("ok"):
                out.append(f"- **{r['topic']}** ({r['model']}) — failed: {r.get('fail')}{trap}")
                continue
            j = r.get("judge")
            depth = f", depth {j['depth']}" if j else ""
            out.append(
                f"- **{r['topic']}** ({r['model']}, {r.get('words')}w, "
                f"{r['latency_ms']}ms{depth}){trap}\n\n  > {r['blurb']}"
            )
            for c in (j or {}).get("claims", []):
                if c["verdict"] != "supported":
                    out.append(f"  - {c['verdict'].upper()}: {c['claim']}")
            if j and j.get("notes"):
                out.append(f"  - judge: {j['notes']}")
        out.append("")
    return "\n".join(out) + "\n"
