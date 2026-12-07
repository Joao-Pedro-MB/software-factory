"""The network client for an issue tracker: read an issue, list the open ones, open or update a draft pull / merge request.

It runs in the orchestrator process, never inside a model session, with the operator's tokens from the environment.
Everything it returns from a tracker was written by strangers and goes into a prompt later, so every text is cleaned
(`clean`: control, format and private-use characters dropped, newlines normalised) and bounded before it leaves here.

Tokens never leave this module's requests: the opener does not follow a redirect (a 3xx is an error, so an Authorization
header cannot be re-sent to another host), a request goes only to `https://` or to a loopback `http://`, an error message
names the tracker and the object but never a header, and a token that a server echoes back is blanked out of its text.
Owner, repository, project, key and number are matched against a pattern before any request, so a hostile reference
cannot reshape a URL. Only the standard library is used."""
from __future__ import annotations

import base64
import http.client
import json
import os
import re
import socket
import stat
import subprocess
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

MAX_TITLE = 300                 # an issue title, one line
MAX_AUTHOR = 80                 # a comment author, one line
MAX_LABELS = 20                 # labels kept per issue
MAX_LABEL = 50                  # one label, one line
MAX_RESPONSE = 4 * 1024 * 1024  # bytes read from one answer
MAX_ERROR_TEXT = 300            # characters of a server's own error message put into ours
MAX_FILE = 1024 * 1024          # bytes read from a local issue file
MAX_REQUEST_TITLE = 200         # title of a pull / merge request
MAX_REQUEST_BODY = 60000        # body of a pull / merge request
GH_TIMEOUT_S = 10               # `gh auth token`
LOOPBACK = ("127.0.0.1", "localhost", "::1")
JIRA_KEY = re.compile(r"[A-Z][A-Z0-9_]{1,19}-[0-9]{1,9}")
SEGMENT = re.compile(r"[A-Za-z0-9._-]+")
NUMBER = re.compile(r"[0-9]{1,10}")
BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,199}")
DRAFT_PREFIX = re.compile(r"\s*(?:draft:|\[draft\]|\(draft\)|wip:|\[wip\])\s*", re.I)   # one marker; GitLab itself reads only Draft: [Draft] (Draft)
MAX_URL = 500                   # an address taken from a tracker's answer, one line
MAX_COMMENT_PAGES = 5           # pages of 100 comments read to find the most recent ones
SCP_REMOTE = re.compile(r"(?:[^@/:\s]+@)?(\[[0-9A-Fa-f:]+\]|[^@/:\s]+):(?!//)(.+)")
ACCEPTED = ("an issue URL on a configured host, github:OWNER/REPO#N, gitlab:GROUP/PROJECT#N, jira:KEY-N, a bare KEY-N (Jira), "
            "or #N / N for this repository's own GitHub or GitLab issues")

DEFAULTS: dict = {
    "timeout_s": 30, "max_body_chars": 20000, "max_comments": 10, "max_comment_chars": 4000,
    "github": {"url": "https://github.com", "token_env": ["GITHUB_TOKEN", "GH_TOKEN"], "gh_cli": True},
    "gitlab": {"url": "https://gitlab.com", "token_env": ["GITLAB_TOKEN"]},
    "jira": {"url": "", "email_env": "JIRA_EMAIL", "token_env": ["JIRA_API_TOKEN"]},
}


class TrackerError(Exception):
    """A tracker said no, was unreachable, or answered with something unusable. `transient` is True when trying again
    later may help (network error, timeout, 408, 429, 5xx); `status` is the HTTP status when there was one."""

    def __init__(self, message: str, *, transient: bool = False, status: int | None = None):
        super().__init__(message)
        self.transient = transient
        self.status = status


@dataclass(frozen=True)
class Ref:
    kind: str       # "github" | "gitlab" | "jira" | "file"
    project: str    # "owner/repo" (github), "group/sub/project" (gitlab), "" (jira, file)
    key: str        # "123", "PROJ-123" or an absolute path

    def label(self) -> str:
        if self.kind in ("github", "gitlab"):
            return f"#{self.key}"
        if self.kind == "file":
            return Path(self.key).name
        return self.key

    def slug(self) -> str:
        """Lower case, only [a-z0-9-]: a branch or run name."""
        text = Path(self.key).stem[:30] if self.kind == "file" else self.key
        return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "issue"


@dataclass(frozen=True)
class Comment:
    author: str
    body: str


@dataclass(frozen=True)
class Issue:
    ref: Ref
    title: str
    body: str
    url: str
    state: str                      # "open" | "closed"
    labels: tuple[str, ...]
    comments: tuple[Comment, ...]
    truncated: bool                 # the body or a comment was cut, or comments were left out


@dataclass(frozen=True)
class Forge:
    kind: str       # "github" | "gitlab"
    project: str    # "owner/repo" or "group/sub/project"
    web: str        # no trailing slash
    api: str


@dataclass(frozen=True)
class _Auth:
    """A token and where it came from. `secret` is never put into a message; `names` is what the operator can set."""
    secret: str = field(repr=False)
    source: str
    names: tuple[str, ...]
    scheme: str     # "bearer" | "private-token" | "basic" | ""
    email: str = ""


# ----------------------------------------------------------------------------------------------------------------- text

