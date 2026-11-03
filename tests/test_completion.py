"""The completion engine (pure logic) and the language data it uses."""
import re

import pytest

from miniide import languages as lang
from miniide.completion import (
    Candidate,
    build_candidates,
    closer_for,
    context_at,
    expand_snippet,
    extract_words,
    in_comment_or_string,
    should_auto_trigger,
)
from miniide.toolchain import Language

C, CPP, PY, H = Language.C, Language.CPP, Language.PYTHON, Language.HEADER


def keys(cands):
    return [c.key for c in cands]


def complete(before, language, doc="", manual=False):
    ctx = context_at(before, language)
    return build_candidates(language, ctx, doc, manual)


# ---------------------------------------------------------------- language data
class TestLanguageData:
    @pytest.mark.parametrize("snippets", [lang.C_SNIPPETS, lang.CPP_SNIPPETS, lang.PY_SNIPPETS])
    def test_snippets_are_well_formed(self, snippets):
        seen = set()
        for s in snippets:
            assert s.key and s.label and s.body and s.detail
            assert s.key not in seen, f"duplicate snippet key {s.key}"
            seen.add(s.key)
            assert s.body.count("$0") <= 1, s.key

    def test_every_block_snippet_places_the_caret(self):
        for s in (*lang.C_SNIPPETS, *lang.CPP_SNIPPETS, *lang.PY_SNIPPETS):
            if "\n" in s.body:
                assert "$0" in s.body, s.key

    def test_function_signatures_look_like_signatures(self):
        for name, sig in lang.C_FUNCTIONS.items():
            assert re.fullmatch(r"[A-Za-z_]\w*", name), name
            assert name in sig and "(" in sig, name

    def test_headers_have_no_brackets_or_duplicates(self):
        for group in (lang.C_HEADERS, lang.CPP_HEADERS, lang.PY_MODULES, lang.DIRECTIVES):
            assert len(group) == len(set(group))
            assert not any(set("<>\" ") & set(x) for x in group)

    def test_cpp_is_a_superset_of_the_c_keywords_that_matter(self):
        for word in ("if", "for", "while", "return", "struct", "int"):
            assert word in lang.CPP_KEYWORDS | lang.CPP_TYPES

    def test_python_data(self):
        assert {"def", "class", "import", "lambda"} <= lang.PY_KEYWORDS
        assert {"print", "len", "range"} <= lang.PY_BUILTINS
        assert "os" in lang.PY_MODULES and "sys" in lang.PY_MODULES


# ---------------------------------------------------------------- context_at
class TestContext:
    def test_plain_word(self):
        c = context_at("    int cou", C)
        assert (c.kind, c.prefix, c.start) == ("word", "cou", 8)

    def test_empty_prefix_after_space(self):
        c = context_at("int ", C)
        assert c.kind == "word" and c.prefix == "" and c.start == 4

    def test_number_is_not_completed(self):
        assert context_at("x = 12", C).kind == "none"
        assert context_at("x = 0x1F", C).kind == "none"

    def test_identifier_with_digits(self):
        assert context_at("value2", C).prefix == "value2"

    @pytest.mark.parametrize("before, opener, prefix", [
        ("#include <std", "<", "std"),
        ("#include <", "<", ""),
        ('#include "my', '"', "my"),
        ("  #  include <sys/ty", "<", "sys/ty"),
    ])
    def test_include(self, before, opener, prefix):
        c = context_at(before, C)
        assert c.kind == "header" and c.opener == opener and c.prefix == prefix
        assert c.start == len(before) - len(prefix)

    def test_directive(self):
        c = context_at("#def", C)
        assert (c.kind, c.prefix, c.start) == ("directive", "def", 1)
        assert context_at("  # ", C).kind == "directive"

    def test_directive_is_c_only(self):
        assert context_at("#def", PY).kind == "word"        # a Python comment

    def test_scope(self):
        c = context_at("std::co", CPP)
        assert c.kind == "scope" and c.qualifier == "std" and c.prefix == "co" and c.start == 5
        assert context_at("std::", CPP).prefix == ""

    def test_member(self):
        assert context_at("obj.na", CPP).kind == "member"
        assert context_at("ptr->va", C).kind == "member"
        assert context_at("self.x", PY).kind == "member"

    def test_python_import(self):
        assert context_at("import o", PY).kind == "module"
        assert context_at("from os.pa", PY).prefix == "os.pa"
        assert context_at("import os, su", PY).prefix == "su"

    def test_python_non_import_line(self):
        assert context_at("importance", PY).kind == "word"
        assert context_at("importance = imp", PY).kind == "word"

    def test_header_file_language_behaves_like_cpp(self):
        assert context_at("std::vec", H).kind == "scope"
        assert context_at("#include <ve", H).kind == "header"


