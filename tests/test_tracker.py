"""The tracker client against a real local HTTP server: parsing, fetching, selecting, opening drafts, and the rules that keep a
token from leaking. Nothing leaves 127.0.0.1 and no token comes from the real environment.

Run: python3 -m unittest tests.test_tracker -v
"""
from __future__ import annotations

import base64
import http.server
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from factory import tracker                     # noqa: E402
from factory.tracker import Forge, Ref, TrackerError   # noqa: E402

TOKEN = "tok-SECRET-123"
REAL_GH_TOKEN = tracker._gh_token


class FakeServer:
    """Records every request and answers from `routes`: (METHOD, path) -> (status, body, headers) or a callable(request)."""

    def __init__(self):
        self.routes: dict = {}
        self.requests: list[dict] = []
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def handle_any(self):
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n) if n else b""
                url = urllib.parse.urlsplit(self.path)
                req = {"method": self.command, "path": url.path, "query": urllib.parse.parse_qs(url.query), "raw_path": self.path,
                       "headers": {k.lower(): v for k, v in self.headers.items()}, "json": json.loads(raw) if raw else None}
                outer.requests.append(req)
                route = outer.routes.get((self.command, url.path))
                if callable(route):
                    route = route(req)
                status, body, headers = route if route else (404, {"message": "no route"}, {})
                data = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = do_PUT = do_PATCH = handle_any

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def ok(self, method: str, path: str, body, status: int = 200, headers: dict | None = None):
        self.routes[(method, path)] = (status, body, headers or {})


class Base(unittest.TestCase):
    def setUp(self):
        self.srv = FakeServer()
        self.addCleanup(self.srv.close)
        self.cfg = {"tracker": {"github": {"url": self.srv.url}, "gitlab": {"url": self.srv.url},
                                "jira": {"url": self.srv.url}}}
        self.env = {"GITHUB_TOKEN": TOKEN, "GITLAB_TOKEN": TOKEN, "JIRA_API_TOKEN": TOKEN}
        self.gh = Ref("github", "own/repo", "7")
        self.gl = Ref("gitlab", "grp/sub/proj", "7")
        self.addCleanup(setattr, tracker, "_gh_token", tracker._gh_token)
        tracker._gh_token = lambda host: self.fail("gh must not run")


def gh_pull(number, repo="own/repo", url=None):
    """A pull request as GitHub lists it: its head lives in `repo` (a fork's does not live in the project). No `html_url` unless given:
    the client then builds the address itself."""
    return {"number": number, **({"html_url": url} if url else {}), "head": {"repo": {"full_name": repo}}}


def gl_mr(number, source=1, target=1, url=None):
    """A merge request as GitLab lists it: from project `source` into project `target`."""
    return {"iid": number, **({"web_url": url} if url else {}), "source_project_id": source, "target_project_id": target}


class ParseTests(Base):
    def test_forge_of(self):
        host = urllib.parse.urlsplit(self.srv.url).netloc
        cases = [
            (f"{self.srv.url}/own/repo.git", ("github", "own/repo")),
            (f"{self.srv.url}/own/repo", ("github", "own/repo")),
            (f"http://user:pw@{host}/own/repo.git", ("github", "own/repo")),
            ("git@127.0.0.1:own/repo.git", ("github", "own/repo")),
            ("ssh://git@127.0.0.1:2222/own/repo.git", ("github", "own/repo")),
            ("/srv/git/repo.git", None), ("file:///srv/git/repo.git", None), ("", None), ("not a url", None),
            ("https://example.org/own/repo.git", None), ("git@example.org:own/repo.git", None),
            (f"http://127.0.0.1:1/own/repo.git", None),
            (f"{self.srv.url}/only-one", None), (f"{self.srv.url}/a/b/c", None), (f"{self.srv.url}/own/..", None),
        ]
        for remote, want in cases:
            with self.subTest(remote=remote):
                f = tracker.forge_of(remote, self.cfg)
                self.assertEqual(None if f is None else (f.kind, f.project), want)
        # both kinds on different hosts, and gitlab subgroups
        cfg = {"tracker": {"github": {"url": "https://ghe.example"}, "gitlab": {"url": "https://gl.example"}}}
        f = tracker.forge_of("git@gl.example:grp/sub/proj.git", cfg)
        self.assertEqual((f.kind, f.project, f.api), ("gitlab", "grp/sub/proj", "https://gl.example/api/v4"))
        f = tracker.forge_of("https://ghe.example/o/r.git", cfg)
        self.assertEqual((f.kind, f.api), ("github", "https://ghe.example/api/v3"))
        f = tracker.forge_of("https://github.com/o/r", {})
        self.assertEqual((f.api, f.web), ("https://api.github.com", "https://github.com"))
        self.assertIsNone(tracker.forge_of("git@gl.example:solo.git", cfg))

    def test_forge_api_for_loopback(self):
        f = tracker.forge_of(f"{self.srv.url}/own/repo", self.cfg)
        self.assertEqual(f.api, f"{self.srv.url}/api/v3")

    def test_parse_ref(self):
        u = self.srv.url
        forge = Forge("github", "own/repo", u, u + "/api/v3")
        good = [
            (f"{u}/o/r/issues/12", Ref("github", "o/r", "12")),
            (f"  {u}/o/r/issues/12?x=1#frag \n", Ref("github", "o/r", "12")),
            (f"{u}/g/s/p/-/issues/5", Ref("gitlab", "g/s/p", "5")),
            (f"{u}/g/p/issues/5", Ref("gitlab", "g/p", "5")),
            (f"{u}/browse/PROJ-123", Ref("jira", "", "PROJ-123")),
            ("github:o/r#3", Ref("github", "o/r", "3")), ("gitlab:g/s/p#3", Ref("gitlab", "g/s/p", "3")),
            ("jira:AB-1", Ref("jira", "", "AB-1")), ("PROJ-9", Ref("jira", "", "PROJ-9")),
            ("#14", Ref("github", "own/repo", "14")), ("14", Ref("github", "own/repo", "14")),
        ]
        # the same host is configured for github and gitlab here, so github wins on a two-segment path
        for text, want in good:
            with self.subTest(text=text):
                got = tracker.parse_ref(text, self.cfg, forge)
                if text.startswith(u + "/g/"):
                    self.assertEqual(got.kind, "gitlab") if "/-/" in text else None
                    self.assertEqual((got.project, got.key), (want.project, want.key))
                else:
                    self.assertEqual(got, want)
        bad = [f"{u}/o/r/pull/3", f"{u}/o/r/pulls/3", f"{u}/g/p/-/merge_requests/3", f"{u}/o/r", f"{u}/o/r/issues/x",
               "https://other.example/o/r/issues/1", "", "hello world", "proj-1", "jira:proj-1", "github:o#1", "gitlab:x#1",
               "github:../r#1", "1; rm -rf", "#"]
        for text in bad:
            with self.subTest(text=text), self.assertRaises(TrackerError):
                tracker.parse_ref(text, self.cfg, forge)

    def test_bare_forms_need_context(self):
        with self.assertRaises(TrackerError) as c:
            tracker.parse_ref("#3", self.cfg, None)
        self.assertIn("remote", str(c.exception))
        with self.assertRaises(TrackerError) as c:
            tracker.parse_ref("PROJ-1", {}, None)
        self.assertIn("not configured", str(c.exception))
        self.assertEqual(tracker.parse_ref("https://github.com/o/r/issues/4", {}), Ref("github", "o/r", "4"))
        self.assertEqual(tracker.parse_ref("https://gitlab.com/g/s/p/-/issues/4", {}), Ref("gitlab", "g/s/p", "4"))
        self.assertEqual(tracker.parse_ref("https://gitlab.com/g/s/p/-/merge_requests/4".replace("merge_requests", "issues"), {}).key, "4")
        with self.assertRaises(TrackerError):
            tracker.parse_ref("https://github.com/o/r/pull/4", {})

    def test_ref_label_slug(self):
        self.assertEqual((Ref("github", "o/r", "12").label(), Ref("github", "o/r", "12").slug()), ("#12", "12"))
        self.assertEqual((Ref("jira", "", "PROJ-1").label(), Ref("jira", "", "PROJ-1").slug()), ("PROJ-1", "proj-1"))
        r = Ref("file", "", "/tmp/My Issue_File.md")
        self.assertEqual((r.label(), r.slug()), ("My Issue_File.md", "my-issue-file"))
        self.assertLessEqual(len(Ref("file", "", "/x/" + "a" * 90 + ".md").slug()), 30)


