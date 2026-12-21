"""The mutator of the mutation check: where a source file can be changed by one token, and in which order the changes are tried.

Pure and standard library only: it reads text and returns text. It never runs the build's code and touches no file (`gate.run_mutation`
writes a changed copy, runs the tests of it in the sandbox and throws it away). A *site* is one token that has a partner: a comparison
(`==` and `!=`, `<` and `<=`, `>` and `>=`), a binary arithmetic operator (`+` and `-`, `*` and `/`), a logical one (`and` and `or`, `&&` and
`||`), a boolean literal, an integer literal (`0` becomes `1`, `1` becomes `0`, any other `n` becomes `n + 1`). Never inside a comment or a
string: each language has a small scanner that knows its comments, its strings (raw, multi-line, with the text the language puts inside
them: Python's f-strings, Kotlin's `${...}`) and its multi-character operators (`->`, `<-`, `:=`, `!!`, `?:`, `..<`, `**`, `//`, `+=` are tokens
of their own and are left alone). A `-` or `+` that starts an operand (`-x`), a `*` that is a pointer or a spread (`*args`, `[]*T`), a `<` that
opens a type argument (`List<Int>`) is not a binary operator and is not a site.

The scanner is not a parser: what it cannot tell (`a *T` in a Go parameter list looks like a product) is a change that may not compile, and the
stack's `invalid` pattern drops such a change at run time. Order is deterministic: `order` sorts by a hash of the seed and the site, so the
same sources give the same changes on every machine and Python version.
"""
from __future__ import annotations

import bisect
import hashlib
import re
from dataclasses import dataclass
from typing import Iterator, Mapping, NamedTuple, Sequence

LANGUAGES = ("python", "go", "kotlin")


class Token(NamedTuple):
    kind: str    # "ident", "number", "op", "punct" or "string"
    text: str
    start: int
    end: int


@dataclass(frozen=True)
class Site:
    path: str
    line: int      # 1-based
    col: int       # 1-based, in characters
    start: int     # offsets of the token in the text
    end: int
    kind: str      # "comparison", "arithmetic", "logic", "boolean" or "integer"
    old: str
    new: str
    source: str    # the source line, stripped

    def describe(self) -> str:
        return f"`{self.old}` became `{self.new}` (column {self.col})"

    def apply(self, text: str) -> str:
        return text[:self.start] + self.new + text[self.end:]


# ---- scanning

_IDENT = re.compile(r"[^\W\d]\w*")
_NUMBER = re.compile(r"(?:0[xXbBoO][0-9A-Fa-f_]+|\d[\d_]*(?:\.\d[\d_]*|\.(?![\w.]))?(?:[eE][+-]?\d+)?)[A-Za-z_]*")
_PLAIN_INT = re.compile(r"(?:0|[1-9][0-9_]*)")   # no float, no prefix, no suffix, no leading zero (`0755` is octal in Go)

_OPS = {
    "python": ("**=", "//=", ">>=", "<<=", "...", "->", ":=", "==", "!=", "<=", ">=", "**", "//", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=",
               "@=", "<<", ">>"),
    "go": ("<<=", ">>=", "&^=", "...", "&&", "||", "<-", "++", "--", "==", "!=", "<=", ">=", ":=", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=",
           "<<", ">>", "&^"),
    "kotlin": ("===", "!==", "..<", "?:", "!!", "?.", "..", "->", "::", "==", "!=", "<=", ">=", "&&", "||", "++", "--", "+=", "-=", "*=", "/=",
               "%=", "=>"),
}
# Words after which an expression starts (so that a `-` or `*` that follows one is not binary).
_PREFIX_WORDS = {
    "python": frozenset("and or not in is if elif else while return yield assert await lambda for del raise from import with as case match except".split()),
    "go": frozenset("return case go defer range else if for switch select goto var const type".split()),
    "kotlin": frozenset("return in is if else when while for throw as yield val var".split()),
}
_BOOLEANS = {"python": {"True": "False", "False": "True"}, "go": {"true": "false", "false": "true"}, "kotlin": {"true": "false", "false": "true"}}
_LOGIC = {"python": {"and": "or", "or": "and"}, "go": {"&&": "||", "||": "&&"}, "kotlin": {"&&": "||", "||": "&&"}}
_COMPARISON = {"==": "!=", "!=": "==", "<": "<=", "<=": "<", ">": ">=", ">=": ">"}
_ARITHMETIC = {"+": "-", "-": "+", "*": "/", "/": "*"}
_PYTHON_STRING_PREFIX = re.compile(r"[rRbBfFuU]{1,3}")


