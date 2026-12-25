"""Tests for operator-configurable skills (`factory/skills_config.py`), `factory doctor`, `factory init`, and `[quality] require_pbt`."""
from __future__ import annotations

import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from factory import cli, doctor, sandbox, skills_config, stacks


class SkillsConfigTests(unittest.TestCase):
    def test_curated_language_skills_discoverable(self):
        found = {s.name: s for s in skills_config.discover_all({})}
        for name in ("python-afk", "go-afk", "kotlin-afk"):
            self.assertIn(name, found)
            self.assertEqual(found[name].source, "curated")
            self.assertGreater(found[name].chars, 100)

    def test_custom_skill_dir_overrides_and_renders_per_node_and_stack(self):
        with tempfile.TemporaryDirectory() as d:
            cdir = Path(d) / "my-skills"
            (cdir / "acme-arch").mkdir(parents=True)
            (cdir / "acme-arch" / "SKILL.md").write_text("---\ndescription: Acme rules\n---\nAlways use hexagonal ports.\n")
            (cdir / "python-afk.md").write_text("# Custom Python Override\nUse strict dataclasses.\n")
            cfg = {
                "skills": {
                    "dirs": [str(cdir)],
                    "default": ["acme-arch"],
                    "python": ["python-afk"],
                    "implement": ["tdd"],
                }
            }
            self.assertIsNone(skills_config.check_config(cfg))
            # Custom overrides curated
            info = skills_config.resolve_skill("python-afk", cfg)
            self.assertIsNotNone(info)
            self.assertEqual(info.source, "custom")
            rendered = skills_config.render_for(cfg, "implement", "python")
            self.assertIn("## Configured Project Skills", rendered)
            self.assertIn("Always use hexagonal ports.", rendered)
            self.assertIn("Use strict dataclasses.", rendered)
            self.assertIn("### Skill: tdd", rendered)
            # Go run gets acme-arch + tdd, not python-afk
            rendered_go = skills_config.render_for(cfg, "implement", "go")
            self.assertNotIn("Use strict dataclasses.", rendered_go)

    def test_check_config_rejects_missing_skill_or_bad_dir(self):
        self.assertIsNotNone(skills_config.check_config({"skills": {"default": ["does-not-exist"]}}))
        self.assertIsNotNone(skills_config.check_config({"skills": {"dirs": ["/nonexistent/path/xyz"]}}))
        self.assertIsNotNone(skills_config.check_config({"skills": {"max_skill_chars": 10}}))
        self.assertIsNotNone(skills_config.check_config({"skills": {"unknown_key": []}}))

    def test_require_pbt_validated_in_quality_config(self):
        self.assertIsNone(stacks.check_config({"stacks": ["python"], "require_pbt": True}))
        self.assertIsNotNone(stacks.check_config({"stacks": ["python"], "require_pbt": "yes"}))