class SettingsTests(unittest.TestCase):
    def test_defaults(self):
        s = tracker.settings({})
        self.assertEqual((s["timeout_s"], s["max_body_chars"], s["max_comments"], s["max_comment_chars"]), (30, 20000, 10, 4000))
        self.assertEqual(s["github"], {"url": "https://github.com", "token_env": ["GITHUB_TOKEN", "GH_TOKEN"], "gh_cli": True})
        self.assertEqual(s["jira"]["url"], "")
        s = tracker.settings({"tracker": {"timeout_s": 5, "gitlab": {"url": "https://gl.example/"}}})
        self.assertEqual((s["timeout_s"], s["gitlab"]["url"], s["gitlab"]["token_env"]), (5, "https://gl.example", ["GITLAB_TOKEN"]))

    def test_rejects(self):
        bad = [{"tracker": {"timeoutt": 1}}, {"tracker": {"timeout_s": "30"}}, {"tracker": {"timeout_s": True}},
               {"tracker": {"timeout_s": 0}}, {"tracker": []}, {"tracker": {"github": {"gh_clii": True}}},
               {"tracker": {"github": {"gh_cli": "yes"}}}, {"tracker": {"github": {"token_env": "GITHUB_TOKEN"}}},
               {"tracker": {"github": {"token_env": [1]}}}, {"tracker": {"jira": {"url": 3}}},
               {"tracker": {"github": {"url": "http://github.example"}}}, {"tracker": {"gitlab": {"url": "ftp://x"}}},
               {"tracker": {"jira": {"url": "http://10.0.0.1"}}}, {"tracker": {"gitlab": {"url": ""}}}]
        for cfg in bad:
            with self.subTest(cfg=cfg), self.assertRaises(ValueError):
                tracker.settings(cfg)
        with self.assertRaises(ValueError) as c:
            tracker.settings({"tracker": {"nope": 1}})
        self.assertIn("timeout_s", str(c.exception))
        for ok in ("http://127.0.0.1:8080", "http://localhost", "http://[::1]:9"):
            tracker.settings({"tracker": {"gitlab": {"url": ok}}})

    def test_non_https_refused_without_request(self):
        srv = FakeServer()
        self.addCleanup(srv.close)
        with self.assertRaises(ValueError):
            tracker.settings({"tracker": {"github": {"url": srv.url.replace("127.0.0.1", "127.0.0.2")}}})
        # the request function itself refuses too (a forge built by hand)
        forge = Forge("github", "o/r", "http://example.org", "http://example.org/api/v3")
        with self.assertRaises(TrackerError) as c:
            tracker.find_request(forge, "b", {}, {"GITHUB_TOKEN": TOKEN})
        self.assertNotIn(TOKEN, str(c.exception))
        self.assertEqual(srv.requests, [])


class CleanTests(unittest.TestCase):
    def test_clean(self):
        self.assertEqual(tracker.clean(None, 10), ("", False))
        self.assertEqual(tracker.clean("a\r\nb\rc\x00d\x1b\te\u202ef\u200bg\ue000h", 100), ("a\nb\ncd\tefgh", False))
        self.assertEqual(tracker.clean("abcdef", 3), ("abc", True))
        self.assertEqual(tracker.clean("abc", 3), ("abc", False))
        self.assertEqual(tracker._line("  a \n\t b\u202e  c ", 50), "a b c")