def _skip_quoted(text: str, i: int, quote: str, escapes: bool = True, multiline: bool = False) -> int:
    """The offset after the string that begins at `i` (the opening quote or the first of three), ended by `quote`. A string of one line
    (`multiline` off, one quote character) that is not closed ends at the end of its line: the source is broken, the rest is not swallowed."""
    j, n = i + len(quote), len(text)
    while j < n:
        if escapes and text[j] == "\\":
            j += 2
        elif text.startswith(quote, j):
            return j + len(quote)
        elif len(quote) == 1 and not multiline and text[j] == "\n":
            return j
        else:
            j += 1
    return n


def _skip_braces(text: str, i: int, language: str, f_prefix: bool) -> int:
    """The offset after the `}` that closes the `{` at `i`; strings inside are skipped (they may hold braces and, in Python 3.12, the quote of
    the string around them). A Python replacement field may have a format spec after a `:` that is not inside brackets (`{x:'>10}`,
    `{x:{width}}`): what follows is text, not code, so a quote in it opens no string; only a `{` in it (a nested field) is code again."""
    depth, j, n = 1, i + 1, len(text)
    brackets = 0   # the `(` and `[` of the expression that are open
    spec = False   # in a format spec
    while j < n and depth:
        c = text[j]
        if spec:
            if c == "{":
                j = _skip_braces(text, j, language, f_prefix)
                continue
            if c == "}":
                depth -= 1
            j += 1
            continue
        if c == "'" and language == "kotlin":   # a character, which may be a brace
            j = _skip_quoted(text, j, "'")
            continue
        if c in "\"'":
            j = _skip_string(text, j, language, f_prefix=bool(j and text[j - 1] in "fF"))
            continue
        if c in "([":
            brackets += 1
        elif c in ")]":
            brackets -= 1
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
        elif c == ":" and language == "python" and depth == 1 and brackets <= 0 and not text.startswith(":=", j):
            spec = True
        j += 1
    return j


def _skip_string(text: str, i: int, language: str, f_prefix: bool = False) -> int:
    """The offset after the string literal that begins at the quote at `i`. Python: `f` strings hold `{expression}`; Kotlin: `${expression}`."""
    if language == "go":   # Go has no triple-quoted string: `""` is an empty string and "`" a raw one, whatever follows
        quote = text[i]
    else:
        quote = text[i] * 3 if text.startswith(text[i] * 3, i) else text[i]
    if language == "go":
        return _skip_quoted(text, i, quote, escapes=quote != "`", multiline=quote == "`")
    if language == "python":
        if not f_prefix:
            return _skip_quoted(text, i, quote)
        j, n = i + len(quote), len(text)
        while j < n:
            c = text[j]
            if c == "\\":
                j += 2
            elif text.startswith(quote, j):
                return j + len(quote)
            elif c == "{" and text.startswith("{{", j):
                j += 2
            elif c == "{":
                j = _skip_braces(text, j, language, f_prefix)
            elif len(quote) == 1 and c == "\n":
                return j
            else:
                j += 1
        return n
    # kotlin: "..." with escapes and templates, """...""" with templates and no escapes
    j, n = i + len(quote), len(text)
    while j < n:
        c = text[j]
        if c == "\\" and len(quote) == 1:
            j += 2
        elif text.startswith(quote, j):
            while text.startswith(quote[0], j + len(quote)) and len(quote) == 3:   # `""""` ends the string after the extra quote characters
                j += 1
            return j + len(quote)
        elif c == "$" and text.startswith("${", j):
            j = _skip_braces(text, j + 1, language, False)
        elif len(quote) == 1 and c == "\n":
            return j
        else:
            j += 1
    return n


