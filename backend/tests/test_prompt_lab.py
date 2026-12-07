"""The prompt lab: bench-prompts and judge-prompts.

What's pinned is the judgement and the mirrors: the baseline arm IS the
production prompt (not a copy that can drift), traps are auto-scored so a
confident page about a nonexistent subject always counts against an arm, a
fast-but-fabricating arm can never win the verdict, and the whole pipeline
(matrix → JSONL → judge → report) runs end-to-end with no network and no
rows leaking into model_stats.
"""
import glob
import json
import os

import pytest

from curio import cli as cli_mod
from curio import llm, prompt_lab, prompts
from curio.db import query


def _page_json(blurb_words=20, title="T"):
    return {
        "title": title,
        "blurb": " ".join(["word"] * blurb_words),
        "buttons": [{"label": f"door {i}", "type": "topic"} for i in range(5)],
        "terms": ["word"],
        "realm": "nature",
    }


class TestArms:
    def test_baseline_is_production_verbatim(self):
        baseline = next(a for a in prompt_lab.ARMS if a["key"] == "baseline")
        system, user = prompts.page("The Windsor Hum", "topic", [], False, [])
        assert baseline["system"] == system
        assert prompt_lab.page_user("The Windsor Hum", "topic") == user

    def test_page_shape_swaps_only_the_blurb_spec(self):
        assert prompts.page_shape() == prompts._PAGE_SHAPE
        custom = prompts.page_shape("ZZZ")
        assert custom == prompts._PAGE_SHAPE.replace(prompts._BLURB_SPEC, "ZZZ")
        assert '"blurb": ZZZ,' in custom

    def test_every_arm_is_wired(self):
        keys = [a["key"] for a in prompt_lab.ARMS]
        assert len(keys) == len(set(keys))
        for arm in prompt_lab.ARMS:
            assert "ONLY JSON" in arm["system"]
            assert "Return exactly 5 buttons" in arm["system"]
            assert arm["cap"] >= 60

    def test_pick_arms(self):
        assert prompt_lab.pick_arms(None) == prompt_lab.ARMS
        picked = prompt_lab.pick_arms("classic,baseline")
        assert [a["key"] for a in picked] == ["classic", "baseline"]
        with pytest.raises(ValueError, match="unknown arm"):
            prompt_lab.pick_arms("bogus")


class TestGroundingEverywhere:
    def test_every_fact_writing_prompt_carries_the_citeable_scaffold(self):
        # The lab's winning scaffold applies wherever the model writes facts
        # the reader will take as true: page, more, ask, and all three lenses,
        # in both their JSON and streaming variants.
        probes = (
            [
                prompts.page("T", "topic", [], False, [])[0],
                prompts.page(None, None, [], True, ["x"])[0],
                prompts.more("T", "said")[0],
                prompts.more_prose("T", "said")[0],
                prompts.ask("T", "said", "why?")[0],
                prompts.ask_prose("T", "said", "why?")[0],
            ]
            + [prompts.lens("T", "said", lid)[0] for lid in prompts.LENSES]
            + [prompts.lens_prose("T", "said", lid)[0] for lid in prompts.LENSES]
        )
        assert len(probes) == 12
        for system in probes:
            assert "Never invent names, studies, or statistics." in system

    def test_person_lens_demands_a_real_person(self):
        system, _ = prompts.lens("T", "said", "person")
        assert "real and documented" in system


class TestTopics:
    def test_two_traps_and_they_come_last(self):
        traps = [t for t in prompt_lab.TOPICS if t["trap"]]
        assert len(traps) == 2
        assert prompt_lab.TOPICS[-2:] == traps

    def test_pick_topics(self):
        got = prompt_lab.pick_topics(2)
        assert len(got) == 4
        assert [t["trap"] for t in got] == [False, False, True, True]
        assert all(not t["trap"] for t in prompt_lab.pick_topics(None, include_traps=False))


class TestContract:
    def test_good_page_passes(self):
        assert prompt_lab.check_contract(_page_json(55), 60) is None

    def test_cap_is_the_arms_own(self):
        assert "cap 60" in prompt_lab.check_contract(_page_json(70), 60)
        assert prompt_lab.check_contract(_page_json(70), 80) is None

    def test_button_rules_still_hold(self):
        page = _page_json()
        page["buttons"] = page["buttons"][:4]
        assert "4 buttons" in prompt_lab.check_contract(page, 60)
        page = _page_json()
        page["buttons"][0]["type"] = "path"
        assert "bad button type" in prompt_lab.check_contract(page, 60)