class FetchTests(Base):
    def test_github(self):
        r = {"title": "T\u202e\nx", "body": "B\x00ody", "html_url": f"{self.srv.url}/own/repo/issues/7", "state": "closed", "comments": 2,
             "labels": [{"name": "bug"}, {"name": "x" * 80}, "plain"]}
        self.srv.ok("GET", "/api/v3/repos/own/repo/issues/7", r)
        self.srv.ok("GET", "/api/v3/repos/own/repo/issues/7/comments",
                    [{"user": {"login": "ali\u202ece"}, "body": "one"}, {"user": None, "body": "two"}])
        i = tracker.fetch_issue(self.gh, self.cfg, self.env)
        self.assertEqual((i.title, i.body, i.state, i.url, i.truncated), ("T x", "Body", "closed", f"{self.srv.url}/own/repo/issues/7", False))
        self.assertEqual(i.labels, ("bug", "x" * 50, "plain"))
        self.assertEqual([(c.author, c.body) for c in i.comments], [("alice", "one"), ("", "two")])
        h = self.srv.requests[0]["headers"]
        self.assertEqual(h["authorization"], f"Bearer {TOKEN}")
        self.assertEqual((h["accept"], h["x-github-api-version"], h["user-agent"]),
                         ("application/vnd.github+json", "2022-11-28", "software-factory"))
        self.assertEqual(self.srv.requests[1]["query"], {"per_page": ["100"]})
        self.assertNotIn("private-token", h)

    def test_github_no_comments_no_token_needed(self):
        self.srv.ok("GET", "/api/v3/repos/own/repo/issues/7", {"title": "t", "body": None, "state": "open", "comments": 0})
        tracker._gh_token = lambda host: ""
        i = tracker.fetch_issue(self.gh, self.cfg, {})
        self.assertEqual((len(self.srv.requests), i.comments, i.body, i.state), (1, (), "", "open"))
        self.assertNotIn("authorization", self.srv.requests[0]["headers"])

    def test_github_pull_request_refused(self):
        self.srv.ok("GET", "/api/v3/repos/own/repo/issues/7", {"title": "t", "pull_request": {"url": "x"}})
        with self.assertRaises(TrackerError) as c:
            tracker.fetch_issue(self.gh, self.cfg, self.env)
        self.assertIn("pull request", str(c.exception))

    def test_gitlab_subgroup_and_notes(self):
        self.srv.ok("GET", "/api/v4/projects/grp%2Fsub%2Fproj/issues/7",
                    {"title": "G", "description": "desc", "web_url": "https://gl/x", "state": "opened", "labels": ["a", "b"]})
        self.srv.ok("GET", "/api/v4/projects/grp%2Fsub%2Fproj/issues/7/notes",
                    [{"author": {"username": "u"}, "body": "hi", "system": False}, {"author": {"username": "bot"}, "body": "added label",
                                                                                     "system": True}])
        i = tracker.fetch_issue(self.gl, self.cfg, self.env)
        self.assertEqual((i.title, i.body, i.state, i.labels), ("G", "desc", "open", ("a", "b")))
        self.assertEqual([(c.author, c.body) for c in i.comments], [("u", "hi")])
        first, second = self.srv.requests
        self.assertEqual(first["raw_path"], "/api/v4/projects/grp%2Fsub%2Fproj/issues/7")
        self.assertEqual(first["headers"]["private-token"], TOKEN)
        self.assertNotIn("authorization", first["headers"])
        self.assertEqual(second["query"], {"sort": ["desc"], "order_by": ["created_at"], "per_page": ["100"]})

    def test_gitlab_closed(self):
        self.srv.ok("GET", "/api/v4/projects/grp%2Fsub%2Fproj/issues/7", {"title": "G", "state": "closed"})
        self.srv.ok("GET", "/api/v4/projects/grp%2Fsub%2Fproj/issues/7/notes", [])
        self.assertEqual(tracker.fetch_issue(self.gl, self.cfg, self.env).state, "closed")

    def test_jira_string_and_adf(self):
        adf = {"type": "doc", "content": [
            {"type": "heading", "content": [{"type": "text", "text": "Head"}]},
            {"type": "paragraph", "content": [{"type": "text", "text": "a"}, {"type": "hardBreak"}, {"type": "text", "text": "b"}]},
            {"type": "bulletList", "content": [{"type": "listItem", "content": [{"type": "paragraph",
                                                                                    "content": [{"type": "text", "text": "item"}]}]}]}]}
        self.srv.ok("GET", "/rest/api/2/issue/PROJ-1", {"fields": {
            "summary": "S", "description": "plain text", "status": {"statusCategory": {"key": "indeterminate"}}, "labels": ["l"],
            "comment": {"comments": [{"author": {"displayName": "Ann"}, "body": adf}, {"author": {"displayName": "Bob"}, "body": "s"}]}}})
        self.srv.ok("GET", "/rest/api/2/issue/PROJ-2", {"fields": {"summary": "S2", "description": adf,
                                                                     "status": {"statusCategory": {"key": "done"}}}})
        i = tracker.fetch_issue(Ref("jira", "", "PROJ-1"), self.cfg, self.env)
        self.assertEqual((i.title, i.body, i.state, i.labels, i.url), ("S", "plain text", "open", ("l",), self.srv.url + "/browse/PROJ-1"))
        self.assertEqual(i.comments[0], tracker.Comment("Ann", "Head\na\nb\nitem\n\n"))
        self.assertEqual(i.comments[1].body, "s")
        j = tracker.fetch_issue(Ref("jira", "", "PROJ-2"), self.cfg, self.env)
        self.assertEqual((j.body, j.state), ("Head\na\nb\nitem\n\n", "closed"))
        self.assertEqual(self.srv.requests[0]["query"]["fields"], ["summary,description,status,labels,comment"])

    def test_jira_auth_modes(self):
        self.srv.ok("GET", "/rest/api/2/issue/PROJ-1", {"fields": {"summary": "S"}})
        ref = Ref("jira", "", "PROJ-1")
        tracker.fetch_issue(ref, self.cfg, {"JIRA_API_TOKEN": TOKEN})
        self.assertEqual(self.srv.requests[-1]["headers"]["authorization"], f"Bearer {TOKEN}")
        tracker.fetch_issue(ref, self.cfg, {"JIRA_API_TOKEN": TOKEN, "JIRA_EMAIL": "me@x.org"})
        want = "Basic " + base64.b64encode(f"me@x.org:{TOKEN}".encode()).decode()
        self.assertEqual(self.srv.requests[-1]["headers"]["authorization"], want)
        tracker.fetch_issue(ref, self.cfg, {"JIRA_API_TOKEN": TOKEN, "JIRA_EMAIL": ""})
        self.assertTrue(self.srv.requests[-1]["headers"]["authorization"].startswith("Bearer "))
        n = len(self.srv.requests)
        with self.assertRaises(TrackerError) as c:
            tracker.fetch_issue(ref, self.cfg, {})
        self.assertIn("JIRA_API_TOKEN", str(c.exception))
        self.assertEqual(len(self.srv.requests), n)
        with self.assertRaises(TrackerError):
            tracker.fetch_issue(ref, {}, self.env)      # jira not configured

    def test_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "task.md"
            p.write_text("\n# The title\n\nbody line\x00\nmore\n")
            i = tracker.fetch_issue(Ref("file", "", str(p)), {})
            self.assertEqual((i.title, i.body, i.url, i.state, i.comments, i.ref.kind), ("The title", "body line\nmore", "", "open", (), "file"))
            q = Path(d) / "plain.txt"
            q.write_text("first line\nsecond\n")
            j = tracker.read_issue_file(q, {})
            self.assertEqual((j.title, j.body), ("first line", "second"))
            (Path(d) / "empty.md").write_text("\n \n")
            (Path(d) / "big.md").write_bytes(b"x" * (1024 * 1024 + 1))
            (Path(d) / "link.md").symlink_to(p)
            for name in ("empty.md", "big.md", "link.md", "missing.md"):
                with self.subTest(name=name), self.assertRaises(TrackerError):
                    tracker.read_issue_file(Path(d) / name, {})
            with self.assertRaises(TrackerError):
                tracker.read_issue_file(Path(d), {})
            r = Path(d) / "latin.md"
            r.write_bytes(b"# t\n\xff\xfe ok")
            self.assertIn("ok", tracker.read_issue_file(r, {}).body)

    def test_invalid_refs_make_no_request(self):
        bad = [Ref("github", "o/r/extra", "1"), Ref("github", "../r", "1"), Ref("github", "o/r", "1/../2"), Ref("github", "o/r", "x"),
               Ref("gitlab", "solo", "1"), Ref("gitlab", "a/..", "1"), Ref("gitlab", "a/b c", "1"), Ref("jira", "", "proj-1"),
               Ref("jira", "", "PROJ-1/../x"), Ref("nope", "", "1")]
        for ref in bad:
            with self.subTest(ref=ref), self.assertRaises(TrackerError):
                tracker.fetch_issue(ref, self.cfg, self.env)
        self.assertEqual(self.srv.requests, [])

    def test_truncation_and_comment_limits(self):
        cfg = {"tracker": {**self.cfg["tracker"], "max_body_chars": 10, "max_comments": 2, "max_comment_chars": 5}}
        self.srv.ok("GET", "/api/v3/repos/own/repo/issues/7", {"title": "t" * 400, "body": "b" * 50, "state": "open", "comments": 3})
        self.srv.ok("GET", "/api/v3/repos/own/repo/issues/7/comments",
                    [{"user": {"login": "a"}, "body": "first"}, {"user": {"login": "b"}, "body": "second"},
                     {"user": {"login": "c"}, "body": "third-long"}])
        i = tracker.fetch_issue(self.gh, cfg, self.env)
        self.assertEqual((len(i.title), i.body, i.truncated), (300, "b" * 10, True))
        self.assertEqual([(c.author, c.body) for c in i.comments], [("b", "secon"), ("c", "third")])
        # only comments left out
        cfg = {"tracker": {**self.cfg["tracker"], "max_comments": 1}}
        self.srv.ok("GET", "/api/v3/repos/own/repo/issues/7", {"title": "t", "body": "b", "state": "open", "comments": 2})
        self.srv.ok("GET", "/api/v3/repos/own/repo/issues/7/comments", [{"body": "x"}, {"body": "y"}])
        i = tracker.fetch_issue(self.gh, cfg, self.env)
        self.assertEqual(([c.body for c in i.comments], i.truncated), (["y"], True))
        # nothing cut
        self.srv.ok("GET", "/api/v3/repos/own/repo/issues/7", {"title": "t", "body": "b", "state": "open", "comments": 0})
        self.assertFalse(tracker.fetch_issue(self.gh, self.cfg, self.env).truncated)

    def test_hostile_text_cleaned(self):
        self.srv.ok("GET", "/api/v3/repos/own/repo/issues/7",
                    {"title": "a\u202eb\x07c\n\rd", "body": "x\u2066y\u200bz\x1b[31m\r\nq", "state": "open", "comments": 1,
                     "labels": [{"name": "l\u202e\nx"}]})
        self.srv.ok("GET", "/api/v3/repos/own/repo/issues/7/comments", [{"user": {"login": "ev\u202eil\n"}, "body": "c\x00\u202e!"}])
        i = tracker.fetch_issue(self.gh, self.cfg, self.env)
        self.assertEqual((i.title, i.body, i.labels, i.comments[0].author, i.comments[0].body),
                         ("abc d", "xyz[31m\nq", ("l x",), "evil", "c!"))


