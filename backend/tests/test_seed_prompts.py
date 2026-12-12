"""The seeds prompt is the home screen's variety knob.

The complaint these tests exist to prevent: home doors that "feel hard coded".
Half of that was a client bug; the other half was this prompt being byte-for-byte
identical on every call, which samples the same distribution every time.
"""

import random

from curio import prompts


class TestSeedPromptVaries:
    def test_two_calls_name_different_domains(self):
        # Not a taste judgement — just that consecutive calls aren't identical.
        # A fixed prompt is what made every hand of doors feel like the last one.
        systems = {prompts.seeds(4, [])[0] for _ in range(12)}
        assert len(systems) > 1

    def test_names_one_domain_per_door(self):
        system, _ = prompts.seeds(4, [], rng=random.Random(7))
        named = [d for d in prompts._DOMAINS if d in system]
        assert len(named) == 4

    def test_domains_are_distinct(self):
        for seed in range(25):
            system, _ = prompts.seeds(4, [], rng=random.Random(seed))
            named = [d for d in prompts._DOMAINS if d in system]
            assert len(named) == len(set(named))

    def test_count_larger_than_domain_list_does_not_raise(self):
        # rng.sample raises if asked for more than the population holds.
        system, _ = prompts.seeds(len(prompts._DOMAINS) + 5, [])
        assert system

    def test_seeded_rng_is_reproducible(self):
        a = prompts.seeds(4, [], rng=random.Random(3))
        b = prompts.seeds(4, [], rng=random.Random(3))
        assert a == b


class TestSeedPromptQualityRules:
    def test_bans_the_stock_trivia(self):
        system, _ = prompts.seeds(4, [])
        assert "octopuses having three hearts" in system
        assert "bananas being berries" in system

    def test_email_doors_ban_the_same_trivia(self):
        # Home and email generate the same shape; a chestnut banned from one and
        # allowed in the other is just an inconsistency waiting to be noticed.
        system, _ = prompts.email_doors(["history"], False, None)
        assert "octopuses having three hearts" in system

    def test_demands_subjects_not_categories(self):
        system, _ = prompts.seeds(4, [])
        assert "not to be a category" in system

    def test_exclude_list_is_carried_into_the_user_message(self):
        _, user = prompts.seeds(4, ["Why do we dream?", "The Radium Girls"])
        assert "Why do we dream?" in user
        assert "The Radium Girls" in user

    def test_no_exclude_list_asks_plainly(self):
        _, user = prompts.seeds(4, [])
        assert "Excluded" not in user

    def test_still_asks_for_bare_json(self):
        system, _ = prompts.seeds(4, [])
        assert "ONLY JSON" in system
        assert '"seeds"' in system


class TestTopicalSeeds:
    """The home-page row anchored to saved interests."""

    def test_topics_and_excludes_reach_the_user_message(self):
        _, user = prompts.topical_seeds(["deep sea biology"], ["shown already"])
        assert "deep sea biology" in user
        assert "shown already" in user

    def test_demands_adjacency_not_restatement(self):
        system, _ = prompts.topical_seeds(["old maps"], [])
        assert "adjacent" in system
        assert "never a restatement" in system

    def test_bans_stock_trivia_and_fabrication(self):
        system, _ = prompts.topical_seeds(["history"], [])
        assert "octopuses having three hearts" in system
        assert "real, verifiable subject" in system

    def test_one_interest_per_door(self):
        system, _ = prompts.topical_seeds(["old maps", "bees"], [])
        assert "exactly one of their interests" in system
        assert "never the interest itself restated" in system
        assert "The star that vanished without a supernova" in system

    def test_email_doors_share_the_one_interest_rule(self):
        system, _ = prompts.email_doors(["old maps", "bees"], False, None)
        assert "exactly one of their interests" in system
        assert "never the interest itself restated" in system
        assert "The star that vanished without a supernova" in system

    def test_fewer_topics_than_doors_covers_every_topic(self):
        # The server deals the anchors — a hand must touch every interest
        # when there are fewer interests than doors.
        _, user = prompts.topical_seeds(
            ["old maps", "bees", "volcanoes"], [], count=6, rng=random.Random(1)
        )
        for topic in ("old maps", "bees", "volcanoes"):
            assert topic in user

    def test_fewer_topics_than_doors_deals_one_anchor_per_door(self):
        _, user = prompts.topical_seeds(
            ["old maps", "bees", "volcanoes"], [], count=6, rng=random.Random(1)
        )
        anchors = user.splitlines()[0]
        assert anchors.startswith("Their interests, one per door in order: ")
        assert len(anchors.split("; ")) == 6

    def test_more_topics_than_doors_samples_without_repeats(self):
        topics = [f"topic {i}" for i in range(8)]
        _, user = prompts.topical_seeds(topics, [], count=6, rng=random.Random(2))
        dealt = [t for t in topics if t in user]
        assert len(dealt) == 6

    def test_sampling_rotates_across_hands(self):
        # With more interests than doors, fresh draws must not pin the same
        # subset forever — that's the whole complaint being fixed.
        topics = [f"topic {i}" for i in range(8)]
        seen = set()
        for seed in range(10):
            _, user = prompts.topical_seeds(topics, [], count=6, rng=random.Random(seed))
            seen.update(t for t in topics if t in user)
        assert seen == set(topics)

    def test_system_demands_in_order_anchoring(self):
        system, _ = prompts.topical_seeds(["old maps", "bees"], [])
        assert "one per door" in system
        assert "in order" in system

    def test_doors_echo_their_interest(self):
        # The echo is what lets the server *check* the pairing instead of
        # trusting it — spread_interests enforces coverage from this field.
        system, _ = prompts.topical_seeds(["old maps"], [])
        assert '"interest"' in system
        assert "copied exactly" in system

    def test_email_doors_deal_one_anchor_per_door(self):
        _, user = prompts.email_doors(
            ["old maps", "bees", "volcanoes"], False, None, count=6, rng=random.Random(1)
        )
        anchors = user.splitlines()[0]
        assert anchors.startswith("Their interests, one per door in order: ")
        assert len(anchors.split("; ")) == 6
        for topic in ("old maps", "bees", "volcanoes"):
            assert topic in anchors

    def test_email_doors_rotate_interests_across_sends(self):
        # In saved order every evening, the first interest owned the email;
        # fresh shuffled deals must reach every interest across sends.
        topics = [f"topic {i}" for i in range(8)]
        seen = set()
        for seed in range(12):
            _, user = prompts.email_doors(topics, False, None, count=3, rng=random.Random(seed))
            seen.update(t for t in topics if t in user)
        assert seen == set(topics)

    def test_email_doors_echo_their_interest(self):
        system, _ = prompts.email_doors(["old maps"], False, None)
        assert '"interest"' in system
        assert "copied exactly" in system

    def test_email_wildcard_is_an_extra_marked_door(self):
        system, user = prompts.email_doors(["old maps"], True, None, count=2)
        assert "completely unrelated" in system
        assert '"surprise"' in system
        assert "Give me 3 doors." in user

    def test_email_without_topics_keeps_general_curiosity(self):
        _, user = prompts.email_doors([], False, None)
        assert "general curiosity" in user

    def test_seeded_rng_is_reproducible(self):
        a = prompts.topical_seeds(["x"], [], rng=random.Random(5))
        b = prompts.topical_seeds(["x"], [], rng=random.Random(5))
        assert a == b

    def test_angle_varies_between_calls(self):
        systems = {prompts.topical_seeds(["x"], [])[0] for _ in range(12)}
        assert len(systems) > 1


