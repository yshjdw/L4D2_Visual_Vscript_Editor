# Open, create, and save projects

Use an editable `.l4vp` file to organize game scripts under `scripts/vscripts`, and reopen saved work with the same scripts and sections.

## Sub-features

- `project-open` loads a tracked project and displays the active script and its sections.
- `project-new` creates a project with an L4D2 entry file and event namespace.
- `project-select-script` switches the canvas and preview to a script selected in the project tree.
- `project-save` saves a new project and reopens it from disk.

## How to get to it (user POV)

- Use **File → Open .l4vp project** or `Ctrl+O`.
- Use **File → New project**, `Ctrl+N`, or the **New project** toolbar button.
- Click or double-click a `.nut` row in the **Project** tab, or right-click the row and choose **Open file**. Use **View → Project** if the dock is closed.
- Use **File → New .nut file**, the **New file** toolbar button, or **New .nut file** in the Project context menu to add a script.
- Use **File → Save project**, `Ctrl+S`, or toolbar **Save**. Use **File → Save project as** or `Ctrl+Shift+S` for a separate copy.

## Driving it with Qt

Preconditions: The tracked `examples/TraceLine_Statement_Demo.l4vp` exists and the editor is ready. Use a fresh output directory for native save and reopen.

- **Open sample.** Run `py -3 -B -X utf8 .cursor/skills/verify-l4d2-visual-vscript-editor/qt_verify.py trace-export`. Verify `01-open-project.png` and the log show **TraceLine Statement Demo**, `director_base_addon.nut`, and **TraceStatementDemo** in the canvas.
- **Create and select.** Run `py -3 -B -X utf8 .cursor/skills/verify-l4d2-visual-vscript-editor/qt_verify.py launch`. Choose **File → New project**, enter `Verification example` and `VerifyEvents`, and select `director_base_addon.nut`. Choose **File → New .nut file**, name it `other.nut`, then click each file under **Project → scripts → vscripts**. Verify the active file in the status bar and the matching canvas/preview after each click.
- **Save and reopen.** Choose **File → Save project as** and save `verification-example.l4vp` into the disposable folder. Confirm the file exists, open it with `Ctrl+O`, and verify both scripts reappear. Capture a screenshot of the reopened tree and the saved file's path.

## Gotchas

- The scripted journey opens a copy. For edits on a native run, use **Save project as** before changing a tracked sample.
- Native open, save, canceled pickers, and unsaved-changes choices require the visible desktop workflow. The automated path supplies filenames to the Qt picker calls.
- A generated `.nut` is script output. Reopen the `.l4vp` file to recover the block project.