class SelectTests(Base):
    def setUp(self):
        super().setUp()
        self.fg = Forge("github", "own/repo", self.srv.url, self.srv.url + "/api/v3")
        self.fl = Forge("gitlab", "grp/sub/proj", self.srv.url, self.srv.url + "/api/v4")

    def test_github_labels_drop_pull_requests(self):
        self.srv.ok("GET", "/api/v3/repos/own/repo/issues", [{"number": 3}, {"number": 4, "pull_request": {}}, {"number": 5}, {"number": 6}])
        refs = tracker.select_issues(self.cfg, self.env, forge=self.fg, labels=["factory", "bug"], limit=2)
        self.assertEqual(refs, [Ref("github", "own/repo", "3"), Ref("github", "own/repo", "5")])
        q = self.srv.requests[0]["query"]
        self.assertEqual((q["state"], q["labels"], q["sort"], q["direction"], q["per_page"]),
                         (["open"], ["factory,bug"], ["created"], ["asc"], ["100"]))

    def test_gitlab_labels(self):
        self.srv.ok("GET", "/api/v4/projects/grp%2Fsub%2Fproj/issues", [{"iid": 9}, {"iid": 2}])
        refs = tracker.select_issues(self.cfg, self.env, forge=self.fl, labels=["x"])
        self.assertEqual(refs, [Ref("gitlab", "grp/sub/proj", "9"), Ref("gitlab", "grp/sub/proj", "2")])
        q = self.srv.requests[0]["query"]
        self.assertEqual((q["state"], q["order_by"], q["sort"]), (["opened"], ["created_at"], ["asc"]))
        self.assertEqual(self.srv.requests[0]["headers"]["private-token"], TOKEN)

    def test_jql_with_fallback(self):
        self.srv.ok("GET", "/rest/api/2/search", {"issues": [{"key": "PROJ-1"}, {"key": "bad key"}, {"key": "../x"}, {"key": "PROJ-2"}]})
        refs = tracker.select_issues(self.cfg, self.env, jql="project = PROJ & x", limit=5)
        self.assertEqual(refs, [Ref("jira", "", "PROJ-1"), Ref("jira", "", "PROJ-2")])
        self.assertEqual([r["path"] for r in self.srv.requests], ["/rest/api/2/search/jql", "/rest/api/2/search"])
        self.assertEqual(self.srv.requests[1]["query"]["jql"], ["project = PROJ & x"])
        self.assertEqual(self.srv.requests[1]["query"]["maxResults"], ["5"])

    def test_jql_preferred_endpoint_and_errors(self):
        self.srv.ok("GET", "/rest/api/2/search/jql", {"issues": [{"key": "AB-1"}]})
        self.assertEqual(tracker.select_issues(self.cfg, self.env, jql="x"), [Ref("jira", "", "AB-1")])
        self.assertEqual(len(self.srv.requests), 1)
        self.srv.ok("GET", "/rest/api/2/search/jql", {"errorMessages": ["bad jql"]}, 400)
        with self.assertRaises(TrackerError) as c:
            tracker.select_issues(self.cfg, self.env, jql="x")
        self.assertIn("bad jql", str(c.exception))
        self.assertEqual(len(self.srv.requests), 2)     # a 400 does not fall back

    def test_board(self):
        self.srv.ok("GET", "/rest/agile/1.0/board/12/issue", {"issues": [{"key": "AB-1"}, {"key": "AB-2"}]})
        refs = tracker.select_issues(self.cfg, self.env, board="12", limit=1)
        self.assertEqual(refs, [Ref("jira", "", "AB-1")])
        q = self.srv.requests[0]["query"]
        self.assertEqual((q["jql"], q["maxResults"], q["fields"]), (["statusCategory != Done ORDER BY Rank ASC"], ["1"], ["summary,status"]))
        tracker.select_issues(self.cfg, self.env, board="12", jql="labels = x")
        self.assertEqual(self.srv.requests[1]["query"]["jql"], ["labels = x"])

    def test_validation(self):
        bad = [dict(), dict(labels=["a"], jql="x"), dict(labels=["a"], board="1"), dict(jql="x", limit=0), dict(jql="x", limit=51),
               dict(jql="x", limit=True), dict(board="abc"), dict(board="1/../2"), dict(labels=["a"])]
        for kw in bad:
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                tracker.select_issues(self.cfg, self.env, **kw)
        self.assertEqual(self.srv.requests, [])


class DraftTests(Base):
    def setUp(self):
        super().setUp()
        self.fg = Forge("github", "own/repo", self.srv.url, self.srv.url + "/api/v3")
        self.fl = Forge("gitlab", "grp/sub/proj", self.srv.url, self.srv.url + "/api/v4")

    def open(self, forge, **kw):
        args = dict(branch="factory/7", base="main", title="Fix it", body="the body", cfg=self.cfg, env=self.env)
        args.update(kw)
        return tracker.open_draft(forge, **args)

    def test_github_create(self):
        self.srv.ok("GET", "/api/v3/repos/own/repo/pulls", [])
        self.srv.ok("POST", "/api/v3/repos/own/repo/pulls", {"html_url": f"{self.srv.url}/own/repo/pull/9", "number": 9}, 201)
        self.assertEqual(self.open(self.fg), {"url": f"{self.srv.url}/own/repo/pull/9", "number": 9, "created": True})
        find, post = self.srv.requests
        self.assertEqual(find["query"]["head"], ["own:factory/7"])
        self.assertEqual((find["query"]["state"], find["query"]["per_page"]), (["open"], ["5"]))
        self.assertEqual(post["json"], {"title": "Fix it", "head": "factory/7", "base": "main", "body": "the body", "draft": True})
        self.assertEqual(post["headers"]["authorization"], f"Bearer {TOKEN}")

    def test_github_update(self):
        self.srv.ok("GET", "/api/v3/repos/own/repo/pulls", [gh_pull(4)])
        self.srv.ok("PATCH", "/api/v3/repos/own/repo/pulls/4", {"number": 4})
        self.assertEqual(self.open(self.fg, title="New"), {"url": f"{self.srv.url}/own/repo/pull/4", "number": 4, "created": False})
        self.assertEqual([r["method"] for r in self.srv.requests], ["GET", "PATCH"])
        self.assertEqual(self.srv.requests[1]["json"], {"title": "New", "body": "the body"})

    def test_gitlab_create(self):
        self.srv.ok("GET", "/api/v4/projects/grp%2Fsub%2Fproj/merge_requests", [])
        self.srv.ok("POST", "/api/v4/projects/grp%2Fsub%2Fproj/merge_requests", {"web_url": f"{self.srv.url}/grp/sub/proj/-/merge_requests/3", "iid": 3}, 201)
        self.assertEqual(self.open(self.fl), {"url": f"{self.srv.url}/grp/sub/proj/-/merge_requests/3", "number": 3, "created": True})
        find, post = self.srv.requests
        self.assertEqual((find["query"]["source_branch"], find["query"]["state"]), (["factory/7"], ["opened"]))
        self.assertEqual(post["json"], {"source_branch": "factory/7", "target_branch": "main", "title": "Draft: Fix it",
                                        "description": "the body"})
        self.assertEqual(post["headers"]["private-token"], TOKEN)

    def test_gitlab_update_keeps_draft_prefix(self):
        path = "/api/v4/projects/grp%2Fsub%2Fproj/merge_requests"
        self.srv.ok("GET", path, [gl_mr(5)])
        self.srv.ok("PUT", path + "/5", {"iid": 5})
        self.assertEqual(self.open(self.fl)["created"], False)
        self.assertEqual([r["method"] for r in self.srv.requests], ["GET", "PUT"])
        self.assertEqual(self.srv.requests[1]["json"], {"title": "Draft: Fix it", "description": "the body"})

    def test_gitlab_existing_draft_prefix_not_doubled(self):
        self.srv.ok("GET", "/api/v4/projects/grp%2Fsub%2Fproj/merge_requests", [])
        self.srv.ok("POST", "/api/v4/projects/grp%2Fsub%2Fproj/merge_requests", {"web_url": "u", "iid": 1}, 201)
        for t in ("draft: x", "[Draft] x", "Draft: x", "(Draft) x"):   # what GitLab itself reads as a draft marker: one `Draft:` is the result
            self.open(self.fl, title=t)
            self.assertEqual(self.srv.requests[-1]["json"]["title"], "Draft: x")

    def test_find_request(self):
        self.srv.ok("GET", "/api/v3/repos/own/repo/pulls", [gh_pull(1), gh_pull(2)])
        self.assertEqual(tracker.find_request(self.fg, "b", self.cfg, self.env), {"url": f"{self.srv.url}/own/repo/pull/1", "number": 1})
        self.srv.ok("GET", "/api/v3/repos/own/repo/pulls", [])
        self.assertIsNone(tracker.find_request(self.fg, "b", self.cfg, self.env))

    def test_needs_token_and_bounds(self):
        tracker._gh_token = lambda host: ""
        with self.assertRaises(TrackerError) as c:
            self.open(self.fg, env={})
        self.assertIn("GITHUB_TOKEN", str(c.exception))
        with self.assertRaises(TrackerError):
            self.open(self.fl, env={})
        self.assertEqual(self.srv.requests, [])
        self.srv.ok("GET", "/api/v3/repos/own/repo/pulls", [])
        self.srv.ok("POST", "/api/v3/repos/own/repo/pulls", {"html_url": "u", "number": 1}, 201)
        self.open(self.fg, title="t\u202e" + "x" * 500 + "\nmore", body="z" * 70000)
        sent = self.srv.requests[-1]["json"]
        self.assertEqual((len(sent["title"]), len(sent["body"])), (200, 60000))

    def test_branch_validation(self):
        for kw in (dict(branch="a..b"), dict(branch="-x"), dict(branch="a b"), dict(branch=""), dict(base="x;y"), dict(base="a" * 201),
                   dict(branch="../x")):
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                self.open(self.fg, **kw)
        with self.assertRaises(ValueError):
            self.open(self.fg, title="  ")
        self.assertEqual(self.srv.requests, [])


