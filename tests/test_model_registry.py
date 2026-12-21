"""Model names of any provider, their prices and who may judge whom: `factory/models.py`, `escalation.separation_*`, `cli.load_config`'s `judge_separation`.

The all-Claude behaviour is pinned by `test_escalation` and `test_budget_small`; this file is about what is new: `provider/model` specs, lineages (`family`), `[model_weights]` and
`[model_prices]`, the family rule of `judge_separation` and what it changes at run time (the arbiter's second ask, the default of the reading of the PRD, the login renewal)."""
from __future__ import annotations

import math
import re
import tempfile
import unittest
from pathlib import Path

from factory import arbitration, cli, escalation, loginwait, models, variants

ROOT = cli.ROOT
SONNET, OPUS, HAIKU = "claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5"
DS, DSR, KIMI, KIMI25 = "deepseek/deepseek-chat", "deepseek/deepseek-reasoner", "moonshot/kimi-k2", "moonshot/kimi-k2.5"


class Names(unittest.TestCase):
    def test_every_claude_form_resolves_as_before(self):
        for form in ("sonnet", "Sonnet", "claude-sonnet-5-5", "claude-sonnet-5-5-20261001", "claude-sonnet-5-5-latest", "claude-sonnet-5-5[1m]", " sonnet "):
            self.assertEqual(models.resolve(form), SONNET, form)
        self.assertEqual(models.resolve("claude-3-5-haiku-20241022"), "claude-haiku-3-5")
        self.assertEqual(models.resolve("claude-opus-4-1-20250805"), "claude-opus-4-1")
        self.assertEqual([models.resolve(n) for n in ("haiku", "opus", "fable")], [HAIKU, OPUS, "claude-fable-5-2"])

    def test_a_provider_spec_resolves_to_itself_lower_cased(self):
        for spec in (DS, DSR, KIMI, KIMI25, "zhipu/glm-4.7", "zhipu/glm-5", "zai/glm-5", "openrouter/moonshotai/kimi-k2:free", "openrouter/deepseek/deepseek-chat"):
            self.assertEqual(models.resolve(spec), spec, spec)
        self.assertEqual(models.resolve(" DeepSeek/DeepSeek-Chat "), DS)
        self.assertEqual(models.resolve("openrouter/x/y#high"), "openrouter/x/y#high")   # a harness's own suffix is part of the spec

    def test_anthropic_prefixed_claude_is_the_claude_model_of_the_bare_name(self):
        self.assertEqual(models.resolve("anthropic/claude-sonnet-5-5"), SONNET)
        self.assertEqual(models.resolve("anthropic/sonnet"), SONNET)
        self.assertEqual(models.resolve("anthropic/claude-opus-5-5-20261001[1m]"), OPUS)
        self.assertTrue(models.same("sonnet", "anthropic/claude-sonnet-5-5"))
        self.assertTrue(models.contains(["opus", "anthropic/claude-sonnet-5-5"], "claude-sonnet-5-5-latest"))
        self.assertEqual(models.resolve("anthropic/not-claude"), "anthropic/not-claude")   # any other spec is itself, even under that provider

    def test_what_is_not_a_name_is_unknown(self):
        for bad in ("", "gpt-5", "deepseek-chat", "claude-sonnet", "anthropic.claude-sonnet-5-5-v1:0", "/x", "x/", "a b/c", "a//b", "a/b/", "-a/b", "A_/\u0001", "x/" + "y" * 100,
                    None, 5, ["a/b"]):
            self.assertIsNone(models.resolve(bad), bad)
            self.assertIsNone(models.weight(bad), bad)
            self.assertIsNone(models.provider(bad), bad)
            self.assertIsNone(models.family(bad), bad)
            self.assertIsNone(models.tier(bad), bad)
        self.assertEqual(models.resolve("x/" + "y" * 98), "x/" + "y" * 98)   # 100 characters in all is the largest
        self.assertEqual(models.unknown(["sonnet", "gpt-5", DS, "a b/c"]), ["gpt-5", "a b/c"])

    def test_provider_tier_and_family(self):
        rows = {   # name: (provider, tier, family)
            "sonnet": ("anthropic", "sonnet", "claude"), "claude-opus-5-5-20261001": ("anthropic", "opus", "claude"),
            "anthropic/claude-sonnet-5-5": ("anthropic", "sonnet", "claude"), "openrouter/anthropic/claude-sonnet-5.5": ("openrouter", None, "claude"),
            DS: ("deepseek", None, "deepseek"), DSR: ("deepseek", None, "deepseek"), "openrouter/deepseek/deepseek-chat": ("openrouter", None, "deepseek"),
            KIMI: ("moonshot", None, "kimi"), KIMI25: ("moonshot", None, "kimi"), "openrouter/moonshotai/kimi-k2:free": ("openrouter", None, "kimi"),
            "zhipu/glm-4.7": ("zhipu", None, "glm"), "zai/glm-5": ("zai", None, "glm"), "openrouter/z-ai/glm-4.6": ("openrouter", None, "glm"),
            "openai/gpt-5": ("openai", None, "gpt"), "openai/o3-mini": ("openai", None, "gpt"), "openai/o4": ("openai", None, "gpt"), "google/gemini-2.5-pro": ("google", None, "gemini"),
            "openrouter/qwen/qwen3-coder": ("openrouter", None, "qwen"), "xai/grok-4": ("xai", None, "grok"), "mistral/devstral-small": ("mistral", None, "mistral"),
            "mistral/codestral-latest": ("mistral", None, "mistral"), "ollama/llama3.3": ("ollama", None, "llama"), "minimax/minimax-m2": ("minimax", None, "minimax"),
            "openrouter/acme/foo-1": ("openrouter", None, "foo"), "acme/1234": ("acme", None, "acme"),   # an unknown lineage: the leading letters of the model's name, else the provider
            "deepseek/chat": ("deepseek", None, "deepseek"), "openrouter/openai/chatgpt-4o": ("openrouter", None, "gpt"),   # a known vendor's name on the route says who trained it
            "openai/orca": ("openai", None, "gpt"),
        }
        for name, want in rows.items():
            self.assertEqual((models.provider(name), models.tier(name), models.family(name)), want, name)

    def test_kin_is_the_same_lineage_by_any_route(self):
        self.assertTrue(models.kin("sonnet", "openrouter/anthropic/claude-opus-5.5"))
        self.assertTrue(models.kin(DS, DSR))
        self.assertTrue(models.kin(DS, "openrouter/deepseek/deepseek-chat"))
        self.assertFalse(models.kin(DS, KIMI))
        self.assertFalse(models.kin("sonnet", DS))
        self.assertFalse(models.kin("nonsense", "nonsense"))   # a name that is not placed is nobody's kin
        self.assertFalse(models.kin(DS, None))
        self.assertFalse(models.same(DS, DSR))   # the same lineage is not the same model
        self.assertTrue(models.same(DS, DS.upper()))

    def test_the_old_comparison_of_a_name_that_is_not_resolved_by_its_text_stays(self):
        self.assertTrue(models.same("custom-x", "custom-x"))
        self.assertFalse(models.same("custom-x", "sonnet"))


