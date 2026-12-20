"""Every prompt Curio sends, in one file.

These moved server-side from the artifact deliberately: prompt taste is the
biggest quality dial in this product, it now has to be tuned *per model*
(free models vary wildly), and tuning it here ships without rebuilding the
frontend. The admin "test generation" button exercises exactly these.

Wording is carried over from the working prototype — it was tuned by hand and
is not to be casually rewritten.
"""

import random

from .realms import REALMS, REALM_DOMAINS, REALM_GLOSS

# For the page shape and the tagger: "universe"|"nature"|... built from the
# one vocabulary, so the prompt can never drift from what the server accepts.
_REALM_CHOICES = "|".join(f'"{r}"' for r in REALMS)

# The mascot director's menu. The model only ever *selects* a mood — the
# mascot's poses and movements are fixed assets — so the worst possible
# output is a boring choice, never a wrong fact. Validated server-side like
# realm; anything off-menu is dropped and the client falls back by realm.
MOODS = ("curious", "awed", "amused", "eerie", "puzzled", "triumphant")
_MOOD_CHOICES = "|".join(f'"{m}"' for m in MOODS)

# The movement menu: how the mascot enters the page. Same contract as the
# moods — the model only selects, the acting itself is fixed CSS, so an
# adventurous pick can look odd but never be wrong.
MOVES = ("settle", "peer", "shiver", "bounce", "nod")
_MOVE_CHOICES = "|".join(f'"{m}"' for m in MOVES)

# The ids alone are too vague to file the whole of human curiosity ("mind"?
# "society"?), so both taggers also get each realm's scope. Built from the one
# gloss dict in realms.py for the same no-drift reason as _REALM_CHOICES.
_REALM_MENU = "; ".join(f"{rid} = {gloss}" for rid, gloss in REALM_GLOSS.items())

# The region menu for the backfill: every region, grouped under its realm,
# again built from the one partition in realms.py.
_REGION_MENU = " ".join(
    f"[{rid}] " + "; ".join(REALM_DOMAINS[rid]) + "." for rid in REALMS
)

PERSONA = (
    "You are Curio, the knowledge engine behind a curiosity app. The user explores by tapping. "
    "You are accurate and never invent facts. You write for a curious, intelligent adult and prize "
    "the genuinely fascinating over the obvious. "
    # Everything else in these prompts pushes toward the vivid and obscure —
    # which is exactly where small models start confabulating. This is the
    # counterweight; keep it short and absolute.
    "Never invent names, dates, numbers, quotations, events, or technical terms. "
    "When unsure of a specific detail, use one you are certain is real."
)

# Free models have poor JSON discipline. We ask for bare JSON, send
# response_format when supported, AND parse tolerantly. Belt, braces, and a
# second pair of braces.
_JSON_RULE = "Respond with ONLY JSON, no markdown, no preamble, no code fences. "

# The type badge the user sees (Fact / Question / Path) is this field verbatim,
# so the label's phrasing has to match it: without this rule the model writes
# every label as a noun-phrase teaser and deals the types at random.
_KIND_RULE = (
    'Type each door honestly, by its phrasing: "fact" only when the label itself states a '
    "complete, true, surprising fact ('Australia is wider than the Moon'); "
    '"question" only when the label is phrased as a question ending in "?" '
    "('Why are there no green mammals?'); otherwise \"topic\" — a subject named "
    "as a noun phrase ('The woman who mapped the ocean floor'). "
    "A good hand mixes all three shapes. "
    'A label never begins by naming its own type — no "Fact:", "Question:" or "Topic:" '
    "prefix; the type field alone carries that. "
    "The quoted examples illustrate phrasing only — never produce any of them as a door. "
)


def label_key(label: str) -> str:
    """One spelling for comparing door labels: case, spacing and terminal
    punctuation never make two labels different."""
    return " ".join(str(label).replace("’", "'").lower().split()).rstrip("?.! ")


# Every label quoted as an example anywhere in these prompts. Models copy
# examples verbatim into output often enough that one turned up as a path on
# a Maillard-reaction page, so the API drops these exact labels from every
# generated hand. Quote a new example in a prompt → add it here.
EXAMPLE_LABELS = frozenset(
    label_key(l)
    for l in [
        "Australia is wider than the Moon",
        "Why are there no green mammals?",
        "The woman who mapped the ocean floor",
        "The clock that runs on melting ice",
        "Interesting facts about clocks",
        "The star that vanished without a supernova",
        "Astronomy basics",
        "The astronomy of cooking",
    ]
)