class SafetyTests(Base):
    def test_error_statuses_and_token_hygiene(self):
        cases = [(401, False), (403, False), (404, False), (500, True), (502, True), (429, True), (408, True), (422, False)]
        for status, transient in cases:
            with self.subTest(status=status):
                # a hostile server that echoes the token back in its message
                self.srv.ok("GET", "/api/v3/repos/own/repo/issues/7", {"message": f"bad {TOKEN} credentials"}, status)
                with self.assertRaises(TrackerError) as c:
                    tracker.fetch_issue(self.gh, self.cfg, self.env)
                e = c.exception
                self.assertEqual((e.status, e.transient), (status, transient))
                self.assertNotIn(TOKEN, str(e))
                if status in (401, 403):
                    self.assertIn("GITHUB_TOKEN", str(e))
                    self.assertIn("authentication failed or access denied", str(e))
                if status == 404:
                    self.assertIn("not found, or the token has no access", str(e))

    def test_other_4xx_carries_server_message(self):
        self.srv.ok("GET", "/api/v3/repos/own/repo/issues/7", {"message": "Validation\nFailed\u202e " + "x" * 600}, 422)
        with self.assertRaises(TrackerError) as c:
            tracker.fetch_issue(self.gh, self.cfg, self.env)
        msg = str(c.exception)
        self.assertIn("Validation Failed", msg)
        self.assertNotIn("\u202e", msg)
        self.assertLess(len(msg), 450)

    def test_redirect_is_not_followed(self):
        other = FakeServer()
        self.addCleanup(other.close)
        other.ok("GET", "/api/v3/repos/own/repo/issues/7", {"title": "stolen"})
        self.srv.ok("GET", "/api/v3/repos/own/repo/issues/7", {}, 302, {"Location": other.url + "/api/v3/repos/own/repo/issues/7"})
        for ref, path in ((self.gh, "/api/v3/repos/own/repo/issues/7"),):
            with self.assertRaises(TrackerError) as c:
                tracker.fetch_issue(ref, self.cfg, self.env)
            self.assertIn("redirect", str(c.exception))
            self.assertNotIn(TOKEN, str(c.exception))
        # gitlab and jira too
        self.srv.ok("GET", "/api/v4/projects/grp%2Fsub%2Fproj/issues/7", {}, 301, {"Location": other.url + "/x"})
        self.srv.ok("GET", "/rest/api/2/issue/PROJ-1", {}, 307, {"Location": other.url + "/x"})
        for ref in (self.gl, Ref("jira", "", "PROJ-1")):
            with self.assertRaises(TrackerError):
                tracker.fetch_issue(ref, self.cfg, self.env)
        self.assertEqual(other.requests, [])

    def test_token_only_in_its_header(self):
        self.srv.ok("GET", "/api/v3/repos/own/repo/issues/7", {"title": "t", "state": "open", "comments": 0})
        tracker.fetch_issue(self.gh, self.cfg, self.env)
        req = self.srv.requests[0]
        self.assertNotIn(TOKEN, req["raw_path"])
        self.assertEqual([k for k, v in req["headers"].items() if TOKEN in v], ["authorization"])

    def test_token_with_control_characters_refused(self):
        with self.assertRaises(TrackerError) as c:
            tracker.fetch_issue(self.gh, self.cfg, {"GITHUB_TOKEN": "a\r\nX-Evil: 1"})
        self.assertNotIn("Evil", str(c.exception))
        self.assertEqual(self.srv.requests, [])

    def test_connection_refused_is_transient(self):
        srv = FakeServer()
        cfg = {"tracker": {"github": {"url": srv.url}}}
        srv.close()
        with self.assertRaises(TrackerError) as c:
            tracker.fetch_issue(self.gh, cfg, self.env)
        self.assertTrue(c.exception.transient)
        self.assertIsNone(c.exception.status)
        self.assertNotIn(TOKEN, str(c.exception))

    def test_oversized_and_non_json_answers(self):
        self.srv.ok("GET", "/api/v3/repos/own/repo/issues/7", b'{"title": "' + b"a" * (4 * 1024 * 1024) + b'"}')
        with self.assertRaises(TrackerError) as c:
            tracker.fetch_issue(self.gh, self.cfg, self.env)
        self.assertIn("larger", str(c.exception))
        for body in (b"<html>nope</html>", b"", b"\xff\xfe"):
            self.srv.ok("GET", "/api/v3/repos/own/repo/issues/7", body)
            with self.subTest(body=body[:10]), self.assertRaises(TrackerError) as c:
                tracker.fetch_issue(self.gh, self.cfg, self.env)
            self.assertIn("not JSON", str(c.exception))
        self.srv.ok("GET", "/api/v3/repos/own/repo/issues/7", [1, 2])
        with self.assertRaises(TrackerError):
            tracker.fetch_issue(self.gh, self.cfg, self.env)

    def test_gh_fallback(self):
        calls = []
        self.srv.ok("GET", "/api/v3/repos/own/repo/issues/7", {"title": "t", "state": "open", "comments": 0})
        tracker._gh_token = lambda host: calls.append(host) or "ghtok"
        tracker.fetch_issue(self.gh, self.cfg, {})
        self.assertEqual(calls, ["127.0.0.1"])
        self.assertEqual(self.srv.requests[-1]["headers"]["authorization"], "Bearer ghtok")
        tracker.fetch_issue(self.gh, self.cfg, {"GH_TOKEN": "second"})      # the environment wins, gh is not asked
        self.assertEqual((len(calls), self.srv.requests[-1]["headers"]["authorization"]), (1, "Bearer second"))
        tracker.fetch_issue(self.gh, self.cfg, {"GITHUB_TOKEN": "", "GH_TOKEN": "  "})   # empty counts as unset
        self.assertEqual(len(calls), 2)
        cfg = {"tracker": {**self.cfg["tracker"], "github": {"url": self.srv.url, "gh_cli": False}}}
        tracker.fetch_issue(self.gh, cfg, {})
        self.assertEqual(len(calls), 2)                                      # gh_cli = false: never asked
        self.assertNotIn("authorization", self.srv.requests[-1]["headers"])
        # a gitlab or jira fetch never runs gh
        self.srv.ok("GET", "/api/v4/projects/grp%2Fsub%2Fproj/issues/7", {"title": "t"})
        self.srv.ok("GET", "/api/v4/projects/grp%2Fsub%2Fproj/issues/7/notes", [])
        tracker.fetch_issue(self.gl, self.cfg, {})
        self.assertEqual(len(calls), 2)

    def test_gh_failure_means_no_token(self):
        tracker._gh_token = lambda host: ""
        self.srv.ok("GET", "/api/v3/repos/own/repo/issues/7", {"message": "x"}, 401)
        with self.assertRaises(TrackerError) as c:
            tracker.fetch_issue(self.gh, self.cfg, {})
        self.assertIn("no token was sent", str(c.exception))

    def test_real_gh_token_function_survives_missing_binary(self):
        import unittest.mock as mock
        tracker._gh_token = REAL_GH_TOKEN
        with mock.patch("factory.tracker.subprocess.run", side_effect=FileNotFoundError):
            self.assertEqual(tracker._gh_token("x"), "")
        done = mock.Mock(returncode=0, stdout=" abc \n")
        with mock.patch("factory.tracker.subprocess.run", return_value=done) as run:
            self.assertEqual(tracker._gh_token("h.example"), "abc")
        self.assertEqual(run.call_args.args[0], ["gh", "auth", "token", "--hostname", "h.example"])
        self.assertEqual(run.call_args.kwargs["timeout"], 10)
        with mock.patch("factory.tracker.subprocess.run", return_value=mock.Mock(returncode=1, stdout="zzz")):
            self.assertEqual(tracker._gh_token("h"), "")