class Prices(unittest.TestCase):
    def setUp(self):
        self.addCleanup(models.take_notes)   # what `weight` has to say once is not left for a later test's log

    CFG = {"model_weights": {"Moonshot/Kimi-K2": 2.5, "sonnet": 4.0},
           "model_prices": {DS: {"input": 0.5, "output": 2.0}, "zhipu/glm-5": {"input": 1, "output": 5, "cache_read": 0.1, "cache_write": 2}, "fable": {"input": 5, "output": 25}}}

    def test_a_configured_weight_wins_in_any_spelling_then_the_claude_tier_then_a_price(self):
        self.assertEqual(models.weight(KIMI, self.CFG), 2.5)
        self.assertEqual(models.weight("openrouter/x/y", self.CFG), max(models.WEIGHT.values()))   # nothing known about it: the dearest weight known
        self.assertEqual(models.weight("sonnet", self.CFG), 4.0)   # the configuration's word over the built-in 3
        self.assertEqual(models.weight("anthropic/claude-sonnet-5-5", self.CFG), 4.0)
        self.assertEqual(models.weight("claude-opus-5-5", self.CFG), 5.0)   # a tier with a built-in weight and none configured
        self.assertEqual(models.weight("haiku"), 1.0)
        self.assertEqual(models.weight(DS, self.CFG), (0.5 / 1.0 + 2.0 / 5.0) / 2)
        self.assertEqual(models.weight("zhipu/glm-5", self.CFG), (1 / models.PRICE_UNIT_IN + 5 / models.PRICE_UNIT_OUT) / 2)
        self.assertEqual(models.weight("fable", self.CFG), (5 + 25 / 5) / 2)   # a tier without a built-in weight takes a priced one
        self.assertEqual(models.weight(DS), max(models.WEIGHT.values()), "without the configuration a model is not priced")

    def test_haiku_prices_make_a_weight_of_one(self):
        self.assertEqual(models.weight(DS, {"model_prices": {DS: {"input": 1, "output": 5}}}), 1.0)

    def test_an_unpriced_model_is_the_dearest_known_and_said_once(self):
        models.take_notes()
        models._said.discard("openrouter/acme/unpriced-x")
        cfg = {"model_weights": {"moonshot/kimi-k2": 40.0}}
        self.assertEqual(models.weight("openrouter/acme/unpriced-x", cfg), 40.0)   # never cheaper than a model the configuration prices
        self.assertEqual(models.weight("openrouter/acme/unpriced-x", cfg), 40.0)
        notes = models.take_notes()
        self.assertEqual(len(notes), 1)
        self.assertIn("openrouter/acme/unpriced-x", notes[0])
        self.assertEqual(models.take_notes(), [])

    def test_price_gives_four_figures_and_the_cache_prices_default_to_the_input_price(self):
        self.assertEqual(models.price("deepseek/DeepSeek-Chat", self.CFG), {"input": 0.5, "output": 2.0, "cache_read": 0.5, "cache_write": 0.5})
        self.assertEqual(models.price("zhipu/glm-5", self.CFG), {"input": 1.0, "output": 5.0, "cache_read": 0.1, "cache_write": 2.0})
        self.assertIsNone(models.price(KIMI, self.CFG))
        self.assertIsNone(models.price("nonsense", self.CFG))
        self.assertIsNone(models.price(DS))

    def test_cost_is_dollars_per_million_tokens(self):
        p = {"input": 1.0, "output": 5.0, "cache_read": 0.1, "cache_write": 1.25}
        got = models.cost({"tokens_in": 1_000_000, "tokens_out": 200_000, "cache_read": 2_000_000, "cache_write": 400_000}, p)
        self.assertAlmostEqual(got, 1.0 + 1.0 + 0.2 + 0.5)
        self.assertAlmostEqual(models.cost({"tokens_in": 500_000}, p), 0.5)   # a missing count is nothing
        self.assertAlmostEqual(models.cost({"cache_read": 1_000_000}, {"input": 2.0, "output": 1.0}), 2.0)   # a cache price the entry lacks is the input price
        self.assertEqual(models.cost({}, p), 0.0)

    def test_cost_never_returns_junk(self):
        p = {"input": 1.0, "output": 5.0}
        for junk in (None, "12", True, -5, float("nan"), float("inf"), [1], {"a": 1}, 1e300):
            got = models.cost({"tokens_in": junk, "tokens_out": junk, "cache_read": junk, "cache_write": junk}, p)
            self.assertTrue(math.isfinite(got) and got >= 0, junk)
        self.assertEqual(models.cost({"tokens_in": -5, "tokens_out": 1_000_000}, p), 5.0)
        for bad in (None, 3, "x", [], {"input": "x", "output": None}, {"input": float("nan"), "output": -1}):
            self.assertEqual(models.cost({"tokens_in": 10, "tokens_out": 10}, bad), 0.0, bad)
        for tokens in (None, 5, "x", [1]):
            self.assertEqual(models.cost(tokens, p), 0.0)

    def test_check_config_names_each_problem(self):
        self.assertIsNone(models.check_config({}))
        self.assertIsNone(models.check_config(self.CFG))
        bad = {
            "a table": ({"model_weights": [1]}, "[model_weights] must be a table"),
            "an unplaced key": ({"model_weights": {"gpt-5": 1.0}}, "'gpt-5' is not a model the factory can resolve"),
            "a key twice": ({"model_weights": {"sonnet": 1.0, "claude-sonnet-5-5": 2.0}}, "are the same model"),
            "text": ({"model_weights": {"sonnet": "3"}}, "must be a number from 0 to 10,000"),
            "a bool": ({"model_weights": {"sonnet": True}}, "must be a number"),
            "nan": ({"model_weights": {"sonnet": float("nan")}}, "must be a number"),
            "inf": ({"model_weights": {"sonnet": float("inf")}}, "must be a number"),
            "negative": ({"model_weights": {"sonnet": -1}}, "must be a number"),
            "too big": ({"model_weights": {"sonnet": 10_001}}, "must be a number"),
            "a price that is not a table": ({"model_prices": {DS: 1.0}}, "must be a table of prices"),
            "no output": ({"model_prices": {DS: {"input": 1}}}, "output is required"),
            "no input": ({"model_prices": {DS: {"output": 1}}}, "input is required"),
            "an unknown price key": ({"model_prices": {DS: {"input": 1, "output": 1, "cache": 1}}}, "unknown key 'cache'"),
            "a bad price": ({"model_prices": {DS: {"input": 1, "output": -1}}}, "output must be a number from 0 to 100,000"),
            "a price too big": ({"model_prices": {DS: {"input": 100_001, "output": 1}}}, "input must be a number"),
            "a bad cache price": ({"model_prices": {DS: {"input": 1, "output": 1, "cache_read": True}}}, "cache_read must be a number"),
            "a price key unplaced": ({"model_prices": {"deepseek-chat": {"input": 1, "output": 1}}}, "'deepseek-chat' is not a model"),
        }
        for what, (cfg, message) in bad.items():
            self.assertIn(message, models.check_config(cfg) or "", what)
        self.assertIsNone(models.check_config({"model_weights": {"x/free": 0}, "model_prices": {"x/free": {"input": 0, "output": 0}}}))   # a free model is allowed

    def test_the_budget_helpers_take_the_prices_of_the_configuration(self):
        cfg = {"model_weights": {DS: 0.5}}
        self.assertEqual(escalation.priced_at(HAIKU, 1.0, DS, cfg), 0.5)
        self.assertEqual(escalation.priced_at(DS, 1.0, HAIKU, cfg), 2.0)
        self.assertAlmostEqual(escalation.priced_at(DS, 1.0, HAIKU), 0.2)   # no configuration: DeepSeek is unpriced, so the dearest known (opus, 5) against haiku's 1
        free = {"model_weights": {DS: 0}}
        self.assertEqual(escalation.priced_at(DS, 1.0, HAIKU, free), 1.0)   # no ratio against a free model: the cost as it is
        st = {"sessions": [{"node": "implement", "model": DS, "cost_usd": 1.0}]}
        self.assertEqual(escalation.session_costs(st, "implement", HAIKU, cfg), [2.0])
        self.assertEqual(escalation.dearest_session(st, "implement", HAIKU, cfg), 2.0)
        self.assertEqual(escalation.median_session(st, "implement", HAIKU, cfg), 2.0)

    def test_the_login_renewal_asks_a_claude_model_only(self):
        cfg = {"models": {"default": DS, "review": SONNET, "x": "openrouter/anthropic/claude-haiku-5.5"}, "model_weights": {DS: 0.1}}
        self.assertEqual(loginwait.renew_model(cfg), SONNET)
        self.assertEqual(loginwait.renew_model({"models": {"default": DS}, "model_weights": {DS: 0.1}}), loginwait.DEFAULT_MODEL)
        self.assertEqual(loginwait.renew_model({"models": {"default": "sonnet", "a": "anthropic/claude-haiku-5-5"}}), "claude-haiku-5-5")   # the CLI takes no provider prefix
        self.assertEqual(loginwait.renew_model({"models": {"default": "anthropic/foo", "a": DS}, "model_weights": {"anthropic/foo": 0.1, DS: 0.1}}), loginwait.DEFAULT_MODEL)   # not every `anthropic/...` is a Claude model