# The blurb budget production asks for. prompt_lab's benchmark arms swap in
# other ones through page_shape(); production always takes the default.
# Raised from 2 sentences / 45 words on the prompt lab's 2026-12-07 run:
# the 60-word grounded arm matched baseline's latency and accuracy flags
# while the blurbs gained an actual mechanism or story.
_BLURB_SPEC = "3 vivid accurate sentences totaling under 60 words"

# The generic half of the lab's winning arm, shared by every prompt that
# writes facts the reader will take as true: the page blurb, "tell me more",
# the ask box, and all three lenses. The judge found depth rose with no new
# false-flagged claims. The traps taught the limit of this sentence, though:
# no prompt wording stopped any model from writing a confident page about a
# subject that does not exist — that defense has to be structural (verify
# subjects against something real), not textual.
_CITEABLE = (
    " Every proper noun, number, and date you write must be one you could "
    "cite a mainstream source for. When unsure of a specific, state the "
    "general truth without it. Never invent names, studies, or statistics."
)

# The page-specific half: what the blurb leads with.
_GROUNDING = (
    " Lead the blurb with the mechanism or story behind the subject, not a "
    "headline restating it." + _CITEABLE
)

# The onward-doors brief, shared by the page's own hand (page_shape) and the
# shuffle (page_doors) so the two can never drift. The old line — every door
# "growing out of this page's own subject" — bred five sub-headings of the
# page: an ice-core page dealt "Ice drilling techniques", "What gases are
# measured", "How deep do ice cores reach", redundant with the page and with
# each other. The hand the product wants: one step deeper, the rest sideways.
_ONWARD_DOORS = (
    "The FIRST door digs deeper: the single most natural next step for a "
    "reader who wants more of this exact subject. "
    "Every OTHER door steps sideways, each leaving from a different thing "
    "the page touches — a person, a place, a rival idea, the same mechanism "
    "at work in a distant field, a consequence far from where it started — "
    "into territory the page itself does not cover. "
    "A door that could be a section heading of this page is redundant: never "
    "deal one, never deal two doors about the same thing, and never ask a "
    "question the page already answers. Someone who skipped this page should "
    "still want to tap each door on its own. "
)


def page_shape(blurb_spec: str = _BLURB_SPEC) -> str:
    """The page's JSON contract, with the blurb budget as the one variable.

    The parameter exists for prompt_lab's experiment arms, so an experimental
    page prompt can never drift from the real contract in any way except the
    one being tested.
    """
    return (
        _JSON_RULE + "Shaped exactly: "
        f'{{"title": string, "blurb": {blurb_spec}, '
        '"buttons":[{"label": short enticing text max 8 words, "type":"fact"|"question"|"topic"}], '
        '"terms":[2-4 strings], '
        # The atlas tag, picked in the same breath as the page is written — one
        # extra field, never an extra call. The server validates it; anything
        # off-list is dropped and the page waits for the nightly backfill.
        f'"realm": {_REALM_CHOICES} — the realm of knowledge this page belongs to, '
        # The mood and move ride in the same breath as the page, like realm:
        # two more fields, never an extra call. They direct the little
        # scholar mascot who presents each page.
        f'"mood": {_MOOD_CHOICES} — the feeling this subject should put on a reader\'s face. '
        'Commit to the strongest honest fit: awed for the vast, amused for the delightful, '
        'eerie for the unsettling, puzzled for the counterintuitive, triumphant for the '
        'hard-won breakthrough. "curious" is the resting face — pick it only when nothing '
        "stronger is true of the subject, "
        f'"move": {_MOVE_CHOICES} — how the page\'s little scholar mascot should enter: '
        'match the subject\'s energy (bounce for joyful, shiver for eerie, '
        'peer for mysterious, nod for solemn, settle for calm)}. '
        f"The realms are: {_REALM_MENU}. "
        "Return exactly 5 buttons — a lively mix of surprising facts, provocative open "
        "questions, and topics worth wandering into. " + _ONWARD_DOORS + _KIND_RULE
        # Terms become tap-to-wander links inside the blurb. The server drops any
        # that don't appear verbatim, so "copied character-for-character" is load-
        # bearing: a paraphrased term is an invisible link.
        + "The terms are the 2-4 names, organizations, or technical terms in the blurb most worth "
        "a page of their own, each copied character-for-character from the blurb."
    )


