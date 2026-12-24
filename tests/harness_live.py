"""Driving a real coding-agent CLI through the real adapter, runner and sandbox against a provider on this machine (`tests/fake_provider.py`). No network, no real key; nothing of the
operator's own state is read or written: a session's home is private and only the CLI's program files are shown to it."""
from __future__ import annotations

import dataclasses
import os
import shutil
import tempfile
from pathlib import Path
from unittest import mock

from factory import harnesses, llm, sandbox
from tests.fake_provider import FakeProvider

HOME = Path.home()
PROGRAM = {"pi": HOME / ".pi/agent/bin/pi", "opencode": HOME / ".opencode/bin/opencode", "hermes": HOME / ".hermes/hermes-agent/.hermes/bin/hermes"}
SHELL = {"pi": "bash", "opencode": "shell", "hermes": "terminal"}
WRITE = {"pi": "write", "opencode": "write", "hermes": "write_file"}
MODEL = "deepseek/deepseek-v4-pro"
KEYS = {"DEEPSEEK_API_KEY": "dummy-deepseek", "MOONSHOT_API_KEY": "dummy-moonshot", "ZHIPU_API_KEY": "dummy-zhipu", "ZAI_API_KEY": "dummy-zai", "OPENROUTER_API_KEY": "dummy-openrouter",
        "ANTHROPIC_API_KEY": "dummy-anthropic", "OPENAI_API_KEY": "dummy-openai"}


def missing(cli: str) -> str:
    """Why the live tests of `cli` cannot run here, else ""."""
    if not (shutil.which(cli) or PROGRAM[cli].exists()):
        return f"{cli} is not installed"
    return sandbox.available() or ""


class Rig:
    """One build's directories: a workspace, and the sandbox state whose private home outlives a session, as in a run."""

    def __init__(self, cli: str) -> None:
        self.cli = cli
        self.tmp = tempfile.TemporaryDirectory(prefix="factory-live-")
        self.root = Path(self.tmp.name)
        self.ws = self.root / "ws"
        self.ws.mkdir()
        (self.ws / "hello.txt").write_text("hi there\n")
        self.logs = self.root / "logs"
        self.logs.mkdir()
        self.n = 0

    def __enter__(self) -> "Rig":
        return self

    def __exit__(self, *exc) -> None:
        self.tmp.cleanup()

    def policy(self, **sb) -> sandbox.Policy:
        cfg = {"sandbox": {"mode": "bwrap", "state_dir": str(self.root / "state"), **sb}}
        return sandbox.policies(cfg, self.ws)[0]

    @property
    def home(self) -> Path:
        return self.policy().home

    def run(self, *steps, model: str = MODEL, tools=("Read", "Write", "Edit", "Bash"), allowed=(), schema=None, budget: float = 2.0, timeout: int = 90, node: str = "implement",
            effort: str | None = "high", cfg: dict | None = None, prompt: str = "Say hello", policy: sandbox.Policy | None = None, sb: dict | None = None, env: dict | None = None,
            fake: dict | None = None):
        """(result, the provider it talked to). Hermes dies now and then in glibc's `getaddrinfo` (about one session in a hundred here): an infrastructure fault the factory retries,
        and so does this, once."""
        args = {k: v for k, v in locals().items() if k not in ("self", "steps")}
        res, p = self._run(*steps, **args)
        if self.cli == "hermes" and "getaddrinfo" in res.error:
            res, p = self._run(*steps, **args)
        return res, p

    def _run(self, *steps, model, tools, allowed, schema, budget, timeout, node, effort, cfg, prompt, policy, sb, env, fake):
        with FakeProvider(*steps, **(fake or {})) as p:
            cfg = {"provider_urls": {harnesses.provider_of(model): p.url}, **(cfg or {})}
            policy = policy or self.policy(**(sb or {}))
            if p.ca is not None:   # the provider's certificate is trusted in the sandbox only
                policy = dataclasses.replace(policy, ca_cert_file=p.ca)
            self.n += 1
            with mock.patch.dict(os.environ, {**KEYS, **(env or {})}):
                res = llm.claude_runner(prompt, model=model, schema=schema, tools=list(tools), allowed=list(allowed), cwd=self.ws, timeout=timeout, budget=budget, effort=effort,
                                        log_path=self.logs / f"{self.n:03d}.json", sandbox=policy, harness=self.cli, cfg=cfg, node=node)
        return res, p


def tool_output(request: dict) -> str:
    """What the tools answered, as the CLI told the model."""
    return "\n".join(str(m.get("content")) for m in request["body"]["messages"] if m.get("role") == "tool")