def clean(text: object, limit: int) -> tuple[str, bool]:
    """(cleaned, truncated). Non-strings become "". Line ends are `\\n`; control characters other than newline and tab,
    format characters (zero width, bidi overrides) and private-use or surrogate characters are dropped."""
    if not isinstance(text, str):
        return "", False
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    out = []
    for ch in text:
        if ch in "\n\t":
            out.append(ch)
            continue
        cat = unicodedata.category(ch)
        if cat in ("Zl", "Zp"):
            out.append("\n")
        elif cat not in ("Cc", "Cf", "Co", "Cs"):
            out.append(ch)
    cleaned = "".join(out)
    limit = max(0, int(limit))
    return (cleaned[:limit], True) if len(cleaned) > limit else (cleaned, False)


def _line(text: object, limit: int) -> str:
    """One line: cleaned, every whitespace run one space, cut."""
    cleaned, _ = clean(text, 1 << 30)
    return " ".join(cleaned.split())[:limit]


def _undrafted(title: str) -> str:
    """The title without any leading draft marker (`Draft:`, `[Draft]`, `(Draft)`, `WIP:`, `[WIP]`, any case, repeated)."""
    while (m := DRAFT_PREFIX.match(title)):
        title = title[m.end():]
    return title.strip()


def _web_url(candidate: object, web: str, fallback: str) -> str:
    """An address a tracker's answer gives for an object, kept only when it is one line of printable ASCII, at most MAX_URL characters
    and on the configured web address; otherwise `fallback`, which is built from the configuration and a validated project and number."""
    if (isinstance(candidate, str) and len(candidate) <= MAX_URL and candidate.startswith(web + "/")
            and candidate.isascii() and all(33 <= ord(c) < 127 for c in candidate)):
        return candidate
    return fallback


# -------------------------------------------------------------------------------------------------------------- settings

def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _check_url(url: str, what: str) -> str:
    """`https://...`, or `http://` to a loopback host. Raises ValueError; returns the url without a trailing slash."""
    parts = urllib.parse.urlsplit(url)
    try:
        parts.port
    except ValueError:
        raise ValueError(f"{what} is not a valid URL") from None
    ok = parts.scheme == "https" or (parts.scheme == "http" and parts.hostname in LOOPBACK)
    if not ok or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError(f"{what} must be an https:// URL (http:// only for 127.0.0.1, localhost or ::1) without credentials, "
                         f"query or fragment, got {url!r}")
    return url.rstrip("/")


def settings(cfg: dict) -> dict:
    """The `[tracker]` table of the config with every default filled in. Raises ValueError on an unknown key or a value
    of the wrong type, so a typo is caught when the command starts."""
    raw = cfg.get("tracker", {}) if isinstance(cfg, dict) else {}
    if not isinstance(raw, dict):
        raise ValueError("config [tracker] must be a table")
    out: dict = {}
    unknown = sorted(set(raw) - set(DEFAULTS))
    if unknown:
        raise ValueError(f"config [tracker]: unknown key {unknown[0]!r}; allowed keys: {', '.join(DEFAULTS)}")
    for key, default in DEFAULTS.items():
        value = raw.get(key, default)
        if isinstance(default, dict):
            out[key] = _section(key, default, value)
        else:
            if not _is_int(value) or value < 1:
                raise ValueError(f"config [tracker] {key} must be a positive integer, got {value!r}")
            out[key] = value
    return out


def _section(name: str, default: dict, value: object) -> dict:
    where = f"config [tracker.{name}]"
    if not isinstance(value, dict):
        raise ValueError(f"{where} must be a table")
    unknown = sorted(set(value) - set(default))
    if unknown:
        raise ValueError(f"{where}: unknown key {unknown[0]!r}; allowed keys: {', '.join(default)}")
    out = {}
    for key, dflt in default.items():
        item = value.get(key, dflt)
        if key == "token_env":
            if not isinstance(item, list) or not all(isinstance(x, str) and x.strip() for x in item):
                raise ValueError(f"{where} token_env must be a list of environment variable names, got {item!r}")
            item = [x.strip() for x in item]
        elif key == "gh_cli":
            if not isinstance(item, bool):
                raise ValueError(f"{where} gh_cli must be true or false, got {item!r}")
        elif key in ("url", "email_env"):
            if not isinstance(item, str):
                raise ValueError(f"{where} {key} must be a string, got {item!r}")
            item = item.strip()
            if key == "url" and item:
                item = _check_url(item, f"{where} url")
            elif key == "url" and name != "jira":
                raise ValueError(f"{where} url must not be empty")
        out[key] = item
    return out


# --------------------------------------------------------------------------------------------------------- hosts, remotes

def _hostport(url: str) -> tuple[str, int | None]:
    parts = urllib.parse.urlsplit(url)
    port = parts.port or {"https": 443, "http": 80}.get(parts.scheme)
    return (parts.hostname or "").lower(), port


def _api_of(kind: str, web: str) -> str:
    if kind == "gitlab":
        return f"{web}/api/v4"
    return "https://api.github.com" if _hostport(web)[0] == "github.com" else f"{web}/api/v3"


def _prefix_of(web: str) -> list[str]:
    """The path segments of a configured address (`https://host/gitlab` -> ["gitlab"])."""
    return [x for x in urllib.parse.urlsplit(web).path.split("/") if x]


def _segments(path: str) -> list[str] | None:
    segs = [s for s in path.strip("/").split("/")]
    if not segs or not all(SEGMENT.fullmatch(s) and set(s) != {"."} for s in segs):
        return None
    return segs