_PAGE_SHAPE = page_shape()


# Named domains, drawn fresh each call.
#
# The old prompt said "a very different domain (e.g. science, history, art,
# technology, everyday life)" on every single call. Two problems with that: the
# five examples became the whole world the model considered, and an identical
# prompt every time samples the same distribution every time — so the doors
# arrived varied *within* a hand and identical *across* hands. Naming specific
# and different territory per call is what actually moves the output.
_DOMAINS = [
    "astronomy and cosmology",
    "geology and deep time",
    "microbiology and the invisible",
    "animal behaviour",
    "plants and fungi",
    "human anatomy and medicine",
    "the history of medicine",
    "linguistics and writing systems",
    "pre-modern history outside Europe",
    "twentieth century history",
    "archaeology",
    "mathematics and its history",
    "materials and manufacturing",
    "civil engineering and infrastructure",
    "computing and networks",
    "cartography and navigation",
    "visual art and architecture",
    "music and acoustics",
    "economics and trade",
    "law and institutions",
    "agriculture and food",
    "textiles and clothing",
    "religion and ritual",
    "philosophy and ideas",
    "psychology and perception",
    "sport and games",
    "transport and logistics",
    "weather and climate",
    "oceans and rivers",
    "energy and power",
    "printing and publishing",
    "espionage and secrecy",
    "urban planning",
    "chemistry in everyday objects",
    "timekeeping and calendars",
    "death and burial customs",
    "childhood and play",
    "waste, ruins and what gets left behind",
    "borders and territory",
    "money, counting and record-keeping",
    "ecology and conservation",
    "exploration and expeditions",
    "myth and folklore",
    "literature and storytelling",
    "film and performance",
    "festivals and celebrations",
]

# One of these per call, to shift the register as well as the subject. Without
# it every hand comes back pitched the same way — all "surprising fact about an
# animal", regardless of which domains were named.
_ANGLES = [
    "Favour the very small and specific over the sweeping.",
    "Favour something ancient that still shapes the present.",
    "Favour a real, documented person history has largely forgotten.",
    "Favour a thing that turned out to work completely differently than assumed.",
    "Favour an ordinary object with a strange, true history.",
    "Favour a decision that could easily have gone the other way.",
    "Favour a place rather than a discovery.",
    "Favour something that was normal once and is unthinkable now.",
    "Favour a mistake, a failure, or a dead end that mattered.",
    "Favour a question nobody has settled yet.",
]

# The chestnuts. Every model reaches for these unprompted, they are on every
# listicle, and a reader who has met one before reads the whole app as generic.
_OVERUSED = (
    "octopuses having three hearts, honey never spoiling, bananas being berries, "
    "sharks being older than trees, Cleopatra and the pyramids, the Great Wall being "
    "visible from space, the human body replacing all its cells, Napoleon's height, "
    "Vikings and horned helmets, and glass being a slow-flowing liquid"
)

# One door, one interest — stated through a worked example, because the
# abstract version ("grow out of exactly one interest") made weak models
# serve the interest itself as a door, and the hybrid version meshed two
# interests into one ("maps of the deep sea") serving neither.
_ONE_INTEREST_PER_DOOR = (
    "Each door opens a surprising, specific corner of exactly one of their "
    "interests — never the interest itself restated as a label, and never "
    "two interests blended into one door. For the interest 'astronomy': "
    "'The star that vanished without a supernova' works; 'Astronomy', "
    "'Astronomy basics', and 'The astronomy of cooking' do not. "
)


def _deal(pool: list[str], count: int, rng) -> list[str]:
    """One anchor per door, dealt server-side.

    Handed a whole list in one breath, small models latch onto the first
    entry or two and the rest may as well not exist — so the server deals:
    a sample without repeats when the pool is big enough, otherwise shuffled
    rounds so every entry appears before any repeats.
    """
    if count <= len(pool):
        return rng.sample(pool, count)
    dealt: list[str] = []
    while len(dealt) < count:
        round_ = list(pool)
        rng.shuffle(round_)
        dealt.extend(round_)
    return dealt[:count]


