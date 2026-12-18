"""AI dock. Only the transport runs in a worker. Qt and the catalog stay on the UI thread."""
from __future__ import annotations

from copy import deepcopy
import re
import json
import sqlite3
from ..ai_history import History, history_path
from threading import Event, Thread
from time import monotonic

from PySide6.QtCore import Qt, QEvent, QTimer, Signal, Slot
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QGraphicsView, QHBoxLayout, QLabel,
    QMessageBox, QPlainTextEdit, QPushButton, QSplitter, QTabWidget, QVBoxLayout, QWidget)

from .. import ai_provider
from ..ai_session import Conversation, Usage, changed_nodes, compact, initial_request, same_project, walk_blocks
from ..codegen import SquirrelGenerator
from ..display_profile import current_profile
from .ai_settings import context_labels, context_mode
from .canvas import BlockWidget, Canvas


def tr(zh, en):
    return en if current_profile().language == 'en' else zh


def row(layout, *widgets):
    line = QHBoxLayout()
    line.setSpacing(5)
    for item in widgets:
        line.addWidget(item)
    layout.addLayout(line)


def combo():
    box = QComboBox()
    box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    box.setMinimumContentsLength(5)
    return box


def viewer():
    widget = QPlainTextEdit()
    widget.setReadOnly(True)
    return widget


def _request(signal, token, config, messages, tools):
    def post(kind, value):
        if not token.is_set():
            try:
                signal.emit(token, kind, value)
            except RuntimeError:  # Owner closed during a blocking read
                token.set()
    try:
        result = ai_provider.complete(config, ai_provider.get_api_key(config), messages, tools,
                                      lambda text:post('text', text), token.is_set)
        post('response', result)
    except (ai_provider.ProviderError, ValueError, OSError, InterruptedError) as exc:
        post('error', str(exc))
    except Exception as exc:
        post('error', type(exc).__name__)


