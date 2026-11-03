"""Every file in examples/ must build and run - keeps the README honest."""
import shutil
from pathlib import Path

import pytest

from miniide.runner import BuildController
from miniide.toolchain import BuildSettings, Toolchain, make_plan

from conftest import needs_gcc, wait_until

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def run_example(path: Path, settings: BuildSettings, tmp_path: Path, stdin: str = ""):
    work = tmp_path / path.parent.name
    shutil.copytree(path.parent, work, dirs_exist_ok=True)       # never write build/ into the repo
    ctrl = BuildController()
    out = []
    ctrl.output.connect(lambda t, k: out.append(t))
    codes = []
    ctrl.run_finished.connect(codes.append)
    diags = []
    ctrl.diagnostics_ready.connect(lambda d, phase: diags.extend(d))
    ctrl.build(make_plan(work / path.name, Toolchain.detect(settings), settings), run_after=True)
    if stdin:
        wait_until(lambda: ctrl.busy and ctrl._phase == "run")
        ctrl.send_input(stdin)
    assert wait_until(lambda: not ctrl.busy)
    return "".join(out), codes, diags


@needs_gcc
@pytest.mark.parametrize("name,expected", [
    ("hello.c", "sqrt(2) = 1.4142"),
    ("hello.cpp", "sum = 15"),
    ("hello.py", "Hello from Python!"),
])
def test_simple_examples(qapp, tmp_path, name, expected):
    text, codes, diags = run_example(EXAMPLES / name, BuildSettings(), tmp_path)
    assert expected in text and codes == [0]
    assert diags == []                                            # examples compile cleanly with -Wall -Wextra


@needs_gcc
def test_interactive_example(qapp, tmp_path):
    text, codes, diags = run_example(EXAMPLES / "interactive.c", BuildSettings(), tmp_path, stdin="Grace")
    assert "Nice to meet you, Grace!" in text and codes == [0]


@needs_gcc
def test_multifile_example(qapp, tmp_path):
    text, codes, diags = run_example(EXAMPLES / "multifile" / "main.c", BuildSettings(compile_all_in_folder=True), tmp_path)
    assert "6 * 7 = 42" in text and codes == [0]


@needs_gcc
@pytest.mark.parametrize("config,tag", [("Debug", "(debug build)"), ("Release", "(release build)")])
def test_project_example(qapp, tmp_path, config, tag):
    """examples/project-demo is a mixed C / C++ project with arguments, a library and two configurations."""
    from miniide.project import Project
    from miniide.projectbuild import make_project_plan

    work = tmp_path / "project-demo"
    shutil.copytree(EXAMPLES / "project-demo", work)
    project = Project.load(work / "project-demo.miniide")
    plan = make_project_plan(project, config, Toolchain.detect(BuildSettings()))
    ctrl = BuildController()
    out, diags = [], []
    ctrl.output.connect(lambda t, k: out.append(t))
    ctrl.diagnostics_ready.connect(lambda d, phase: diags.extend(d))
    ctrl.build(plan, run_after=True, force=False)
    assert wait_until(lambda: not ctrl.busy)
    text = "".join(out)
    assert "right triangle 3 x 4: hypotenuse 5" in text and "circle of radius 3: area 28.2743" in text and tag in text, text
    assert diags == []                                                        # clean with -Wall -Wextra
    assert (work / "build" / config / "shapes").exists()