# ---------------------------------------------------------------- comments and strings
class TestCommentsAndStrings:
    @pytest.mark.parametrize("before", [
        "// todo pri",
        "int x; // pri",
        "/* pri",
        'printf("hel',
        "char c = 'a",
        r'puts("a \" b',
        "int a; /* x */ /* y",
        "/* a // b",
    ])
    def test_inside_c(self, before):
        assert in_comment_or_string(before, C)

    @pytest.mark.parametrize("before", [
        "int pri",
        'printf("hello"); pri',
        "/* x */ pri",
        r'char *s = "a \\"; pri',
        "x = 1; ",
        "http_url = a / b",
        "",
    ])
    def test_outside_c(self, before):
        assert not in_comment_or_string(before, C)

    @pytest.mark.parametrize("before", [
        "# a comment pri",
        "x = 1  # note",
        'print("hel',
        "s = 'abc",
        'doc = """still open',
        "s = '''x' still",
    ])
    def test_inside_python(self, before):
        assert in_comment_or_string(before, PY)

    @pytest.mark.parametrize("before", [
        "pri",
        'print("a # not a comment"); pri',
        'x = """closed"""; pri',
        "x = 'it''s'; pri",
    ])
    def test_outside_python(self, before):
        assert not in_comment_or_string(before, PY)

    def test_multiline_state_carried_in(self):
        assert in_comment_or_string("still in comment", C, inside_block="comment")
        assert not in_comment_or_string("closes */ pri", C, inside_block="comment")
        assert in_comment_or_string("more text", PY, inside_block="string")
        assert not in_comment_or_string('end""" pri', PY, inside_block="string")

    def test_the_triple_quote_kind_matters(self):
        assert in_comment_or_string("it\'s \"\"\" still inside", PY, inside_block="'''")
        assert not in_comment_or_string("closes ''' pri", PY, inside_block="'''")
        assert in_comment_or_string("closes ''' not", PY, inside_block='"""')

    def test_hash_in_c_string_is_not_a_comment_start(self):
        assert not in_comment_or_string('puts("#"); pri', C)


# ---------------------------------------------------------------- words in the document
class TestExtractWords:
    def test_frequency_order(self):
        text = "alpha beta beta gamma gamma gamma"
        assert extract_words(text) == ["gamma", "beta", "alpha"]

    def test_short_words_and_numbers_skipped(self):
        text = "a bb ccc 123 4abc _x _long_name"
        assert extract_words(text) == ["_long_name", "ccc"]

    def test_numeric_literals_do_not_leak_words(self):
        assert extract_words("x = 0xFF + 1e5 + 10ul + 0b101") == []

    def test_current_word_not_suggested_back(self):
        assert extract_words("hello hello", exclude="hel") == ["hello"]
        assert extract_words("foo bar", exclude="foo") == ["bar"]
        assert "foo" in extract_words("foo foo bar", exclude="foo")

    def test_alphabetical_tie_break(self):
        assert extract_words("zeta alpha mid") == ["alpha", "mid", "zeta"]

    def test_huge_text_is_truncated_not_slow(self):
        words = extract_words("word " * 2_000_000)
        assert words == ["word"]

    def test_unicode_identifiers(self):
        assert "größe" in extract_words("größe = 3")


