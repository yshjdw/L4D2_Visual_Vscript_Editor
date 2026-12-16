---
name: verify-l4d2-visual-vscript-editor
description: Use when verifying the Windows PySide6 desktop UI of L4D2 Visual VScript Editor, including .l4vp projects, block editing, Squirrel preview and validation, or .nut and VPK export.
---

# Verify L4D2 Visual VScript Editor

Run from the repository root on Windows with Python 3.10+ and PySide6 from `requirements.txt`. The editor uses the bundled `resources/catalog.sqlite3`. The offline journey requires neither provider credentials nor a game installation.

## Launch

The documented desktop command is `py -3 app.py` and uses the usual Windows settings. For verification, use the isolated launch below. It opens the real editor window offscreen, shows the starter canvas and preview, then runs Doctor and the mapped journey in the same process.

```powershell
py -3 -B -X utf8 .cursor/skills/verify-l4d2-visual-vscript-editor/qt_verify.py trace-export
```

The helper starts with an empty temporary directory and redirects the settings constructor to a real, file-backed `QSettings` INI. It seeds only `updates/check_on_startup=false` and starts the production `MainWindow` with the startup update dialog already handled. It loads the local Windows fonts into this process for screenshots. Existing editor instances and the normal settings backend stay outside the run.

For features that need a visible desktop, real native dialogs, or pointer input, run the production `app.py` entry point with the same disposable settings adapter. Wait for the starter canvas, Squirrel preview, and offline API catalog to appear.

```powershell
py -3 -B -X utf8 .cursor/skills/verify-l4d2-visual-vscript-editor/qt_verify.py launch
```

If PySide6 cannot import, use the repository setup command `py -3 -m pip install -r requirements.txt`. If the bundled catalog or sample is missing, report the missing path and verify from a complete checkout.

## Doctor

On scripted launch, require `DOCTOR PASS`. The read-only check inspects the live window and reports its PID, editor and PySide6 versions, Qt platform, and offline method count. It requires resolved settings under the run directory, startup updates and validation bypass disabled, and a usable starter project, preview, and catalog. A process without these checks is insufficient.

On visible launch, verify the version in the title bar. Check that the starter project renders, **Methods** has rows, and **Settings** shows both **Check updates at startup** and **Ignore static validation when exporting NUT / VPK** unchecked.

## Drive

Read the [feature map](features/README.md), then follow the recipe for each entry point under test. The trace-export command covers these production paths:

1. Trigger **File → Open .l4vp project** and supply a copy of the tracked TraceLine sample at the native picker boundary. Read the project name, active script, and rendered canvas heading.
2. Trigger **Visual editor → Preview / validate**, click **Validation**, and then click **Squirrel .nut preview**. Check actual UI text.
3. Trigger **File → Export current .nut** and supply a fresh export path at the native picker boundary. Click **No** on the real VPK question. Verify the written script equals the displayed preview, the sample still has its original hash, and the export directory contains zero VPKs.

The Qt driver uses menu captions to find QActions and QtTest clicks to use the tabs and confirmation button. Run the visible desktop recipes separately for native pickers, physical drag-and-drop, shortcuts, or alternate menu and toolbar entry points. L4D2 runtime execution requires a separate in-game test.

## Evidence

Every automated run prints and retains a unique `%TEMP%\l4vscript-evidence-*` directory. To place that directory under an existing evidence folder, add `--evidence-root 'D:\path\to\existing-folder'`. Keep evidence outside the checkout.

- `journey.log` records the live Doctor result, menu actions, picker inputs, visible results, export hash, and cleanup result.
- `00-ready.png` through `05-exported.png` show the starter editor, loaded project and canvas, validation, Squirrel preview, real VPK question, and post-export state.
- `preview.nut.txt` and `director_base_addon.nut` capture the complete displayed and written code, including lines below the preview viewport.

For a visible desktop run, capture the action, resulting screen or visible text, and an independent check of any files written. Record which entry point you used and whether it was offscreen or native. Save screenshots and artifacts in a separate evidence directory before closing the run.

## Cleanup

The scripted run closes its own window and discards its own `%TEMP%\l4vscript-scratch-*` directory. Require `Scratch removed` and confirm the printed evidence folder still contains the log, screenshots, and export. Python unwinds temporary scratch on a scripted failure as well. Retain failure logs and screenshots.

Close a visible launch through its own window and resolve any save prompt using disposable paths. Wait for `Scratch removed` in that terminal. For an unresponsive run, interrupt the terminal command that started it and confirm its process stopped. If required, remove only the exact expired scratch directory printed for that run after resolving it and confirming it is under `%TEMP%`. Leave evidence and other editor windows in place.

## Helpers

- `qt_verify.py` takes `trace-export` for the automated journey or `launch` for a native desktop session. Both commands are shown above.
- `tools/gui_smoke.py` is the source checkout's lower-level Qt smoke harness. It directly edits objects and has a known failure on this baseline: the initial section checks close the catalog before a later lookup raises `sqlite3.ProgrammingError`. Use the isolated journey above for user-facing proof.

## AI and built-in examples

Use the [Mod-derived test cases](../../../tests/mod_cases/README.md) for export regressions, independent Squirrel execution, held-out prompts and the evidence required for game runs. Run `py -3 -B -X utf8 -m unittest discover -s tests -p test_mod_scenarios.py -v` from the repository root. Set `L4V_SQUIRREL` to the full Squirrel CLI path to include the VM cases. Report skips and keep VM observations separate from in-game results.

Follow [AI settings, draft and examples](features/ai-and-examples.md) for the localhost desktop journey, then compare the results with the [AI editor specification](../../../docs/superpowers/specs/2026-12-15-ai-block-editor-design.md).

- Drive the real settings and sidebar with prerecorded provider responses at the network boundary. Verify live draft updates, diagnostics, whole-draft apply and undo, and retention of validated steps on interruption. Capture the visible result and compare actual project state before and after each apply, undo, and rejected operation.
- Switch from full project to a selection, then check subsequent request bodies and tool responses for scope leakage. Cover raw Squirrel attempts to introduce a variable, cross-file `IncludeScript` changes, and a read-only explanation. Keep secrets out of the evidence.
- Use an actual model and the same four game scenarios and unseen variants for the three context prototypes in the specification. Record first draft static results, first draft in-game observations, and results after model repair separately. Each game proof needs a trigger, expected behavior, and console log. Report all-attempt token usage per successful trial, including retries, and keep provider-reported counts separate from estimates.
