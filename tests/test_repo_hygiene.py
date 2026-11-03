"""Cheap checks that keep release metadata and resources consistent."""
import re
from pathlib import Path

from miniide import __version__

ROOT = Path(__file__).resolve().parent.parent


def test_changelog_documents_the_current_version():
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert re.search(rf"^## \[{re.escape(__version__)}\]", text, re.MULTILINE), \
        f"CHANGELOG.md has no section for version {__version__}"


def test_icon_is_a_valid_svg(qapp):
    from miniide.theme import app_icon

    icon = app_icon()
    assert (ROOT / "miniide" / "resources" / "icon.svg").is_file()
    assert not icon.isNull()
    pixmap = icon.pixmap(64, 64)
    assert not pixmap.isNull() and pixmap.width() == 64


def test_window_has_an_icon(window):
    assert not window.windowIcon().isNull()


def test_required_project_files_exist():
    for name in ("README.md", "LICENSE", "CHANGELOG.md", "CONTRIBUTING.md", "pyproject.toml", ".gitignore",
                 ".github/workflows/ci.yml", ".github/ISSUE_TEMPLATE/bug_report.yml", "docs/PROJECTS.md",
                 "docs/WINDOWS_TEST_CHECKLIST.md", "examples/project-demo/project-demo.miniide", "tools/make_icons.py",
                 "miniide/resources/icon.svg", "miniide/resources/icon.ico", "miniide/resources/icon-256.png", "miniide/resources/icon-512.png"):
        assert (ROOT / name).is_file(), name


def test_every_example_is_referenced_in_the_readme_or_tests():
    """Top-level entries of examples/ (single files, or a whole example folder) must be documented or tested."""
    haystack = (ROOT / "README.md").read_text(encoding="utf-8") + "".join(
        p.read_text(encoding="utf-8") for p in (ROOT / "tests").glob("test_*.py"))
    for example in (ROOT / "examples").iterdir():
        assert example.name in haystack, f"examples/{example.name} is neither documented nor tested"


# --------------------------------------------------------------------------- docs stay in sync with the code
def test_project_docs_mention_every_setting():
    """If a setting is added to the project format, docs/PROJECTS.md must explain it."""
    from miniide.project import Configuration, Project

    docs = (ROOT / "docs" / "PROJECTS.md").read_text(encoding="utf-8")
    top_level = set(Project(path=Path("x.miniide"), name="x").to_dict()) - {"run"}
    run_keys = {"run.args", "run.cwd"}
    config_keys = set(Configuration("x").__dataclass_fields__) - {"name", "extra"}
    for key in sorted(top_level | run_keys | config_keys):
        assert f"`{key}`" in docs, f"docs/PROJECTS.md does not document `{key}`"


def test_changelog_mentions_the_main_features_of_this_release():
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    section = text.split("## [0.2.0]")[0]
    for word in ("Projects", "Configurations", "Clean", "compile_commands.json", "crash-safe"):
        assert word in section, word


def test_readme_documents_the_documented_shortcuts():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for shortcut in ("Ctrl+F9", "F9", "Ctrl+Shift+F9", "Ctrl+Shift+N", "F10", "F8", "Shift+F5"):
        assert shortcut in readme, shortcut


def test_every_screenshot_in_the_readme_exists():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    import re

    for rel in re.findall(r"\]\((docs/[^)]+\.png)\)", readme):
        assert (ROOT / rel).is_file(), rel


def test_all_relative_links_in_the_docs_resolve():
    import re

    for doc in ("README.md", "CONTRIBUTING.md", "CHANGELOG.md", "docs/PROJECTS.md", "docs/WINDOWS_TEST_CHECKLIST.md"):
        text = (ROOT / doc).read_text(encoding="utf-8")
        for target in re.findall(r"\]\(((?!https?:|#|mailto:)[^)\s]+)\)", text):
            path = (ROOT / doc).parent / target.split("#")[0]
            assert path.exists(), f"{doc} links to missing file {target}"


def test_setup_feature_is_documented():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    checklist = (ROOT / "docs" / "WINDOWS_TEST_CHECKLIST.md").read_text(encoding="utf-8")
    assert "Set Up Compiler & Python" in readme and "winget" in readme and (ROOT / "docs" / "setup-dialog.png").is_file()
    assert "Automatic setup of the compiler and Python" in changelog.split("## [0.3.0]")[0]
    assert "Automatic setup of the compiler" in checklist and "winget install --id BrechtSanders.WinLibs.POSIX.UCRT" in checklist