class TestKindContract:
    """The Fact / Question / Path badge is the seed's type field verbatim.

    Without a definition in the prompt, every label arrives as a noun-phrase
    teaser and the types are dealt at random — four "facts" that state
    nothing, a "question" that doesn't ask. Every door-producing prompt must
    carry the same contract."""

    def test_every_door_prompt_defines_the_types(self):
        for system in (
            prompts.seeds(4, [])[0],
            prompts.topical_seeds(["old maps"], [])[0],
            prompts.email_doors(["history"], False, None)[0],
            prompts.page("label", "topic", [], False, [])[0],  # page buttons
        ):
            assert "Type each door honestly" in system
            assert "Australia is wider than the Moon" in system
            assert "Why are there no green mammals?" in system
            assert "The woman who mapped the ocean floor" in system


class TestAntiFabrication:
    """Every prompt inherits the no-invention clause; the risky ones add more.

    These pin wording deliberately: the counterweight to 'vivid, surprising,
    obscure' is these exact clauses, and losing one in a rewrite should fail
    a test, not a user."""

    def test_persona_forbids_invention(self):
        assert "Never invent names, dates, numbers" in prompts.PERSONA
        assert "certain is real" in prompts.PERSONA

    def test_ask_admits_uncertainty_rather_than_guessing(self):
        system, _ = prompts.ask("T", "said", "q?")
        assert "say so plainly instead of guessing" in system

    def test_seeds_require_real_subjects(self):
        system, _ = prompts.seeds(4, [])
        assert "real, verifiable subject" in system

    def test_email_doors_require_real_subjects(self):
        system, _ = prompts.email_doors(["history"], False, None)
        assert "real, verifiable subject" in system

    def test_risky_angles_were_tempered(self):
        joined = " ".join(prompts._ANGLES)
        assert "a person whose name has been forgotten" not in joined
        assert "real, documented person" in joined


class TestTermMarkers:
    """Deeper prose carries its tap-to-wander links as inline [[term]] markers.

    The client's parser is the only consumer, so the contract lives in the
    prompt wording: all four prose prompts (streaming and JSON fallback alike)
    must ask for the same marker syntax — a stream failure that falls back to
    JSON must not silently lose the links."""

    def test_all_four_prose_prompts_ask_for_markers(self):
        for system in (
            prompts.more("T", "said")[0],
            prompts.ask("T", "said", "q?")[0],
            prompts.more_prose("T", "said")[0],
            prompts.ask_prose("T", "said", "q?")[0],
        ):
            assert "[[Fritz Haber]]" in system
            assert "double square brackets" in system

    def test_page_blurb_does_not_use_markers(self):
        # The blurb's links come from the verified terms array instead;
        # markers leaking into the blurb prompt would render as raw brackets.
        system, _ = prompts.page("label", "topic", [], False, [])
        assert "[[" not in system