class AssistantPanel(QWidget):
    incoming = Signal(object, str, object)

    def __init__(self, window):
        super().__init__(window)
        self.w = window
        self.project = None
        self.session = self.undo_state = self.token = None
        self.chat = Conversation(History(history_path(window.preferences)))
        self.changes = {}
        self._render_pending = False
        self.blockers = []
        self.draft_warnings = []
        self.labels = []
        self.usage = Usage()
        self.setMinimumWidth(310)
        self.setStyleSheet('QPushButton:disabled {color:#8190a5;background:#273448;border-color:#35445c;}'
                           'QPushButton {padding:6px;}')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(9,9,9,9)
        self.connection = QLabel()
        self.connection.setTextFormat(Qt.PlainText)
        self.connection.setMinimumWidth(80)
        self.connection.setStyleSheet('color:#9bd4ff;font-weight:bold;')
        self.settings_button = self.button('AI 设置','AI settings',self.settings)
        row(layout, self.connection, self.settings_button)
        self.mode, self.scope, self.target = (combo() for _ in range(3))
        self.mode.addItems(['']*3)
        self.scope.addItems(['']*2)
        row(layout, self.mode, self.scope)
        self.rag = QCheckBox()
        self.rag.setChecked(window.preferences.value('ai/local_rag',True,type=bool))
        self.rag.toggled.connect(lambda enabled: self.w.preferences.setValue('ai/local_rag',enabled))
        row(layout,self.target,self.rag)
        self.expand_button = self.button('将本次草稿范围扩大到全局工程','Expand draft scope to whole project',self.expand)
        layout.addWidget(self.expand_button)
        self.log = viewer()
        self.log.setObjectName('aiTranscript')
        self.log.setMaximumBlockCount(3000)
        layout.addWidget(self.log, 1)
        self.stats = QLabel()
        self.stats.setStyleSheet('color:#adbcd2;font-size:9pt;')
        self.stats.setWordWrap(True)
        layout.addWidget(self.stats)
        self.input = QPlainTextEdit()
        self.input.setObjectName('aiPrompt')
        self.input.setFixedHeight(88)
        layout.addWidget(self.input)
        self.send_button = self.button('发送','Send',self.send)
        self.send_button.setStyleSheet('QPushButton:enabled {background:#226cba;color:white;}')
        self.stop_button = self.button('停止','Stop',self.stop)
        self.new_button = self.button('新对话','New chat',self.new_chat)
        row(layout,self.send_button,self.stop_button,self.new_button,
            self.button('历史','History',self.history))
        self.apply_button = self.button('应用','Apply',self.apply)
        self.undo_button = self.button('撤销','Undo',self.undo)
        self.discard_button = self.button('丢弃','Discard',self.discard)
        self.toggle = self.button('看草稿','Draft',self.toggle_view)
        row(layout,self.toggle,self.apply_button,self.discard_button,self.undo_button)
        self._build_preview()
        self.incoming.connect(self._receive,Qt.QueuedConnection)
        self.mode.currentIndexChanged.connect(self.controls)
        self.scope.currentIndexChanged.connect(self._scope_changed)
        self.target.currentIndexChanged.connect(self._scope_changed)
        self.w.canvas.viewport().installEventFilter(self)
        self.retranslate()

    def button(self, zh, en, handler):
        button = QPushButton()
        button.clicked.connect(handler)
        self.labels.append((button,zh,en))
        return button

    def _build_preview(self):
        self.page = QWidget()
        layout = QVBoxLayout(self.page)
        layout.setContentsMargins(4,2,4,2)
        self.banner = QLabel()
        self.banner.setStyleSheet('color:#ffd580;font-weight:bold;')
        self.paths = combo()
        self.paths.currentIndexChanged.connect(self.show_file)
        self.nodes = combo()
        self.nodes.currentIndexChanged.connect(self.focus_change)
        row(layout,self.banner,self.paths,self.nodes)
        self.view = Canvas(self.w.catalog,self.page)
        self.view.viewport().removeEventFilter(self.view)
        self.view.setInteractive(False)
        self.view.setAcceptDrops(False)
        self.view.setDragMode(QGraphicsView.ScrollHandDrag)
        self.code, self.diagnostics = viewer(), viewer()
        self.tabs = QTabWidget()
        self.tabs.addTab(self.code,'.nut')
        self.tabs.addTab(self.diagnostics,'')
        splitter = QSplitter(Qt.Vertical)
        splitter.addWidget(self.view)
        splitter.addWidget(self.tabs)
        splitter.setSizes([560,220])
        layout.addWidget(splitter)
        self.w.workspace.addWidget(self.page)

    def retranslate(self):
        for button,zh,en in self.labels:
            button.setText(tr(zh,en))
        self.banner.setText(tr('草稿 · 未应用','Draft · pending'))
        for i, pair in enumerate([('脚本构建','Build script'),('讲解运行逻辑','Explain logic'),('讲解 API','Explain API')]):
            self.mode.setItemText(i,tr(*pair))
        self.scope.setItemText(0,tr('当前选中','Selection'))
        self.scope.setItemText(1,tr('全局工程','Project'))
        self.rag.setText(tr('本地 RAG','Local RAG'))
        self.rag.setToolTip(tr('脚本构建时检索本地资料。A 为参考，B 仅作线索，C 仅作反例。不上传 Mod 源码。',
                              'Retrieve local references for builds. A reference, B clue, C pitfall. No mod source uploads.'))
        self.input.setPlaceholderText(tr('描述目标或提问，发送后会将所选范围交给模型。',
            'Describe a task. Sending shares the chosen scope with the model.'))
        self.log.setPlaceholderText(tr('先在画布中点选积木或分区，也可以选择全局工程。\n\n草稿经你确认后才会写入工程。',
            'Pick a block or section on the canvas, or choose Project.\n\nReview changes before applying.'))
        self._connection()
        self.controls()

    def _connection(self):
        config = ai_provider.load_config(self.w.preferences)
        self.connection.setText(config['model'][:26])
        self.connection.setToolTip(config['provider']+' · '+config['model']+'\n'+config['base_url'])

    def settings(self):
        from .ai_settings import AISettingsDialog
        if self.busy:
            self.log.appendPlainText(tr('请先停止生成。','Stop generation before changing settings.'))
            self.w.show_dock(self.w.ai_dock)
            return
        if AISettingsDialog(self.w.preferences,self.w).exec():
            self._connection()
            self.new_chat()

    @property
    def busy(self):
        return self.token is not None

    def controls(self):
        pending = bool(self.changes)
        for widget in (self.scope,self.target,self.mode):
            widget.setEnabled(not self.busy and not pending)
        for widget in (self.send_button,self.new_button,self.settings_button):
            widget.setEnabled(not self.busy)
        self.rag.setEnabled(not self.busy and self.mode.currentIndex()==0)
        self.stop_button.setEnabled(self.busy)
        self.expand_button.setVisible(pending and self.scope.currentIndex()==0)
        self.expand_button.setEnabled(pending and not self.busy and (not self.blockers or self.session.selection_deleted))
        self.apply_button.setEnabled(pending and not self.busy and not self.blockers)
        self.discard_button.setEnabled(pending and not self.busy)
        self.undo_button.setEnabled(self.undo_state is not None and not self.busy and not pending)
        self.toggle.setEnabled(pending)
        self.toggle.setText(tr('看原稿','Original') if self.w.workspace.currentWidget()==self.page
                            else tr('看草稿','Draft'))

    def toggle_view(self):
        self.w.workspace.setCurrentIndex(0 if self.w.workspace.currentWidget()==self.page else 1)
        self.controls()

    def expand(self):
        if self.busy or not self.session:
            return
        try:
            self.session.expand_scope()
        except ValueError as exc:
            self.log.appendPlainText(str(exc))
            return
        self.scope.setCurrentIndex(1)
        self.log.appendPlainText(tr('草稿已保留。下一条消息将发送当前工程范围。','Draft retained. The next message will use the whole project.'))
        self.controls()

    def eventFilter(self, obj, event):
        if (event.type()==QEvent.MouseButtonPress and event.button()==Qt.LeftButton
                and not self.busy and not self.changes):
            canvas = self.w.canvas
            root, hit = canvas._precise_widget_at(event.position())
            while hit and not isinstance(hit,BlockWidget):
                hit = hit.parentWidget()
            section = next((s.model for s in canvas.board.items_by_id.values() if s.widget()==root),None)
            node = hit.block if hit else section
            self.refresh_targets(node.id if node else None)
        return False

    def refresh_targets(self, selected):
        self.target.blockSignals(True)
        self.target.clear()
        self.target.addItem(tr('选择分区或积木…','Pick a section or block…'),None)
        doc = self.w.current_doc
        for section in doc.sections if doc else ():
            self.target.addItem(f'{section.name} · {section.kind}',section.id)
            for block in walk_blocks(section.blocks):
                label = next((str(block.args[key]) for key in ('event','function','method','name')
                              if block.args.get(key)), '')
                self.target.addItem(f'    {block.kind} {label[:40]} · {block.id}',block.id)
        self.target.setCurrentIndex(max(0,self.target.findData(selected)))
        self.target.blockSignals(False)
        self._scope_changed()

    def document_changed(self):
        if self.project is not self.w.project:
            self.discard()
            self.undo_state = None
            self.project = self.w.project
            self.new_chat()
        elif self.session and (not self.w.current_doc or self.doc_id != self.w.current_doc.id):
            self.stop()
        if not self.session:
            self.refresh_targets(self.target.currentData())
        self.controls()

    def _scope_changed(self):
        self.target.setVisible(self.scope.currentIndex()==0)
        self.target.setToolTip(self.target.currentText())
        doc = self.w.current_doc
        key = (self.w.project.name,doc.id if doc else None,
               self.target.currentData() if self.scope.currentIndex()==0 else '*')
        if self.chat.select(key):
            self.log.clear()
            self.stats.clear()

    def new_chat(self):
        self.chat.select(self.chat.scope,reset=True)
        self.log.clear()
        self.stats.clear()

    def history(self):
        dialog = QDialog(self)
        dialog.setWindowTitle(tr('本机对话历史','Local chat history'))
        dialog.resize(760,560)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel(tr('仅在本机保存最近 21 个对话，每个最多 50 轮。选择继续后，下次发送时会带上近期上下文。',
                                   'Local only. Last 21 chats, up to 50 turns each. Resume includes recent context on your next send.')))
        sessions = combo()
        sessions.setPlaceholderText(tr('暂无历史对话','No saved chats'))
        layout.addWidget(sessions)
        text = viewer()
        layout.addWidget(text)
        try:
            rows = self.chat.store.sessions()
        except (sqlite3.Error, OSError, ValueError):
            rows = []
            text.setPlainText(tr('无法读取本机历史。','Could not load local history.'))
        def show(index):
            if index >= 0:
                text.setPlainText('\n\n'.join('› '+q+'\n'+a for q,a in rows[index].turns))
        sessions.currentIndexChanged.connect(show)
        for item in rows:
            title = item.turns[0][0].replace('\n',' ')[:48]
            sessions.addItem(title+'  ·  '+item.label)
        if rows:
            sessions.setCurrentIndex(0)
        def clear():
            if QMessageBox.question(dialog,tr('清空历史','Clear history'),
                    tr('删除本机所有工程的对话并清空当前聊天？此操作无法撤销。',
                       'Delete saved chats for all projects and clear the current chat? This cannot be undone.')) != QMessageBox.Yes:
                return
            try:
                self.chat.clear_history()
            except (sqlite3.Error, OSError):
                QMessageBox.warning(dialog,'AI',tr('无法删除历史。','Could not delete history.'))
                return
            self.log.clear()
            self.stats.clear()
            dialog.accept()
        button = QPushButton(tr('清空历史','Clear history'),dialog)
        button.clicked.connect(clear)
        button.setEnabled(not self.busy and bool(rows))
        def resume():
            index = sessions.currentIndex()
            if index < 0 or self.busy or self.changes:
                return
            item = rows[index]
            if len(item.scope) != 3 or not self.w.current_doc:
                return
            project, doc, target = item.scope
            same_doc = (project,doc) == (self.w.project.name,self.w.current_doc.id)
            saved_index = self.target.findData(target) if same_doc and target else -1
            restore = same_doc and (target == '*' or saved_index > 0)
            if restore and target == '*' and self.scope.currentIndex() == 0:
                if QMessageBox.question(dialog,'AI',tr('该对话使用全局工程。切换到全局后继续？',
                         'This chat used the whole project. Switch to Project and continue?')) != QMessageBox.Yes:
                    return
            if not restore:
                no_target = self.scope.currentIndex()==0 and not self.target.currentData()
                destination = (tr('当前全局工程','the whole current project') if no_target or self.scope.currentIndex()==1
                               else self.target.currentText())
                if QMessageBox.question(dialog,'AI',tr(
                    f'原工程、脚本或选区与当前不符。把这段问答带到「{destination}」并另开对话？下次发送时会附上近期内容。',
                    f'Original scope unavailable. Continue in {destination} as a new chat? Recent context will be sent with the next question.')) != QMessageBox.Yes:
                    return
                if no_target:
                    self.scope.setCurrentIndex(1)
            else:
                if target != '*':
                    self.target.setCurrentIndex(saved_index)
                self.scope.setCurrentIndex(1 if target == '*' else 0)
            self._scope_changed()
            self.chat.resume(item)
            self.log.setPlainText(text.toPlainText())
            self.log.moveCursor(QTextCursor.End)
            self.stats.setText(tr('已恢复问答。下次发送将读取当前工程。','Chat restored. Next send reads the current project.'))
            dialog.accept()
            self.input.setFocus()

        resume_button = QPushButton(tr('继续对话','Continue chat'),dialog)
        resume_button.setObjectName('resumeChat')
        resume_button.setDefault(True)
        resume_button.clicked.connect(resume)
        resume_button.setEnabled(bool(rows) and not self.busy and not self.changes)
        if self.busy or self.changes:
            layout.addWidget(QLabel(tr('请先停止生成并应用或丢弃草稿，再继续历史对话。',
                                       'Stop generation and apply or discard the draft before continuing.')))
        row(layout,button,resume_button)
        dialog.exec()

    def _ground(self, question):
        words = re.findall(r'[a-zA-Z_][a-zA-Z_0-9]{2,}(?:\.[a-zA-Z_]\w*)?',question,flags=re.ASCII)
        ranked = sorted(dict.fromkeys(words),key=lambda x:('.' in x or '_' in x,not x.islower(),len(x)),reverse=True)
        exact, fallback = [], []
        for word in ranked[:6] or [question[:80]]:
            rows = self.session.execute('search_catalog',{'query':word[:160],'limit':4})['results']
            name = word.rsplit('.',1)[-1].lower().removeprefix('ongameevent_')
            exact.extend(r for r in rows if r['name'].lower()==name and r not in exact)
            fallback.extend(rows)
        return (exact or fallback)[:6]

    def send(self):
        if self.busy or not self.w.current_doc:
            return
        question = self.input.toPlainText().strip()
        selected = self.target.currentData() if self.scope.currentIndex()==0 else None
        if not question or (self.scope.currentIndex()==0 and not selected):
            self.log.appendPlainText(tr('请填写问题并选择范围。','Enter a question and select a scope.'))
            return
        if self.session and not self._sync_manual_edits():
            return
        if self.session and self.doc_id!=self.w.current_doc.id:
            origin = next((d.name for d in self.base.documents if d.id==self.doc_id),'')
            self.log.appendPlainText(tr('请先切回发起草稿的脚本 · ','Return to the original script · ')+origin)
            return
        self.config = ai_provider.load_config(self.w.preferences)
        mode = ('build','logic','api')[self.mode.currentIndex()]
        if mode=='build' and not self.config['supports_tools']:
            self.log.appendPlainText(tr('该模型只支持讲解，请切换支持工具的模型。','Chat only. Choose a tool-capable model to build.'))
            return
        if mode=='build' and not self.config.get('tools_verified'):
            self.log.appendPlainText(tr('请在 AI 设置中测试连接，确认工具可用后保存。当前可用讲解模式。',
                                       'Test the connection in AI settings and save after the tool check passes. Explanations are available.'))
            return
        try:
            from ..ai_tools import ToolSession
            if self.session is None:
                self.base = deepcopy(self.project)
                self.doc_id = self.w.current_doc.id
                self.session = ToolSession(self.project,self.doc_id,selection_id=selected,
                    read_only=mode!='build')
            self.session.profile = context_mode(self.w.preferences)
            self.session.rag_enabled = self.rag.isChecked()
            catalog = self._ground(question) if mode=='api' else None
            self.messages,self.tools = initial_request(self.session,mode,question,self.chat,self.config,catalog)
        except Exception as exc:
            self.log.appendPlainText(str(exc))
            if not self.changes:
                self._release()
            return
        self.question = question
        self.answer = ''
        self.usage = Usage()
        self.started = monotonic()
        self.input.clear()
        self.log.appendPlainText('› '+question+'\n')
        if self.session.rag_sources:
            from ..local_rag import workspace_matches
            counts = workspace_matches(question)
            if counts:
                self.log.appendPlainText(tr('· 本地 Mod 事件匹配（仅统计） ','· Local mod event matches (counts only) ')
                                         + '  '.join(f'{grade} × {n}' for grade,n in counts.items()))
            self.log.appendPlainText(tr('· 本地检索 ','· Local retrieval ') + '  ·  '.join(self.session.rag_sources))
        self.stats.setText(tr('正在请求…','Requesting…'))
        self.token = Event()
        self.controls()
        self._round()

    def _round(self):
        count = self.usage.requests + 1
        total = self.usage.total
        self.stats.setText(tr(f'正在请求第 {count} 轮', f'Requesting round {count}')
                           + f' · {total if total is not None else "?"} tokens')
        self.streamed = ''
        self.awaiting_response = True
        Thread(target=_request,args=(self.incoming,self.token,self.config,self.messages,self.tools),
               daemon=True).start()

    def _append(self, text):
        self.log.moveCursor(QTextCursor.End)
        self.log.insertPlainText(text)
        self.log.ensureCursorVisible()

    @Slot(object,str,object)
    def _receive(self, token, kind, result):
        if token is not self.token:
            return
        if kind=='text':
            self.streamed += result
            self._append(result)
        elif kind=='error':
            self.finish(result)
        else:
            try:
                self.awaiting_response = False
                self.usage.add(result.get('usage') or {})
                if not self.streamed:
                    self._append(result['text'])
                self.answer += result['text']
                if not result['calls']:
                    self.finish()
                    return
                if not self.tools:
                    self.finish(tr('聊天连接未授权工具。','Tools unavailable for this connection.'))
                    return
                self.messages.append(ai_provider.assistant_message(result))
                self.batch_revision = self.session.revision
                self.pending_calls = iter(result['calls'])
                self._step(token)
            except Exception as exc:
                self.finish(str(exc))

    def _step(self, token):
        if token is not self.token:
            return
        call = next(self.pending_calls,None)
        if call is None:
            # Return local review with the last tool result, without adding an HTTP round.
            if self.session.revision != self.batch_revision:
                if not self._flush_preview():
                    self.finish(self.blockers[0])
                    return
                last = self.messages[-1]
                payload = json.loads(last['content'])
                if 'blocking' not in payload:
                    review = self.blockers[:5] + self.draft_warnings[:5]
                    if review:
                        payload['draft_review'] = [str(item)[:320] for item in review]
                        last['content'] = compact(payload)
            self._append('\n')
            self._round()
            return
        name, args = call['name'], call['arguments']
        self.usage.calls += 1
        try:
            result = self.session.execute(name,args)
        except ValueError as exc:
            result = {'error':str(exc)[:1000]}
            self.log.appendPlainText('× '+name+' · '+result['error'])
            if name in ('create_script','include_script','create_section') and not self.scope.currentIndex():
                self.log.appendPlainText(tr('跨范围操作需切换到全局工程。','Choose Project to allow edits beyond this selection.'))
        except Exception as exc:
            self.finish(str(exc))
            return
        else:
            self.log.appendPlainText('· '+name+' '+str(result.get('id','')))
            if args.get('gap'):
                self.log.appendPlainText(tr('积木缺口 · ','Block gap · ')+str(args['gap']))
            if self.session.revision != self.batch_revision:
                self._render_pending = True
        self.messages.append({'role':'tool','tool_call_id':call['id'],'content':compact(result)})
        QTimer.singleShot(0,lambda:self._step(token))

    def _flush_preview(self):
        if self._render_pending:
            self._render_pending = False
            try:
                self.render()
            except Exception as exc:
                self.blockers = [str(exc)]
                return False
        return True

    def finish(self, message=''):
        if not self._flush_preview():
            message = self.blockers[0]
        if self.awaiting_response:
            self.usage.add({})
            self.awaiting_response = False
        if self.token:
            self.token.set()
        self.token = None
        if message:
            self.log.appendPlainText('· '+message)
        if not self.chat.record(self.question,self.answer or message or '…'):
            self.log.appendPlainText(tr('本轮对话未能保存到本机。','Could not save this turn locally.'))
        u = self.usage
        def shown(value):
            return value if value is not None else '?'
        self.stats.setText(f'{context_labels()[self.session.profile]} · {u.requests} HTTP · {u.calls} tools · '
                           f'{monotonic()-self.started:.1f}s · {shown(u.total)} tokens'
                           f'\n↑ {shown(u.inputs)}   ↓ {shown(u.outputs)}   cache {shown(u.cached)}')
        self.messages = []
        self.pending_calls = None
        if not self.changes:
            self._release()
        self.controls()

    def stop(self):
        if self.busy:
            self.finish(tr('已停止，保留已验证的操作。','Stopped. Validated operations retained.'))

    def render(self):
        previous = self.changes
        self.changes = changed_nodes(self.base,self.session.draft)
        self.blockers = self.session.diagnostics()
        self.draft_warnings = self.session.warnings()
        self.paths.blockSignals(True)
        self.paths.clear()
        for doc in self.session.draft.documents:
            if doc.id in self.changes:
                self.paths.addItem(doc.name,doc.id)
                if previous.get(doc.id)!=self.changes[doc.id]:
                    self.paths.setCurrentIndex(self.paths.count()-1)
        self.paths.blockSignals(False)
        self.w.workspace.setCurrentIndex(1 if self.changes else 0)
        self.show_file()
        self.controls()

    def show_file(self):
        if not self.session or not self.paths.currentData():
            return
        draft = deepcopy(self.session.draft)
        doc = next(d for d in draft.documents if d.id==self.paths.currentData())
        self.paths.setToolTip('\n'.join(self.paths.itemText(i) for i in range(self.paths.count())))
        self.code.setPlainText(SquirrelGenerator().compile_runtime(draft,doc))
        warnings = self.draft_warnings+[issue.text for issue in self.w.validator.check(draft,doc)]
        self.diagnostics.setPlainText('\n'.join(dict.fromkeys([*self.blockers,*warnings])) or
                                      tr('未发现静态问题。','No static issues found.'))
        self.tabs.setTabText(1,tr('静态检查','Validation')+f' · {len(self.blockers)} '+tr('阻塞','blocking'))
        if self.blockers:
            self.tabs.setCurrentIndex(1)
        changed = {sid for sid,_ in self.changes[doc.id]}
        self.view.sync_preview(doc,show_data_sections=any(s.kind=='data' and s.id in changed for s in doc.sections))
        self.nodes.blockSignals(True)
        self.nodes.clear()
        sections = {s.id:s for s in doc.sections}
        blocks = {b.id:b for s in doc.sections if s.id in changed for b in walk_blocks(s.blocks)}
        original = {s.id:s for d in self.base.documents if d.id==doc.id for s in d.sections}
        # Deleted stacks have no canvas item. Focus the surviving section instead.
        remaining = {b.id for d in draft.documents for s in d.sections for b in walk_blocks(s.blocks)}
        def show_removed(items, sid):
            for block in items:
                if block.id not in remaining:
                    self.nodes.addItem(tr('已删除积木 · ','Deleted block · ')+block.kind+' · '+block.id,(sid,''))
                else:
                    for children in block.branches.values():
                        show_removed(children, sid)
        for sid in changed:
            if sid in original and sid in sections:
                show_removed(original[sid].blocks, sid)
        for sid,bid in self.changes[doc.id]:
            if sid not in sections:
                self.nodes.addItem(tr('已删除分区 · ','Deleted section · ')+original[sid].name,(sid,''))
                continue
            section = sections[sid]
            block = blocks.get(bid)
            self.nodes.addItem((block.kind+' · '+bid) if block else section.name,(sid,bid))
        self.nodes.setCurrentIndex(self.nodes.count()-1)
        self.nodes.blockSignals(False)
        self.focus_change()

    def focus_change(self):
        if self.nodes.currentData():
            self.view.focus_diagnostic(*self.nodes.currentData())

    def _release(self):
        if self.session:
            self.session.close()
        self.session = self.base = None
        self.changes = {}
        self.blockers = []
        self.w.workspace.setCurrentIndex(0)
        self.view.load_document(None)
        self.code.clear()
        self.diagnostics.clear()
        self.paths.clear()
        self.nodes.clear()

    def discard(self):
        self.stop()
        self._release()
        if self.project is self.w.project:
            self.refresh_targets(self.target.currentData())
        self.controls()

    def _sync_manual_edits(self):
        """Keep the draft detached until the merged project passes the normal checks."""
        from ..ai_merge import merge_draft, DraftConflict
        if self.w.project is not self.project:
            self.log.appendPlainText(tr('当前工程已切换，不能跨工程应用草稿。','Cannot apply a draft to a different project.'))
            return False
        if same_project(self.project,self.base):
            return True
        try:
            merged = merge_draft(self.base,self.project,self.session.draft)
            self.session.rebase(self.project, merged)
        except (DraftConflict, ValueError) as exc:
            self.log.appendPlainText(tr('合并冲突，手动编辑和草稿均已保留。请检查或撤回冲突处的手动修改后重试 · ',
                                        'Both versions kept. Review or revert the conflicting manual edit and retry · ')+str(exc))
            return False
        self.base = deepcopy(self.project)
        self.render()
        self.log.appendPlainText(tr('已合并手动编辑，保留当前布局。','Merged manual edits and kept the current layout.'))
        return True

    def _replace(self, project, doc_id):
        # Modeless Data editors own references to the old document instances.
        for editor in tuple(getattr(QApplication.instance(),'_l4_data_windows',())):
            owner = editor.canvas.board.owner_document
            if any(owner is doc for doc in self.project.documents):
                editor.close()
        self.project.documents = project.documents
        doc = next((d for d in project.documents if d.id==doc_id),project.documents[0])
        self.w.load_document(doc)
        self.w.mark_dirty()

    def apply(self):
        if self.busy or not self.changes:
            return
        if not self._sync_manual_edits():
            return
        if not self.changes:
            self.discard()
            return
        if self.blockers or self.session.diagnostics():
            self.render()
            return
        before, after = deepcopy(self.project), deepcopy(self.session.draft)
        was_dirty, title = self.w.dirty, self.w.windowTitle()
        focus = self.paths.currentData()
        self._release()
        self._replace(after,focus)
        self.undo_state = before,deepcopy(self.project),self.doc_id,was_dirty,title
        self.log.appendPlainText(tr('已整批应用。','Draft applied.'))
        self.controls()

    def undo(self):
        if not self.undo_state or self.session:
            return
        before, expected, doc_id, was_dirty, title = self.undo_state
        if self.w.project is not self.project or not same_project(self.project,expected):
            self.log.appendPlainText(tr('应用后已有其他编辑，撤销已取消。','Later edits found. Undo cancelled.'))
            return
        self.undo_state = None
        saved_after_apply = not self.w.dirty
        self._replace(before,doc_id)
        if not was_dirty and not saved_after_apply:
            self.w.dirty = False
            self.w.setWindowTitle(title)
        self.log.appendPlainText(tr('已撤销上次 AI 修改。','Last AI change undone.'))
        self.controls()

    def confirm_leave(self):
        return not (self.busy or self.changes) or QMessageBox.question(
            self.w,'AI',tr('退出当前工程将丢弃 AI 草稿，是否继续？',
                           'Leaving this project discards the AI draft. Continue?'),
            QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes

    def shutdown(self):
        self.discard()