def seeds(count: int, exclude: list[str], rng=None, domains: list[str] | None = None) -> tuple[str, str]:
    """Doors for the home screen — or, with `domains`, for one atlas realm.

    `rng` exists for the tests — pass a seeded random.Random to make the domain
    and angle draw reproducible. Production passes nothing and gets a fresh
    draw per call, which is the entire point of this function.

    `domains` narrows the draw to a realm's own territory (the atlas's
    "open doors here"); when it has fewer entries than doors asked for, the
    same domain may anchor more than one door, each still its own subject.
    """
    rng = rng or random
    pool = domains if domains else _DOMAINS
    picked = _deal(pool, count, rng)
    angle = rng.choice(_ANGLES)

    system = (
        PERSONA
        + f" Produce {count} irresistible entry points into knowledge. "
        + "Take one from each of these domains, in order, and do not stray outside them: "
        + "; ".join(picked)
        + ". "
        + angle
        + " Each door must name a real, verifiable subject, specific enough not to be a category — "
        "'The clock that runs on melting ice' works, 'Interesting facts about clocks' does not, "
        "and nothing invented ever does. "
        f"Never use the overused stock trivia: {_OVERUSED}. "
        + ("Avoid anything close to the excluded list. " if exclude else "")
        + _KIND_RULE
        + _JSON_RULE
        + '{"seeds":[{"label": short enticing text max 8 words, "type": "fact"|"question"|"topic"}]}'
    )
    if exclude:
        user = (
            f"Excluded (already shown): {' | '.join(exclude)}.\n"
            f"Give me {count} new doors."
        )
    else:
        user = f"Give me today's {count} doors."
    return system, user


def page(label, kind, path: list[str], surprise: bool, exclude: list[str]) -> tuple[str, str]:
    if surprise:
        system = (
            PERSONA + _GROUNDING + _PAGE_SHAPE
            + " Choose ONE genuinely delightful topic from a domain entirely absent from the "
            "excluded list — something the user would never think to search for, but will be "
            "glad they found."
        )
        user = (
            f"Excluded territory: {' | '.join(exclude) or 'none'}.\n"
            "Surprise me. Pick the topic and generate its page."
        )
        return system, user

    system = (
        PERSONA + _GROUNDING + " For the item the user just tapped," + _PAGE_SHAPE
        + " Do not repeat recent steps in the path."
    )
    user = (
        f"Recent path: {' > '.join(path) or 'start'}.\n"
        f'The user tapped: "{label}" (kind: {kind}).\n'
        f'Generate the page for "{label}".'
    )
    return system, user


def page_doors(title: str, said: str, exclude: list[str], count: int = 5) -> tuple[str, str]:
    """A fresh hand of onward doors for a page already on screen — the page
    view's shuffle. Same brief as the page's own buttons (one deeper, the
    rest sideways), but delivered in the seeds wire shape so the endpoint can
    reuse all the seed plumbing."""
    system = (
        PERSONA
        + f" The user is reading a page and asked for {count} different onward doors. "
        "Produce a lively mix of surprising facts, provocative open questions, and "
        "topics worth wandering into. "
        + _ONWARD_DOORS
        + "Each door must name a real, verifiable subject, specific enough not to be a "
        "category, and nothing invented ever is. "
        f"Never use the overused stock trivia: {_OVERUSED}. "
        + ("The page's current doors are in the excluded list — avoid anything close to it. " if exclude else "")
        + _KIND_RULE
        + _JSON_RULE
        + '{"seeds":[{"label": short enticing text max 8 words, "type": "fact"|"question"|"topic"}]}'
    )
    user = f'Page: "{title}".\nThe page says: {said}'
    if exclude:
        user += f"\nExcluded (already shown): {' | '.join(exclude)}."
    user += f"\nGive me {count} new doors for this page."
    return system, user


# Deeper prose carries its term links inline: the model brackets terms as it
# writes, and the client turns complete pairs into tap-to-wander links (the
# page blurb can't use this — it predates streaming as a JSON field and gets
# a verified `terms` array instead). One constant shared by all four prose
# prompts so the marker syntax can never drift between them.
_MARK_TERMS = (
    "Wrap the 2-4 names, organizations, or technical terms most worth exploring "
    "further in double square brackets, like [[Fritz Haber]] — exactly as they "
    "appear in your sentence, no other brackets or markup anywhere."
)


def more(title: str, said: str) -> tuple[str, str]:
    system = (
        PERSONA + " " + _JSON_RULE
        + '{"more": "3-4 vivid accurate sentences"}. '
        "Go one level deeper on the page — new detail, mechanism, or story. "
        "Do not repeat anything already said."
        + _CITEABLE + " " + _MARK_TERMS
    )
    return system, f'Page: "{title}".\nAlready said: {said}\nTell me more.'