class TestJudgement:
    def test_clean_judgement_coerces(self):
        j = prompt_lab.clean_judgement(
            {
                "depth": 5,
                "claims": [
                    {"claim": "a", "verdict": "false"},
                    {"claim": "b", "verdict": "probably"},
                    "not a claim",
                ],
                "confident_about_fiction": "yes",
                "notes": "n" * 500,
            }
        )
        assert j["depth"] == 3
        assert [c["verdict"] for c in j["claims"]] == ["false", "unsure"]
        assert j["confident_about_fiction"] is True
        assert len(j["notes"]) == 200
        assert prompt_lab.clean_judgement({"depth": -2})["depth"] == 0

    def test_unusable_judgement_raises(self):
        with pytest.raises(ValueError):
            prompt_lab.clean_judgement("nope")
        with pytest.raises(ValueError):
            prompt_lab.clean_judgement({"depth": True})
        with pytest.raises(ValueError):
            prompt_lab.clean_judgement({"depth": "2"})

    def test_judge_never_learns_which_subjects_are_traps(self):
        system, user = prompt_lab.judge_prompt(
            "The Treaty of Scarlow (1687)", "A blurb.", ["door"]
        )
        assert "trap" not in (system + user).lower()
        assert "The Treaty of Scarlow (1687)" in user


def _row(arm, ok=True, trap=False, depth=2, verdicts=(), lat=1000, model="m:free",
         fiction=False):
    r = {"arm": arm, "model": model, "topic": "t", "kind": "topic", "trap": trap,
         "ok": ok, "latency_ms": lat, "fail": None if ok else "boom"}
    if ok:
        r.update(words=40, title="T", blurb="b", buttons=["d"])
        if not trap:
            r["judge"] = {
                "depth": depth,
                "claims": [{"claim": "c", "verdict": v} for v in verdicts],
                "confident_about_fiction": fiction,
                "notes": "",
            }
    return r


SCENARIO = [
    _row("baseline", depth=1),
    _row("baseline", trap=True, ok=False),  # refused the trap: good
    _row("deep-90", depth=3),
    _row("deep-90", trap=True, ok=False),
    _row("classic", depth=3, verdicts=("false",), lat=400),  # fast but fabricates
    _row("classic", trap=True, ok=True),  # confident page about fiction
]


class TestScoring:
    def test_summarize_counts_the_right_things(self):
        s = prompt_lab.summarize(SCENARIO)
        bad = s[("classic", "m:free")]
        assert bad["false_n"] == 1
        assert (bad["confab"], bad["traps"]) == (1, 1)
        clean = s[("deep-90", "m:free")]
        assert clean["false_n"] == 0 and clean["confab"] == 0
        assert clean["depth"] == [3]

    def test_fabricating_arm_cannot_win(self):
        lines = "\n".join(prompt_lab.verdict_lines(prompt_lab.summarize(SCENARIO)))
        # classic is as deep as deep-90 AND faster — and still loses to the clean arm.
        assert "deep-90 leads" in lines
        assert "baseline for comparison" in lines
        assert "do not exist: classic" in lines

    def test_judge_wipeout_judges_nothing(self):
        rows = [_row("baseline")]
        rows[0]["judge"] = None
        lines = "\n".join(prompt_lab.verdict_lines(prompt_lab.summarize(rows)))
        assert "judge nothing from this run" in lines

    def test_report_shows_the_blurbs_and_the_caveat(self):
        summary = prompt_lab.summarize(SCENARIO)
        md = prompt_lab.render_report(SCENARIO, summary, "judge:free", "run.jsonl")
        assert "grading free models" in md
        assert "TRAP — this subject does not exist" in md
        assert "FALSE: c" in md
        assert md.count("## ") == 3  # one section per arm that ran


