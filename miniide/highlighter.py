"""Syntax highlighting for C, C++ and Python.

A small hand-written scanner is used instead of a pile of regexes: it handles
strings containing ``//`` or ``#``, block comments and Python triple-quoted
strings that span lines (tracked through the block state).
"""
from __future__ import annotations

import re

from PySide6.QtGui import QFont, QSyntaxHighlighter, QTextCharFormat, QTextDocument

from .languages import C_KEYWORDS, C_TYPES, CPP_KEYWORDS, CPP_TYPES, PY_BUILTINS, PY_KEYWORDS
from .theme import LIGHT, Theme
from .toolchain import Language

_IDENT = re.compile(r"[A-Za-z_]\w*")
_NUMBER = re.compile(r"0[xX][0-9a-fA-F']+[uUlL]*|0[bB][01']+|(?:\d[\d_']*\.?[\d_']*|\.\d[\d_']*)(?:[eE][+-]?\d+)?[fFuUlLjJ]*")
_DIRECTIVE = re.compile(r"\s*#\s*(\w*)")
_INCLUDE_ARG = re.compile(r"\s*(<[^>\n]*>)")

NORMAL, BLOCK_COMMENT, TRIPLE_SINGLE, TRIPLE_DOUBLE = 0, 1, 2, 3


def _find_close(text: str, delim: str, start: int) -> int:
    """Index of the closing ``delim`` (honouring backslash escapes) or -1."""
    j, n = start, len(text)
    while j < n:
        if text[j] == "\\":
            j += 2
        elif text.startswith(delim, j):
            return j
        else:
            j += 1
    return -1


class CodeHighlighter(QSyntaxHighlighter):
    def __init__(self, document: QTextDocument, language: Language = Language.UNKNOWN, theme: Theme = LIGHT):
        super().__init__(document)
        self._language = language
        self._theme = theme
        self._build_formats()

    # -- configuration -------------------------------------------------------
    def set_language(self, language: Language) -> None:
        if language is not self._language:
            self._language = language
            self.rehighlight()

    def set_theme(self, theme: Theme) -> None:
        self._theme = theme
        self._build_formats()
        self.rehighlight()

    def _build_formats(self) -> None:
        def fmt(color, bold=False, italic=False) -> QTextCharFormat:
            f = QTextCharFormat()
            f.setForeground(color)
            if bold:
                f.setFontWeight(QFont.Weight.Bold)
            f.setFontItalic(italic)
            return f

        t = self._theme
        self.f_keyword = fmt(t.keyword, bold=True)
        self.f_type = fmt(t.type_)
        self.f_builtin = fmt(t.builtin)
        self.f_function = fmt(t.function)
        self.f_string = fmt(t.string)
        self.f_comment = fmt(t.comment, italic=True)
        self.f_number = fmt(t.number)
        self.f_preproc = fmt(t.preproc)

    # -- scanning ------------------------------------------------------------
    def highlightBlock(self, text: str) -> None:
        lang = self._language
        if lang is Language.UNKNOWN:
            self.setCurrentBlockState(NORMAL)
            return
        py = lang is Language.PYTHON
        keywords = PY_KEYWORDS if py else (C_KEYWORDS if lang is Language.C else CPP_KEYWORDS)
        types = frozenset() if py else (C_TYPES if lang is Language.C else CPP_TYPES)
        n = len(text)
        i = 0
        state = max(self.previousBlockState(), NORMAL)

        # Continue a construct that started on an earlier line.
        if state == BLOCK_COMMENT:
            end = text.find("*/")
            if end < 0:
                self.setFormat(0, n, self.f_comment)
                self.setCurrentBlockState(BLOCK_COMMENT)
                return
            self.setFormat(0, end + 2, self.f_comment)
            i, state = end + 2, NORMAL
        elif state in (TRIPLE_SINGLE, TRIPLE_DOUBLE):
            delim = "'''" if state == TRIPLE_SINGLE else '"""'
            end = _find_close(text, delim, 0)
            if end < 0:
                self.setFormat(0, n, self.f_string)
                self.setCurrentBlockState(state)
                return
            self.setFormat(0, end + 3, self.f_string)
            i, state = end + 3, NORMAL

        # Preprocessor directive (C / C++)
        if not py and i == 0:
            m = _DIRECTIVE.match(text)
            if m and text.lstrip().startswith("#"):
                self.setFormat(0, m.end(), self.f_preproc)
                i = m.end()
                if m.group(1) == "include":
                    inc = _INCLUDE_ARG.match(text, i)
                    if inc:
                        self.setFormat(inc.start(1), inc.end(1) - inc.start(1), self.f_string)
                        i = inc.end()

        while i < n:
            c = text[i]

            if not py and text.startswith("//", i):
                self.setFormat(i, n - i, self.f_comment)
                break
            if not py and text.startswith("/*", i):
                end = text.find("*/", i + 2)
                if end < 0:
                    self.setFormat(i, n - i, self.f_comment)
                    state = BLOCK_COMMENT
                    break
                self.setFormat(i, end + 2 - i, self.f_comment)
                i = end + 2
                continue
            if py and c == "#":
                self.setFormat(i, n - i, self.f_comment)
                break

            if c in "\"'":
                if py and text.startswith(c * 3, i):
                    delim = c * 3
                    end = _find_close(text, delim, i + 3)
                    if end < 0:
                        self.setFormat(i, n - i, self.f_string)
                        state = TRIPLE_SINGLE if c == "'" else TRIPLE_DOUBLE
                        break
                    self.setFormat(i, end + 3 - i, self.f_string)
                    i = end + 3
                    continue
                j = i + 1
                while j < n and text[j] != c:
                    j += 2 if text[j] == "\\" else 1
                j = min(j + 1, n)
                self.setFormat(i, j - i, self.f_string)
                i = j
                continue

            if py and c == "@" and not text[:i].strip():
                m = re.compile(r"@[\w.]+").match(text, i)
                if m:
                    self.setFormat(i, m.end() - i, self.f_preproc)
                    i = m.end()
                    continue

            if c.isdigit() or (c == "." and i + 1 < n and text[i + 1].isdigit()):
                m = _NUMBER.match(text, i)
                if m and m.end() > i:
                    self.setFormat(i, m.end() - i, self.f_number)
                    i = m.end()
                    continue

            if c.isalpha() or c == "_":
                m = _IDENT.match(text, i)
                word = m.group(0)
                if word in keywords:
                    self.setFormat(i, len(word), self.f_keyword)
                elif word in types:
                    self.setFormat(i, len(word), self.f_type)
                elif py and word in PY_BUILTINS:
                    self.setFormat(i, len(word), self.f_builtin)
                elif text[m.end():].lstrip().startswith("("):
                    self.setFormat(i, len(word), self.f_function)
                i = m.end()
                continue

            i += 1

        self.setCurrentBlockState(state)
