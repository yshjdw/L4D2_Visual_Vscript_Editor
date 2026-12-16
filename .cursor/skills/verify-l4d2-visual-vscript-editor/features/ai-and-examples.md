# Verify AI editing and built-in examples

Run the isolated Doctor and trace-export journey from the [verification skill](../SKILL.md) first. From the project root run the following commands.

```powershell
py -3 -B -X utf8 -m unittest discover -s tests -p "test_ai*.py" -v
py -3 -B -X utf8 -m unittest discover -s tests -p test_comments.py -v
py -3 -B -X utf8 -m unittest discover -s tests -p test_builtin_examples.py -v
py -3 -B -X utf8 tools/compare_ai_context.py
```

## Settings and scope

[Desktop tests](../../../../tests/test_ai_desktop.py) use the actual editor, fresh INI files and a loopback HTTP server. [Settings tests](../../../../tests/test_ai_provider_dialog.py) exercise the model picker, profiles and probes. Require a confirmed tool probe before Build, then verify a click on a nested statement selects that exact ID. Confirm the probe never sends the project. Switch from Project to Selection and inspect captured request bodies for leaked earlier answers, other scripts or hidden comments. A chat-only profile can explain but cannot build.

## Draft and export

1. Open the tracked TraceLine statement sample. From AI assistant, select its function and request a comment and a print call. Inspect both in the draft after a simulated disconnect. The original project must be unchanged.
2. Apply once, inspect the normal preview and undo. Edit manually before applying or undoing in separate runs. Both conflicts must leave the manual change intact.
3. Stop during a delayed response. Verify no late text lands. Expand a selected draft explicitly to Project, assemble the streamed script creation and IncludeScript calls, and check both files in the batch export. Reject missing tool permissions, malformed raw declarations and references that escape selection with [tool tests](../../../../tests/test_ai_tools.py).
4. Choose each project from File → Open built-in example. Check the new copy has no backing path, is marked dirty, survives save and reload, and exports every script matching the preview. The standalone VM tests require L4V_SQUIRREL.

Reject Qt tracebacks even if unittest reports success. Keep local transcripts and keys out of evidence. Report game results only with trigger, expected result and observed game log. The offline comparison reports request bytes. A live comparison sends billable requests and requires a configured profile and an explicit decision to use it. See the [version guide](../../../../CHANGELOGS/CHANGELOG_v26.20.md) for the separate live protocol.