class DoctorAndInitTests(unittest.TestCase):
    def test_generate_local_config_presets_load_cleanly(self):
        for preset in doctor.PRESETS:
            for stack in ("python", "go", "kotlin"):
                text = doctor.generate_local_config(preset=preset, stack=stack)
                self.assertIn(f"{stack}-afk", text)
                self.assertIn("budget_stop", text)

    def test_cli_init_and_skills_commands(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "config.local.toml"
            rc = cli._main(["init", "--preset", "deepseek-kimi", "--stack", "go", "--out", str(out)])
            self.assertEqual(rc, 0)
            content = out.read_text()
            self.assertIn('implement = "deepseek/deepseek-v4-pro"', content)
            self.assertIn('go = ["go-afk"]', content)
            # Refuses overwrite without --force
            with self.assertRaises(SystemExit):
                cli._main(["init", "--out", str(out)])
            # Overwrites with --force
            self.assertEqual(cli._main(["init", "--preset", "glm-kimi", "--stack", "kotlin", "--out", str(out), "--force"]), 0)
            self.assertIn('implement = "zhipu/glm-5"', out.read_text())

    def test_doctor_runs_and_formats(self):
        cfg = cli.load_config()
        checks = doctor.run_doctor(cfg)
        self.assertTrue(any(c.name == "python" and c.status == "ok" for c in checks))
        self.assertTrue(any(c.name == "skills" and c.status == "ok" for c in checks))
        report = doctor.format_doctor(checks)
        self.assertIn("Summary:", report)

    def test_doctor_says_when_a_configured_cli_cannot_be_started_the_way_its_adapter_starts_it(self):
        cfg = {"harness": "opencode", "models": {"default": "deepseek/deepseek-flash"}}
        with tempfile.TemporaryDirectory() as d:
            program = Path(d) / "opencode"
            program.write_text("#!/bin/sh\nexit 1\n")
            program.chmod(0o755)
            with mock.patch.dict(os.environ, {"PATH": d}), mock.patch.object(doctor, "_cmd_version", return_value="1.0"):
                (got,) = [c for c in doctor.run_doctor(cfg) if c.name == "harness:opencode"]
                self.assertEqual(got.status, "fail")
                self.assertIn("standalone program", got.detail)
                program.write_bytes(b"\x7fELF")   # what its installer puts there: nothing is started to find out
                (got,) = [c for c in doctor.run_doctor(cfg) if c.name == "harness:opencode"]
                self.assertEqual(got.status, "ok", got.detail)

    def test_doctor_says_when_there_is_no_login_at_all(self):
        with tempfile.TemporaryDirectory() as d:
            env = {k: v for k, v in os.environ.items() if k not in sandbox.SESSION_ENV_KEEP}
            with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(sandbox, "REAL_CREDENTIALS", Path(d) / "none.json"):
                (got,) = [c for c in doctor.run_doctor(cli.load_config()) if c.name == "auth:claude"]
        self.assertEqual(got.status, "warn")
        self.assertIn("no Claude login found", got.detail)
        self.assertIn("claude setup-token", got.detail)

    def test_doctor_refuses_a_git_without_the_option_every_call_uses(self):
        real = doctor._cmd_version
        for version, status in (("git version 2.40.1", "fail"), ("git version 2.41.0", "ok"), ("git version 3.0.0", "ok")):
            with self.subTest(version=version), mock.patch.object(doctor, "_cmd_version", lambda b, v=version: v if b == "git" else real(b)):
                (got,) = [c for c in doctor.run_doctor(cli.load_config()) if c.name == "git"]
                self.assertEqual(got.status, status, got.detail)
        self.assertIn("2.41", doctor.MIN_GIT_NOTE)

    def test_a_sandbox_that_cannot_start_says_what_to_do(self):
        for stderr, said in (("bwrap: Unknown option --overlay-src", "0.11"), ("bwrap: setting up uid map: Permission denied", "user namespaces"),
                             ("bwrap: No permissions to create new namespace, likely because the kernel does not allow non-privileged user namespaces.", "user namespaces")):
            with self.subTest(stderr=stderr), mock.patch.object(sandbox.subprocess, "run", return_value=mock.Mock(returncode=1, stderr=stderr)):
                got = sandbox.available()
                self.assertIn(stderr, got)
                self.assertIn(said, got)
                self.assertIn("docs/getting-started.md", got)
        with mock.patch.object(sandbox.subprocess, "run", side_effect=FileNotFoundError):
            self.assertIn("install bubblewrap 0.11", sandbox.available())
        with mock.patch.object(sandbox.subprocess, "run", return_value=mock.Mock(returncode=1, stderr="bwrap: something else")):
            self.assertEqual(sandbox.available(), "bwrap: something else")

    def test_doctor_ends_with_what_to_do_next(self):
        ok, warn, fail = (doctor.Check("x", s, "d") for s in ("ok", "warn", "fail"))
        self.assertIn("Next: put the FAIL lines right", doctor.format_doctor([ok, fail, warn]))
        self.assertIn("bin/factory new --profile cheap", doctor.format_doctor([ok, warn]))
        self.assertNotIn("bin/factory new", doctor.format_doctor([fail]))
        python, go = (doctor.Check(f"stack:{s}", "warn", "not installed") for s in ("python", "go"))
        self.assertIn("bin/factory stacks install python", doctor.format_doctor([ok, python, go]))
        self.assertIn("--stack go", doctor.format_doctor([ok, python, doctor.Check("stack:go", "ok", "ready")]))
        login = doctor.Check("auth:claude", "warn", "no login")
        self.assertNotIn("bin/factory new", doctor.format_doctor([ok, login]))   # a first build could not start

    def test_the_command_alone_shows_how_to_begin(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli._main([]), 0)
        for said in ("usage: factory", "bin/factory init", "bin/factory doctor", "docs/getting-started.md"):
            self.assertIn(said, out.getvalue())

    def test_init_names_the_next_steps(self):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(out):
            cli._main(["init", "--stack", "go", "--out", str(Path(d) / "c.toml")])
        self.assertIn("bin/factory stacks install go", out.getvalue())
        self.assertIn("bin/factory doctor", out.getvalue())

    def test_cli_skills_check_and_list(self):
        with mock.patch("builtins.print"):
            self.assertEqual(cli._main(["skills", "check"]), 0)
            self.assertEqual(cli._main(["skills", "list"]), 0)
            self.assertEqual(cli._main(["skills", "show", "python-afk"]), 0)

    def test_nodes_render_does_not_expand_template_vars_in_skills(self):
        from factory import llm, nodes
        with tempfile.TemporaryDirectory() as d:
            ws = Path(d) / "ws"
            ws.mkdir()
            sdir = Path(d) / "skills"
            sdir.mkdir()
            (sdir / "literal.md").write_text("Keep literal $idea and $toolchain intact.\n")
            cfg = cli.load_config()
            cfg["skills"] = {"dirs": [str(sdir)], "default": ["literal"]}
            captured: list[str] = []

            def fake_llm(prompt, **kw):
                captured.append(prompt)
                return llm.LLMResult(ok=True, structured={"summary": "ok"}, cost_usd=0.0, ran=True)

            ctx = mock.Mock(
                cfg=cfg, ws=ws, _confine=ws, log_dir=ws / ".factory" / "logs",
                prompts=Path(__file__).resolve().parent.parent / "prompts",
                plugin=None, plugin_stack=None, llm=fake_llm, session_sandbox=None,
                log=lambda *a: None, event=None,
            )
            state = {"idea": "REPLACED_IDEA", "toolchain": "REPLACED_TC", "stack": "python",
                     "cost_usd": 0.0, "steps": 1, "last_error": {}, "research_done": False}
            nodes._call(ctx, state, "implement", prompt="implement", schema={}, tools=["Read"], allowed=[])
            self.assertEqual(len(captured), 1)
            self.assertIn("Keep literal $idea and $toolchain intact.", captured[0])

    def test_prd_change_prompt_skills_render_and_bad_utf8_falls_back(self):
        with tempfile.TemporaryDirectory() as d:
            bad_dir = Path(d) / "bad"
            bad_dir.mkdir()
            (bad_dir / "python-afk.md").write_bytes(b"\xff\xfeinvalid utf8")
            cfg = {"skills": {"dirs": [str(bad_dir)], "prd_change": ["python-afk"]}}
            info = skills_config.resolve_skill("python-afk", cfg)
            self.assertIsNotNone(info)
            self.assertEqual(info.source, "curated")
            rendered = skills_config.render_for(cfg, "prd", "python", prompt="prd_change")
            self.assertIn("### Skill: python-afk", rendered)

    def test_cli_validates_slug_budget_poll_and_escapes_skills_dir(self):
        with tempfile.TemporaryDirectory() as d:
            # factory init creates nested parent dirs and escapes quotes in skills_dir
            nested = Path(d) / "sub" / "dir" / "config.local.toml"
            rc = cli._main(["init", "--out", str(nested), "--skills-dir", 'my "quoted" skills'])
            self.assertEqual(rc, 0)
            import tomllib
            parsed = tomllib.loads(nested.read_text())
            self.assertEqual(parsed["skills"]["dirs"], ['my "quoted" skills'])
            # factory new rejects path-traversal slug and non-positive budget
            with self.assertRaises(SystemExit):
                cli._main(["new", "--slug", "../../escape", "build a cli"])
            with self.assertRaises(SystemExit):
                cli._main(["new", "--budget", "0", "build a cli"])
            # factory watch rejects negative poll
            with self.assertRaises(SystemExit):
                cli._main(["watch", d, "--poll", "-1", "--once"])


if __name__ == "__main__":
    unittest.main()