def _valid_project(kind: str, project: str) -> list[str]:
    segs = _segments(project)
    if segs is None or (kind == "github" and len(segs) != 2) or (kind == "gitlab" and len(segs) < 2):
        raise TrackerError(f"{kind} project {_line(project, 80)!r} is not a valid "
                           f"{'OWNER/REPO' if kind == 'github' else 'GROUP/.../PROJECT'} path")
    return segs


def forge_of(remote_url: str, cfg: dict) -> Forge | None:
    """The forge a git remote lives on, or None (unknown host, local path, file:// URL, unparsable text)."""
    s = settings(cfg)
    text = remote_url.strip() if isinstance(remote_url, str) else ""
    if not text or len(text) > 2000 or any(ord(c) < 32 or ord(c) == 127 for c in text):
        return None
    http_like = False
    if "://" in text:
        parts = urllib.parse.urlsplit(text)
        scheme = parts.scheme.lower()
        if scheme not in ("https", "http", "ssh", "git", "git+ssh", "ssh+git"):
            return None
        try:
            port = parts.port
        except ValueError:
            return None
        host, path, http_like = (parts.hostname or "").lower(), parts.path, scheme in ("https", "http")
        if http_like:
            port = port or {"https": 443, "http": 80}[scheme]
    else:
        m = SCP_REMOTE.fullmatch(text)
        if not m:
            return None
        host, path, port = m.group(1).strip("[]").lower(), m.group(2), None
    if not host:
        return None
    path = path.strip("/")
    if path.endswith(".git"):
        path = path[:-4]
    segs = _segments(path)
    if segs is None:
        return None
    for kind in ("github", "gitlab"):
        web = s[kind]["url"]
        chost, cport = _hostport(web)
        if host == chost and (not http_like or port == cport):
            rest = segs
            if http_like:   # an instance under a path prefix: the prefix is not part of the project (an ssh remote carries none)
                prefix = _prefix_of(web)
                if rest[:len(prefix)] != prefix:
                    continue
                rest = rest[len(prefix):]
            if (kind == "github" and len(rest) != 2) or (kind == "gitlab" and len(rest) < 2):
                return None
            return Forge(kind, "/".join(rest), web, _api_of(kind, web))
    return None


def forge_for(kind: str, project: str, cfg: dict) -> Forge:
    """The forge the operator names (`github:owner/repo`, `gitlab:group/project`), built by the same rules as `forge_of`: the web and API
    addresses are the configured host's, the project must be a valid path. TrackerError when it is not one."""
    if kind not in ("github", "gitlab"):
        raise TrackerError(f"a forge is github or gitlab, not {_line(kind, 40)!r}")
    segs = _valid_project(kind, project.strip("/") if isinstance(project, str) else "")
    web = settings(cfg)[kind]["url"]
    return Forge(kind, "/".join(segs), web, _api_of(kind, web))


# --------------------------------------------------------------------------------------------------------------- parsing

def parse_ref(text: str, cfg: dict, forge: Forge | None = None) -> Ref:
    """An issue reference from what the operator typed; see ACCEPTED for the forms."""
    s = settings(cfg)
    raw = text.strip() if isinstance(text, str) else ""
    shown = _line(raw, 120)
    bad = TrackerError(f"cannot read {shown!r} as an issue; accepted: {ACCEPTED}")
    if not raw:
        raise bad
    if re.fullmatch(r"#?[0-9]{1,10}", raw):
        if forge is None:
            raise TrackerError("a bare issue number needs a repository whose remote is a configured GitHub or GitLab host "
                               f"(configure [tracker.github] / [tracker.gitlab] url); accepted: {ACCEPTED}")
        return Ref(forge.kind, forge.project, raw.lstrip("#"))
    if raw.startswith(("http://", "https://")):
        return _parse_url(raw, s, bad)
    if m := re.fullmatch(r"(github|gitlab):([^#\s]+)#([0-9]{1,10})", raw):
        _valid_project(m.group(1), m.group(2))
        return Ref(m.group(1), m.group(2).strip("/"), m.group(3))
    if m := re.fullmatch(r"jira:(.+)", raw):
        if not JIRA_KEY.fullmatch(m.group(1)):
            raise bad
        return Ref("jira", "", m.group(1))
    if JIRA_KEY.fullmatch(raw):
        if not s["jira"]["url"]:
            raise TrackerError(f"{raw} looks like a Jira key but Jira is not configured (set [tracker.jira] url)")
        return Ref("jira", "", raw)
    raise bad


def _parse_url(raw: str, s: dict, bad: TrackerError) -> Ref:
    parts = urllib.parse.urlsplit(raw)
    try:
        hostport = _hostport(raw)
    except ValueError:
        raise bad from None
    path = urllib.parse.unquote(parts.path)
    jira = s["jira"]["url"]
    if jira and raw.split("?")[0].split("#")[0].startswith(jira + "/browse/"):
        key = path.rsplit("/browse/", 1)[1].strip("/")
        if JIRA_KEY.fullmatch(key):
            return Ref("jira", "", key)
        raise bad
    for kind in ("github", "gitlab"):
        if hostport != _hostport(s[kind]["url"]):
            continue
        prefix = "/" + "/".join(_prefix_of(s[kind]["url"]))
        own = path
        if prefix != "/":   # an instance under a path prefix: the address must carry it, and the project starts after it
            if not own.startswith(prefix + "/"):
                continue
            own = own[len(prefix):]
        if re.search(r"/(?:pull|pulls|merge_requests)/[0-9]+/?$", own):
            raise TrackerError(f"{_line(raw, 120)!r} is a pull / merge request, not an issue")
        pattern = r"/([^/]+/[^/]+)/issues/([0-9]{1,10})/?" if kind == "github" else r"/(.+?)/(?:-/)?issues/([0-9]{1,10})/?"
        m = re.fullmatch(pattern, own)
        if not m:
            continue
        _valid_project(kind, m.group(1))
        return Ref(kind, m.group(1), m.group(2))
    raise bad