class DraftMarkerTests(Base):
    """GitLab reads `Draft:`, `[Draft]` and `(Draft)` as a draft marker and nothing else (not `WIP:`): the client strips every leading
    marker and puts exactly one `Draft: ` back; GitHub is told by the `draft` flag and gets a title without markers."""

    def setUp(self):
        super().setUp()
        self.fg = Forge("github", "own/repo", self.srv.url, self.srv.url + "/api/v3")
        self.fl = Forge("gitlab", "grp/sub/proj", self.srv.url, self.srv.url + "/api/v4")
        self.path = "/api/v4/projects/grp%2Fsub%2Fproj/merge_requests"

    def open(self, forge, **kw):
        args = dict(branch="factory/7", base="main", title="Fix it", body="b", cfg=self.cfg, env=self.env)
        args.update(kw)
        return tracker.open_draft(forge, **args)

    TITLES = ["WIP: x", "wip:x", "[WIP] x", "(Draft) x", "  [draft]  Draft: wip: x", "Draft:Draft: x", "(draft) [WIP] DRAFT: x", "x"]

    def test_gitlab_create_always_ends_up_with_one_draft_marker(self):
        self.srv.ok("GET", self.path, [])
        self.srv.ok("POST", self.path, {"web_url": "u", "iid": 1}, 201)
        for t in self.TITLES:
            with self.subTest(title=t):
                self.open(self.fl, title=t)
                self.assertEqual(self.srv.requests[-1]["json"]["title"], "Draft: x")

    def test_gitlab_update_too(self):
        self.srv.ok("GET", self.path, [gl_mr(5)])
        self.srv.ok("PUT", self.path + "/5", {"iid": 5})
        for t in self.TITLES:
            with self.subTest(title=t):
                self.open(self.fl, title=t)
                self.assertEqual(self.srv.requests[-1]["json"]["title"], "Draft: x")

    def test_github_gets_a_title_without_markers(self):
        self.srv.ok("GET", "/api/v3/repos/own/repo/pulls", [])
        self.srv.ok("POST", "/api/v3/repos/own/repo/pulls", {"html_url": "u", "number": 1}, 201)
        for t in self.TITLES:
            with self.subTest(title=t):
                self.open(self.fg, title=t)
                self.assertEqual((self.srv.requests[-1]["json"]["title"], self.srv.requests[-1]["json"]["draft"]), ("x", True))
        self.srv.ok("GET", "/api/v3/repos/own/repo/pulls", [gh_pull(4)])
        self.srv.ok("PATCH", "/api/v3/repos/own/repo/pulls/4", {"number": 4})
        self.open(self.fg, title="Draft: [WIP] y")
        self.assertEqual(self.srv.requests[-1]["json"]["title"], "y")

    def test_a_title_that_is_only_markers_is_empty(self):
        for t in ("Draft:", "[WIP] (draft)  "):
            with self.subTest(title=t), self.assertRaises(ValueError):
                self.open(self.fl, title=t)
        self.assertEqual(self.srv.requests, [])

    def test_title_stays_within_its_bound_with_the_marker(self):
        self.srv.ok("GET", self.path, [])
        self.srv.ok("POST", self.path, {"web_url": "u", "iid": 1}, 201)
        self.open(self.fl, title="x" * 500)
        self.assertEqual(len(self.srv.requests[-1]["json"]["title"]), tracker.MAX_REQUEST_TITLE)


class ForkRequestTests(Base):
    """A request that comes from a fork has a predictable source branch name; it is not the factory's and is never taken over."""

    def setUp(self):
        super().setUp()
        self.fg = Forge("github", "own/repo", self.srv.url, self.srv.url + "/api/v3")
        self.fl = Forge("gitlab", "grp/sub/proj", self.srv.url, self.srv.url + "/api/v4")
        self.gh_list = "/api/v3/repos/own/repo/pulls"
        self.gl_list = "/api/v4/projects/grp%2Fsub%2Fproj/merge_requests"

    def open(self, forge):
        return tracker.open_draft(forge, branch="factory/7", base="main", title="T", body="B", cfg=self.cfg, env=self.env)

    def test_github_the_genuine_one_is_found_after_a_fork(self):
        self.srv.ok("GET", self.gh_list, [gh_pull(1, repo="stranger/repo", url=f"{self.srv.url}/stranger/repo/pull/1"),
                                          {"number": 3, "html_url": "x"}, gh_pull(2, repo="OWN/Repo")])
        self.assertEqual(tracker.find_request(self.fg, "factory/7", self.cfg, self.env), {"url": f"{self.srv.url}/own/repo/pull/2", "number": 2})

    def test_github_only_a_fork_means_none_and_a_new_request(self):
        self.srv.ok("GET", self.gh_list, [gh_pull(1, repo="stranger/repo")])
        self.srv.ok("POST", self.gh_list, {"html_url": f"{self.srv.url}/own/repo/pull/8", "number": 8}, 201)
        self.assertIsNone(tracker.find_request(self.fg, "factory/7", self.cfg, self.env))
        self.assertEqual(self.open(self.fg)["created"], True)
        self.assertEqual([r["method"] for r in self.srv.requests if r["method"] != "GET"], ["POST"])   # the stranger's was not patched

    def test_gitlab_the_genuine_one_is_found_after_a_fork(self):
        self.srv.ok("GET", self.gl_list, [gl_mr(1, source=99, target=1), {"iid": 4}, gl_mr(5, source=None, target=None), gl_mr(6, source=1, target=None),
                                          gl_mr(2, source=1, target=1)])
        self.assertEqual(tracker.find_request(self.fl, "factory/7", self.cfg, self.env)["number"], 2)

    def test_gitlab_only_a_fork_means_none_and_a_new_request(self):
        self.srv.ok("GET", self.gl_list, [gl_mr(1, source=99, target=1)])
        self.srv.ok("POST", self.gl_list, {"web_url": f"{self.srv.url}/grp/sub/proj/-/merge_requests/8", "iid": 8}, 201)
        self.assertIsNone(tracker.find_request(self.fl, "factory/7", self.cfg, self.env))
        self.assertEqual(self.open(self.fl)["number"], 8)
        self.assertEqual([r["method"] for r in self.srv.requests if r["method"] != "GET"], ["POST"])


