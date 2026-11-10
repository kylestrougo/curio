"""The atlas vocabulary: eight realms of knowledge, fixed on purpose.

The atlas draws every page the user has ever read onto one map, so the
territories must be stable — a vocabulary that drifts redraws the whole
map under their feet. Eight is deliberate: few enough that a small free
model picks the right one reliably while writing the page (the tag is one
more JSON field in the same call, never a separate request), and few
enough to fit a phone screen as a world view.

REALM_DOMAINS partitions the seed-domain list in prompts.py: tapping a
territory on the atlas deals doors drawn from that realm's domains, using
the same "take one from each, in order" dealing the home seeds use. A
test pins the partition to prompts._DOMAINS exactly, so a domain added
there must be filed here before the suite goes green.
"""

# Order is the atlas's display order, top of the map to the bottom.
REALMS = {
    "history": "History",
    "cosmos": "Science & the Cosmos",
    "life": "The Living World",
    "places": "Places & Journeys",
    "ideas": "Ideas & Belief",
    "arts": "Arts & Making",
    "everyday": "Everyday Things",
    "machines": "Numbers & Machines",
}

REALM_DOMAINS = {
    "history": [
        "pre-modern history outside Europe",
        "twentieth century history",
        "archaeology",
        "espionage and secrecy",
        "waste, ruins and what gets left behind",
        "the history of medicine",
    ],
    "cosmos": [
        "astronomy and cosmology",
        "geology and deep time",
        "weather and climate",
        "oceans and rivers",
        "chemistry in everyday objects",
    ],
    "life": [
        "microbiology and the invisible",
        "animal behaviour",
        "plants and fungi",
        "human anatomy and medicine",
    ],
    "places": [
        "cartography and navigation",
        "transport and logistics",
        "urban planning",
        "borders and territory",
    ],
    "ideas": [
        "linguistics and writing systems",
        "religion and ritual",
        "philosophy and ideas",
        "psychology and perception",
        "law and institutions",
        "economics and trade",
        "death and burial customs",
    ],
    "arts": [
        "visual art and architecture",
        "music and acoustics",
        "printing and publishing",
    ],
    "everyday": [
        "agriculture and food",
        "textiles and clothing",
        "sport and games",
        "childhood and play",
    ],
    "machines": [
        "mathematics and its history",
        "materials and manufacturing",
        "civil engineering and infrastructure",
        "computing and networks",
        "energy and power",
        "timekeeping and calendars",
        "money, counting and record-keeping",
    ],
}


def valid_realm(value) -> str | None:
    """The realm id if the model (or client) sent a real one, else None.

    None is a first-class answer — an untagged page simply waits for the
    nightly backfill rather than landing in a wrong territory.
    """
    if isinstance(value, str) and value.strip().lower() in REALMS:
        return value.strip().lower()
    return None