# ------------------------------------------------------------------------------------------------------------------ HTTP

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):    # None: the 3xx answer is raised as an HTTPError
        return None


def _gh_token(host: str) -> str:
    """The token of the `gh` command line tool for `host`, or "" (no binary, not logged in, any failure)."""
    try:
        done = subprocess.run(["gh", "auth", "token", "--hostname", host], capture_output=True, text=True, timeout=GH_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError):
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


def _auth(kind: str, cfg_s: dict, env: Mapping[str, str] | None) -> _Auth:
    env = os.environ if env is None else env
    sect = cfg_s[kind]
    names = tuple(sect["token_env"])
    secret, source = "", ""
    for name in names:
        if (value := env.get(name, "").strip()):
            secret, source = value, name
            break
    if not secret and kind == "github" and sect["gh_cli"]:
        secret = (_gh_token(_hostport(sect["url"])[0]) or "").strip()
        source = "gh"
    if secret and (not secret.isascii() or any(c.isspace() or ord(c) < 33 for c in secret)):
        raise TrackerError(f"the {kind} token from {source} contains characters that cannot be sent in a header")
    if not secret:
        return _Auth("", "", names, "")
    if kind == "github":
        return _Auth(secret, source, names, "bearer")
    if kind == "gitlab":
        return _Auth(secret, source, names, "private-token")
    email = env.get(sect["email_env"], "").strip() if sect["email_env"] else ""
    return _Auth(secret, source, names, "basic" if email else "bearer", email)


def _need_token(kind: str, auth: _Auth, why: str) -> None:
    if not auth.secret:
        raise TrackerError(f"{why} needs a {kind} token; set {' or '.join(auth.names)}")


def _headers(kind: str, auth: _Auth, body: bool) -> dict:
    h = {"Accept": "application/json", "User-Agent": "software-factory"}
    if kind == "github":
        h.update({"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"})
    if body:
        h["Content-Type"] = "application/json"
    if auth.scheme == "bearer":
        h["Authorization"] = f"Bearer {auth.secret}"
    elif auth.scheme == "private-token":
        h["PRIVATE-TOKEN"] = auth.secret
    elif auth.scheme == "basic":
        h["Authorization"] = "Basic " + base64.b64encode(f"{auth.email}:{auth.secret}".encode()).decode()
    return h


def _texts(value: object, depth: int = 0) -> list[str]:
    """The strings in an error field: a string, the `message` of an object (else its string values), the items of a list."""
    if isinstance(value, str):
        return [value]
    if depth > 3:
        return []
    if isinstance(value, list):
        return [t for item in value for t in _texts(item, depth + 1)]
    if isinstance(value, dict):
        return _texts(value["message"], depth + 1) if isinstance(value.get("message"), str) else [
            t for item in value.values() for t in _texts(item, depth + 1)]
    return []


def _server_message(raw: bytes, secret: str) -> str:
    """What the server said about a 4xx, as one short line: its `message` and `error` and the text in `errorMessages` and `errors` (GitHub's
    422 says "Validation Failed" in `message` and the reason, "A pull request already exists", in `errors`)."""
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except (ValueError, RecursionError):
        return ""
    if not isinstance(data, dict):
        return ""
    parts: list[str] = []
    for key in ("message", "error", "errorMessages", "errors"):
        if data.get(key):
            parts += [t for t in _texts(data[key]) if t.strip()]
    text = "; ".join(dict.fromkeys(parts))
    if secret:
        text = text.replace(secret, "***")   # before the cut: a token cut in two would no longer be found
    return _line(text, MAX_ERROR_TEXT)


def _request(kind: str, method: str, url: str, s: dict, auth: _Auth, what: str, payload: dict | None = None) -> object:
    """One HTTP request, the JSON answer decoded. Every failure is a TrackerError that names `what` and never a token."""
    parts = urllib.parse.urlsplit(url)
    if not (parts.scheme == "https" or (parts.scheme == "http" and parts.hostname in LOOPBACK)):
        raise TrackerError(f"{kind} {what}: refusing to send a request to a non-https URL")
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=_headers(kind, auth, data is not None))
    # a loopback `http://` address is reached directly: a proxy from the environment would be handed the token in clear
    opener = urllib.request.build_opener(*([urllib.request.ProxyHandler({})] if parts.scheme == "http" else []), _NoRedirect)
    try:
        with opener.open(req, timeout=s["timeout_s"]) as resp:
            raw = resp.read(MAX_RESPONSE + 1)
    except urllib.error.HTTPError as e:
        try:
            raw_err = e.read(65536)
        except Exception:
            raw_err = b""
        finally:
            e.close()
        raise _http_error(kind, e.code, what, auth, raw_err, e.headers) from None
    except (urllib.error.URLError, TimeoutError, ConnectionError, socket.timeout, http.client.HTTPException, OSError) as e:
        reason = getattr(e, "reason", e)
        raise TrackerError(f"{kind} {what}: cannot reach the server ({_line(type(reason).__name__ + ': ' + str(reason), 120)})",
                           transient=True) from None
    if len(raw) > MAX_RESPONSE:
        raise TrackerError(f"{kind} {what}: the answer is larger than {MAX_RESPONSE // (1024 * 1024)} MiB")
    try:
        return json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        raise TrackerError(f"{kind} {what}: the answer is not JSON") from None