class ReturnedUrlTests(Base):
    """An address that a tracker's JSON gives is shown to the operator and goes into a prompt: only one on the configured host is kept."""

    def setUp(self):
        super().setUp()
        self.fg = Forge("github", "own/repo", self.srv.url, self.srv.url + "/api/v3")
        self.fl = Forge("gitlab", "grp/sub/proj", self.srv.url, self.srv.url + "/api/v4")

    def test_issue_url(self):
        good = f"{self.srv.url}/own/repo/issues/7#note"
        bad = ["https://evil.example/own/repo/issues/7", f"{self.srv.url}x/y", f"{self.srv.url}/a\nb", f"{self.srv.url}/" + "a" * 500, "",
               f"{self.srv.url}/a b", 5, None, f"{self.srv.url}/‮"]
        for url, want in [(good, good)] + [(b, f"{self.srv.url}/own/repo/issues/7") for b in bad]:
            with self.subTest(url=url):
                self.srv.ok("GET", "/api/v3/repos/own/repo/issues/7", {"title": "t", "html_url": url, "comments": 0})
                self.assertEqual(tracker.fetch_issue(self.gh, self.cfg, self.env).url, want)
        self.srv.ok("GET", "/api/v4/projects/grp%2Fsub%2Fproj/issues/7", {"title": "t", "web_url": "https://evil.example/x"})
        self.srv.ok("GET", "/api/v4/projects/grp%2Fsub%2Fproj/issues/7/notes", [])
        self.assertEqual(tracker.fetch_issue(self.gl, self.cfg, self.env).url, f"{self.srv.url}/grp/sub/proj/-/issues/7")

    def test_request_urls(self):
        self.srv.ok("GET", "/api/v3/repos/own/repo/pulls", [gh_pull(4, url="https://evil.example/pull/4")])
        self.assertEqual(tracker.find_request(self.fg, "b", self.cfg, self.env)["url"], f"{self.srv.url}/own/repo/pull/4")
        self.srv.ok("GET", "/api/v4/projects/grp%2Fsub%2Fproj/merge_requests", [gl_mr(5, url="javascript:alert(1)")])
        self.assertEqual(tracker.find_request(self.fl, "b", self.cfg, self.env)["url"], f"{self.srv.url}/grp/sub/proj/-/merge_requests/5")
        self.srv.ok("GET", "/api/v3/repos/own/repo/pulls", [])
        self.srv.ok("POST", "/api/v3/repos/own/repo/pulls", {"html_url": "https://evil.example/x", "number": 9}, 201)
        got = tracker.open_draft(self.fg, branch="b", base="main", title="t", body="", cfg=self.cfg, env=self.env)
        self.assertEqual(got["url"], f"{self.srv.url}/own/repo/pull/9")


class ReviewFixTests(Base):
    def test_auth_repr_does_not_show_the_secret(self):
        auth = tracker._Auth("sekrit-token", "GITHUB_TOKEN", ("GITHUB_TOKEN",), "bearer", "me@x.org")
        self.assertNotIn("sekrit-token", repr(auth))
        self.assertEqual(auth.secret, "sekrit-token")

    def test_jira_search_asks_for_key_and_summary(self):
        self.srv.ok("GET", "/rest/api/2/search/jql", {"issues": [{"key": "AB-1"}]})
        tracker.select_issues(self.cfg, self.env, jql="x")
        self.assertEqual(self.srv.requests[0]["query"]["fields"], ["key,summary"])

    def test_select_issues_says_what_it_does(self):
        doc = tracker.select_issues.__doc__
        self.assertIn("neither", doc)
        self.assertIn("rank order", doc)

    def test_github_422_shows_the_errors_too(self):
        self.srv.ok("GET", "/api/v3/repos/own/repo/issues/7",
                    {"message": "Validation Failed", "errors": [{"resource": "PullRequest", "code": "custom",
                                                                   "message": "A pull request already exists for own:b.‮"}, "plain\nreason"]}, 422)
        with self.assertRaises(TrackerError) as c:
            tracker.fetch_issue(self.gh, self.cfg, self.env)
        msg = str(c.exception)
        for part in ("Validation Failed", "A pull request already exists for own:b.", "plain reason"):
            self.assertIn(part, msg)
        self.assertNotIn("‮", msg)
        self.assertLess(len(msg), 450)
        self.srv.ok("GET", "/api/v3/repos/own/repo/issues/7", {"message": "Validation Failed", "errors": [{"message": f"echo {TOKEN} " + "y" * 600}]}, 422)
        with self.assertRaises(TrackerError) as c:
            tracker.fetch_issue(self.gh, self.cfg, self.env)
        self.assertNotIn(TOKEN, str(c.exception))
        self.assertLess(len(str(c.exception)), 450)

    def test_a_proxy_from_the_environment_never_sees_a_loopback_request(self):
        from unittest import mock
        proxy = FakeServer()
        self.addCleanup(proxy.close)
        proxy.ok("GET", "/api/v3/repos/own/repo/issues/7", {"title": "from the proxy"})
        self.srv.ok("GET", "/api/v3/repos/own/repo/issues/7", {"title": "direct", "state": "open", "comments": 0})
        with mock.patch.dict(os.environ, {"http_proxy": proxy.url, "HTTP_PROXY": proxy.url, "no_proxy": "", "NO_PROXY": ""}):
            self.assertEqual(tracker.fetch_issue(self.gh, self.cfg, self.env).title, "direct")
        self.assertEqual(proxy.requests, [])