# ---------------------------------------------------------------- build_candidates
class TestCandidates:
    def test_c_function_with_signature(self):
        out = complete("    prin", C)
        c = next(c for c in out if c.key == "printf")
        assert c.kind == "function" and "format" in c.detail

    def test_c_keywords_and_types(self):
        out = complete("whi", C)
        assert next(c.kind for c in out if c.key == "while" and c.kind != "snippet") == "keyword"
        assert next(c.kind for c in complete("size_", C) if c.key == "size_t") == "type"

    def test_case_insensitive_prefix(self):
        assert "printf" in keys(complete("PRIN", C))

    def test_cpp_only_words_not_offered_in_c(self):
        assert "namespace" not in keys(complete("names", C))
        assert "namespace" in keys(complete("names", CPP))
        assert "class" not in keys(complete("clas", C))

    def test_python_only_words_not_offered_in_c(self):
        assert "lambda" not in keys(complete("lamb", C))
        assert "lambda" in keys(complete("lamb", PY))

    def test_python_builtin_with_doc(self):
        c = next(c for c in complete("pri", PY) if c.key == "print")
        assert c.kind == "builtin" and c.detail.startswith("print(")

    def test_python_self_is_a_keyword_kind(self):
        assert next(c for c in complete("sel", PY) if c.key == "self").kind == "keyword"

    def test_constants(self):
        assert next(c for c in complete("NUL", C) if c.key == "NULL").kind == "constant"
        assert next(c for c in complete("Tru", PY) if c.key == "True").kind == "constant"

    def test_snippets_listed_with_insert_text(self):
        c = next(c for c in complete("mai", C) if c.kind == "snippet")
        assert c.key == "main" and "$0" in c.insert and "int main" in c.insert
        assert c.label.startswith("main")

    def test_a_fully_typed_word_is_not_offered_again(self):
        # only the snippet of the same name remains (so typing "while" + Tab still expands it)
        assert [c.kind for c in complete("while", C) if c.key == "while"] == ["snippet"]
        assert "whiles" not in keys(complete("whiles", C))
        assert "keyword" in [c.kind for c in complete("while", C, manual=True) if c.key == "while"]
        assert complete("static_assert", CPP) == []

    def test_fully_typed_snippet_key_still_expands(self):
        assert "main" in keys(complete("main", C))

    @pytest.mark.parametrize("manual", [False, True])
    def test_empty_prefix_offers_only_a_short_useful_list(self, manual):
        out = complete("    ", C, "alpha_var beta_var", manual=manual)
        assert out and all(c.kind in ("keyword", "type", "snippet", "word") for c in out)
        assert not any(c.kind in ("function", "constant") for c in out)      # no 100-line dump of library calls
        if not manual:
            assert not any(c.kind == "word" for c in out)                    # words only on request

    def test_document_words(self):
        doc = "int cursor = 0;\ncursor++;\nint cursor_pos;\n"
        out = complete("    cur", C, doc)
        assert keys(out) == ["cursor", "cursor_pos"]
        assert all(c.kind == "word" for c in out)

    def test_document_word_does_not_duplicate_a_keyword(self):
        doc = "while while while"
        out = complete("whi", C, doc)
        assert not [c for c in out if c.kind == "word"]
        assert {c.kind for c in out if c.key == "while"} == {"keyword", "snippet"}

    def test_dedup_is_case_insensitive_between_sources(self):
        doc = "Printf Printf"
        assert sum(1 for k in keys(complete("prin", C, doc)) if k.lower() == "printf") == 1

    def test_the_word_being_typed_is_not_suggested(self):
        assert "zzq" not in keys(complete("zzq", C, "zzq"))
        assert "zzqx" in keys(complete("zzq", C, "zzqx zzq"))

    def test_member_access_offers_document_words_only(self):
        doc = "point.xcoord = 1; point.ycoord = 2;"
        out = complete("point.xc", C, doc)
        assert keys(out) == ["xcoord"]
        assert complete("point.", C, "") == []

    def test_cpp_scope_std(self):
        out = complete("std::co", CPP, "count_value = 1")
        assert "cout" in keys(out) and "count_value" not in keys(out)
        assert all(c.kind == "std" for c in out)

    def test_cpp_scope_other_namespace_offers_nothing(self):
        assert complete("foo::ba", CPP, "bar bar") == []

    def test_cpp_std_vector_detail(self):
        assert "vector" in next(c for c in complete("std::vec", CPP) if c.key == "vector").detail.lower()

    def test_include_headers(self):
        out = complete("#include <std", C)
        assert {"stdio.h", "stdlib.h"} <= set(keys(out))
        assert all(c.kind == "header" for c in out)
        assert "iostream" not in keys(complete("#include <io", C))
        assert "iostream" in keys(complete("#include <io", CPP))

    def test_cpp_can_include_c_headers(self):
        assert "stdio.h" in keys(complete("#include <stdi", CPP))

    def test_include_without_duplicates(self):
        names = keys(complete("#include <", CPP))
        assert len(names) == len(set(names))

    def test_directives(self):
        assert keys(complete("#inc", C)) == ["include"]
        assert {"if", "ifdef", "ifndef", "include"} <= set(keys(complete("#i", C)))
        assert "if" not in keys(complete("#if", C))                     # already typed in full

    def test_python_modules(self):
        assert {"os", "operator"} <= set(keys(complete("import o", PY)))
        assert "sys" in keys(complete("from sy", PY))

    def test_nothing_while_typing_a_number(self):
        assert complete("x = 12", C, "12 12 12") == []

    def test_precomputed_words_are_used(self):
        ctx = context_at("zz", C)
        out = build_candidates(C, ctx, document_text="IGNORED zzfromtext", words=["zzcached"])
        assert keys(out) == ["zzcached"]

    def test_limit_and_order(self):
        out = build_candidates(C, context_at("s", C))
        assert 0 < len(out) <= 200
        lowered = [c.key.lower() for c in out]
        assert lowered == sorted(lowered)

    def test_same_text_ordering_puts_the_snippet_first(self):
        out = complete("fo", C)
        same = [c for c in out if c.key == "for"]
        assert [c.kind for c in same] == ["snippet", "keyword"]

    def test_results_are_candidates(self):
        assert all(isinstance(c, Candidate) for c in complete("s", PY))

    def test_candidates_are_cached_and_unchanged_by_use(self):
        a = build_candidates(C, context_at("pr", C))
        b = build_candidates(C, context_at("pr", C))
        assert a == b


