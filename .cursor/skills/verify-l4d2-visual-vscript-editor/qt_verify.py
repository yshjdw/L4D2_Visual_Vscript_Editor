"""Drive the production Qt editor with a disposable INI settings backend."""

import argparse
from hashlib import sha256
import logging
import os
from pathlib import Path
import shutil
import sys
import tempfile
from unittest.mock import patch

import PySide6
from PySide6.QtCore import QSettings, QTimer, Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QLabel, QMessageBox, QTabBar


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from l4visual.ui import main_window
from l4visual.ui.canvas import SectionItem
from l4visual.version import APP_VERSION


SAMPLE = ROOT / "examples" / "TraceLine_Statement_Demo.l4vp"
PROJECT = "TraceLine Statement Demo"
SCRIPT = "director_base_addon.nut"
SECTION = "TraceStatementDemo"
LOG = logging.getLogger("qt_verify")


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def isolated_settings(scratch):
    require(not any(scratch.iterdir()), f"Settings directory is not empty: {scratch}")
    prefs = QSettings(str(scratch / "settings.ini"), QSettings.Format.IniFormat)
    prefs.setValue("updates/check_on_startup", False)
    prefs.sync()
    require(prefs.status() == QSettings.Status.NoError, "Could not write isolated settings")
    LOG.info("Clean settings seeded with startup updates off: %s", prefs.fileName())
    return prefs


def load_offscreen_fonts():
    fonts = Path(os.environ["WINDIR"]) / "Fonts"
    for filename in ("segoeui.ttf", "consola.ttf"):
        require(QFontDatabase.addApplicationFont(str(fonts / filename)) >= 0,
                f"Could not load Windows font for offscreen evidence: {fonts / filename}")
    for filename in ("msyh.ttc", "seguisym.ttf", "seguiemj.ttf"):
        supplemental = fonts / filename
        if supplemental.is_file():
            QFontDatabase.addApplicationFont(str(supplemental))
    LOG.info("Loaded Windows UI and monospace fonts for offscreen screenshots")


def doctor(app, window, scratch):
    """Inspect the live instance without updating its preferences or project."""
    require(app.platformName() == "offscreen", f"Unexpected Qt platform: {app.platformName()}")
    require(window.isVisible() and f"L4D2 Visual VScript {APP_VERSION}" in window.windowTitle(),
            "The production editor window did not become visible")
    require(Path(window.preferences.fileName()).resolve().is_relative_to(scratch),
            "Window is using settings outside this run")
    require(not window.check_updates_on_startup_action.isChecked(), "Startup updates are on")
    require(not window.ignore_check_action.isChecked(), "Static validation bypass is on")
    require(window.project_tree.topLevelItemCount() == 1 and window.preview.toPlainText().strip(),
            "The starter project and preview are unavailable")
    require(window.api_browser.topLevelItemCount() > 0, "The offline API catalog is empty")
    LOG.info("DOCTOR PASS — PID %s, editor %s, PySide6 %s, Qt %s, %s offline methods shown",
             os.getpid(), APP_VERSION, PySide6.__version__, app.platformName(),
             window.api_browser.topLevelItemCount())


def screenshot(widget, evidence, filename):
    QApplication.processEvents()
    require(widget.grab().save(str(evidence / filename)), f"Could not write screenshot: {filename}")


def choose_tab(tab_bar, caption):
    index = next((i for i in range(tab_bar.count()) if tab_bar.tabText(i) == caption), -1)
    require(index >= 0, f"Missing tab {caption!r}")
    LOG.info("Click tab: %s", caption)
    QTest.mouseClick(tab_bar, Qt.MouseButton.LeftButton, pos=tab_bar.tabRect(index).center())
    require(tab_bar.currentIndex() == index, f"Tab {caption!r} did not become current")


def trigger(window, menu_caption, action_caption, evidence, *, decline_vpk=False):
    menu_action = next((a for a in window.menuBar().actions() if a.text() == menu_caption), None)
    require(menu_action is not None and menu_action.menu() is not None, f"Missing menu {menu_caption!r}")
    menu = menu_action.menu()
    action = next((a for a in menu.actions() if a.text() == action_caption), None)
    require(action is not None and action.isEnabled(), f"Missing or disabled action {action_caption!r}")

    dialogs = []
    failures = []

    def respond_to_dialog():
        dialog = QApplication.activeModalWidget()
        if not isinstance(dialog, QDialog):
            return
        title = dialog.windowTitle()
        dialogs.append(title)
        if decline_vpk and isinstance(dialog, QMessageBox) and title == "Package VPK":
            try:
                require(dialog.grab().save(str(evidence / "04-vpk-question.png")),
                        "Could not save VPK question screenshot")
                LOG.info("Click No on %s: %s", title, dialog.text())
                QTest.mouseClick(dialog.button(QMessageBox.StandardButton.No), Qt.MouseButton.LeftButton)
            except Exception as exc:
                failures.append(str(exc))
                dialog.reject()
            return
        LOG.error("Unexpected modal %s: %s", title, dialog.text() if isinstance(dialog, QMessageBox) else "")
        dialog.reject()

    timer = QTimer(window)
    timer.timeout.connect(respond_to_dialog)
    timer.start(25)
    try:
        LOG.info("Trigger QAction: %s → %s (%s)", menu_caption, action_caption,
                 action.shortcut().toString())
        action.trigger()
    finally:
        timer.stop()
    require(dialogs == (["Package VPK"] if decline_vpk else []),
            f"Unexpected modal sequence for {action_caption}: {dialogs}")
    require(not failures, "; ".join(failures))