def test_the_winget_package_ids_in_the_code_match_the_docs():
    from miniide.setup_tools import PYTHON_WINGET_ID, WINLIBS_ID

    docs = (ROOT / "README.md").read_text(encoding="utf-8") + (ROOT / "docs" / "WINDOWS_TEST_CHECKLIST.md").read_text(encoding="utf-8")
    assert PYTHON_WINGET_ID in docs and WINLIBS_ID in docs


def test_changelog_mentions_the_main_features_of_the_editing_release():
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    section = text.split("## [0.3.1]")[0]
    for word in ("completion", "snippets", "Ctrl+Space", "themes", "Ctrl+Shift+T", "High Contrast", "console"):
        assert word in section, word


def test_readme_documents_every_theme_and_the_new_shortcuts():
    from miniide.theme import THEMES

    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for theme in THEMES:
        assert theme.title in readme, f"README.md does not mention the {theme.title} theme"
    for shortcut in ("Ctrl+Space", "Ctrl+Shift+T"):
        assert shortcut in readme, shortcut


def test_readme_documents_what_completion_offers():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    section = readme.split("\n## Code completion\n")[1].split("\n## Themes\n")[0]
    for word in ("snippet", "#include", "std::", "import", "comments", "lexical", "Auto-Complete While Typing"):
        assert word in section, word


def test_completion_and_theme_screenshots_exist_and_are_used():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for name in ("docs/autocomplete.png", "docs/themes.png"):
        assert name in readme and (ROOT / name).stat().st_size > 10_000, name


def test_every_module_is_listed_in_the_project_layout():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    layout = readme.split("## Project layout")[1].split("## Development")[0]
    for module in sorted((ROOT / "miniide").glob("*.py")):
        if module.stem in ("__init__", "__main__"):
            continue
        assert module.name in layout, f"{module.name} is not in the README project layout"


def _github_slug(heading: str) -> str:
    import re

    text = re.sub(r"[`*_]", "", heading.strip().lower())
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


def test_in_page_anchors_resolve_and_headings_are_unique():
    import re
    from collections import Counter

    for doc in ("README.md", "CONTRIBUTING.md", "CHANGELOG.md", "docs/PROJECTS.md", "docs/WINDOWS_TEST_CHECKLIST.md"):
        text = (ROOT / doc).read_text(encoding="utf-8")
        text_no_code = re.sub(r"```.*?```", "", text, flags=re.DOTALL)
        headings = [_github_slug(h) for h in re.findall(r"^#{1,6}\s+(.+?)\s*$", text_no_code, re.MULTILINE)]
        if doc in ("README.md", "docs/PROJECTS.md"):                       # documents that link to their own sections
            dupes = [slug for slug, n in Counter(headings).items() if n > 1]
            assert not dupes, f"{doc} has headings with the same anchor: {dupes}"
        for anchor in re.findall(r"\]\(#([^)\s]+)\)", text_no_code):
            assert anchor in headings, f"{doc} links to #{anchor} but no heading has that anchor"


def test_changelog_mentions_the_main_features_of_the_appearance_release():
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    section = text.split("## [0.4.0]")[0]
    for word in ("Appearance", "Custom", "Ctrl+=", "Ctrl+0", "icon", "contrast", "mouse wheel", "console"):
        assert word in section, word


def test_readme_documents_fonts_zoom_and_custom_colours():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    section = readme.split("\n## Themes\n")[1].split("\n## How building works\n")[0]
    for word in ("Custom", "#rrggbb", "Start from", "contrast", "OK", "Settings > Appearance", "Ctrl+=", "Ctrl+0",
                 "mouse wheel", "6-40", "Reset Zoom", "console"):
        assert word in section, word
    for shortcut in ("Ctrl+=", "Ctrl+0"):
        assert shortcut in readme.split("## Keyboard shortcuts")[1].split("## Code completion")[0], shortcut


def test_images_referenced_by_html_in_the_readme_exist():
    import re

    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    sources = re.findall(r'<img[^>]+src="([^"]+)"', readme)
    assert "miniide/resources/icon-256.png" in sources
    for src in sources:
        assert (ROOT / src).is_file(), src


def test_the_appearance_screenshot_exists_and_is_used():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "docs/appearance.png" in readme and (ROOT / "docs" / "appearance.png").stat().st_size > 10_000


def test_contributing_explains_the_icon_workflow():
    text = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    assert "tools/make_icons.py" in text and "icon.svg" in text and "test_icon.py" in text
    assert (ROOT / "tools" / "make_icons.py").is_file()
