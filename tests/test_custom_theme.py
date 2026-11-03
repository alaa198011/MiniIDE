"""Custom themes: saving / loading, robustness against garbage, and the shared contrast rules."""
import json
from dataclasses import fields

import pytest
from PySide6.QtGui import QColor

from miniide.theme import (
    COLOR_FIELDS, COLOR_GROUPS, COLOR_LABELS, CONTRAST_RULES, CUSTOM, DARK, HIGH_CONTRAST, LIGHT, THEMES, Theme,
    contrast_issues, contrast_ratio, theme_from_dict, theme_from_json, theme_to_dict, theme_to_json, with_color,
)

IDS = [t.name for t in THEMES]


# ---------------------------------------------------------------- the editor covers every colour
def test_every_colour_field_is_editable_exactly_once():
    theme_colours = {f.name for f in fields(Theme)} - {"name", "title"}
    assert set(COLOR_FIELDS) == theme_colours
    assert len(COLOR_FIELDS) == len(set(COLOR_FIELDS)) == 16
    assert set(COLOR_LABELS) == theme_colours and all(COLOR_LABELS.values())
    assert [title for title, _rows in COLOR_GROUPS] == ["Editor", "Panels and line numbers", "Syntax", "Messages"]


def test_contrast_rules_only_name_real_fields():
    for fg, bg, minimum in CONTRAST_RULES:
        assert fg in COLOR_FIELDS and bg in COLOR_FIELDS and fg != bg and 1.0 < minimum <= 7.0


# ---------------------------------------------------------------- storing a theme
@pytest.mark.parametrize("theme", THEMES, ids=IDS)
def test_round_trip_through_dict_and_json(theme):
    again = theme_from_json(theme_to_json(theme))
    assert theme_to_dict(again) == theme_to_dict(theme)
    assert (again.name, again.title) == (CUSTOM, "Custom")
    assert again.is_dark == theme.is_dark


def test_the_stored_form_is_plain_hex_json():
    data = json.loads(theme_to_json(DARK))
    assert set(data) == set(COLOR_FIELDS)
    assert all(isinstance(v, str) and len(v) == 7 and v.startswith("#") for v in data.values())
    assert data["background"] == "#1e1f22"


def test_missing_entries_come_from_the_base_theme():
    theme = theme_from_dict({"keyword": "#112233"}, base=DARK)
    assert theme.keyword.name() == "#112233"
    assert theme.background == DARK.background and theme.string == DARK.string


@pytest.mark.parametrize("bad", ["red", "#fff", "#12345", "#1234567", "112233", "#gg0000", "", None, 5, ["#112233"], {"x": 1}])
def test_malformed_values_fall_back_to_the_base(bad):
    theme = theme_from_dict({"keyword": bad, "string": "#00ff00"}, base=LIGHT)
    assert theme.keyword == LIGHT.keyword                                    # ignored
    assert theme.string.name() == "#00ff00"                                  # the good value next to it is kept


def test_upper_case_hex_is_accepted_and_normalised():
    assert theme_from_dict({"keyword": "#AABBCC"}).keyword.name() == "#aabbcc"


def test_unknown_keys_are_ignored():
    theme = theme_from_dict({"keyword": "#010203", "name": "hacked", "title": "x", "nonsense": "#ffffff", "is_dark": True})
    assert (theme.name, theme.title) == (CUSTOM, "Custom") and theme.keyword.name() == "#010203"


@pytest.mark.parametrize("text", ["", "   ", "not json", "{", "[1, 2]", "42", "null", '"text"', None, 7])
def test_unusable_stored_text_means_no_custom_theme(text):
    assert theme_from_json(text) is None


def test_empty_object_is_a_copy_of_the_base():
    theme = theme_from_json("{}", base=HIGH_CONTRAST)
    assert theme_to_dict(theme) == theme_to_dict(HIGH_CONTRAST)


def test_with_color_changes_one_field_only():
    changed = with_color(LIGHT, "keyword", QColor("#ff00ff"))
    assert changed.keyword.name() == "#ff00ff" and changed.string == LIGHT.string
    assert LIGHT.keyword.name() != "#ff00ff"                                 # the original is untouched
    with pytest.raises(KeyError):
        with_color(LIGHT, "name", QColor("#000000"))


# ---------------------------------------------------------------- the contrast report
@pytest.mark.parametrize("theme", THEMES, ids=IDS)
def test_built_in_themes_have_no_issues(theme):
    assert contrast_issues(theme) == []


def test_a_keyword_the_colour_of_the_background_is_reported():
    bad = with_color(LIGHT, "keyword", LIGHT.background)
    issues = contrast_issues(bad)
    pair = [i for i in issues if (i.foreground, i.background) == ("keyword", "background")]
    assert len(pair) == 1 and pair[0].ratio == pytest.approx(1.0) and pair[0].minimum == 4.5
    assert pair[0].message.startswith("Keywords on background: contrast 1.00:1")
    assert "4.5:1" in pair[0].message


def test_only_the_broken_pairs_are_reported():
    bad = with_color(DARK, "comment", DARK.background)
    assert {(i.foreground, i.background) for i in contrast_issues(bad)} == {("comment", "background"), ("comment", "current_line")}


def test_unreadable_text_is_reported_on_every_surface():
    grey = QColor("#808080")
    bad = LIGHT
    for field in ("background", "current_line", "foreground"):
        bad = with_color(bad, field, grey)
    pairs = {(i.foreground, i.background) for i in contrast_issues(bad)}
    assert {("foreground", "background"), ("foreground", "current_line")} <= pairs


def test_a_selection_that_cannot_be_seen_is_reported():
    bad = with_color(LIGHT, "selection", LIGHT.background)
    issues = [i for i in contrast_issues(bad) if i.foreground == "selection"]
    assert issues and "hard to see" in issues[0].message


def test_ratio_in_the_report_is_the_real_ratio():
    bad = with_color(LIGHT, "string", QColor("#9a9a9a"))
    issue = next(i for i in contrast_issues(bad) if (i.foreground, i.background) == ("string", "background"))
    assert issue.ratio == pytest.approx(contrast_ratio(QColor("#9a9a9a"), LIGHT.background))


def test_a_custom_theme_made_from_a_good_theme_stays_good():
    for theme in THEMES:
        assert contrast_issues(theme_from_dict(theme_to_dict(theme), base=LIGHT)) == []


def test_issue_messages_are_unique_per_pair():
    bad = theme_from_dict({f: "#777777" for f in COLOR_FIELDS})
    messages = [i.message for i in contrast_issues(bad)]
    assert len(messages) == len(set(messages)) > 20
