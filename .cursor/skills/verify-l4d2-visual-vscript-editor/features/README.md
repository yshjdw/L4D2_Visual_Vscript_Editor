# L4D2 Visual VScript Editor verification map

Use the [verification skill](../SKILL.md) to launch, check, and clean up the editor. The recipes use the default English / General profile and the tracked [examples](../../../../examples/).

## Baseline

- Require a passing Doctor before driving the automated journey. On a native launch, use the visible readiness checks in the skill.
- Leave static validation enabled. Use disposable paths for project saves and exports.
- Capture the action and resulting state for each entry point. Report a missing precondition or skipped path with the observed reason.
- Use `trace-export` for the listed automated checks. Use `launch` and the exact controls below for the other paths.

## Features

- [Open, create, and save projects](project-files.md)
- [Edit visual blocks and use the offline catalog](blocks-and-catalog.md)
- [Preview Squirrel and navigate validation results](preview-and-validation.md)
- [Export VScript and VPK addons](nut-and-vpk-export.md)
- [AI settings, draft editing, explanations and built-in examples](ai-and-examples.md)
