"""Code completion engine: decides *what* to offer for the text in front of the cursor (no Qt).

The editor widget (``editor.py``) shows the popup; everything that can be tested without a GUI lives here:
finding the word being typed and what surrounds it (``#include <``, ``import``, ``std::``, ``obj.``), staying
quiet inside comments and strings, collecting candidates (keywords, types, library functions, snippets and the
identifiers already used in the file), ranking them, and expanding snippets.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import Optional, Sequence

from . import languages as lang
from .toolchain import Language

MAX_DOCUMENT_CHARS = 400_000        # do not scan more than this for words (keeps typing smooth)
MAX_RESULTS = 200
MAX_DOC_WORDS = 400

# Entries are sorted alphabetically; this decides the order of entries with the same text.  A snippet comes
# before the bare keyword of the same name (``while`` gives the whole loop; the plain keyword is one key down).
KIND_RANK = {"snippet": -1, "keyword": 0, "type": 1, "builtin": 2, "function": 2, "std": 2, "module": 2,
             "header": 2, "directive": 2, "constant": 3, "word": 5}


@dataclass(frozen=True)
class Candidate:
    key: str            # what is matched against the typed prefix
    label: str          # what the popup shows
    insert: str         # what replaces the prefix (snippets: may contain newlines and one "$0" caret marker)
    kind: str           # keyword, type, builtin, function, std, constant, snippet, header, module, directive, word
    detail: str = ""    # tooltip: signature or short description


@dataclass(frozen=True)
class CompletionContext:
    kind: str           # "word" | "member" | "scope" | "directive" | "header" | "module" | "none"
    prefix: str         # the partial word in front of the cursor
    start: int          # column in the line where ``prefix`` starts
    opener: str = ""    # header: the opening "<" or '"'
    qualifier: str = ""  # scope: the name in front of "::" (e.g. "std")


_C_FAMILY = (Language.C, Language.CPP, Language.HEADER)
_INCLUDE = re.compile(r"""^\s*#\s*include\s*([<"])([\w./+\-]*)$""")
_DIRECTIVE = re.compile(r"^\s*#\s*(\w*)$")
_PY_IMPORT = re.compile(r"^\s*(?:import\s+(?:[\w.]+\s*,\s*)*|from\s+)([\w.]*)$")
_TRAILING_WORD = re.compile(r"\w*$")
_WORD = re.compile(r"(?<!\w)[^\W\d]\w*")           # an identifier, not the tail of a number like 0xFF or 4abc


def context_at(before: str, language: Language) -> CompletionContext:
    """Analyse the text of the current line in front of the cursor."""
    if language in _C_FAMILY:
        m = _INCLUDE.match(before)
        if m:
            return CompletionContext("header", m.group(2), len(before) - len(m.group(2)), opener=m.group(1))
        m = _DIRECTIVE.match(before)
        if m:
            return CompletionContext("directive", m.group(1), len(before) - len(m.group(1)))
    elif language is Language.PYTHON:
        m = _PY_IMPORT.match(before)
        if m:
            return CompletionContext("module", m.group(1), len(before) - len(m.group(1)))

    prefix = _TRAILING_WORD.search(before).group()          # type: ignore[union-attr]  (always matches, maybe empty)
    start = len(before) - len(prefix)
    if prefix[:1].isdigit():                                  # the user is typing a number
        return CompletionContext("none", "", len(before))
    head = before[:start]
    if language in (Language.CPP, Language.HEADER, Language.C) and head.endswith("::"):
        q = re.search(r"(\w+)::$", head)
        return CompletionContext("scope", prefix, start, qualifier=q.group(1) if q else "")
    if head.endswith(".") or head.endswith("->"):
        return CompletionContext("member", prefix, start)
    return CompletionContext("word", prefix, start)