class Loading(unittest.TestCase):
    """`load_config` and `judge_separation`. The shipped configuration names Claude everywhere; a cross-family run changes the nodes it needs to."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(models.take_notes)

    def write(self, models: dict[str, str | None] | None = None, top: str = "", fallback: str = "", tail: str = "") -> Path:
        text = (ROOT / "config.toml").read_text()
        head, sep, rest = text.partition("[fallback_models]")   # `[models]` is before it, and so is no other table with these keys
        for node, name in (models or {}).items():
            if name is None:   # the operator names none: the line of the shipped file goes
                head = re.sub(rf'(?m)^{node} = "[^"]*".*\n', "", head, count=1)
                continue
            head, n = re.subn(rf'(?m)^{node} = "[^"]*"', f'{node} = "{name}"', head, count=1)
            if not n:
                head = head.replace("[models]\n", f'[models]\n{node} = "{name}"\n', 1)
        text = head + sep + rest
        if fallback:
            text = text.replace("\n[fallback_models]\n", "\n[fallback_models]\n" + fallback + "\n", 1)
        p = Path(self.tmp.name) / "cfg.toml"
        p.write_text(top + text + "\n" + tail + "\n")
        return p

    # A run on DeepSeek that is judged by Kimi and by Claude, in every node the family rule looks at.
    ACROSS = {"implement": DS, "review": KIMI, "plan_review": KIMI, "amend_judge": KIMI}

    def load(self, **kw) -> dict:
        return cli.load_config(path=self.write(**kw))

    def refused(self, *needles: str, **kw) -> str:
        with self.assertRaises(SystemExit) as e:
            self.load(**kw)
        for n in needles:
            self.assertIn(n, str(e.exception))
        return str(e.exception)

    def test_the_shipped_configuration_and_every_profile_load_as_before_under_the_model_rule(self):
        for profile in (None, "cheap", "medium-cheap", "cheap-escalate", "medium-escalate"):
            cfg = cli.load_config(profile)
            self.assertEqual((cfg["judge_separation"], cfg["judge_separation_rule"]), ("auto", "model"), profile)
            self.assertEqual(cfg["models"]["holdout_support"], HAIKU, profile)
        self.assertNotIn("model_weights", cli.load_config())

    def test_a_cross_family_run_is_held_to_the_family_rule_and_loads(self):
        cfg = self.load(models=self.ACROSS)
        self.assertEqual(cfg["judge_separation_rule"], "family")
        self.assertEqual(cfg["models"]["holdout_support"], HAIKU)   # the cheapest configured model that is not DeepSeek's lineage: a Claude model here is one the file names
        self.assertEqual(cfg["models"]["holdout"], OPUS)

    def test_a_judge_of_the_authors_family_is_refused_with_both_nodes_both_models_and_the_family(self):
        text = self.refused(models={**self.ACROSS, "review": DSR})
        for needle in ("review (deepseek/deepseek-reasoner)", "implement (deepseek/deepseek-chat)", "'deepseek' family", "mixes families", "claude, deepseek, kimi", 'judge_separation = "model"'):
            self.assertIn(needle, text)

    def test_the_model_rule_loads_the_same_configuration(self):
        cfg = self.load(models={**self.ACROSS, "review": DSR}, top='judge_separation = "model"\n')
        self.assertEqual(cfg["judge_separation_rule"], "model")

    def test_the_family_rule_asked_for_refuses_an_all_claude_configuration(self):
        text = self.refused('judge_separation = "family"', top='judge_separation = "family"\n')
        self.assertIn("'claude' family", text)
        self.assertNotIn("mixes families", text)   # it was asked for, not worked out

    def test_a_value_of_the_setting_that_is_none_of_the_three_is_refused(self):
        for bad in ('"strict"', "true", "3"):
            self.refused("judge_separation must be one of: auto, model, family", top=f"judge_separation = {bad}\n")

    def test_a_fallback_of_the_judge_of_the_authors_family_is_refused(self):
        self.refused("a fallback of review (deepseek/deepseek-reasoner)", "implement (deepseek/deepseek-chat)", models=self.ACROSS, fallback=f'review = ["{KIMI25}", "{DSR}"]')

    def test_a_fallback_of_the_author_of_the_judges_family_is_refused(self):
        self.refused("review (moonshot/kimi-k2)", "a fallback of implement (moonshot/kimi-k2.5)", "'kimi' family", models=self.ACROSS, fallback=f'implement = ["{KIMI25}"]')
        self.refused("a fallback of prd (moonshot/kimi-k2.5)", models=self.ACROSS, fallback=f'default = ["{KIMI25}"]')   # a node with no list of its own gets `default`: the first author it reaches is prd

    def test_an_escalation_step_of_the_judges_family_is_refused_where_the_model_rule_lets_it_pass(self):
        tail = f'[escalation]\nimplement = ["{DS}", "{KIMI25}"]'
        self.refused("an [escalation] step of implement (moonshot/kimi-k2.5)", "'kimi' family", models=self.ACROSS, tail=tail)
        self.load(models=self.ACROSS, tail=tail, top='judge_separation = "model"\n')   # kimi-k2.5 is not kimi-k2: another model, as the model rule asks

    def test_the_arbiter_and_the_reading_of_the_prd_are_checked_under_the_family_rule_and_not_under_the_model_rule(self):
        for node in ("holdout_arbiter", "holdout_support"):
            across = {**self.ACROSS, node: DSR}
            self.refused(f"{node} (deepseek/deepseek-reasoner)", "implement (deepseek/deepseek-chat)", models=across)
            self.assertEqual(self.load(models=across, top='judge_separation = "model"\n')["models"][node], DSR)

    def test_a_default_fallback_of_the_arbiters_family_is_refused(self):
        self.refused("a fallback of holdout_arbiter (deepseek/deepseek-chat)", models={**self.ACROSS, "holdout_arbiter": KIMI}, fallback=f'default = ["{DS}"]')

    def test_a_name_that_cannot_be_placed_is_refused_under_the_family_rule_and_does_not_start_it_under_auto(self):
        self.refused("is not a model the factory can resolve", models={**self.ACROSS, "review": "custom-x"})
        cfg = self.load(fallback='implement = ["opusplan"]')   # accepted today (a node that judges nothing): still loads, and is not a second lineage
        self.assertEqual(cfg["judge_separation_rule"], "model")

    def test_the_tables_of_prices_are_checked_at_load(self):
        self.refused("[model_prices] 'deepseek-chat' is not a model", tail='[model_prices]\n"deepseek-chat" = { input = 1, output = 1 }')
        self.refused("[model_weights] sonnet: must be a number", tail='[model_weights]\nsonnet = -1')
        cfg = self.load(models=self.ACROSS, tail=f'[model_weights]\n"{DS}" = 0.3\n[model_prices]\n"{KIMI}" = {{ input = 0.6, output = 2.5 }}')
        self.assertEqual(models.weight(DS, cfg), 0.3)
        self.assertEqual(models.weight(KIMI, cfg), (0.6 + 2.5 / 5) / 2)

    def test_the_default_reading_of_the_prd_in_a_cross_family_run_is_the_cheapest_allowed_model(self):
        across = {"default": DS, "prd": DS, "amend": DS, "implement": DS, "plan_review": KIMI, "amend_judge": KIMI, "review": KIMI, "holdout": KIMI, "holdout_arbiter": KIMI}
        cfg = {"models": {**across}, "judge_separation_rule": "family", "model_weights": {DS: 0.5, KIMI: 2.0}}
        self.assertEqual(escalation.support_default(cfg), KIMI)   # DeepSeek's own model would be the cheaper but is the model it reads for
        self.assertEqual(arbitration.support_settings(cfg)["model"], KIMI)
        self.assertEqual(escalation.support_default({**cfg, "judge_separation_rule": "model"}), KIMI)   # the model rule: not the model that builds, whatever the lineage
        everywhere = {"models": {"default": DS}, "judge_separation_rule": "model"}
        self.assertIsNone(escalation.support_default(everywhere))   # nothing else is configured: the old default stands
        self.assertEqual(escalation.support_default({**cfg, "judge_separation_rule": "model", "escalation": {"implement": [DS, KIMI]}}), None)   # a step of the ladder builds too
        self.assertEqual(arbitration.support_settings({**cfg, "models": {**across, "holdout_support": SONNET}})["model"], SONNET)   # what the operator named stays
        cfg_all = {"models": {"default": SONNET, "ship": HAIKU}}
        self.assertIsNone(escalation.support_default(cfg_all))   # all Claude: the old default (`issue_prune`, `ship`, `default`)
        self.assertEqual(arbitration.support_settings(cfg_all)["model"], HAIKU)
        self.assertIsNone(escalation.support_default({"models": {"default": "m", "ship": "s"}}))   # names that are not placed do not start the new path

    def test_the_filled_in_default_of_a_loaded_configuration_is_one_the_rule_allows(self):
        text = self.write(models={**self.ACROSS, "ship": DS, "issue_prune": DS, "holdout_support": None}, tail=f'[model_weights]\n"{DS}" = 0.1').read_text()
        self.assertNotIn('holdout_support = "', text.split("[fallback_models]")[0])   # the file names none: `fill_support` chooses
        cfg = cli.load_config(path=self.write(models={**self.ACROSS, "ship": DS, "issue_prune": DS, "holdout_support": None}, tail=f'[model_weights]\n"{DS}" = 0.1'))
        self.assertEqual(cfg["models"]["holdout_support"], SONNET)   # not `issue_prune` or `ship` (DeepSeek's: the model it reads for), nor Kimi (as dear as the dearest known): the cheapest allowed
        self.assertEqual(cfg["judge_separation_rule"], "family")

    def test_the_second_ask_of_the_arbiter_keeps_to_the_family_rule(self):
        base = {"models": {"default": SONNET, "implement": DS, "holdout_arbiter": KIMI}, "escalation": {"implement": [DS, OPUS]},
                "model_weights": {DS: 0.5, KIMI: 1.0}}
        self.assertEqual(escalation.reask_choice(base), (OPUS, True))   # the model rule: the first step dearer than the arbiter's own
        self.assertEqual(escalation.reask_choice({**base, "judge_separation_rule": "model"}), (OPUS, True))
        self.assertEqual(escalation.reask_choice({**base, "judge_separation_rule": "family"}), (KIMI, False))   # every step is a model the build may be written on
        self.assertEqual(escalation.reask_choice({**base, "escalation": {"implement": [DS, DSR]}, "judge_separation_rule": "family"}), (KIMI, False))
        self.assertEqual(escalation.reask_choice({**base, "model_weights": {DS: 0.5, KIMI: 1.0, DSR: 3.0}, "escalation": {"implement": [DS, DSR]}, "judge_separation_rule": "family"}), (KIMI, False))

    def test_attempts_only_ever_take_a_model_of_the_list_checked_at_load(self):
        cfg = {"models": {"default": SONNET, "implement": DS}, "escalation": {"implement": [DS, KIMI25]}, "judge_separation_rule": "family"}
        for attempt in (1, 2, 3, 9):
            self.assertIn(escalation.attempt_choice(cfg, "implement", {"issue_attempts": {"i": attempt}}, "i")[0], cfg["escalation"]["implement"])


class Variants(unittest.TestCase):
    """A bench variant overlays `[models]`; the family rule is worked out again for the merged configuration and held for the trial."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cfg = {**cli.load_config(), "bench_dir": str(Path(self.tmp.name) / "bench")}
        (Path(self.tmp.name) / "bench" / "variants").mkdir(parents=True)

    def variant(self, name: str, toml: str) -> dict:
        (Path(self.tmp.name) / "bench" / "variants" / f"{name}.toml").write_text(toml)
        return variants.load(self.cfg, name)

    def test_a_variant_that_stays_with_claude_is_what_it_was(self):
        v = self.variant("same", '[models]\nreview = "claude-haiku-5-5"\n')
        self.assertEqual(v["overlay"], {"models": {**self.cfg["models"], "review": HAIKU}})   # no rule key: the rule is the configuration's

    def test_a_variant_that_changes_the_lineages_is_held_to_the_family_rule(self):
        v = self.variant("across", f'[models]\nimplement = "{DS}"\nreview = "{KIMI}"\nplan_review = "{KIMI}"\namend_judge = "{KIMI}"\n')
        self.assertEqual(v["overlay"]["judge_separation_rule"], "family")
        self.assertEqual(variants.apply(self.cfg, v)["judge_separation_rule"], "family")
        self.assertEqual(self.cfg["judge_separation_rule"], "model")

    def test_a_variant_that_puts_a_judge_in_its_authors_family_is_refused(self):
        with self.assertRaises(variants.VariantError) as e:
            self.variant("bad", f'[models]\nimplement = "{DS}"\nreview = "{DSR}"\nplan_review = "{KIMI}"\namend_judge = "{KIMI}"\n')
        self.assertIn("variant bad:", str(e.exception))
        self.assertIn("review (deepseek/deepseek-reasoner)", str(e.exception))

    def test_a_variant_may_not_make_a_judge_a_step_of_the_escalation_list(self):
        self.cfg = {**cli.load_config("cheap-escalate"), "bench_dir": self.cfg["bench_dir"]}   # review is haiku, the list is haiku then sonnet
        self.variant("fine", '[models]\nreview = "claude-opus-5-5"\n')
        with self.assertRaises(variants.VariantError) as e:
            self.variant("step", '[models]\nreview = "claude-sonnet-5-5"\n')
        self.assertIn("a judge is not the model it judges", str(e.exception))

    def test_a_variant_may_not_set_the_rule_or_the_prices(self):
        for key in ("judge_separation", "model_weights", "model_prices"):
            with self.assertRaises(variants.VariantError) as e:
                self.variant("x", f'{key} = "model"\n' if key == "judge_separation" else f"[{key}]\n")
            self.assertIn("may not be overridden", str(e.exception))

    def test_a_variant_under_an_explicit_family_rule_is_held_to_it(self):
        self.cfg["judge_separation"] = "family"
        self.cfg["judge_separation_rule"] = "family"
        with self.assertRaises(variants.VariantError) as e:
            self.variant("claude", '[models]\nreview = "claude-haiku-5-5"\n')
        self.assertIn('judge_separation = "family"', str(e.exception))


if __name__ == "__main__":
    unittest.main()
