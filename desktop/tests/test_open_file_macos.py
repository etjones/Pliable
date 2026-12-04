"""Opening a project file the system hands to the desktop program: one named when it is started, and one a second copy
passes to the copy that is already running (what a double-click does on Windows and Linux)."""

import subprocess
from pathlib import Path

import pytest
from OCP.BRep import BRep_Builder
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.gp import gp_Pnt
from OCP.TopoDS import TopoDS_Compound

from macos_ui import DesktopApp, wait_until
from pliable import bodies, projectfile
from test_shell_macos import make_ready


def boxes(path: Path, count: int) -> Path:
    """A project file of `count` separate boxes."""
    shape = TopoDS_Compound()
    builder = BRep_Builder()
    builder.MakeCompound(shape)
    for i in range(count):
        builder.Add(shape, BRepPrimAPI_MakeBox(gp_Pnt(30.0 * i, 0, 0), 10, 10, 10).Shape())
    path.write_bytes(projectfile.pack(projectfile.Project(shape, bodies.fresh(shape), path.stem)))
    return path


def shows_bodies(app: DesktopApp, count: int) -> None:
    wait_until(lambda: app.has_button(f"▾ Bodies {count}"), f"the model with {count} bodies", 30)


def asks_about_unsaved_work(app: DesktopApp) -> None:
    """The page's own question is up: Close Anyway, Cancel or Save. (Other cards have a Cancel button too, so wait for this one.)"""
    wait_until(lambda: app.has_button("Close Anyway"), "the question about unsaved work")


def start_again_with(app: DesktopApp, project: Path) -> None:
    """Start a second copy of the program with a file, as a double-click does where every double-click starts the program."""
    second = subprocess.run([app.process.args[0], str(project)], capture_output=True, text=True, timeout=20)
    assert second.returncode == 0, second.stderr  # it handed the file over and ended


@pytest.fixture
def opened_at_start(tmp_path: Path) -> Path:
    return boxes(tmp_path / "three.plbl", 3)


def test_a_file_named_at_the_start_is_opened(app: DesktopApp) -> None:
    make_ready(app)
    shows_bodies(app, 3)


def test_a_second_copy_hands_its_file_to_the_running_window(app: DesktopApp, tmp_path: Path) -> None:
    make_ready(app)
    shows_bodies(app, 3)
    start_again_with(app, boxes(tmp_path / "five.plbl", 5))
    shows_bodies(app, 5)
    assert app.running()


def test_a_handed_over_file_asks_about_unsaved_work_first(app: DesktopApp, tmp_path: Path) -> None:
    make_ready(app)
    shows_bodies(app, 3)
    app.press("Primitives")  # one edit: a box with the tool's own values
    app.press("Apply")
    shows_bodies(app, 4)
    start_again_with(app, boxes(tmp_path / "five.plbl", 5))
    asks_about_unsaved_work(app)
    app.press("Cancel")
    wait_until(lambda: not app.has_button("Close Anyway"), "the question to close")
    shows_bodies(app, 4)
    start_again_with(app, boxes(tmp_path / "five.plbl", 5))
    asks_about_unsaved_work(app)
    app.press("Close Anyway")
    shows_bodies(app, 5)