def trace_export(window, scratch, evidence):
    require(SAMPLE.is_file(), f"Tracked sample is missing: {SAMPLE}")
    source_hash = sha256(SAMPLE.read_bytes()).hexdigest()
    sample_copy = scratch / SAMPLE.name
    shutil.copyfile(SAMPLE, sample_copy)
    LOG.info("Use a disposable copy of %s (SHA-256 %s)", SAMPLE, source_hash)

    with patch.object(QFileDialog, "getOpenFileName",
                      return_value=(str(sample_copy), "L4D2 (*.l4vp)")) as picker:
        trigger(window, "File", "Open .l4vp project", evidence)
        picker.assert_called_once()
    LOG.info("Open picker supplied %s", sample_copy)
    require(window.windowTitle().endswith(PROJECT), "Opened project title is missing")
    project_tab = next((tab for tab in window.findChildren(QTabBar)
                        if any(tab.tabText(i) == "Project" for i in range(tab.count()))), None)
    require(project_tab is not None, "Project dock tab is missing")
    choose_tab(project_tab, "Project")
    project = window.project_tree.topLevelItem(0)
    document = project.child(0).child(0).child(0)
    require((project.text(0), document.text(0), document.child(0).text(0)) ==
            (PROJECT, SCRIPT, f"function · {SECTION}"), "Project tree does not show the expected script/section")
    # Inspect the renderable SectionItem widget rather than reading the project model.
    section_labels = [label.text() for item in window.canvas.scene().items()
                      if isinstance(item, SectionItem) and item.isVisible()
                      for label in item.widget().findChildren(QLabel)]
    require(any(SECTION in label for label in section_labels), "Canvas section heading is missing")
    screenshot(window, evidence, "01-open-project.png")
    LOG.info("Project tree shows %s / scripts / vscripts / %s; canvas shows %s", PROJECT, SCRIPT, SECTION)

    trigger(window, "Visual editor", "Preview / validate", evidence)
    choose_tab(window.output_tabs.tabBar(), "Validation")
    require(window.issues.count() == 1 and
            window.issues.item(0).text() == "No issues found by the current static checks.",
            "The sample has validation issues")
    screenshot(window, evidence, "02-validation.png")
    LOG.info("Validation: %s", window.issues.item(0).text())
    choose_tab(window.output_tabs.tabBar(), "Squirrel .nut preview")
    preview = window.preview.toPlainText()
    for token in (f"::{window.project.runtime_namespace}.{SECTION} <- function()", "TraceLine(ray);", 'ray.rawin("hit")', "printl(ray.pos);"):
        require(token in preview, f"Preview lacks expected Squirrel token: {token}")
    (evidence / "preview.nut.txt").write_text(preview, encoding="utf-8")
    screenshot(window, evidence, "03-squirrel-preview.png")

    with patch.object(QFileDialog, "getSaveFileName",
                      return_value=(str(evidence / Path(SCRIPT).stem), "VScript (*.nut)")) as picker:
        trigger(window, "File", "Export current .nut", evidence, decline_vpk=True)
        picker.assert_called_once()
        require(picker.call_args.args[2] == SCRIPT, "Save picker default does not match the current script")
    exported = evidence / SCRIPT
    require(exported.is_file() and exported.read_text(encoding="utf-8") == preview,
            "The exported .nut is missing or differs from the preview")
    require(not list(evidence.glob("*.vpk")), "Choosing No still produced a VPK")
    require(sha256(SAMPLE.read_bytes()).hexdigest() == source_hash, "The tracked project changed")
    LOG.info("Exported %s (%s bytes, SHA-256 %s), matches preview; no VPK written",
             exported, exported.stat().st_size, sha256(exported.read_bytes()).hexdigest())
    screenshot(window, evidence, "05-exported.png")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("trace-export", "launch"))
    parser.add_argument("--evidence-root", type=Path,
                        help="Existing directory for a new evidence subdirectory; defaults to TEMP")
    args = parser.parse_args()
    if args.mode == "launch" and args.evidence_root:
        parser.error("--evidence-root is only for trace-export")

    evidence = None
    handlers = [logging.StreamHandler(sys.stdout)]
    if args.mode == "trace-export":
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        evidence = Path(tempfile.mkdtemp(prefix="l4vscript-evidence-", dir=args.evidence_root)).resolve()
        handlers.append(logging.FileHandler(evidence / "journey.log", encoding="utf-8"))
    else:
        os.environ["QT_QPA_PLATFORM"] = "windows"
    logging.basicConfig(handlers=handlers, level=logging.INFO, format="%(message)s")
    if evidence:
        LOG.info("Evidence: %s", evidence)
    try:
        with tempfile.TemporaryDirectory(prefix="l4vscript-scratch-") as directory:
            scratch = Path(directory).resolve()
            prefs = isolated_settings(scratch)
            with patch.object(main_window, "QSettings", return_value=prefs):
                if args.mode == "launch":
                    import app as editor
                    with patch.object(editor, "QSettings", return_value=prefs):
                        result = editor.main()
                else:
                    qt = QApplication([])
                    load_offscreen_fonts()
                    window = main_window.MainWindow(startup_checked=True)
                    window.show()
                    qt.processEvents()
                    doctor(qt, window, scratch)
                    screenshot(window, evidence, "00-ready.png")
                    trace_export(window, scratch, evidence)
                    require(window.close(), "The verification window refused to close")
                    result = 0
        require(not scratch.exists(), f"Scratch survived cleanup: {scratch}")
        LOG.info("Scratch removed: %s", scratch)
        if evidence:
            require((evidence / SCRIPT).is_file() and (evidence / "05-exported.png").is_file(),
                    "Proof files did not survive cleanup")
            LOG.info("PASS — clean launch, open project, validate, preview, export, and cleanup")
        return result
    except Exception:
        LOG.exception("Verification failed")
        return 1


if __name__ == "__main__":
    sys.exit(main())