def scan(text: str, language: str) -> Iterator[Token]:
    """The tokens of `text` that are code: no whitespace, no comment; a string is one token of kind "string"."""
    if language not in LANGUAGES:
        raise ValueError(f"no scanner for {language!r}")
    ops = _OPS[language]
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c in " \t\r\n\f\v":
            i += 1
            continue
        two = text[i:i + 2]
        if language == "python" and c == "#" or language != "python" and two == "//":
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        if language != "python" and two == "/*":
            depth, j = 1, i + 2
            while j < n and depth:
                if language == "kotlin" and text.startswith("/*", j):   # Kotlin's block comments nest
                    depth, j = depth + 1, j + 2
                elif text.startswith("*/", j):
                    depth, j = depth - 1, j + 2
                else:
                    j += 1
            i = j
            continue
        if language == "python" and (m := _PYTHON_STRING_PREFIX.match(text, i)) and m.end() < n and text[m.end()] in "\"'":
            prefix = m.group(0)
            end = _skip_string(text, m.end(), language, f_prefix="f" in prefix.lower())
            yield Token("string", text[i:end], i, end)
            i = end
            continue
        if c == '"' or (c == "`" and language in ("go", "kotlin")) or (c == "'" and language == "python"):   # Kotlin: a name in backticks is one token
            end = _skip_string(text, i, language)
            yield Token("string", text[i:end], i, end)
            i = end
            continue
        if c == "'":   # a Go rune or a Kotlin character: 'a', '\'', 'A'
            end = _skip_quoted(text, i, "'")
            yield Token("string", text[i:end], i, end)
            i = end
            continue
        if c.isdigit():
            m = _NUMBER.match(text, i)
            end = m.end() if m else i + 1
            yield Token("number", text[i:end], i, end)
            i = end
            continue
        if m := _IDENT.match(text, i):
            yield Token("ident", m.group(0), i, m.end())
            i = m.end()
            continue
        for op in ops:
            if text.startswith(op, i):
                yield Token("op", op, i, i + len(op))
                i += len(op)
                break
        else:
            yield Token("op" if c in "+-*/<>=!&|%^~?:" else "punct", c, i, i + 1)
            i += 1


# ---- sites

def _operand_before(prev: Token | None, language: str) -> bool:
    """Whether the token before ends an operand, so that a `-` after it is a subtraction and not the sign of what follows."""
    if prev is None:
        return False
    if prev.kind in ("number", "string"):
        return True
    if prev.kind == "ident":
        return prev.text not in _PREFIX_WORDS[language]
    return prev.text in (")", "]", "}") or (language == "kotlin" and prev.text == "!!")


def _go_pointer(tokens: Sequence[Token], i: int, text: str) -> bool:
    """A Go `*` that is a pointer type or a dereference and not a product: a space before it and none after it (gofmt writes products as
    `a * b` or `a*b`), or the `*` of `[]*T` and `map[K]*V`."""
    t = tokens[i]
    before = t.start > 0 and text[t.start - 1] in " \t"
    after = t.end < len(text) and text[t.end] not in " \t\n"
    if before and after:
        return True
    prev = tokens[i - 1] if i else None
    if prev is not None and prev.text == "]":   # `[]*T`, `map[K]*V`: the bracket is empty, or opens after `map`
        depth, j = 0, i - 1
        while j >= 0:
            if tokens[j].text == "]":
                depth += 1
            elif tokens[j].text == "[":
                depth -= 1
                if depth == 0:
                    return j + 1 == i - 1 or (j > 0 and tokens[j - 1].text == "map")
            j -= 1
    return False


def _kotlin_type_argument(tokens: Sequence[Token], i: int, text: str) -> bool:
    """A Kotlin `<` or `>` that is part of a type (`List<Int>`, `Map<String, List<Int>>`): ktlint writes a comparison with a space on both
    sides, so one that touches a neighbour is a bracket."""
    t = tokens[i]
    return not (t.start > 0 and text[t.start - 1] in " \t\n" and t.end < len(text) and text[t.end] in " \t\n")


def _python_muted(tokens: Sequence[Token], text: str) -> tuple[set[int], set[int]]:
    """(the indices of the tokens of a Python file where no change is made, the indices of the tokens that start a statement). Muted: every
    token of a decorator, whatever number of lines it has (`@dataclass(frozen=True, slots=True)` is configuration, and a change there is
    mostly no change of behaviour); the integers inside `Literal[...]` (a type, not a value); the boolean of `strict=True` (zip's and
    its kin: it only turns on a check). A statement starts after a line break that is outside every bracket and is not a continuation
    (a backslash), and after a `;`: a `*` there is a star-target (`*head, tail = parts`), not a product."""
    starts: set[int] = set()
    depth = 0
    for i, t in enumerate(tokens):
        prev = tokens[i - 1] if i else None
        if prev is None or (depth == 0 and (prev.text == ";" or ("\n" in text[prev.end:t.start] and prev.text != "\\"))):
            starts.add(i)
        if t.kind == "punct" and t.text in "([{":
            depth += 1
        elif t.kind == "punct" and t.text in ")]}":
            depth = max(0, depth - 1)
    muted: set[int] = set()
    n = len(tokens)
    for i, t in enumerate(tokens):
        if t.text == "@" and t.kind == "punct" and i in starts:   # a decorator runs to the next statement
            j = i + 1
            while j < n and j not in starts:
                j += 1
            muted.update(range(i, j))
        elif t.kind == "ident" and t.text == "Literal" and i + 1 < n and tokens[i + 1].text == "[":
            depth, j = 0, i + 1
            while j < n:
                depth += (tokens[j].text == "[") - (tokens[j].text == "]")
                if depth == 0:
                    break
                j += 1
            muted.update(range(i, j + 1))
        elif t.kind == "ident" and t.text == "strict" and i + 2 < n and tokens[i + 1].text == "=" and tokens[i + 2].text in ("True", "False"):
            muted.add(i + 2)
    return muted, starts


