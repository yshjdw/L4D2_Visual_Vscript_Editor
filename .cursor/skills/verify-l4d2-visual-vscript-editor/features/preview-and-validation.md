# Preview Squirrel and navigate validation results

Inspect code generated from the active visual script, check the available static rules, and use a reported issue to find its section on the canvas.

## Sub-features

- `preview-code` refreshes the Squirrel preview for the active script.
- `validation-clear` shows a clean static-check result for the valid TraceLine sample.
- `validation-locate` identifies an invalid section and navigates to it on the canvas.

## How to get to it (user POV)

- Choose **Visual editor → Preview / validate**, press `F5`, or click toolbar **Generate code**.
- Select **Squirrel .nut preview** or **Validation** beneath the canvas.
- Click an issue row to navigate to its source.

## Driving it with Qt

Preconditions: The TraceLine Statement sample is present and the static validation setting is enabled. For the invalid-input case, use a disposable copy.

- **Verify a clean preview.** Run `py -3 -B -X utf8 .cursor/skills/verify-l4d2-visual-vscript-editor/qt_verify.py trace-export`. Check `02-validation.png` for **No issues found by the current static checks.** Check `03-squirrel-preview.png` and `preview.nut.txt` for `TraceStatementDemo`, `TraceLine(ray);`, and the guard on `ray.rawin("hit")`.
- **Verify an error and navigation.** Run `py -3 -B -X utf8 .cursor/skills/verify-l4d2-visual-vscript-editor/qt_verify.py launch` and open the sample in a disposable **Save project as** copy. Choose **Visual editor → Add section** and create a second **Function** named `TraceStatementDemo`. Press `F5`, select **Validation**, then click the duplicate-section issue. Capture the issue and focused section. Rename the duplicate to `TraceVerification` and check that the issue disappears after another validation.

## Gotchas

- Check the active script in the Project tree before comparing Squirrel. The preview is per script.
- The no-issues message describes the available static rules. Gameplay and engine behavior require a separate L4D2 test.
- A message alone is insufficient proof of navigation. Capture the focused section after clicking the issue.
