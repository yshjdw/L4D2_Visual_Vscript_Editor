# Edit visual blocks and use the offline catalog

Build a function on the canvas, attach a block or API call, and use the preview to see the resulting Squirrel.

## Sub-features

- `blocks-section` adds a named function section to the active script.
- `blocks-palette` finds and inserts a block from the Block library.
- `catalog-method` filters offline methods and inserts a real API call.
- `catalog-browse` searches Methods, NetProps, and Events in the offline catalog.

## How to get to it (user POV)

- Choose **Visual editor → Add section**, toolbar **Add section**, or toolbar **＋Function**.
- Open the **Block library** tab and use **Search blocks...**. Drag a block into a section or an appropriate expression socket.
- Open **L4D2 API catalog (offline)** via **View** or **Show / hide API catalog**. Use its **Methods**, **NetProps**, or **Events** tabs and the **Search official API / event / NetProp** field.
- Drag a method into the canvas or double-click a method result with an eligible section selected. Double-click an event result after adding an event section via **Visual editor → Add event section**.

## Driving it with Qt

Preconditions: Launch the visible editor in English / General mode. Open `examples/TraceLine_Statement_Demo.l4vp` and work in a disposable **Save project as** copy.

- **Add a section.** Run `py -3 -B -X utf8 .cursor/skills/verify-l4d2-visual-vscript-editor/qt_verify.py launch`. Choose **Visual editor → Add section**, select **Function**, enter `VerifyEditor`, and accept. Confirm a named function heading on the canvas and a function row under the active script in the Project tree.
- **Insert a block.** Select **Block library**, search `If`, and drag the **If** statement into `VerifyEditor`. Confirm that the section now shows an If block with a condition slot, then press `F5` and capture the Squirrel `if (...)` under `VerifyEditor`.
- **Find and insert an API call.** Select the `VerifyEditor` section on the canvas. In **Methods**, search `FindByClassname`, then double-click `CEntities.FindByClassname`. Confirm the method block appears and `Entities.FindByClassname(` is present within the generated `VerifyEditor` function.
- **Browse offline entries.** Search `m_iHealth` on **NetProps** and locate the leaf under a matching entity class. Search `player_death` on **Events** and verify the exact event name appears. Capture the filter and matching row in each tab.

## Gotchas

- Language and block style change display names. Use English / General for the matched captions and preserve canonical API tokens in Squirrel assertions.
- The API double-click path needs a selected compatible section. Event rows require an event section.
- Match the block shape to its target. Statement blocks go in section bodies and value blocks go in expression sockets.
- The scripted trace-export fixture demonstrates rendering existing blocks. Editing, catalog insertion, and desktop drag-and-drop require the visible recipes above.