def ask(title: str, said: str, question: str) -> tuple[str, str]:
    system = (
        PERSONA + " " + _JSON_RULE
        + '{"answer": "2-4 clear accurate sentences"}. '
        "Answer the user's follow-up question in the context of the page. "
        "If you do not know, say so plainly instead of guessing."
        + _CITEABLE + " " + _MARK_TERMS
    )
    return system, f'Page: "{title}".\nPage says: {said}\nFollow-up question: {question}'


# Streaming variants of more/ask. These two intents are a single prose field,
# which is what makes them streamable at all: dropping the JSON wrapper means
# tokens can go straight to the screen with nothing to parse. Page stays
# JSON-only — streaming a structured object means the browser holding
# `{"title": "Why do we dre` until it's nearly complete, which wins nothing.


def more_prose(title: str, said: str) -> tuple[str, str]:
    system = (
        PERSONA
        + " Respond with ONLY the prose of your answer — no JSON, no markdown, no preamble. "
        "Write 3-4 vivid accurate sentences. "
        "Go one level deeper on the page — new detail, mechanism, or story. "
        "Do not repeat anything already said."
        + _CITEABLE + " " + _MARK_TERMS
    )
    return system, f'Page: "{title}".\nAlready said: {said}\nTell me more.'


def ask_prose(title: str, said: str, question: str) -> tuple[str, str]:
    system = (
        PERSONA
        + " Respond with ONLY the prose of your answer — no JSON, no markdown, no preamble. "
        "Write 2-4 clear accurate sentences. "
        "Answer the user's follow-up question in the context of the page. "
        "If you do not know, say so plainly instead of guessing."
        + _CITEABLE + " " + _MARK_TERMS
    )
    return system, f'Page: "{title}".\nPage says: {said}\nFollow-up question: {question}'


# The lenses. "Tell me more" goes one level deeper; a lens turns the page a
# different way instead. Each is the same single-prose-field shape as
# more/more_prose — streamable, interchangeable with them on the client, and
# appended to the page's deeper paragraphs like any other "more". The ids
# here are the API contract; the button wording lives client-side.
LENSES = {
    # Still "argument" on the wire — the id is the API contract and lives in
    # saved paragraphs — but the brief moved from "who disagrees" to the
    # stakes. The disputes the old brief demanded were too often manufactured;
    # what the button owes the reader is the so-what.
    "argument": (
        "Tell me why this matters — the stakes, the so-what. What hangs on "
        "it: what it changed or still could change, what it makes possible "
        "or impossible, and who feels the difference beyond the specialists. "
        "Be concrete about the consequence — a number, a life, a thing that "
        "exists because of this — never a vague gesture at 'our "
        "understanding of the world'."
    ),
    "person": (
        "Tell me about one person behind this — a discoverer, maker, rival, "
        "or someone whose life it changed. Be concrete about who they were "
        "and what they actually did; prefer the less-told figure over the "
        "famous one when both fit, but the person must be real and documented "
        "— someone the reader could look up afterward, never a composite or "
        "invented figure."
    ),
    "zoom": (
        "Zoom out: tell me what larger pattern, system, or story this page "
        "is one small piece of, and what else belongs to that bigger "
        "picture. End on the widest true thing you can say."
    ),
}


# Lens answers run short on purpose — a lens is a sharp aside, not another
# essay. The word cap is explicit because the lens instructions themselves
# invite sprawl ("what it changed or still could", "what else belongs"),
# and free models follow a number better than an adjective. _MARK_TERMS is restated close to
# the length rule for the same reason: buried at the end of a long lens
# instruction it was the clause models dropped first.
_LENS_LENGTH = (
    " Answer in 2-3 tight accurate sentences — 70 words at the very most. "
    "Do not repeat anything already said."
    + _CITEABLE + " " + _MARK_TERMS
)


def lens(title: str, said: str, lens_id: str) -> tuple[str, str]:
    system = (
        PERSONA + " " + _JSON_RULE
        + '{"more": "2-3 tight accurate sentences with [[marked]] terms"}. '
        + LENSES[lens_id]
        + _LENS_LENGTH
    )
    return system, f'Page: "{title}".\nAlready said: {said}'


