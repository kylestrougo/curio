"""The atlas vocabulary: eight realms of knowledge, each split into regions.

The atlas draws every page the user has ever read onto one map, so the
territories must be stable — a vocabulary that drifts redraws the whole
map under their feet. Eight is deliberate: few enough that a small free
model picks the right one reliably while writing the page (the tag is one
more JSON field in the same call, never a separate request), and few
enough to fit a phone screen as a world view.

Granularity comes from the second level: every realm is divided into
REGIONS — the seed domains in REALM_DOMAINS. A page gets a region from
the nightly backfill, and a territory only shows the regions its owner
has actually wandered, so the same universal map reads differently for a
cook and a programmer without any per-user vocabulary.

REALM_DOMAINS partitions the seed-domain list in prompts.py: tapping a
territory on the atlas deals doors drawn from that realm's domains, using
the same "take one from each, in order" dealing the home seeds use. A
test pins the partition to prompts._DOMAINS exactly, so a domain added
there must be filed here before the suite goes green.
"""

# Order is the atlas's display order, top of the map to the bottom.
REALMS = {
    "universe": "Universe",
    "nature": "Nature",
    "technology": "Technology",
    "mind": "Mind",
    "history": "History",
    "society": "Society",
    "arts": "Arts",
    "lifestyle": "Lifestyle",
}

# What each realm contains, in words the tagging model actually sees. The
# ids alone ("mind", "society") are too vague to file the whole of human
# curiosity; these scopes are written to be collectively exhaustive, so any
# interest — fiction, pop culture, politics, health, video games — has one
# obvious home. Both taggers (the page-birth prompt and the nightly
# backfill) are built from this dict, so prompt and vocabulary can't drift.
REALM_GLOSS = {
    "universe": "space, physics, chemistry, mathematics, and the fundamental laws of reality",
    "nature": "earth, climate, ecosystems, animals, plants, biology, health, and medicine",
    "technology": "engineering, computing, AI, inventions, software, and electronics",
    "mind": "psychology, philosophy, religion, cognition, consciousness, and language",
    "history": "civilizations, wars, historical events, eras, cultures, and influential people",
    "society": "politics, economics, business, law, government, and institutions",
    "arts": "literature, music, film, visual arts, design, and creative expression",
    "lifestyle": "food, cooking, travel, sports, fitness, games, and hobbies",
}

# The regions: each realm's territory, named. Also the seed-domain pools —
# a region is at once a place on the map and a deck of doors to deal from.
REALM_DOMAINS = {
    "universe": [
        "astronomy and cosmology",
        "chemistry in everyday objects",
        "mathematics and its history",
        "timekeeping and calendars",
    ],
    "nature": [
        "geology and deep time",
        "weather and climate",
        "oceans and rivers",
        "microbiology and the invisible",
        "animal behaviour",
        "plants and fungi",
        "human anatomy and medicine",
        "ecology and conservation",
    ],
    "technology": [
        "materials and manufacturing",
        "civil engineering and infrastructure",
        "computing and networks",
        "energy and power",
        "transport and logistics",
        "cartography and navigation",
    ],
    "mind": [
        "linguistics and writing systems",
        "religion and ritual",
        "philosophy and ideas",
        "psychology and perception",
        "myth and folklore",
        "death and burial customs",
    ],
    "history": [
        "pre-modern history outside Europe",
        "twentieth century history",
        "archaeology",
        "espionage and secrecy",
        "waste, ruins and what gets left behind",
        "the history of medicine",
    ],
    "society": [
        "law and institutions",
        "economics and trade",
        "money, counting and record-keeping",
        "urban planning",
        "borders and territory",
    ],
    "arts": [
        "visual art and architecture",
        "music and acoustics",
        "printing and publishing",
        "literature and storytelling",
        "film and performance",
    ],
    "lifestyle": [
        "agriculture and food",
        "textiles and clothing",
        "sport and games",
        "childhood and play",
        "festivals and celebrations",
        "exploration and expeditions",
    ],
}

# region -> its realm, derived from the one partition so it can't disagree.
REGION_REALM = {
    region: realm for realm, regions in REALM_DOMAINS.items() for region in regions
}

# The curated pool (shared/seed-pool.json) predates the realms and tags its
# doors with its own 17 domains. This files each of those into a realm, so a
# territory deal can fall back to the pool when every model in the chain is
# down. A test pins it to the pool file exactly — a domain added there must
# be filed here before the suite goes green.
POOL_DOMAIN_REALM = {
    "space": "universe",
    "measurement": "universe",
    "biology": "nature",
    "geology": "nature",
    "body": "nature",
    "engineering": "technology",
    "technology": "technology",
    "language": "mind",
    "mind": "mind",
    "history": "history",
    "navigation": "history",
    "institutions": "society",
    "cities": "society",
    "ritual": "society",
    "art": "arts",
    "sound": "arts",
    "food": "lifestyle",
}


def valid_realm(value) -> str | None:
    """The realm id if the model (or client) sent a real one, else None.

    None is a first-class answer — an untagged page simply waits for the
    nightly backfill rather than landing in a wrong territory.
    """
    if isinstance(value, str) and value.strip().lower() in REALMS:
        return value.strip().lower()
    return None


def valid_region(value) -> str | None:
    """The region id if the model (or client) sent a real one, else None."""
    if isinstance(value, str) and value.strip().lower() in REGION_REALM:
        return value.strip().lower()
    return None
