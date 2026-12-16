import io
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import uuid

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QSettings
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QLineEdit
from l4visual import ai_provider as ai
from l4visual.ui.ai_settings import AISettingsDialog


class SettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ini = Path(tmp.name) / "prefs.ini"
        self.settings = QSettings(str(self.ini), QSettings.IniFormat)
        ai.save_config(
            self.settings,
            dict(
                ai.default_config("custom"),
                model="local",
                base_url=f"http://127.0.0.1:8888/{uuid.uuid4().hex}",
                stream=False,
            ),
        )
        self.dialog = AISettingsDialog(self.settings)
        self.addCleanup(self.dialog.close)
        self.dialog.show()
        self.app.processEvents()

    def test_profile_switch_save_and_cancel(self):
        d = self.dialog
        self.assertEqual(d.key.echoMode(), QLineEdit.Password)
        d.provider.setCurrentIndex(d.provider.findData("claude"))
        self.assertEqual(d.model.currentText(), "claude-sonnet-4-6")
        self.assertTrue(d.base.isReadOnly())
        d.effort.setCurrentIndex(d.effort.findData("high"))
        d.templates["api"].setPlainText("keep examples short")
        d.model.setCurrentIndex(1)
        self.assertNotEqual(d.templates["api"].toPlainText(), "keep examples short")
        d.model.setCurrentIndex(0)
        self.assertEqual(d.templates["api"].toPlainText(), "keep examples short")
        d.accept()
        self.assertEqual(d.result(), QDialog.Accepted)
        self.assertEqual(ai.load_config(self.settings)["effort"], "high")
        self.assertEqual(ai.load_config(self.settings)["templates"]["api"], "keep examples short")
        second = AISettingsDialog(self.settings)
        second.templates["api"].setPlainText("discard this")
        second.reject()
        self.assertEqual(ai.load_config(self.settings)["templates"]["api"], "keep examples short")

    def test_advanced_json_errors_leave_dialog_open(self):
        for body in ["[]", '{"stream": false}', '{"seed": 1,"seed":2}', "not JSON"]:
            self.dialog.extra_body.setPlainText(body)
            self.dialog.accept()
            self.assertTrue(self.dialog.isVisible())
            self.assertTrue(self.dialog.status.text())
        self.dialog.extra_body.setPlainText('{"chat_template":"test"}')
        self.dialog.accept()
        self.assertEqual(ai.load_config(self.settings)["extra_body"]["chat_template"], "test")

    @unittest.skipUnless(os.name == "nt", "Windows credential manager")
    def test_key_not_in_settings_or_advanced_fields(self):
        c = ai.load_config(self.settings)
        self.addCleanup(ai.set_api_key, c, "")
        secret = uuid.uuid4().hex
        self.dialog.key.setText(secret)
        self.dialog.templates["logic"].setPlainText(secret)
        self.dialog.accept()
        self.assertTrue(self.dialog.isVisible())
        self.dialog.templates["logic"].setPlainText("test")
        self.dialog.accept()
        self.assertEqual(ai.get_api_key(c), secret)
        self.assertNotIn(secret, self.ini.read_text())
        d = AISettingsDialog(self.settings)
        self.assertFalse(d.key.text())
        d.remove_key.setChecked(True)
        d.accept()
        self.assertFalse(ai.get_api_key(c))

    def test_connection_probe_off_gui_thread_and_chat_only(self):
        arrived = threading.Event()
        release = threading.Event()
        requests = []

        def server(req):
            requests.append(json.loads(req.data))
            arrived.set()
            release.wait(2)
            return io.BytesIO(b'{"choices":[{"message":{"content":"OK"}}]}')

        with patch.object(ai, "_open", side_effect=server):
            self.dialog.test_button.click()
            self.assertTrue(arrived.wait(1))
            self.assertFalse(self.dialog.tabs.isEnabled())
            release.set()
            deadline = time.monotonic() + 4
            while not self.dialog.tabs.isEnabled() and time.monotonic() < deadline:
                QTest.qWait(15)
            self.assertTrue(self.dialog.tabs.isEnabled())
            self.assertNotIn("tools", requests[0])
            self.assertTrue(requests[1]["tools"])
            self.dialog.accept()
            self.assertFalse(ai.load_config(self.settings)["supports_tools"])

    def test_only_successful_tool_probe_enables_build_for_this_endpoint_and_model(self):
        dialog = self.dialog
        self.assertFalse(ai.load_config(self.settings)["tools_verified"])
        self.assertTrue(dialog.status.text())
        call = {"id": "ping", "type": "function", "function": {"name": "editor_ping", "arguments": "{}"}}
        chat = io.BytesIO(b'{"choices":[{"message":{"content":"OK"}}]}')
        tools = io.BytesIO(json.dumps({"choices": [{"message": {"tool_calls": [call]}}]}).encode())
        with patch.object(ai, "_open", side_effect=[chat, tools]):
            dialog.test_button.click()
            deadline = time.monotonic() + 4
            while not dialog.tabs.isEnabled() and time.monotonic() < deadline:
                QTest.qWait(15)
            self.assertTrue(dialog.tabs.isEnabled())
            self.assertFalse(ai.load_config(self.settings)["tools_verified"])
            dialog.accept()
        saved = ai.load_config(self.settings)
        self.assertTrue(saved["tools_verified"])
        self.assertFalse(ai.load_config(self.settings, "custom", "another")["tools_verified"])
        self.assertFalse(
            ai.load_config(self.settings, "custom", "local", saved["base_url"] + "/other")["tools_verified"]
        )
        changed = AISettingsDialog(self.settings)
        changed.model.setCurrentText("another")
        changed.accept()
        self.assertFalse(ai.load_config(self.settings)["tools_verified"])