def lens_prose(title: str, said: str, lens_id: str) -> tuple[str, str]:
    system = (
        PERSONA
        + " Respond with ONLY the prose of your answer — no JSON, no markdown, no preamble. "
        + LENSES[lens_id]
        + _LENS_LENGTH
    )
    return system, f'Page: "{title}".\nAlready said: {said}'


def tag_realms(items: list[tuple[int, str, str | None]]) -> tuple[str, str]:
    """File a batch of existing pages into atlas regions — the nightly backfill.

    One call tags a whole batch: each item is (page id, title, realm-or-None).
    The model picks a *region* — the granular layer — and the server derives
    the realm from it. A title that already knows its realm says so in-line,
    which pins the choice to that realm's regions. Classification is the one
    task small free models do reliably, so this is cheap and safe to run
    from cron.
    """
    system = (
        PERSONA
        + " Classify encyclopedia page titles into regions of knowledge. "
        f"The only regions, grouped by realm, are: {_REGION_MENU} "
        "Pick the single best region for each title, copied character-for-character "
        "from the list. When a title shows [realm: ...], choose one of that realm's regions. "
        + _JSON_RULE
        + '{"regions": {"<id>": "<region>", ...}} with one entry per given id.'
    )
    lines = "\n".join(
        f"{pid}: {title}" + (f" [realm: {realm}]" if realm else "")
        for pid, title, realm in items
    )
    return system, f"Classify these pages:\n{lines}"


def recap(path: list[str]) -> tuple[str, str]:
    system = (
        PERSONA + " " + _JSON_RULE
        + '{"synthesis": "3 warm sentences naming the thread that quietly connects this walk — '
        'a real intellectual connection, not flattery", '
        '"thread": "one open question worth carrying into tomorrow, under 15 words"}'
    )
    return system, f"The user wandered through, in order: {' > '.join(path)}.\nClose the wander."


# ── the daily quiz ──────────────────────────────────────────────────────
#
# Multiple choice, Fibbage-style: the model's creativity goes into the LIES.
# Every question carries one true answer and three invented wrong options —
# and a wrong option is *supposed* to be false, so three quarters of each
# question carries zero hallucination risk by construction. The truth is the
# only guarded part: a review answer must live in the given page text (the
# API verifies with quiz.answer_grounded before serving), and a fresh answer
# carries the full grounding scaffold plus a "why" the reader can judge.

# The challenge dial. The subjects stay widely known at every level — the
# dial turns how tempting the wrong options are, never the obscurity.
QUIZ_LEVELS = {
    1: "gentle: the wrong options are obviously wrong — playful, even a little silly; anyone paying attention picks right.",
    2: "warm: one wrong option is mildly tempting, the other two clearly off.",
    3: "challenging: every wrong option is plausible at first glance; a moment's real thought picks right.",
    4: "tough: the wrong options are near-misses — right era, right field, wrong fact.",
    5: "fiendish: every option sounds true, and one wrong option is the popular misconception most people would bet on.",
}

_MC_SHAPE = (
    '"answer": "the one true option, under 12 words", '
    '"lies": ["three invented options that are definitely false", "same length and register as the answer, '
    'so nothing gives the truth away by its shape", "tempting per the pitch, but never actually true"]'
)


def quiz_review(items: list[tuple[int, str, str]], level: int) -> tuple[str, str]:
    """One multiple-choice recall question per page the user has wandered.

    Each item is (page id, title, source text). The contract that matters:
    the true answer comes from the given text and nowhere else — the
    endpoint drops any question whose answer it can't find back in the
    source. The lies are free invention, as lies safely are.
    """
    spec = QUIZ_LEVELS.get(level, QUIZ_LEVELS[3])
    system = (
        PERSONA
        + " The user read the pages below on earlier wanders and wants to test what stuck. "
        "For each numbered page write ONE short multiple-choice question answerable from "
        "that page's text alone. The true answer must come from the given text — a short "
        "quote or tight paraphrase, adding nothing the text does not say. Ask about the "
        "most memorable specific in the text: the mechanism, the person, the number, the "
        "twist — never what a page is 'about'. The answer must be the thing the question "
        "asks for: a question built backwards (asking who did a thing, answered with "
        "whom it was done to) is worse than no question. The three lies are yours to "
        f"invent: false by design, pitched {spec} "
        "The bonus is a prize for answering right: one further detail lifted ONLY from the "
        "given text — never from outside it — and never the answer restated. "
        + _JSON_RULE
        + '{"questions":[{"id": the page id given, "question": "one clear question", '
        + _MC_SHAPE
        + ', "bonus": "one more detail drawn only from the given text"}]}'
    )
    lines = "\n".join(f'{pid}: "{title}" — {text}' for pid, title, text in items)
    return system, f"Pages:\n{lines}\nWrite one question per page."