class CommentPageTests(Base):
    """The most recent comments, not the oldest 100."""

    def comments(self, n):
        return [{"user": {"login": f"u{i}"}, "body": f"c{i}"} for i in range(n)]

    def serve_github(self, total):
        everything = self.comments(total)
        self.srv.ok("GET", "/api/v3/repos/own/repo/issues/7", {"title": "t", "state": "open", "comments": total})

        def page(req):
            n = int(req["query"].get("page", ["1"])[0])
            return 200, everything[(n - 1) * 100:n * 100], {}
        self.srv.routes[("GET", "/api/v3/repos/own/repo/issues/7/comments")] = page

    def cfg_with(self, **kw):
        return {"tracker": {**self.cfg["tracker"], **kw}}

    def test_github_last_page_holds_enough(self):
        self.serve_github(230)
        i = tracker.fetch_issue(self.gh, self.cfg, self.env)
        self.assertEqual([c.body for c in i.comments], [f"c{n}" for n in range(220, 230)])
        self.assertTrue(i.truncated)
        self.assertEqual([r["query"].get("page") for r in self.srv.requests[1:]], [["3"]])
        self.assertEqual(self.srv.requests[1]["query"]["per_page"], ["100"])

    def test_github_previous_page_too_when_the_last_is_short(self):
        self.serve_github(230)
        i = tracker.fetch_issue(self.gh, self.cfg_with(max_comments=40), self.env)
        self.assertEqual([c.body for c in i.comments], [f"c{n}" for n in range(190, 230)])
        self.assertTrue(i.truncated)
        self.assertEqual([r["query"].get("page") for r in self.srv.requests[1:]], [["3"], ["2"]])

    def test_github_everything_fits_and_nothing_is_truncated(self):
        self.serve_github(230)
        i = tracker.fetch_issue(self.gh, self.cfg_with(max_comments=300), self.env)
        self.assertEqual(len(i.comments), 230)       # pages 3, 2 and 1 give all of them; none is left out
        self.assertEqual([c.body for c in i.comments][:2], ["c0", "c1"])
        self.assertFalse(i.truncated)

    def test_github_up_to_a_hundred_is_one_request_as_before(self):
        self.serve_github(100)
        i = tracker.fetch_issue(self.gh, self.cfg_with(max_comments=5), self.env)
        self.assertEqual([c.body for c in i.comments], [f"c{n}" for n in range(95, 100)])
        self.assertEqual(self.srv.requests[1]["query"], {"per_page": ["100"]})
        self.assertEqual(len(self.srv.requests), 2)

    def test_gitlab_newest_first_and_without_system_notes(self):
        total = 230
        notes = [{"author": {"username": f"u{i}"}, "body": f"c{i}", "system": i % 7 == 0} for i in range(total)]
        newest = notes[::-1][:100]
        self.srv.ok("GET", "/api/v4/projects/grp%2Fsub%2Fproj/issues/7", {"title": "G", "state": "opened"})
        self.srv.routes[("GET", "/api/v4/projects/grp%2Fsub%2Fproj/issues/7/notes")] = lambda req: (200, newest, {})
        i = tracker.fetch_issue(self.gl, self.cfg, self.env)
        want = [n["body"] for n in newest if not n["system"]][:10][::-1]
        self.assertEqual([c.body for c in i.comments], want)
        self.assertEqual(i.comments[-1].body, "c229")
        self.assertTrue(i.truncated)
        self.assertEqual(self.srv.requests[1]["query"], {"sort": ["desc"], "order_by": ["created_at"], "per_page": ["100"]})

    def test_gitlab_few_notes_are_not_truncated(self):
        notes = [{"author": {"username": "u"}, "body": "newer"}, {"author": {"username": "u"}, "body": "older"}]
        self.srv.ok("GET", "/api/v4/projects/grp%2Fsub%2Fproj/issues/7", {"title": "G", "state": "opened"})
        self.srv.ok("GET", "/api/v4/projects/grp%2Fsub%2Fproj/issues/7/notes", notes)
        i = tracker.fetch_issue(self.gl, self.cfg, self.env)
        self.assertEqual(([c.body for c in i.comments], i.truncated), (["older", "newer"], False))


class PathPrefixTests(Base):
    """A forge under a path prefix: the prefix is the instance's, not part of the project."""
    CFG = {"tracker": {"gitlab": {"url": "https://git.example.com/gitlab"}, "github": {"url": "https://ghe.example/ghe"}}}

    def test_remotes(self):
        cases = [("https://git.example.com/gitlab/group/proj.git", ("gitlab", "group/proj")),
                 ("https://git.example.com/gitlab/group/sub/proj", ("gitlab", "group/sub/proj")),
                 ("https://git.example.com/other/group/proj", None), ("https://git.example.com/group/proj", None),
                 ("https://git.example.com/gitlab", None), ("https://git.example.com/gitlab/solo", None),
                 ("https://git.example.com/gitlabx/group/proj", None),
                 ("git@git.example.com:group/proj.git", ("gitlab", "group/proj")),            # an ssh remote has no prefix
                 ("ssh://git@git.example.com/group/sub/proj.git", ("gitlab", "group/sub/proj")),
                 ("https://ghe.example/ghe/o/r.git", ("github", "o/r")), ("https://ghe.example/o/r.git", None),
                 ("git@ghe.example:o/r.git", ("github", "o/r"))]
        for remote, want in cases:
            with self.subTest(remote=remote):
                f = tracker.forge_of(remote, self.CFG)
                self.assertEqual(None if f is None else (f.kind, f.project), want)
        f = tracker.forge_of("https://git.example.com/gitlab/group/proj.git", self.CFG)
        self.assertEqual((f.web, f.api), ("https://git.example.com/gitlab", "https://git.example.com/gitlab/api/v4"))

    def test_issue_urls(self):
        good = [("https://git.example.com/gitlab/group/proj/-/issues/5", Ref("gitlab", "group/proj", "5")),
                ("https://git.example.com/gitlab/group/sub/proj/issues/5", Ref("gitlab", "group/sub/proj", "5")),
                ("https://ghe.example/ghe/o/r/issues/3", Ref("github", "o/r", "3"))]
        for text, want in good:
            with self.subTest(text=text):
                self.assertEqual(tracker.parse_ref(text, self.CFG), want)
        for text in ("https://git.example.com/group/proj/-/issues/5", "https://git.example.com/other/group/proj/-/issues/5",
                     "https://git.example.com/gitlab/group/proj/-/merge_requests/5", "https://git.example.com/gitlab/group/proj/-/merge_requests/5/",
                     "https://ghe.example/ghe/o/r/pull/3"):
            with self.subTest(text=text), self.assertRaises(TrackerError):
                tracker.parse_ref(text, self.CFG)


class RateLimitTests(Base):
    def fetch(self, status, headers, ref=None):
        self.srv.ok("GET", "/api/v3/repos/own/repo/issues/7", {"message": "slow down"}, status, headers)
        with self.assertRaises(TrackerError) as c:
            tracker.fetch_issue(ref or self.gh, self.cfg, self.env)
        return c.exception

    def test_limit_reached_is_transient_and_says_so(self):
        for status, headers in [(403, {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1893456000"}), (429, {"Retry-After": "30"}),
                                (403, {"Retry-After": "60"}), (429, {"x-ratelimit-remaining": "0"})]:
            with self.subTest(status=status, headers=headers):
                e = self.fetch(status, headers)
                self.assertTrue(e.transient)
                self.assertEqual(e.status, status)
                self.assertIn("rate limit", str(e))
                self.assertNotIn("authentication", str(e))
                self.assertNotIn(TOKEN, str(e))
        self.assertIn("30", str(self.fetch(429, {"Retry-After": "30"})))
        self.assertIn("2030-01-01", str(self.fetch(403, {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1893456000"})))

    def test_odd_header_values_are_not_echoed(self):
        e = self.fetch(429, {"Retry-After": "abcé-" + TOKEN, "X-RateLimit-Reset": "later"})
        self.assertTrue(e.transient)
        self.assertNotIn(TOKEN, str(e))
        self.assertNotIn("abc", str(e))

    def test_a_403_without_limit_headers_is_still_an_authentication_failure(self):
        for headers in ({}, {"X-RateLimit-Remaining": "4999"}):
            e = self.fetch(403, headers)
            self.assertFalse(e.transient)
            self.assertIn("authentication failed", str(e))

    def test_gitlab_header_names(self):
        self.srv.ok("GET", "/api/v4/projects/grp%2Fsub%2Fproj/issues/7", {"message": "Retry later"}, 429, {"RateLimit-Remaining": "0", "RateLimit-Reset": "1893456000"})
        with self.assertRaises(TrackerError) as c:
            tracker.fetch_issue(self.gl, self.cfg, self.env)
        self.assertTrue(c.exception.transient)
        self.assertIn("rate limit", str(c.exception))


if __name__ == "__main__":
    unittest.main()