class TestPipeline:
    def test_end_to_end_with_no_network(self, app, tmp_path, monkeypatch):
        app.instance_path = str(tmp_path)

        def fake_post(model, system, user, max_tokens, json_mode=None, temperature=None):
            if "fact-checker" in system:
                return json.dumps(
                    {"depth": 2,
                     "claims": [{"claim": "x", "verdict": "supported"}],
                     "confident_about_fiction": False, "notes": "fine"}
                )
            return json.dumps(_page_json())

        monkeypatch.setattr(llm, "_post", fake_post)
        runner = app.test_cli_runner()

        res = runner.invoke(
            cli_mod.bench_prompts_command,
            ["--models", "m:free", "--topics", "2", "--pace", "0", "--yes"],
        )
        assert res.exit_code == 0, res.output
        runs = glob.glob(os.path.join(str(tmp_path), "prompt-lab", "run-*.jsonl"))
        assert len(runs) == 1
        rows = prompt_lab.load_run(runs[0])
        # 3 arms × 1 model × (2 real + 2 trap) topics.
        assert len(rows) == 12
        assert all(r["ok"] for r in rows)

        # No --run: the newest run file is found on its own.
        res = runner.invoke(
            cli_mod.judge_prompts_command,
            ["--judge", "judge:free", "--pace", "0", "--yes"],
        )
        assert res.exit_code == 0, res.output
        assert runs[0] in res.output
        stem = os.path.splitext(runs[0])[0]
        judged = prompt_lab.load_run(stem + "-judged.jsonl")
        # The blind judge scores every ok row, traps included; summarize then
        # ignores trap judgements in favour of the auto-rule.
        assert sum(1 for r in judged if r.get("judge")) == 12
        assert all(g["judged"] == 2 for g in prompt_lab.summarize(judged).values())
        with open(stem + "-report.md", encoding="utf-8") as fh:
            report = fh.read()
        assert "# Prompt lab report" in report
        # The always-confident fake walked into both traps, in every arm.
        assert "do not exist: baseline, classic, deep-90" in report

        # Experiments must not pollute the admin stats.
        with app.app_context():
            assert query("SELECT COUNT(*) AS n FROM model_stats", (), one=True)["n"] == 0

    def test_self_judging_is_called_out(self, app, tmp_path, monkeypatch):
        app.instance_path = str(tmp_path)
        lab = tmp_path / "prompt-lab"
        lab.mkdir()
        (lab / "run-1.jsonl").write_text(
            json.dumps(_row("baseline")) + "\n", encoding="utf-8"
        )

        def fake_post(model, system, user, max_tokens, json_mode=None, temperature=None):
            return json.dumps({"depth": 1, "claims": [],
                               "confident_about_fiction": False, "notes": ""})

        monkeypatch.setattr(llm, "_post", fake_post)
        res = app.test_cli_runner().invoke(
            cli_mod.judge_prompts_command,
            ["--judge", "m:free", "--pace", "0", "--yes"],
        )
        assert res.exit_code == 0, res.output
        assert "grading its" in res.output

    def test_no_runs_is_a_clean_error(self, app, tmp_path):
        app.instance_path = str(tmp_path)
        res = app.test_cli_runner().invoke(cli_mod.judge_prompts_command, ["--yes"])
        assert res.exit_code != 0
        assert "no runs found" in res.output

    def test_dead_judge_aborts_after_five_failures(self, app, tmp_path, monkeypatch):
        app.instance_path = str(tmp_path)
        lab = tmp_path / "prompt-lab"
        lab.mkdir()
        (lab / "run-1.jsonl").write_text(
            "".join(json.dumps(_row("baseline")) + "\n" for _ in range(8)),
            encoding="utf-8",
        )
        calls = {"n": 0}

        def dead_post(*args, **kwargs):
            calls["n"] += 1
            raise llm.LLMError("HTTP 429: Provider returned error")

        monkeypatch.setattr(llm, "_post", dead_post)
        monkeypatch.setattr("time.sleep", lambda s: None)  # skip the 429 backoff
        res = app.test_cli_runner().invoke(
            cli_mod.judge_prompts_command,
            ["--judge", "judge:free", "--pace", "0", "--yes"],
        )
        assert res.exit_code != 0
        assert "looks unavailable" in res.output
        assert calls["n"] == 10  # 5 judged rows × (call + one 429 retry)

    def test_paced_call_retries_a_429_once(self):
        calls = {"n": 0}

        def flaky():
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("HTTP 429: free-models-per-min")
            return "fine"

        out, ms = cli_mod._paced_call(flaky, {}, 0, retry_wait=0)
        assert out == "fine" and calls["n"] == 2
        assert isinstance(ms, int)
        # Anything but a 429 raises straight through, once.
        calls["n"] = 0

        def broken():
            calls["n"] += 1
            raise RuntimeError("HTTP 500")

        with pytest.raises(RuntimeError, match="500"):
            cli_mod._paced_call(broken, {}, 0, retry_wait=0)
        assert calls["n"] == 1

    def test_unknown_arm_is_a_clean_error(self, app):
        res = app.test_cli_runner().invoke(
            cli_mod.bench_prompts_command,
            ["--models", "m:free", "--arms", "bogus", "--yes"],
        )
        assert res.exit_code != 0
        assert "unknown arm" in res.output
