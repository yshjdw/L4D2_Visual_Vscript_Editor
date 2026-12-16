"""Local, bounded history. Only explicit continuation restores context."""
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
import json
import os
import re
import sqlite3


def history_path(settings):
    from PySide6.QtCore import QSettings, QStandardPaths
    if settings.format() == QSettings.IniFormat:
        return Path(settings.fileName()).with_suffix('.history.sqlite3')
    root = os.getenv('LOCALAPPDATA') or QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation)
    return Path(root) / "L4Visual" / "ai-history.sqlite3"


def redact(text):
    text = re.sub(r'(?i)\b(?:sk-|AIza)[\w.-]{8,}', '[redacted]', text)
    return re.sub(r'(?i)((?:bearer\s+|(?:api[_ -]?key|authorization)["\x27]?\s*[:=]\s*["\x27]?))[\w./+=-]+',
                  r'\1[redacted]', text)


@dataclass
class SavedChat:
    chat_id: str
    scope: tuple
    stamp: str
    turns: list

    @property
    def label(self):
        return self.stamp + "  ·  " + " / ".join(str(v) for v in self.scope)


class History:
    def __init__(self, path):
        self.path = Path(path)

    def _open(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=0.25)
        db.execute("CREATE TABLE IF NOT EXISTS turns (id INTEGER PRIMARY KEY, chat TEXT, scope TEXT, question TEXT, answer TEXT, stamp TEXT DEFAULT (datetime('now','localtime')))")
        return db

    def append(self, chat, scope, question, answer, inherited=()):
        with closing(self._open()) as db, db:
            scope_json = json.dumps(scope,ensure_ascii=False)
            db.executemany("INSERT INTO turns(chat,scope,question,answer) VALUES(?,?,?,?)",
                           [(chat,scope_json,redact(q),redact(a)) for q,a in (*inherited,(question,answer))])
            db.execute("DELETE FROM turns WHERE chat=? AND id NOT IN (SELECT id FROM turns WHERE chat=? ORDER BY id DESC LIMIT 50)", (chat,chat))
            db.execute("DELETE FROM turns WHERE chat NOT IN (SELECT chat FROM turns GROUP BY chat ORDER BY MAX(id) DESC LIMIT 21)")

    def sessions(self):
        groups = {}
        with closing(self._open()) as db:
            for chat, scope, q, a, stamp in db.execute("SELECT chat,scope,question,answer,stamp FROM turns ORDER BY id"):
                if chat not in groups:
                    keys = json.loads(scope)
                    if not isinstance(keys, list):
                        continue
                    groups[chat] = SavedChat(chat, tuple(keys), stamp, [])
                item = groups.pop(chat)
                item.stamp = stamp
                item.turns.append((q,a))
                groups[chat] = item
        return list(reversed(groups.values()))

    def read(self):
        return [(item.label,item.turns) for item in self.sessions()]

    def clear(self):
        with closing(self._open()) as db, db:
            db.execute("PRAGMA secure_delete=ON")
            db.execute("DELETE FROM turns")