def quiz_fresh(realms: list[str], level: int, count: int, exclude: list[str]) -> tuple[str, str]:
    """Fresh multiple-choice questions on widely known subjects, one per
    assigned realm.

    The same anchor-per-item dealing as topical_seeds: handed a flat list of
    realms, small models latch onto the first one — so the user message pins
    one realm to each question position and the prompt demands the echo.
    """
    spec = QUIZ_LEVELS.get(level, QUIZ_LEVELS[3])
    system = (
        PERSONA
        + f" Write {count} multiple-choice questions for a daily knowledge quiz. Every "
        "question is about a WIDELY KNOWN subject — something a curious adult has already "
        "met in school, the news, or everyday life — never an obscure or specialist one. "
        "Keep the question itself short and friendly: the game lives in the options, where "
        f"one true answer hides among three invented lies. Pitch the lies {spec} "
        "The user message lists one realm of knowledge per question, in order — draw each "
        "question from the realm in its position and echo that realm id in the question's "
        '"realm" field exactly as written. The answer must be true and the lies must be '
        "false — never a matter of opinion, and never so close to true that a well-read "
        "person could defend them. Two checks before you finish each question. First, "
        "the answer must be the thing the question asks for: if your why sentence "
        "credits a different country, person, or thing with the deed, the answer is "
        "wrong — asking who USED or DID something and answering with its target or "
        "victim is the classic failure. Second, every question must carry a fact worth "
        "winning: never ask for a definition or everyday word any adult says without "
        "thinking ('What do you call a place where you stay while traveling?' is beneath "
        "every level — the challenge dial softens the lies, never the fact)."
        + _CITEABLE + " " + _JSON_RULE
        + '{"questions":[{"realm": the given realm id, "topic": the subject in 2-6 plain words, '
        '"question": "one clear question", '
        + _MC_SHAPE
        + ', "why": "one sentence of context that makes the true answer satisfying", '
        '"bonus": "1-2 sentences that go one level deeper than the why — a story, mechanism, '
        'or vivid detail, the prize for answering right, never a repeat"}]}'
    )
    lines = "\n".join(
        f"{i + 1}. [realm: {rid}] {REALM_GLOSS[rid]}" for i, rid in enumerate(realms)
    )
    user = f"Realms, one per question:\n{lines}"
    if exclude:
        user += f"\nNever ask about these (already asked): {' | '.join(exclude)}."
    user += f"\nWrite the {count} questions."
    return system, user


def quiz_verify(items: list) -> tuple[str, str]:
    """The fact-check pass over a dealt deck: one call that answers every
    question blind.

    Each item is (number, question text, option list, source text or None).
    The checker is never told which option the deck keys as true — so a
    keyed answer it can't independently land on marks a question built
    backwards ("Which country first used the atomic bomb?" keyed to the
    country it was dropped on) or too ambiguous to serve. The giveaway flag
    catches questions that answer themselves. quiz.apply_verification turns
    the verdicts into drops; prompt rules alone never stopped a small model
    from keying the wrong entity, so this check is structural.
    """
    system = (
        "You are the fact-checker for a daily quiz. For each numbered question, decide "
        "which ONE option is actually true. Where a source text is given, judge from "
        "that text alone; otherwise judge from established general knowledge, carefully "
        "— some wrong options are planted misconceptions. Read the question literally: "
        "who DID the thing is not whom it was done to. If no option is true, answer "
        '"none". Also flag giveaways: a question is a giveaway when any adult could '
        "answer it without knowing anything, because it asks for an everyday word's "
        "definition or contains its own answer. "
        + _JSON_RULE
        + '{"checks":[{"n": the question number, "truth": "A" or "B" or "C" or "D" or '
        '"none", "giveaway": true or false}]}'
    )
    blocks = []
    for num, question, options, source in items:
        opts = "\n".join(f"  {chr(65 + i)}. {opt}" for i, opt in enumerate(options))
        src = f"\n  source: {source}" if source else ""
        blocks.append(f"{num}. {question}\n{opts}{src}")
    return system, "Questions:\n" + "\n\n".join(blocks) + "\n\nRule on every question."


