"""What a new user reads first must be true of the code: the commands of the first pages parse, their links lead somewhere, and the example specs are accepted by the queue."""
from __future__ import annotations

import contextlib
import io
import re
import shlex
import tempfile
import unittest
from pathlib import Path
from urllib.parse import unquote

from factory import cli, doctor, watch

ROOT = Path(__file__).resolve().parent.parent
FIRST_PAGES = ("README.md", "docs/getting-started.md", "examples/specs/README.md", "CONTRIBUTING.md")
PAGES = [*FIRST_PAGES, "SECURITY.md", "bench/README.md", "reports/README.md", "research_notes/README.md",
         *sorted(str(p.relative_to(ROOT)) for p in (ROOT / "docs").glob("*.md")), "reports/2026-12-24-bugs-features-and-new-projects.md"]


def anchor(heading: str) -> str:
    """The name GitHub gives a heading in a link."""
    return re.sub(r"[^\w\- ]", "", re.sub(r"[`*]", "", heading.strip().lower())).replace(" ", "-")


class FirstPages(unittest.TestCase):
    def commands(self):
        for page in FIRST_PAGES:
            for block in re.findall(r"```(?:bash|sh)\n(.*?)```", (ROOT / page).read_text(), re.S):
                for line in block.splitlines():
                    if re.match(r"\s*(?:\./)?bin/factory ", line):
                        yield page, line.strip()
            for code in re.findall(r"`((?:\./)?bin/factory [^`]+)`", re.sub(r"```.*?```", "", (ROOT / page).read_text(), flags=re.S)):
                if len(code.split()) > 2 or code.split()[1] in ("doctor", "sandbox-check", "stats"):   # `bin/factory new` alone is a name, not a command to type
                    yield page, code

    def test_every_command_is_one_the_parser_accepts(self):
        seen = set()
        for page, line in self.commands():
            words = shlex.split(re.sub(r"<language>", "python", line), comments=True)[1:]
            words = ["5" if w == "N" else w for w in words]
            with self.subTest(page=page, line=line), contextlib.redirect_stderr(err := io.StringIO()):
                try:
                    seen.add(cli.build_parser().parse_args(words).cmd)
                except SystemExit:
                    self.fail(err.getvalue())
        self.assertLessEqual({"init", "stacks", "doctor", "sandbox-check", "new", "change", "solve", "watch", "resume"}, seen)

    def test_every_link_inside_the_repository_leads_somewhere(self):
        for page in dict.fromkeys(PAGES):
            text = re.sub(r"```.*?```", "", (ROOT / page).read_text(), flags=re.S)
            for link in re.findall(r"\]\(([^)\s]+)\)", text):
                if re.match(r"[a-z]+:", link):
                    continue
                path, _, name = link.partition("#")
                target = (ROOT / page).parent / unquote(path) if path else ROOT / page
                with self.subTest(page=page, link=link):
                    self.assertTrue(target.exists())
                    if name:
                        self.assertIn(name, [anchor(h) for h in re.findall(r"(?m)^#+ (.*)$", target.read_text())])

    def test_the_heading_that_the_sandbox_errors_name_exists(self):
        page, heading = re.fullmatch(r'(\S+), "(.+)"', cli.sandbox.HELP_PAGE).groups()
        self.assertIn(f"### {heading}\n", (ROOT / page).read_text())

    def test_the_git_version_is_the_same_everywhere(self):
        need = ".".join(map(str, doctor.MIN_GIT))
        self.assertIn(need, doctor.MIN_GIT_NOTE)
        for page in ("README.md", "docs/getting-started.md", "CONTRIBUTING.md", "docs/sandbox.md"):
            self.assertRegex((ROOT / page).read_text(), rf"git[^.\n]{{0,20}}{re.escape(need)}", page)


class ExampleSpecs(unittest.TestCase):
    def test_the_queue_accepts_each_example(self):
        kinds = {}
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "project").mkdir()
            for spec in sorted((ROOT / "examples/specs").glob("0*.md")):
                copy = Path(d) / spec.name
                copy.write_text(spec.read_text().replace("repo: ~/code/expenses", "repo: project"))
                kinds[spec.name] = watch.read_spec(copy).kind
        self.assertEqual(kinds, {"01-new-project.md": "new", "02-feature.md": "feature", "03-bug.md": "bug"})

    def test_the_queue_commands_of_the_first_pages_would_start_every_example(self):
        """A spec starts only when its whole budget still fits under `--max-spend`: a command whose limit is too low would do nothing."""
        found = 0
        for page, line in FirstPages().commands():
            words = shlex.split(line, comments=True)[1:]
            if words[0] != "watch":
                continue
            found += 1
            a = cli.build_parser().parse_args(words)
            runner = watch.Runner(lambda a=a: cli.load_config(a.profile), None, None)
            with tempfile.TemporaryDirectory() as d:
                (Path(d) / "project").mkdir()
                most = 0.0
                for spec in (ROOT / "examples/specs").glob("0*.md"):
                    copy = Path(d) / spec.name
                    copy.write_text(spec.read_text().replace("repo: ~/code/expenses", "repo: project"))
                    most += runner._cap(watch.read_spec(copy), runner.config())
            self.assertLessEqual(most, a.max_spend, f"{page}: {line}")
        self.assertGreaterEqual(found, 3)


if __name__ == "__main__":
    unittest.main()
