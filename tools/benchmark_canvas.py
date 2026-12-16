"""Compare full and incremental Qt canvas refreshes on an in-memory project copy."""
import os
import sys
from copy import deepcopy
from pathlib import Path
from time import perf_counter

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication
from l4visual.block_reorder import move_block
from l4visual.catalog import Catalog
from l4visual.models import Block
from l4visual.storage import load_project
from l4visual.ui.canvas import Canvas, BlockWidget


def measure(app, label, action):
    start = perf_counter()
    action()
    for _ in range(4):
        app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    print(label, round(1000 * (perf_counter() - start)), "ms", flush=True)


def run(app, catalog, path, incremental):
    doc = load_project(path).documents[0]
    functions = [s for s in doc.sections if s.kind == "function" and len(s.blocks) >= 2]
    first, second = sorted(functions, key=lambda s: len(s.blocks), reverse=True)[:2]
    view = Canvas(catalog)
    view.resize(950, 650)
    view.show()
    board = view.board
    print("incremental" if incremental else "full", first.name, second.name, flush=True)
    measure(app, "initial", lambda: view.load_document(doc))
    for target in (first, second):
        if not move_block(doc, first.blocks[-1].id, target, target.blocks, 0):
            raise ValueError("Choose a sample with movable function statements")
        measure(app, "move to " + target.name,
                (lambda: board.refresh_blocks({first.id, target.id})) if incremental else board.refresh_sections)
        for section in (first, second):
            item = board.items_by_id[section.id]
            layout = item.widget().layout()
            widgets = [layout.itemAt(i).widget() for i in range(layout.count())]
            assert [w.block.id for w in widgets if isinstance(w, BlockWidget)] == [b.id for b in section.blocks]
    draft = deepcopy(doc)
    blocks = next(s for s in draft.sections if s.id == first.id).blocks
    refresh = view.sync_preview if incremental else view.load_document
    blocks.append(Block("return"))
    measure(app, "preview add", lambda: refresh(deepcopy(draft)))
    blocks.pop()
    measure(app, "preview remove", lambda: refresh(deepcopy(draft)))
    assert view.current_document == draft
    view.close()
    view.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


if __name__ == "__main__":
    app = QApplication([])
    catalog = Catalog()
    for incremental in (False, True):
        run(app, catalog, sys.argv[1], incremental)
    catalog.close()