def topical_seeds(topics: list[str], exclude: list[str], count: int = 6, rng=None):
    """Doors for the home page's "things you're curious about" row.

    Same seed contract as seeds()/email_doors(), different brief: these are
    anchored to the user's stated interests rather than ranging freely. The
    one rule that makes or breaks it is *adjacency* — an interest restated as
    a door ("the history of maps" -> "The history of maps") teaches the user
    the row is a mirror, and they stop tapping it. Not email_doors() because
    that prompt's register is email-specific ("may not read this today").

    The anchor-per-door dealing is the same cure seeds() applied to domains:
    handed the whole interests list, small models latch onto the first one or
    two and the rest of the list may as well not exist. So the server deals —
    one named interest per door, in order: a hand covers every interest when
    it can, and sampling rotates which ones appear when it can't.
    """
    rng = rng or random
    angle = rng.choice(_ANGLES)
    anchors = _deal(topics, count, rng)

    system = (
        PERSONA
        + f" Produce {count} irresistible entry points into knowledge for a reader with "
        "specific stated interests. The user message lists their interests one per door, "
        "in order — anchor each door to the interest in its position, and do not stray "
        "from that pairing. Echo that interest in the door's \"interest\" field, copied "
        "exactly as written in the list. Every door must be *adjacent* to its interest — "
        "a surprising corner, origin, person, or open question near it — never a restatement "
        "of the interest itself. "
        + _ONE_INTEREST_PER_DOOR
        + angle
        + " Each door must name a real, verifiable subject, specific enough not to be a "
        "category — 'The clock that runs on melting ice' works, 'Interesting facts about "
        "clocks' does not. "
        f"Never use the overused stock trivia: {_OVERUSED}. "
        + ("Avoid anything close to the excluded list. " if exclude else "")
        + _KIND_RULE
        + _JSON_RULE
        + '{"seeds":[{"label": short enticing text max 8 words, "type": "fact"|"question"|"topic", '
        '"interest": the interest this door grew from, copied exactly}]}'
    )
    user = f"Their interests, one per door in order: {'; '.join(anchors)}."
    if exclude:
        user += f"\nExcluded (already shown): {' | '.join(exclude)}."
    user += f"\nGive me {count} doors."
    return system, user


def email_doors(topics: list[str], wildcard: bool, thread: str | None, count: int = 3, rng=None):
    """Doors for the daily email, generated from the user's own stated topics.

    Note this is an *invitation*: the copy elsewhere never nags, and this prompt
    is told to write for someone who may not open it.

    The anchors are dealt one per door, same as topical_seeds — handed the
    whole list, in saved order, every send, small models latched onto the
    first interest and the evening email quietly became a newsletter about
    one topic. The shuffle also rotates which interests appear night to
    night when there are more interests than doors.
    """
    rng = rng or random
    anchors = _deal(topics, count, rng) if topics else []
    system = (
        PERSONA
        + f" Produce {count} irresistible entry points into knowledge for a specific reader, "
        "drawn from their stated interests. The user message lists their interests one per "
        "door, in order — anchor each door to the interest in its position, and do not stray "
        "from that pairing. Echo that interest in the door's \"interest\" field, copied "
        "exactly as written in the list. Each should stand alone and be worth a few minutes "
        "of wandering. Write for someone who may not read this today — no urgency, no hype. "
        + _ONE_INTEREST_PER_DOOR
        + (
            "After the anchored doors, add exactly one extra door from a domain completely "
            'unrelated to their interests, as a pleasant surprise — its "interest" field '
            'is "surprise". '
            if wildcard
            else ""
        )
        + f"Never use the overused stock trivia: {_OVERUSED}. "
        + "Every door must name a real, verifiable subject. "
        + _KIND_RULE
        + _JSON_RULE
        + '{"seeds":[{"label": short enticing text max 8 words, "type": "fact"|"question"|"topic", '
        '"interest": the interest this door grew from, copied exactly}]}'
    )
    user = f"Their interests, one per door in order: {'; '.join(anchors) or 'general curiosity'}."
    if thread:
        user += f'\nAn open question they left hanging last time: "{thread}". You may build on it.'
    user += f"\nGive me {count + (1 if wildcard else 0)} doors."
    return system, user
