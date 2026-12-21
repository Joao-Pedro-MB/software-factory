"""`config.local.toml`: the values of one machine, read by `load_config` after `config.toml` and before the profile,
only when it is given no path."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from factory import cli
from factory.cli import ROOT, load_config


class LocalConfig(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.local = Path(self.tmp.name) / "config.local.toml"
        patch = mock.patch.object(cli, "LOCAL_CONFIG", self.local)   # never the repository's own file
        patch.start()
        self.addCleanup(patch.stop)

    def test_without_a_local_file_nothing_changes(self):
        self.assertFalse(self.local.exists())
        self.assertEqual(load_config(), load_config(path=ROOT / "config.toml"))

    def test_a_top_level_key_is_replaced(self):
        self.local.write_text('builds_dir = "~/elsewhere"\nmax_issues = 5\n')
        cfg = load_config()
        self.assertEqual((cfg["builds_dir"], cfg["max_issues"]), ("~/elsewhere", 5))
        self.assertEqual(cfg["total_budget_usd"], load_config(path=ROOT / "config.toml")["total_budget_usd"])

    def test_a_table_is_merged_one_level_deep(self):
        base = load_config(path=ROOT / "config.toml")
        self.local.write_text('[models]\nimplement = "claude-opus-5-5"\n')
        cfg = load_config()
        self.assertEqual(cfg["models"]["implement"], "claude-opus-5-5")
        self.assertEqual({k: v for k, v in cfg["models"].items() if k != "implement"},
                         {k: v for k, v in base["models"].items() if k != "implement"})

    def test_a_nested_table_is_replaced_whole(self):
        base = load_config(path=ROOT / "config.toml")
        self.assertGreater(len(base["services"]["postgres"]), 1)   # the nested table of config.toml has more than one key
        key, val = next(iter(base["services"]["postgres"].items()))
        self.local.write_text(f"[services.postgres]\n{key} = {val!r}\n".replace("'", '"').replace("True", "true").replace("False", "false"))
        cfg = load_config()
        self.assertEqual(cfg["services"]["postgres"], {key: val})   # the other keys of config.toml's nested table are gone
        self.assertEqual({k: v for k, v in cfg["services"].items() if k != "postgres"},
                         {k: v for k, v in base["services"].items() if k != "postgres"})

    def test_a_list_is_replaced_and_never_joined(self):
        self.local.write_text('[sandbox]\nhome_readable = ["~/tools/go"]\n')
        sb = load_config()["sandbox"]
        self.assertEqual(sb["home_readable"], ["~/tools/go"])
        self.assertEqual(sb["mode"], "bwrap")   # the rest of the table stays

    def test_the_profile_is_applied_after_the_local_file(self):
        self.local.write_text('total_budget_usd = 99.0\nmax_issues = 6\n[models]\nresearch = "claude-opus-5-5"\n')
        cfg = load_config("cheap")
        self.assertEqual(cfg["total_budget_usd"], 4.0)   # the profile's value wins over the local file's
        self.assertEqual(cfg["max_issues"], 3)
        self.assertEqual(set(cfg["models"].values()), {"claude-haiku-5-5"})   # model_all covers the key the local file changed

    def test_a_file_that_does_not_parse_is_refused_by_name(self):
        self.local.write_text("builds_dir = \n")
        with self.assertRaises(SystemExit) as e:
            load_config()
        self.assertIn("config.local.toml", str(e.exception))

    def test_a_value_the_checks_refuse_is_refused(self):
        self.local.write_text('[sandbox]\nmode = "docker"\n')
        with self.assertRaises(SystemExit):
            load_config()

    def test_a_named_file_is_read_alone(self):
        self.local.write_text('builds_dir = "~/elsewhere"\n')
        self.assertEqual(load_config(path=ROOT / "config.toml")["builds_dir"], "~/software-factory-builds")


class Published(unittest.TestCase):
    """What the tracked files say to someone who clones the repository: nothing of one machine."""

    def test_config_toml_names_no_path_of_one_machine(self):
        cfg = load_config(path=ROOT / "config.toml")
        self.assertEqual(cfg["builds_dir"], "~/software-factory-builds")
        self.assertTrue(all(p.startswith("~/") for p in cfg["sandbox"]["home_readable"]), cfg["sandbox"]["home_readable"])

    def test_the_local_file_is_git_ignored(self):
        self.assertIn("config.local.toml", (ROOT / ".gitignore").read_text().split())


if __name__ == "__main__":
    unittest.main()
