"""Edit connection profiles without exposing credentials in widgets or settings."""
from __future__ import annotations

import json
from threading import Event, Thread

from PySide6.QtCore import QObject, Qt, Signal, Slot
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .. import ai_provider as ai
from ..display_profile import current_profile


def tr(zh, en):
    return en if current_profile().language == "en" else zh


def _json_object(text, field):
    def unique(entries):
        obj = dict(entries)
        if len(obj) != len(entries):
            raise ValueError()
        return obj

    try:
        obj = json.loads(text.strip() or "{}", object_pairs_hook=unique)
        if not isinstance(obj, dict):
            raise ValueError()
        json.dumps(obj, allow_nan=False)
        return obj
    except (ValueError, RecursionError):
        raise ValueError(field + " · " + tr("请填写有效的 JSON 对象，键名不可重复。", "Use a JSON object with unique keys.")) from None


class _Probe(QObject):
    done = Signal(str, object)

    def __init__(self):
        super().__init__()
        self.stop = Event()

    def run(self, config, key):
        # No project data, conversation, or editable templates go to the probe.
        auth, chat, tool = tr("认证", "Auth"), tr("聊天", "Chat"), tr("工具", "Tools")
        skipped = tr("未测试", "not tested")
        ok = tr("通过", "OK")
        status, supported = "", None
        try:

            def request(prompt, tools):
                return ai.complete(config, key, [{"role": "user", "content": prompt}], tools, None, self.stop.is_set)

            request("Reply only OK.", [])
            status = f"{auth} · {ok}    {chat} · {ok}    {tool} · "
            response = request(
                "Call editor_ping once with no arguments.",
                [
                    {
                        "type": "function",
                        "function": {
                            "name": "editor_ping",
                            "description": "Check tool support.",
                            "parameters": {"type": "object", "properties": {}},
                        },
                    }
                ],
            )
            supported = any(c["name"] == "editor_ping" and not c["arguments"] for c in response["calls"])
            status += ok if supported else tr("未调用，可使用讲解模式。", "No call received. Explanations are available.")
        except (ai.ProviderError, ValueError, OSError) as exc:
            if status:
                status += str(exc)
                if str(exc).startswith(("HTTP 400 ", "HTTP 422 ")):
                    supported = False
            else:
                status = f"{auth} / {chat} · {exc}    {tool} · {skipped}"
        except Exception:
            status += tr("测试未完成，请检查连接。", "Test failed. Check the connection.")
        if not self.stop.is_set():
            self.done.emit(status, supported)


def context_labels():
    return {"A": tr("完整加载", "Full context"),
            "B": tr("智能预取", "Smart prefetch"),
            "C": tr("按需加载", "On demand")}


def context_mode(preferences):
    mode = preferences.value("ai/context_mode", "C", type=str)
    return mode if mode in context_labels() else "C"