def _rate_limited(headers: Mapping[str, str] | None) -> str | None:
    """When a 403 or 429 is the tracker's rate limit (a `Retry-After` header, or a `RateLimit-Remaining` / `X-RateLimit-Remaining` of 0):
    when it lifts, as text made only of digits we parsed ("; retry after 30s", "; resets at 2030-01-01 00:00 UTC", or ""). None when
    it is not one."""
    if headers is None:
        return None
    h = {str(k).lower(): str(v).strip() for k, v in headers.items()}
    if "retry-after" not in h and h.get("x-ratelimit-remaining", h.get("ratelimit-remaining", "")) != "0":
        return None
    if h.get("retry-after", "").isascii() and h.get("retry-after", "").isdigit() and len(h["retry-after"]) <= 7:
        return f"; retry after {int(h['retry-after'])}s"
    reset = h.get("x-ratelimit-reset", h.get("ratelimit-reset", ""))
    if reset.isascii() and reset.isdigit() and len(reset) <= 11 and int(reset) > 10 ** 9:
        try:
            return "; resets at " + datetime.fromtimestamp(int(reset), timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        except (OverflowError, OSError, ValueError):
            pass
    return ""


def _http_error(kind: str, status: int, what: str, auth: _Auth, raw: bytes, headers: Mapping[str, str] | None = None) -> TrackerError:
    if 300 <= status < 400:
        return TrackerError(f"{kind} {what}: unexpected redirect (HTTP {status}); check the configured url", status=status)
    if status in (403, 429) and (when := _rate_limited(headers)) is not None:
        return TrackerError(f"{kind} {what}: the rate limit was reached (HTTP {status}){when}; try again later", transient=True, status=status)
    if status in (401, 403):
        used = f"token from {auth.source}" if auth.secret else "no token was sent"
        return TrackerError(f"{kind} {what}: authentication failed or access denied (HTTP {status}; {used}; "
                            f"set {' or '.join(auth.names)})", status=status)
    if status == 404:
        return TrackerError(f"{kind} {what}: not found, or the token has no access to it (HTTP 404)", status=status)
    transient = status in (408, 429) or status >= 500
    said = _server_message(raw, auth.secret)
    return TrackerError(f"{kind} {what}: HTTP {status}" + (f": {said}" if said else ""), transient=transient, status=status)


def _q(**params: object) -> str:
    return urllib.parse.urlencode({k: v for k, v in params.items()})


def _seg(value: str) -> str:
    return urllib.parse.quote(value, safe="")


def _dict(data: object, kind: str, what: str) -> dict:
    if not isinstance(data, dict):
        raise TrackerError(f"{kind} {what}: unexpected answer shape")
    return data


def _list(data: object, kind: str, what: str) -> list:
    if not isinstance(data, list):
        raise TrackerError(f"{kind} {what}: unexpected answer shape")
    return data


# ----------------------------------------------------------------------------------------------------------- fetch_issue

def _adf(node: object, depth: int = 0) -> str:
    """Atlassian Document Format to text: text nodes joined, a newline after a paragraph, heading or list item."""
    if isinstance(node, str):
        return node
    out: list[str] = []

    def walk(n: object, d: int) -> None:
        if d > 60:
            return
        if isinstance(n, list):
            for x in n:
                walk(x, d + 1)
            return
        if not isinstance(n, dict):
            return
        kind = n.get("type")
        if kind == "text":
            out.append(n["text"] if isinstance(n.get("text"), str) else "")
        elif kind == "hardBreak":
            out.append("\n")
        elif kind == "mention" and isinstance(n.get("attrs"), dict):
            out.append(str(n["attrs"].get("text", "")))
        else:
            walk(n.get("content", []), d + 1)
        if kind in ("paragraph", "heading", "listItem"):
            out.append("\n")

    walk(node, depth)
    return "".join(out)


def _build(ref: Ref, s: dict, title: object, body: object, url: str, state: str, labels: object,
           comments: Sequence[tuple[object, object]], total: int = 0) -> Issue:
    """`comments` oldest first; the last `max_comments` are kept. `total`: how many the tracker has, when it says (comments not fetched
    count as left out)."""
    body_text, cut = clean(body, s["max_body_chars"])
    keep = [c for c in comments][-s["max_comments"]:]
    cut = cut or len(keep) < max(len(comments), total)
    out = []
    for author, text in keep:
        t, c = clean(text, s["max_comment_chars"])
        cut = cut or c
        if t.strip():
            out.append(Comment(_line(author, MAX_AUTHOR), t))
    names = []
    for item in labels if isinstance(labels, list) else []:
        name = _line(item.get("name") if isinstance(item, dict) else item, MAX_LABEL)
        if name:
            names.append(name)
    return Issue(ref, _line(title, MAX_TITLE), body_text, url, state, tuple(names[:MAX_LABELS]), tuple(out), cut)


def fetch_issue(ref: Ref, cfg: dict, env: Mapping[str, str] | None = None) -> Issue:
    """The issue, its labels and its most recent comments, cleaned and bounded."""
    if ref.kind == "file":
        return read_issue_file(Path(ref.key), cfg)
    s = settings(cfg)
    if ref.kind in ("github", "gitlab"):
        segs = _valid_project(ref.kind, ref.project)
        if not NUMBER.fullmatch(ref.key):
            raise TrackerError(f"{ref.kind} issue number {_line(ref.key, 40)!r} is not a number")
        what = f"issue {ref.project}#{ref.key}"
        auth = _auth(ref.kind, s, env)
        if ref.kind == "github":
            return _fetch_github(ref, s, auth, segs, what)
        return _fetch_gitlab(ref, s, auth, what)
    if ref.kind == "jira":
        return _fetch_jira(ref, s, env)
    raise TrackerError(f"unknown tracker kind {_line(ref.kind, 40)!r}")


def _fetch_github(ref: Ref, s: dict, auth: _Auth, segs: list[str], what: str) -> Issue:
    api = _api_of("github", s["github"]["url"])
    base = f"{api}/repos/{_seg(segs[0])}/{_seg(segs[1])}/issues/{ref.key}"
    d = _dict(_request("github", "GET", base, s, auth, what), "github", what)
    if "pull_request" in d:
        raise TrackerError(f"#{ref.key} is a pull request, not an issue")
    count = d["comments"] if _is_int(d.get("comments")) and d["comments"] > 0 else 0
    comments: list = []
    if count:
        def page_of(query: str) -> list:
            items = _list(_request("github", "GET", f"{base}/comments?{query}", s, auth, what + " comments"), "github", what)
            return [((c.get("user") or {}).get("login", "") if isinstance(c.get("user"), dict) else "", c.get("body"))
                    for c in items if isinstance(c, dict)]
        if count <= 100:
            comments = page_of("per_page=100")
        else:   # the pages run oldest first: the most recent comments are on the last one (and, when it is short, the ones before)
            page = -(-count // 100)
            for _ in range(MAX_COMMENT_PAGES):
                comments = page_of(_q(per_page=100, page=page)) + comments
                page -= 1
                if page < 1 or len(comments) >= s["max_comments"]:
                    break
    state = "closed" if d.get("state") == "closed" else "open"
    web = s["github"]["url"]
    url = _web_url(d.get("html_url"), web, f"{web}/{'/'.join(segs)}/issues/{ref.key}")
    return _build(ref, s, d.get("title"), d.get("body"), url, state, d.get("labels"), comments, count)


def _fetch_gitlab(ref: Ref, s: dict, auth: _Auth, what: str) -> Issue:
    api = _api_of("gitlab", s["gitlab"]["url"])
    base = f"{api}/projects/{_seg(ref.project)}/issues/{ref.key}"
    d = _dict(_request("gitlab", "GET", base, s, auth, what), "gitlab", what)
    # newest first, so that the 100 asked for are the most recent ones; the kept ones are put back in the order they were written
    notes = _list(_request("gitlab", "GET", f"{base}/notes?{_q(sort='desc', order_by='created_at', per_page=100)}", s, auth,
                           what + " notes"), "gitlab", what)
    written = [((n.get("author") or {}).get("username", "") if isinstance(n.get("author"), dict) else "", n.get("body"))
               for n in notes if isinstance(n, dict) and n.get("system") is not True]
    comments = written[:s["max_comments"]][::-1]
    state = "open" if d.get("state") == "opened" else "closed"
    web = s["gitlab"]["url"]
    url = _web_url(d.get("web_url"), web, f"{web}/{'/'.join(_valid_project('gitlab', ref.project))}/-/issues/{ref.key}")
    return _build(ref, s, d.get("title"), d.get("description"), url, state, d.get("labels"), comments,
                  len(written) + (1 if len(notes) >= 100 else 0))   # a full page may be followed by older notes


def _jira_auth(s: dict, env: Mapping[str, str] | None) -> _Auth:
    _jira_configured(s)
    auth = _auth("jira", s, env)
    _need_token("jira", auth, "Jira")
    return auth


def _jira_configured(s: dict) -> str:
    if not s["jira"]["url"]:
        raise TrackerError("Jira is not configured (set [tracker.jira] url)")
    return s["jira"]["url"]


def _fetch_jira(ref: Ref, s: dict, env: Mapping[str, str] | None) -> Issue:
    if not JIRA_KEY.fullmatch(ref.key):
        raise TrackerError(f"jira key {_line(ref.key, 40)!r} is not a valid issue key")
    web = _jira_configured(s)
    auth = _jira_auth(s, env)
    what = f"issue {ref.key}"
    url = f"{web}/rest/api/2/issue/{_seg(ref.key)}?{_q(fields='summary,description,status,labels,comment')}"
    d = _dict(_request("jira", "GET", url, s, auth, what), "jira", what)
    f = d.get("fields") if isinstance(d.get("fields"), dict) else {}
    status = f.get("status") if isinstance(f.get("status"), dict) else {}
    category = status.get("statusCategory") if isinstance(status.get("statusCategory"), dict) else {}
    block = f.get("comment") if isinstance(f.get("comment"), dict) else {}
    comments = [((c.get("author") or {}).get("displayName", "") if isinstance(c.get("author"), dict) else "", _adf(c.get("body")))
                for c in block.get("comments", []) if isinstance(c, dict)] if isinstance(block.get("comments"), list) else []
    return _build(ref, s, f.get("summary"), _adf(f.get("description")), f"{web}/browse/{ref.key}",
                  "closed" if category.get("key") == "done" else "open", f.get("labels"), comments)


# ------------------------------------------------------------------------------------------------------- select_issues

def select_issues(cfg: dict, env: Mapping[str, str] | None = None, *, forge: Forge | None = None, labels: Sequence[str] = (),
                  jql: str = "", board: str = "", limit: int = 5) -> list[Ref]:
    """At most `limit` issues from one source. Labels (with `forge`): the open issues that carry them, oldest first. A jql: the operator's own
    query, run as written, neither narrowed to open issues nor reordered (its `ORDER BY`, if any, decides). A board: the issues of the
    board that are not Done, in rank order, or, with a jql too, those the jql selects."""
    if not _is_int(limit) or not 1 <= limit <= 50:
        raise ValueError("limit must be an integer from 1 to 50")
    labels = [x.strip() for x in labels if isinstance(x, str) and x.strip()]
    board = str(board).strip() if board else ""
    jql = jql.strip() if isinstance(jql, str) else ""
    if board and labels:
        raise ValueError("give exactly one of labels, jql or board (a jql may accompany a board)")
    if not (labels or jql or board) or (labels and jql):
        raise ValueError("give exactly one of labels, jql or board (a jql may accompany a board)")
    if board and not re.fullmatch(r"[0-9]{1,10}", board):
        raise ValueError("board must be the board's number")
    s = settings(cfg)
    if labels:
        if forge is None:
            raise ValueError("selecting by label needs the repository's forge")
        return _select_labels(forge, s, env, labels, limit)
    web = _jira_configured(s)
    auth = _jira_auth(s, env)
    if board:
        query = _q(maxResults=limit, fields="summary,status", jql=jql or "statusCategory != Done ORDER BY Rank ASC")
        data = _dict(_request("jira", "GET", f"{web}/rest/agile/1.0/board/{board}/issue?{query}", s, auth, f"board {board}"),
                     "jira", "board")
    else:
        query = _q(jql=jql, maxResults=limit, fields="key,summary")
        try:
            data = _request("jira", "GET", f"{web}/rest/api/2/search/jql?{query}", s, auth, "search")
        except TrackerError as e:
            if e.status not in (404, 405, 410):
                raise
            data = _request("jira", "GET", f"{web}/rest/api/2/search?{query}", s, auth, "search")
        data = _dict(data, "jira", "search")
    keys = [i.get("key") for i in data.get("issues", []) if isinstance(i, dict)] if isinstance(data.get("issues"), list) else []
    return [Ref("jira", "", k) for k in keys if isinstance(k, str) and JIRA_KEY.fullmatch(k)][:limit]


def _select_labels(forge: Forge, s: dict, env: Mapping[str, str] | None, labels: list[str], limit: int) -> list[Ref]:
    segs = _valid_project(forge.kind, forge.project)
    auth = _auth(forge.kind, s, env)
    what = f"issues of {forge.project}"
    if forge.kind == "github":
        query = _q(state="open", labels=",".join(labels), sort="created", direction="asc", per_page=100)
        url = f"{forge.api}/repos/{_seg(segs[0])}/{_seg(segs[1])}/issues?{query}"
        items = _list(_request("github", "GET", url, s, auth, what), "github", what)
        numbers = [i.get("number") for i in items if isinstance(i, dict) and "pull_request" not in i]
    else:
        query = _q(state="opened", labels=",".join(labels), order_by="created_at", sort="asc", per_page=100)
        items = _list(_request("gitlab", "GET", f"{forge.api}/projects/{_seg(forge.project)}/issues?{query}", s, auth, what),
                      "gitlab", what)
        numbers = [i.get("iid") for i in items if isinstance(i, dict)]
    return [Ref(forge.kind, forge.project, str(n)) for n in numbers if _is_int(n) and n > 0][:limit]


# --------------------------------------------------------------------------------------------------- pull / merge requests

def branch_problem(name: object, what: str) -> str:
    """Why `name` is not a branch name this module sends to a forge ("" when it is): the one rule `open_draft` and `find_request` hold a
    branch to, public so that a caller can ask before it has done anything the rule would make useless."""
    if not isinstance(name, str) or not BRANCH.fullmatch(name) or ".." in name:
        shown = _line(name, 80) if isinstance(name, str) else repr(name)[:80]
        return f"{what} {shown!r} is not a valid branch name (only letters, digits and . _ / - are allowed, and it must begin with a letter or a digit)"
    return ""


def _check_branch(name: str, what: str) -> str:
    if branch_problem(name, what):
        raise ValueError(f"{what} {name!r} is not a valid branch name")
    return name


def _request_url(forge: Forge, number: int) -> str:
    """The address of request `number`, built from the configuration and the project (never from an answer)."""
    path = "/".join(_valid_project(forge.kind, forge.project))
    return f"{forge.web}/{path}/-/merge_requests/{number}" if forge.kind == "gitlab" else f"{forge.web}/{path}/pull/{number}"


def find_request(forge: Forge, branch: str, cfg: dict, env: Mapping[str, str] | None = None) -> dict | None:
    """The open pull / merge request of the project itself whose source is `branch`, as {"url", "number"}, or None. The listing also holds
    requests from forks, whose source branch may have any name, so one that does not come from the project is skipped: it is not ours to
    update."""
    _check_branch(branch, "branch")
    s = settings(cfg)
    segs = _valid_project(forge.kind, forge.project)
    auth = _auth(forge.kind, s, env)
    what = f"requests of {forge.project}"
    if forge.kind == "github":
        query = _q(head=f"{segs[0]}:{branch}", state="open", per_page=5)
        items = _list(_request("github", "GET", f"{forge.api}/repos/{_seg(segs[0])}/{_seg(segs[1])}/pulls?{query}", s, auth, what),
                      "github", what)
        key_url, key_num = "html_url", "number"
    else:
        query = _q(source_branch=branch, state="opened", per_page=5)
        items = _list(_request("gitlab", "GET", f"{forge.api}/projects/{_seg(forge.project)}/merge_requests?{query}", s, auth, what),
                      "gitlab", what)
        key_url, key_num = "web_url", "iid"
    for item in items:
        if not isinstance(item, dict) or not _is_int(item.get(key_num)) or item[key_num] < 1:
            continue
        if forge.kind == "github":
            head = item.get("head") if isinstance(item.get("head"), dict) else {}
            repo = head.get("repo") if isinstance(head.get("repo"), dict) else {}
            ours = isinstance(repo.get("full_name"), str) and repo["full_name"].lower() == "/".join(segs).lower()
        else:
            source, target = item.get("source_project_id"), item.get("target_project_id")
            ours = _is_int(source) and _is_int(target) and source == target
        if ours:
            return {"url": _web_url(item.get(key_url), forge.web, _request_url(forge, item[key_num])), "number": item[key_num]}
    return None


def open_draft(forge: Forge, *, branch: str, base: str, title: str, body: str, cfg: dict,
               env: Mapping[str, str] | None = None) -> dict:
    """Open a DRAFT pull / merge request for `branch`, or update the title and body of the one already open. It never marks
    anything ready, merges or closes. Returns {"url", "number", "created"}. On GitLab the title is what marks a draft, and only `Draft:`,
    `[Draft]` and `(Draft)` do (not `WIP:`): every leading marker is dropped and one `Draft: ` put back, on create and on update; GitHub
    has the `draft` flag, and its title carries no marker."""
    _check_branch(branch, "branch")
    _check_branch(base, "base")
    s = settings(cfg)
    segs = _valid_project(forge.kind, forge.project)
    auth = _auth(forge.kind, s, env)
    _need_token(forge.kind, auth, "opening a draft request")
    title = _undrafted(_line(title, MAX_REQUEST_TITLE))
    if not title:
        raise ValueError("title is empty")
    text, _ = clean(body, MAX_REQUEST_BODY)
    gitlab = forge.kind == "gitlab"
    if gitlab:
        title = ("Draft: " + title)[:MAX_REQUEST_TITLE]
    what = f"request for {branch}"
    found = find_request(forge, branch, cfg, env)
    if gitlab:
        root = f"{forge.api}/projects/{_seg(forge.project)}/merge_requests"
    else:
        root = f"{forge.api}/repos/{_seg(segs[0])}/{_seg(segs[1])}/pulls"
    if found:
        method, url = ("PUT" if gitlab else "PATCH"), f"{root}/{found['number']}"
        payload = {"title": title, "description": text} if gitlab else {"title": title, "body": text}
        _request(forge.kind, method, url, s, auth, what, payload)
        return {"url": found["url"], "number": found["number"], "created": False}
    payload = ({"source_branch": branch, "target_branch": base, "title": title, "description": text} if gitlab else
               {"title": title, "head": branch, "base": base, "body": text, "draft": True})
    d = _dict(_request(forge.kind, "POST", root, s, auth, what, payload), forge.kind, what)
    url, number = d.get("web_url" if gitlab else "html_url"), d.get("iid" if gitlab else "number")
    if not _is_int(number) or number < 1:
        raise TrackerError(f"{forge.kind} {what}: the answer names no request")
    return {"url": _web_url(url, forge.web, _request_url(forge, number)), "number": number, "created": True}


# -------------------------------------------------------------------------------------------------------------- file

def read_issue_file(path: Path, cfg: dict) -> Issue:
    """A local Markdown or text file as an issue: the first line (a heading's text without its `#`) is the title, the rest
    the body. A regular file only (no symlink), at most MAX_FILE bytes."""
    s = settings(cfg)
    p = os.path.abspath(os.fspath(path))
    try:
        st = os.lstat(p)
        if not stat.S_ISREG(st.st_mode):
            raise TrackerError(f"{Path(p).name} is not a regular file (a symlink or a directory is not read)")
        if st.st_size > MAX_FILE:
            raise TrackerError(f"{Path(p).name} is larger than {MAX_FILE // 1024} KiB")
        fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0))
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise TrackerError(f"{Path(p).name} is not a regular file")
            raw = os.read(fd, MAX_FILE + 1)
        finally:
            os.close(fd)
    except OSError as e:
        raise TrackerError(f"cannot read {Path(p).name}: {e.strerror or type(e).__name__}") from None
    if len(raw) > MAX_FILE:
        raise TrackerError(f"{Path(p).name} is larger than {MAX_FILE // 1024} KiB")
    text, _ = clean(raw.decode("utf-8", errors="replace"), 1 << 30)
    lines = text.split("\n")
    first = next((i for i, ln in enumerate(lines) if ln.strip()), None)
    if first is None:
        raise TrackerError(f"{Path(p).name} is empty")
    title = re.sub(r"^\s*#{1,6}\s+", "", lines[first]).strip() or lines[first].strip()
    body, cut = clean("\n".join(lines[first + 1:]).strip("\n"), s["max_body_chars"])
    return Issue(Ref("file", "", p), _line(title, MAX_TITLE), body, "", "open", (), (), cut)