def in_comment_or_string(before: str, language: Language, inside_block: str = "") -> bool:
    """Is the end of ``before`` (the line up to the cursor) inside a comment or a string literal?

    ``inside_block`` says that the previous lines left a multi-line construct open: ``"comment"`` (C block
    comment) or the triple quote that closes a Python string - three double or three single quotes (the plain
    word ``"string"`` means three double quotes)."""
    py = language is Language.PYTHON
    state = inside_block                                     # "", "comment" or "string"
    quote = '"""'                                            # closes a multi-line Python string
    if state in ('"""', "'''"):
        state, quote = "string", state
    i, n = 0, len(before)
    while i < n:
        c = before[i]
        if state == "comment":                               # C block comment
            end = before.find("*/", i)
            if end < 0:
                return True
            i, state = end + 2, ""
            continue
        if state == "string":                                # Python triple-quoted string
            end = _find_unescaped(before, quote, i)
            if end < 0:
                return True
            i, state = end + len(quote), ""
            continue
        if py:
            if c == "#":
                return True
            if c in "\"'":
                triple = c * 3
                if before.startswith(triple, i):
                    end = _find_unescaped(before, triple, i + 3)
                    if end < 0:
                        return True
                    i = end + 3
                    continue
        else:
            if before.startswith("//", i):
                return True
            if before.startswith("/*", i):
                state = "comment"
                i += 2
                continue
        if c in "\"'":
            j = i + 1
            while j < n and before[j] != c:
                j += 2 if before[j] == "\\" else 1
            if j >= n:
                return True                                   # the string is still open at the cursor
            i = j + 1
            continue
        i += 1
    return state != ""


def _find_unescaped(text: str, delimiter: str, start: int) -> int:
    j = start
    while j < len(text):
        if text[j] == "\\":
            j += 2
        elif text.startswith(delimiter, j):
            return j
        else:
            j += 1
    return -1


def extract_words(text: str, min_len: int = 3, exclude: str = "") -> list[str]:
    """Identifiers used in ``text`` (most frequent first).

    ``exclude`` is the half-typed word at the cursor: one occurrence of it is not counted, so it is not
    suggested back to the user unless it also appears elsewhere."""
    if len(text) > MAX_DOCUMENT_CHARS:
        text = text[:MAX_DOCUMENT_CHARS]
    counts = Counter(w for w in _WORD.findall(text) if len(w) >= min_len)
    if exclude and exclude in counts:
        counts[exclude] -= 1
    words = [(w, c) for w, c in counts.items() if c > 0]
    words.sort(key=lambda wc: (-wc[1], wc[0].lower(), wc[0]))
    return [w for w, _ in words[:MAX_DOC_WORDS]]


# ---------------------------------------------------------------------- candidate lists
_BASE_CACHE: dict[Language, list[Candidate]] = {}
_CONSTANT_WORDS = {"NULL", "EOF", "true", "false", "True", "False", "None"}


def _base_candidates(language: Language) -> list[Candidate]:
    cached = _BASE_CACHE.get(language)
    if cached is not None:
        return cached
    out: dict[tuple[str, str], Candidate] = {}

    def add(key: str, kind: str, detail: str = "", label: str = "", insert: str = "") -> None:
        out.setdefault((key, kind), Candidate(key, label or key, insert or key, kind, detail))

    def add_words(words, default_kind: str) -> None:
        for w in sorted(words):
            add(w, "constant" if w in _CONSTANT_WORDS else default_kind)

    if language in (Language.C, Language.CPP, Language.HEADER):
        cpp = language is not Language.C
        add_words(lang.CPP_KEYWORDS if cpp else lang.C_KEYWORDS, "keyword")
        add_words(lang.CPP_TYPES if cpp else lang.C_TYPES, "type")
        for name, sig in lang.C_FUNCTIONS.items():
            add(name, "function", sig)
        for name, text in lang.C_CONSTANTS.items():
            add(name, "constant", text)
        if cpp:
            for name, text in lang.CPP_STD.items():
                add(name, "std", text)
        for s in (lang.CPP_SNIPPETS if cpp else lang.C_SNIPPETS):
            add(s.key, "snippet", s.detail, s.label, s.body)
    elif language is Language.PYTHON:
        add_words(lang.PY_KEYWORDS, "keyword")
        for w in sorted(lang.PY_BUILTINS):
            if w in ("self", "cls"):
                add(w, "keyword", "the instance / class inside a method")
            else:
                add(w, "builtin", lang.PY_BUILTIN_DOC.get(w, ""))
        for s in lang.PY_SNIPPETS:
            add(s.key, "snippet", s.detail, s.label, s.body)
    result = list(out.values())
    _BASE_CACHE[language] = result
    return result