class AISettingsDialog(QDialog):
    def __init__(self, preferences, parent=None):
        super().__init__(parent)
        self.preferences = preferences
        self.setWindowTitle(tr("AI 设置", "AI settings"))
        self.resize(610, 510)
        self._probe = None
        self._profiles = {}
        self._current = None
        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        connection = QWidget()
        self.tabs.addTab(connection, tr("连接与模型", "Connection and model"))
        form = QFormLayout(connection)
        self.provider = QComboBox()
        for name, code in [
            ("DeepSeek", "deepseek"),
            (tr("Kimi · 中国", "Kimi · China"), "kimi"),
            ("OpenAI", "openai"),
            ("Claude", "claude"),
            ("Gemini", "gemini"),
            (tr("自定义 · OpenAI 兼容", "Custom · OpenAI compatible"), "custom"),
        ]:
            self.provider.addItem(name, code)
        form.addRow(tr("服务商", "Provider"), self.provider)
        self.base = QLineEdit()
        self.base.setPlaceholderText("https://example.com/v1")
        form.addRow("Base URL", self.base)
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.Password)
        form.addRow("API Key", self.key)
        self.remove_key = QCheckBox(tr("保存时删除已存的密钥", "Remove saved key on Save"))
        self.remove_key.toggled.connect(self.key.setDisabled)
        form.addRow("", self.remove_key)
        self.model = QComboBox()
        self.model.setEditable(True)
        self.model.setInsertPolicy(QComboBox.NoInsert)
        self.model.lineEdit().setPlaceholderText(tr("选择或输入模型 ID", "Choose or enter a model ID"))
        form.addRow(tr("模型 ID", "Model ID"), self.model)
        self.effort = QComboBox()
        form.addRow(tr("思考强度", "Reasoning effort"), self.effort)
        self.stream = QCheckBox(tr("流式输出 · stream", "Stream responses"))
        form.addRow("", self.stream)
        hint = QLabel(
            tr(
                "密钥仅存于 Windows 凭据管理器。更改服务地址后需重新输入。测试会发送两条简短请求，可能产生费用。",
                "Keys are stored in Windows Credential Manager for this endpoint. Testing sends up to two short requests and may incur charges.",
            )
        )
        hint.setWordWrap(True)
        form.addRow(hint)

        advanced = QWidget()
        self.tabs.addTab(advanced, tr("高级参数", "Advanced"))
        fields = QFormLayout(advanced)
        self.context_mode = QComboBox()
        for mode, label in context_labels().items():
            self.context_mode.addItem(label, mode)
        self.context_mode.setCurrentIndex(self.context_mode.findData(context_mode(preferences)))
        fields.addRow(tr("上下文加载策略", "Context loading"), self.context_mode)
        self.top_k = QSpinBox()
        self.top_k.setRange(0, 1000000)
        self.top_k.setSpecialValueText(tr("不发送", "Omit"))
        fields.addRow("top_k", self.top_k)
        self.model_kwargs = QPlainTextEdit()
        self.extra_body = QPlainTextEdit()
        fields.addRow("model_kwargs", self.model_kwargs)
        fields.addRow("extra_body", self.extra_body)
        help_text = QLabel(
            tr(
                "两项都使用 JSON 对象，合并到请求正文。不要重复界面参数或填写密钥。支持 chat_template 的自定义服务可在 extra_body 中指定。",
                "Both JSON objects merge into the request. Omit keys and fields managed by the editor. Custom servers can accept chat_template via extra_body.",
            )
        )
        help_text.setWordWrap(True)
        fields.addRow(help_text)

        templates = QWidget()
        self.tabs.addTab(templates, tr("提示词模板", "Prompt templates"))
        prompts = QFormLayout(templates)
        self.templates = {}
        for mode, label in [
            ("build", tr("脚本构建", "Build script")),
            ("logic", tr("讲解运行逻辑", "Explain logic")),
            ("api", tr("讲解 API", "Explain API")),
        ]:
            self.templates[mode] = QPlainTextEdit()
            prompts.addRow(label, self.templates[mode])
        reset = QPushButton(tr("恢复默认模板", "Restore defaults"))
        reset.clicked.connect(self._reset)
        prompts.addRow("", reset)

        self.status = QLabel()
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        self.status.setMinimumHeight(42)
        layout.addWidget(self.status)
        row = QHBoxLayout()
        self.test_button = QPushButton(tr("测试连接", "Test connection"))
        self.test_button.clicked.connect(self._test)
        row.addWidget(self.test_button)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Save).setText(tr("保存", "Save"))
        self.buttons.button(QDialogButtonBox.Cancel).setText(tr("取消", "Cancel"))
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        row.addWidget(self.buttons)
        layout.addLayout(row)
        self.provider.setCurrentIndex(self.provider.findData(ai.load_config(preferences)["provider"]))
        self.provider.currentIndexChanged.connect(self._select_provider)
        self.model.currentTextChanged.connect(self._select_model)
        self.base.textChanged.connect(self._change_address)
        self._select_provider()
        self.key.textEdited.connect(self._invalidate_test)
        self.remove_key.toggled.connect(self._invalidate_test)

    def _invalidate_test(self):
        self._tools_verified = False
        self._show_test_status()

    def _show_test_status(self):
        if self._tools_verified:
            message = tr("工具测试已通过，可以构建脚本。", "Tool test passed. Script building is enabled.")
        elif self._supports_tools:
            message = tr(
                "请先测试连接以启用脚本构建。可直接使用讲解模式。", "Test the connection to enable script building. Explanations are available now."
            )
        else:
            message = tr("此模型上次未通过工具测试，可使用讲解模式或重新测试。", "Tool test did not pass. Use explanations or test again.")
        self.status.setText(message)

    def _reset(self):
        for k, value in ai.default_config()["templates"].items():
            self.templates[k].setPlainText(value)

    def _select_provider(self):
        p = self.provider.currentData()
        c = ai.load_config(self.preferences, p)
        self.base.setReadOnly(p != "custom")
        self.base.blockSignals(True)
        self.base.setText(c["base_url"])
        self.base.blockSignals(False)
        self.model.blockSignals(True)
        self.model.clear()
        self.model.addItems(ai.PRESETS[p][1])
        if c["model"] and self.model.findText(c["model"]) == -1:
            self.model.addItem(c["model"])
        self.model.setCurrentText(c["model"])
        self.model.blockSignals(False)
        self._change_address()

    def _change_address(self):
        self.key.clear()
        self.remove_key.setChecked(False)
        self._select_model()
        p, base, _ = self._current
        try:
            saved = bool(base and ai.get_api_key(dict(provider=p, base_url=base)))
        except OSError as exc:
            self.status.setText(str(exc))
            saved = False
        self.remove_key.setEnabled(saved)
        self.key.setPlaceholderText(
            tr("已保存，留空保留原密钥", "Saved. Leave blank to keep it.") if saved else tr("填写 API Key", "Enter API key")
        )

    def _snapshot(self):
        return dict(
            effort=self.effort.currentData(),
            stream=self.stream.isChecked(),
            top_k=self.top_k.value(),
            model_kwargs=self.model_kwargs.toPlainText(),
            extra_body=self.extra_body.toPlainText(),
            supports_tools=self._supports_tools,
            tools_verified=self._tools_verified,
            templates={k: field.toPlainText() for k, field in self.templates.items()},
        )

    def _select_model(self):
        if self._current:
            self._profiles[self._current] = self._snapshot()
        p, base, model = (
            self.provider.currentData(),
            self.base.text().strip().rstrip("/"),
            self.model.currentText().strip(),
        )
        self._current = (p, base, model)
        c = self._profiles.get(self._current)
        if c is None:
            c = ai.load_config(self.preferences, p, model, base)
            for name in ("model_kwargs", "extra_body"):
                c[name] = json.dumps(c[name], indent=2, ensure_ascii=False)
        self.effort.clear()
        self.effort.addItem(tr("服务默认", "Provider default"), "")
        for option in ai.efforts(p, model):
            self.effort.addItem(option, option)
        self.effort.setCurrentIndex(max(0, self.effort.findData(c["effort"])))
        self.effort.setEnabled(self.effort.count() > 1)
        self.stream.setChecked(c["stream"])
        self.top_k.setValue(c["top_k"])
        self.top_k.setEnabled(ai.allows_top_k(p, model))
        self.model_kwargs.setPlainText(c["model_kwargs"])
        self.extra_body.setPlainText(c["extra_body"])
        for k, field in self.templates.items():
            field.setPlainText(c["templates"][k])
        self._supports_tools = c["supports_tools"]
        self._tools_verified = c["tools_verified"] and self._supports_tools
        self._show_test_status()

    def _values(self):
        p, base, model = self._current
        c = dict(self._snapshot(), provider=p, base_url=base, model=model)
        for name in ("model_kwargs", "extra_body"):
            c[name] = _json_object(c[name], name)
        ai.validate_config(c)
        key = "" if self.remove_key.isChecked() else self.key.text().strip()
        if not key and not self.remove_key.isChecked():
            key = ai.get_api_key(c)
        if key and len(key) >= 8 and key in json.dumps(c, ensure_ascii=False):
            raise ValueError(tr("密钥只能填入 API Key 栏。", "Use only the API Key field for credentials."))
        return c, key

    def accept(self):
        if self._probe:
            return
        try:
            c, key = self._values()
            if self.key.text().strip() or self.remove_key.isChecked():
                ai.set_api_key(c, key)
            ai.save_config(self.preferences, c)
            self.preferences.setValue("ai/context_mode", self.context_mode.currentData())
        except (ValueError, OSError) as exc:
            self.status.setText(str(exc))
            return
        self.key.clear()
        super().accept()

    def reject(self):
        self._stop()
        self.key.clear()
        super().reject()

    def _stop(self):
        if self._probe:
            self._probe.stop.set()
            self._probe = None
        self.tabs.setEnabled(True)
        self.buttons.button(QDialogButtonBox.Save).setEnabled(True)
        self.test_button.setText(tr("测试连接", "Test connection"))

    @Slot(str, object)
    def _finished(self, status, supported):
        if self.sender() != self._probe:
            return
        self._stop()
        if supported is not None:
            self._supports_tools = supported
        self._tools_verified = supported is True
        self.status.setText(status)

    def _test(self):
        if self._probe:
            self._stop()
            self.status.setText(tr("已停止测试。", "Test stopped."))
            return
        try:
            config, key = self._values()
        except (ValueError, OSError) as exc:
            self.status.setText(str(exc))
            return
        self.tabs.setDisabled(True)
        self.buttons.button(QDialogButtonBox.Save).setDisabled(True)
        self.status.setText(tr("正在测试认证、聊天和工具…", "Testing authentication, chat and tools…"))
        self.test_button.setText(tr("停止测试", "Stop test"))
        self._probe = _Probe()
        self._probe.done.connect(self._finished, Qt.QueuedConnection)
        Thread(target=self._probe.run, args=(config, key), daemon=True).start()