def sites(text: str, language: str, path: str = "") -> list[Site]:
    """Every site of `text`, in source order."""
    tokens = list(scan(text, language))
    muted, starts = _python_muted(tokens, text) if language == "python" else (set(), set())
    newlines = [m.start() for m in re.finditer("\n", text)]
    lines = text.split("\n")
    booleans, logic = _BOOLEANS[language], _LOGIC[language]
    found: list[Site] = []

    def add(t: Token, kind: str, new: str) -> None:
        line = bisect.bisect_left(newlines, t.start) + 1
        found.append(Site(path, line, t.start - (newlines[line - 2] + 1 if line > 1 else 0) + 1, t.start, t.end, kind, t.text, new,
                          lines[line - 1].strip()))

    for i, t in enumerate(tokens):
        prev = tokens[i - 1] if i else None
        if i in muted:
            continue
        if t.kind == "ident":
            if t.text in booleans and not (prev is not None and prev.text == "." and prev.end == t.start):
                add(t, "boolean", booleans[t.text])
            elif t.text in logic and language == "python":
                add(t, "logic", logic[t.text])
        elif t.kind == "number":
            if _PLAIN_INT.fullmatch(t.text) and not (t.start and text[t.start - 1] == "."):
                value = int(t.text.replace("_", ""))
                add(t, "integer", str({0: 1, 1: 0}.get(value, value + 1)))
        elif t.kind == "op":
            if t.text in logic and language != "python":
                add(t, "logic", logic[t.text])
            elif t.text in _COMPARISON:
                if t.text in "<>" and language == "kotlin" and _kotlin_type_argument(tokens, i, text):
                    continue
                add(t, "comparison", _COMPARISON[t.text])
            elif t.text in _ARITHMETIC and _operand_before(prev, language):
                if i in starts:   # Python: the first token of a statement is not a binary operator (`*head, tail = parts`)
                    continue
                if t.text == "*" and language == "go" and _go_pointer(tokens, i, text):
                    continue
                add(t, "arithmetic", _ARITHMETIC[t.text])
    return found


# ---- order

def _key(seed: str, site: Site) -> str:
    return hashlib.sha256(f"{seed}\0{site.path}\0{site.start}\0{site.old}\0{site.new}".encode()).hexdigest()


def order(found: Mapping[str, Sequence[Site]], added: Mapping[str, set[str]], seed: str) -> list[Site]:
    """Every site of `found` ({path: its sites}) in the order they are tried: first those on a line the attempt added (`added`: {path: the
    stripped text of each added line}), then the others; in each group the files take turns (in an order the seed gives), and a file gives
    its sites on lines not yet used first, so that the changes are spread over the files and over the lines. Deterministic: the order depends
    on the seed and on the sites, nothing else."""
    def queue(site_list: Sequence[Site]) -> list[Site]:
        ranked = sorted(site_list, key=lambda s: _key(seed, s))
        seen: set[int] = set()
        first = [s for s in ranked if not (s.line in seen or seen.add(s.line))]
        taken = set(map(id, first))
        return first + [s for s in ranked if id(s) not in taken]

    out: list[Site] = []
    for group in (True, False):
        queues = []
        for path in sorted(found, key=lambda p: hashlib.sha256(f"{seed}\0{p}".encode()).hexdigest()):
            wanted = [s for s in found[path] if (s.source in added.get(path, ())) == group]
            if wanted:
                queues.append(queue(wanted))
        for turn in range(max((len(q) for q in queues), default=0)):
            out += [q[turn] for q in queues if turn < len(q)]
    return out


def seed_of(parts: Sequence[tuple[str, str]], salt: str = "") -> str:
    """The seed of a gate run: a digest of what the changes are made from (`parts`: (path, blob id) of the files the check reads, and of the
    tests: a different test is a different run) and `salt` (the stack's `[mutation]` table)."""
    h = hashlib.sha256(salt.encode())
    for path, oid in sorted(parts):
        h.update(f"\0{path}\0{oid}".encode())
    return h.hexdigest()
