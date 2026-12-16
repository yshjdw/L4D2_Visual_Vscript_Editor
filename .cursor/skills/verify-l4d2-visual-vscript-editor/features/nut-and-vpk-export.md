# Export VScript and VPK addons

Write the active script or all project scripts as Squirrel, and optionally package them with addon metadata in a Valve VPK.

## Sub-features

- `export-current-nut` writes the active script and can decline optional packaging.
- `export-all-nut` writes all scripts below `scripts/vscripts` in the chosen folder.
- `export-vpk` writes a VPK containing `addoninfo.txt` and one or more scripts.
- `export-check-gate` blocks an export when static checking finds an error.

## How to get to it (user POV)

- Use **File → Export current .nut**, `Ctrl+E`, or toolbar **Export .nut**. The VPK question appears after a successful script export.
- Use **File → Export all .nut files**. Choose an output folder and respond to the optional VPK question.
- Use **File → Export VPK addon** to enter addon metadata and choose a VPK destination.

## Driving it with Qt

Preconditions: The active project is the valid TraceLine Statement sample, **Ignore static validation when exporting NUT / VPK** is unchecked, and native exports use a dedicated empty output folder.

- **Export the active script.** Run `py -3 -B -X utf8 .cursor/skills/verify-l4d2-visual-vscript-editor/qt_verify.py trace-export`. Confirm `director_base_addon.nut` is present and matches `preview.nut.txt`. Confirm the log records the real VPK question, the **No** click, and zero VPKs written.
- **Export all scripts.** Run `py -3 -B -X utf8 .cursor/skills/verify-l4d2-visual-vscript-editor/qt_verify.py launch`. Open the sample, choose **File → Export all .nut files**, select the empty destination and decline the VPK question. Verify the message reports the written count and the destination contains `scripts/vscripts/director_base_addon.nut` with the sample's TraceLine code.
- **Package the project.** Choose **File → Export VPK addon**, enter `Verification sample` as the addon title, and save `verification.vpk` to the output folder. Observe **VPK export successful**. Inspect the archive directory using a VPK reader and verify `addoninfo.txt` and `scripts/vscripts/director_base_addon.nut`. A successful message and file extension alone do not prove package contents.
- **Verify the export gate.** Reproduce the duplicate-function diagnostic from [Preview Squirrel and navigate validation results](preview-and-validation.md) in a disposable project. Choose **File → Export current .nut**. Verify the validation error appears, the native save picker is never shown, and the attempted destination contains no new `.nut`.

## Gotchas

- The scripted journey uses the current-script entry point and supplies its save path. Batch export, VPK building, and the native picker require their own runs.
- Choosing **No** on optional packaging leaves the exported scripts available.
- Leave the validation bypass off when testing the export gate. A valid VPK archive still needs a separate in-game run to verify the script's behavior.