def _starts(candidates, prefix: str):
    p = prefix.lower()
    return [c for c in candidates if c.key.lower().startswith(p)]


def build_candidates(
    language: Language,
    ctx: CompletionContext,
    document_text: str = "",
    manual: bool = False,
    limit: int = MAX_RESULTS,
    words: Optional[Sequence[str]] = None,
) -> list[Candidate]:
    """What to offer for ``ctx``.  ``manual`` is true when the user asked (Ctrl+Space) rather than typed.

    Identifiers already used in the file come from ``words`` (the editor caches them while a popup is open) or,
    if that is not given, are extracted from ``document_text``."""
    if ctx.kind == "none":
        return []
    if ctx.kind == "header":
        names = lang.C_HEADERS if language is Language.C else (*lang.CPP_HEADERS, *lang.C_HEADERS)
        found = [Candidate(n, n, n, "header", "#include " + (ctx.opener or "<") + n) for n in dict.fromkeys(names)]
    elif ctx.kind == "directive":
        found = [Candidate(n, n, n, "directive", "#" + n) for n in lang.DIRECTIVES]
    elif ctx.kind == "module":
        found = [Candidate(n, n, n, "module", "import " + n) for n in lang.PY_MODULES]
    elif ctx.kind == "scope":
        found = [c for c in _base_candidates(language) if c.kind == "std"] if ctx.qualifier == "std" else []
    else:
        found = [] if ctx.kind == "member" else list(_base_candidates(language))
        if ctx.kind == "word" and not ctx.prefix:
            found = [c for c in found if c.kind in ("keyword", "type", "snippet")]     # "show me everything" is too much
    matches = _starts(found, ctx.prefix)

    if ctx.kind in ("word", "member") and (words is not None or document_text) and (ctx.prefix or manual):
        known = {c.key.lower() for c in matches}
        pool = words if words is not None else extract_words(document_text, exclude=ctx.prefix)
        for w in pool:
            if w.lower().startswith(ctx.prefix.lower()) and w.lower() not in known:
                matches.append(Candidate(w, w, w, "word", "used in this file"))
                known.add(w.lower())

    if not manual and ctx.prefix:                                 # nothing to complete if it is already typed in full
        matches = [c for c in matches if c.kind == "snippet" or c.key != ctx.prefix]
    matches.sort(key=lambda c: (c.key.lower(), KIND_RANK.get(c.kind, 9), c.key))
    return matches[:limit]


def should_auto_trigger(ctx: CompletionContext, typed: str) -> bool:
    """Should typing ``typed`` open the popup by itself?  (Ctrl+Space always works.)"""
    if ctx.kind == "none" or len(typed) != 1:
        return False
    wordy = typed.isalnum() or typed == "_"
    if ctx.kind == "header":
        return wordy or typed in '<"/.-+'
    if ctx.kind == "directive":
        return wordy or typed == "#"
    if ctx.kind == "scope":
        return wordy or typed == ":"
    if ctx.kind == "module":
        return wordy and len(ctx.prefix) >= 1
    return wordy and len(ctx.prefix) >= 2                       # plain words and members


def expand_snippet(body: str, indent: str = "", indent_unit: str = "    ") -> tuple[str, int]:
    """Prepare snippet text for insertion: continue indentation on new lines and locate the caret.

    Returns ``(text, caret_offset)`` - the offset of the ``$0`` marker (or the end if there is none)."""
    del indent_unit                                                # snippets already contain their own indentation
    text = body.replace("\n", "\n" + indent)
    caret = text.find("$0")
    if caret < 0:
        return text, len(text)
    return text.replace("$0", "", 1).replace("$0", ""), caret


def closer_for(opener: str) -> str:
    return {"<": ">", '"': '"'}.get(opener, "")