# ---------------------------------------------------------------- snippets
class TestSnippetExpansion:
    def test_caret_position(self):
        text, caret = expand_snippet("if ($0) {\n}")
        assert text == "if () {\n}" and caret == 4

    def test_no_marker_puts_caret_at_end(self):
        text, caret = expand_snippet("hello")
        assert (text, caret) == ("hello", 5)

    def test_indent_is_continued(self):
        text, caret = expand_snippet("for (;;) {\n    $0\n}", indent="    ")
        assert text == "for (;;) {\n        \n    }"
        assert text[caret - 8:caret] == "        "

    def test_only_first_marker_counts(self):
        text, caret = expand_snippet("a$0b$0c")
        assert text == "abc" and caret == 1

    @pytest.mark.parametrize("snippets", [lang.C_SNIPPETS, lang.CPP_SNIPPETS, lang.PY_SNIPPETS])
    def test_all_snippets_expand_without_leftover_markers(self, snippets):
        for s in snippets:
            text, caret = expand_snippet(s.body, indent="  ")
            assert "$0" not in text and 0 <= caret <= len(text), s.key

    def test_closer_for(self):
        assert closer_for("<") == ">" and closer_for('"') == '"' and closer_for("") == ""


# ---------------------------------------------------------------- when the popup opens by itself
class TestAutoTrigger:
    def trig(self, before, typed, language=C):
        return should_auto_trigger(context_at(before, language), typed)

    def test_words_need_two_letters(self):
        assert not self.trig("p", "p")
        assert self.trig("pr", "r")
        assert not self.trig("x = ", " ")

    def test_only_word_characters_open_a_word_popup(self):
        assert not self.trig("pri(", "(") and not self.trig("pr;", ";")
        assert self.trig("_x", "x")

    def test_include_opens_on_the_bracket(self):
        assert self.trig("#include <", "<")
        assert self.trig('#include "', '"')
        assert self.trig("#include <sys/", "/")
        assert not self.trig("#include <stdio.h>", ">")

    def test_directive_opens_on_hash(self):
        assert self.trig("#", "#")
        assert self.trig("#de", "e")

    def test_scope_opens_on_second_colon(self):
        assert self.trig("std::", ":", CPP)
        assert self.trig("std::c", "c", CPP)

    def test_python_import(self):
        assert self.trig("import o", "o", PY)
        assert not self.trig("import ", " ", PY)

    def test_numbers_and_multi_character_input_never_trigger(self):
        assert not self.trig("x = 12", "2")
        assert not should_auto_trigger(context_at("pri", C), "ri")
        assert not should_auto_trigger(context_at("pri", C), "")
