"""Production widgets and HTTP adapter. Only the external model is a fixture."""
from copy import deepcopy
import gc
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
from threading import Thread, Event
from time import monotonic
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QSettings, QTimer, QPoint, Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QListWidget, QFileDialog, QMessageBox
from l4visual.ui import main_window
from l4visual.storage import load_project, save_project
from l4visual import ai_provider

ROOT = Path(__file__).resolve().parents[1]


def call(tool, **args):
    return {'id':'call_'+tool,'type':'function','function':{'name':tool,'arguments':json.dumps(args)}}


class Endpoint(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        self.server.requests.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
        item = self.server.replies.pop(0)
        if callable(item):
            item = item(self.server.requests[-1])
        if isinstance(item, Event):
            item.wait(5)
            item = 'late response'
        if item is None:
            self.send_error(503)
            return
        calls = isinstance(item, list)
        msg = {'role':'assistant','content':None if calls else item}
        if calls:
            msg['tool_calls'] = item
        raw = json.dumps({'choices':[{'message':msg,'finish_reason':'tool_calls' if calls else 'stop'}],
                          'usage':{'prompt_tokens':21,'completion_tokens':8,'total_tokens':29}}).encode()
        self.send_response(200)
        if self.server.requests[-1].get('stream'):
            self.send_header('Content-Type','text/event-stream')
            self.end_headers()
            if calls:
                function = item[0]['function']
                args = function['arguments']
                deltas = [{'tool_calls':[{'index':0,'id':item[0]['id'],
                    'function':{'name':function['name'],'arguments':args[:8]}}]},
                    {'tool_calls':[{'index':0,'function':{'arguments':args[8:]}}]}]
            else:
                deltas = [{'content':item}]
            for delta in deltas:
                chunk = json.dumps({'choices':[{'delta':delta}]}).encode()
                self.wfile.write(b'data: '+chunk+b'\n\n')
            self.wfile.write(b'data: [DONE]\n\n')
            return
        self.send_header('Content-Type','application/json')
        self.end_headers()
        self.wfile.write(raw)


class AIDesktop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        for name in ('segoeui.ttf','consola.ttf','msyh.ttc'):
            path = Path(os.getenv('WINDIR',''))/'Fonts'/name
            if path.is_file():
                QFontDatabase.addApplicationFont(str(path))
        cls.server = ThreadingHTTPServer(('127.0.0.1',0), Endpoint)
        Thread(target=cls.server.serve_forever,daemon=True).start()
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.server.requests = []
        self.server.replies = []
        self.prefs = QSettings(str(self.folder/'prefs.ini'),QSettings.IniFormat)
        self.prefs.setValue('updates/check_on_startup',False)
        ai_provider.save_config(self.prefs, {**ai_provider.default_config('custom'), 'stream':False, 'tools_verified':True,
            'model':'fixture','base_url':f'http://127.0.0.1:{self.server.server_port}/v1'})
        with patch.object(main_window,'QSettings',return_value=self.prefs):
            self.w = main_window.MainWindow(startup_checked=True)
        self.p = self.w.ai_panel
        self.w.show()
        self.w.show_dock(self.w.ai_dock)
        self.addCleanup(self.close_editor)
        QTest.qWait(30)

    def close_editor(self):
        self.p.discard()
        self.w.dirty = False
        self.w.close()
        self.w.deleteLater()
        QTest.qWait(20)
        # Reclaim cyclic Qt wrappers on the GUI thread before another HTTP fixture runs.
        gc.collect()

    def wait(self, done, timeout=6):
        end = monotonic()+timeout
        while not done() and monotonic() < end:
            QTest.qWait(15)
        self.assertTrue(done(), self.p.log.toPlainText())

    def send(self, question, *replies, timeout=6):
        self.server.replies.extend(replies)
        self.p.input.setPlainText(question)
        self.p.send_button.click()
        self.wait(lambda:not self.p.busy, timeout)

    def select(self, node):
        self.p.scope.setCurrentIndex(0)
        self.p.target.setCurrentIndex(self.p.target.findData(node.id))
        self.assertEqual(self.p.target.currentData(), node.id)

    def test_context_preference(self):
        from l4visual.ui.ai_settings import AISettingsDialog
        dialog = AISettingsDialog(self.prefs,self.w)
        self.assertFalse(hasattr(self.p,'profile'))
        self.assertEqual(dialog.context_mode.currentData(),'C')
        self.assertTrue(dialog.tabs.widget(1).isAncestorOf(dialog.context_mode))
        dialog.context_mode.setCurrentIndex(dialog.context_mode.findData('B'))
        dialog.accept()
        self.prefs.sync()
        restored = AISettingsDialog(QSettings(self.prefs.fileName(),QSettings.IniFormat),self.w)
        self.assertEqual(restored.context_mode.currentData(),'B')
        label = restored.context_mode.currentText()
        self.assertIn(label,('智能预取','Smart prefetch'))
        restored.context_mode.setCurrentIndex(0)
        restored.reject()
        self.select(self.w.current_doc.sections[1])
        self.send('test','ok')
        self.assertIn(label,self.p.stats.text())
        self.assertIn('"profile":"B"',self.server.requests[-1]['messages'][-1]['content'].replace(' ',''))

    def test_rag_toggle_is_local_and_remembered(self):
        self.select(self.w.current_doc.sections[1])
        self.assertTrue(self.p.rag.isChecked())
        self.send('推牛', 'ok')
        self.assertIn('Local retrieval',self.server.requests[-1]['messages'][0]['content'])
        self.assertIn('catalog:entity_shoved',self.p.log.toPlainText())
        self.p.rag.click()
        self.assertFalse(self.prefs.value("ai/local_rag",True,type=bool))
        self.send('推牛', 'ok')
        self.assertNotIn('Local retrieval',self.server.requests[-1]['messages'][0]['content'])

    def test_build_feedback_reaches_next_request_without_extra_round(self):
        section = next(s for s in self.w.current_doc.sections if s.kind=='function')
        self.select(section)
        lookup = call("add_block",parent_id=section.id,kind="call",args={"function":"EntIndexToHScript","parameters":[1],"output":"candidate"})
        use = call("add_block",parent_id=section.id,kind="method",args={"method":"IsValid","target":"candidate"})
        use["id"] = "call_use"
        feedback = []
        def repair(request):
            result = json.loads(request["messages"][-1]["content"])
            feedback.append(result.get("draft_review"))
            return [call("add_block",parent_id=section.id,kind="if",index=len(section.blocks)+1,
                         args={"condition":"candidate == null"})]
        def exit_if_null(request):
            parent = json.loads(request["messages"][-1]["content"])["id"]
            return [call("add_block",parent_id=parent,kind="return",args={})]
        self.send("检查实体", [lookup,use], repair, exit_if_null, "reviewed", timeout=15)
        self.assertEqual(len(self.server.requests), 4)
        self.assertIn("candidate", str(feedback))
        self.assertNotIn("PRIVATE_MARKER", str(feedback))
        self.assertNotIn("draft_review", self.server.requests[-1]["messages"][-1]["content"])
        self.assertIn("candidate == null", self.p.code.toPlainText())
        self.assertFalse(self.p.session.warnings())

    def test_history_continue_and_fresh_context(self):
        from PySide6.QtWidgets import QPushButton
        section = self.w.current_doc.sections[1]
        self.select(section)
        self.send("original question","previous answer")
        self.p.new_chat()
        self.send("unrelated question","unrelated reply")
        self.p.new_chat()
        def resume():
            dialog = QApplication.activeModalWidget()
            from PySide6.QtWidgets import QComboBox
            dialog.findChild(QComboBox).setCurrentIndex(1)
            button = dialog.findChild(QPushButton,"resumeChat")
            if button:
                button.click()
            dialog.close()
        QTimer.singleShot(50,resume)
        self.p.history()
        self.assertIn("previous answer",self.p.log.toPlainText())
        self.assertEqual(len(self.server.requests),2)
        section.comment = "latest project"
        self.send("keep going","continued")
        payload = str(self.server.requests[-1]["messages"])
        self.assertIn("previous answer",payload)
        self.assertIn("latest project",payload)
        self.assertNotIn("unrelated reply",payload)
        self.assertEqual(len(self.p.chat.history()),2)

    def test_local_history_after_reopen(self):
        from PySide6.QtWidgets import QPlainTextEdit, QPushButton
        self.select(self.w.current_doc.sections[1])
        self.send('history question', 'saved answer')
        self.w.close()
        with patch.object(main_window, 'QSettings', return_value=self.prefs):
            window = main_window.MainWindow(startup_checked=True)
        self.addCleanup(window.close)
        window.show()
        self.assertEqual(window.ai_panel.chat.messages(), [])
        observed = []
        def inspect():
            dialog = QApplication.activeModalWidget()
            observed.append(dialog.findChild(QPlainTextEdit).toPlainText())
            button = dialog.findChild(QPushButton)
            observed.append(button.text())
            button.click()
            dialog.close()
        QTimer.singleShot(50, inspect)
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.Yes):
            window.ai_panel.history()
        self.assertIn('saved answer', observed[0])
        self.assertTrue(observed[1])
        self.assertEqual(window.ai_panel.chat.history(), [])

    def test_visual_condition_tokens_after_apply(self):
        from l4visual.ui.canvas import EmbeddedVariableReference, EmbeddedExpressionWidget
        s=next(s for s in self.w.current_doc.sections if s.kind=='function')
        self.select(s)
        def add(kind,**args):
            return dict(call('add_block',parent_id=s.id,kind=kind,args=args),id='call_'+args.get('name','if'))
        self.send('visual conditions',[add('var',name='victim',value=None),add('var',name='attacker',value=None),add('if',condition='victim == null || attacker == null')],'ok')
        self.assertTrue(self.p.apply_button.isEnabled(),self.p.log.toPlainText())
        self.p.apply_button.click()
        QTest.qWait(150)
        panel=self.w.canvas.board.items_by_id[s.id].widget()
        refs=panel.findChildren(EmbeddedVariableReference)
        ops=panel.findChildren(EmbeddedExpressionWidget)

        self.assertGreaterEqual(sum(r.isVisible() for r in refs),2)
        self.assertGreaterEqual(sum(r.isVisible() for r in ops),3)
        self.assertIn('((victim == null) || (attacker == null))',self.w.preview.toPlainText())

    def test_continue_past_sixteen_rounds(self):
        self.select(self.w.current_doc.sections[1])
        self.send('review', *[[call('check_draft')] for _ in range(17)], 'review complete', timeout=40)
        self.assertEqual(self.p.usage.requests,18)
        self.assertIn('review complete',self.p.log.toPlainText())

    def test_long_string_wrap_and_roundtrip(self):
        from PySide6.QtWidgets import QPlainTextEdit
        from PySide6.QtCore import QMimeData
        from l4visual.ui.canvas import ExpressionSlot, MIME_BLOCK
        from l4visual.models import Block, Section, ScriptDocument
        from l4visual.codegen import expression
        view = self.w.canvas
        call = Block('call',dict(function='printl',parameters=['null']))
        section = Section('function','Text',[call])
        doc = ScriptDocument('test.nut',[section])
        view.load_document(doc)
        panel = view.board.items_by_id[section.id].widget()
        slot = panel.findChild(ExpressionSlot)
        mime = QMimeData()
        mime.setData(MIME_BLOCK,b'long_string')
        self.assertTrue(view.embed_in_socket(mime,slot))
        QTest.qWait(50)
        panel = view.board.items_by_id[section.id].widget()
        editor = panel.findChild(QPlainTextEdit,'longStringEditor')
        self.assertIsNotNone(editor)
        from PySide6.QtCore import Qt
        item=view.board.items_by_id[section.id]
        center=item.mapToScene(editor.mapTo(panel,editor.rect().center()))
        view.centerOn(center)
        point=view.mapFromScene(center)
        self.assertIsNone(view._nested_press_target(point))
        QTest.mouseClick(view.viewport(),Qt.LeftButton,pos=point)
        QTest.keyClicks(view.viewport(),"hello")
        self.assertEqual(editor.toPlainText(),"hello")
        text = '配置ABC' * 200 + '"test"'
        editor.setPlainText(text)
        QTest.qWait(30)
        self.assertGreater(editor.document().firstBlock().layout().lineCount(),1)
        self.assertEqual(json.loads(expression(call.args['parameters'][0])),text)
        editor.setPlainText(text+'\nnext')
        copy=ScriptDocument.from_dict(doc.to_dict())
        arg=copy.sections[0].blocks[0].args['parameters'][0]
        self.assertIn(r'\n',expression(arg))
        self.assertIn('next',expression(arg))

    def test_script_build_result_tokens(self):
        from l4visual.models import Block, ScriptDocument, Section
        from l4visual.ui.canvas import VariableToken
        from l4visual.utility_blocks import create_utility_args, change_utility_operation
        self.assertIn(self.p.mode.itemText(0),('脚本构建','Build script'))
        blocks = [
            Block('utility',dict(create_utility_args('string_contains'),output='is_baseball_bat')),
            Block('operator',dict(left=1,operator='==',right=1,output='matches')),
            Block('math_call',dict(function='abs',parameters=[1],output='distance')),
            Block('rawin',dict(target='marks',key='player',output='seen')),
        ]
        section = Section('function','Check',blocks)
        self.p.view.load_document(ScriptDocument('test.nut',[section]))
        panel = self.p.view.board.items_by_id[section.id].widget()
        tokens = {t.block.id:t.text() for t in panel.findChildren(VariableToken) if t.key=='output'}
        for b in blocks:
            self.assertIn(b.args['output'],tokens[b.id])
        change_utility_operation(blocks[0],'entity_valid')
        self.assertEqual(blocks[0].args['output'],'is_baseball_bat')

    def test_move_delete_preview_apply_undo(self):
        from l4visual.models import Block, Section
        a,b,c=[Block("return",dict(value=i)) for i in range(3)]
        fn=Section("function","SortDemo",[a,b,c])
        self.w.current_doc.sections.append(fn)
        self.p.scope.setCurrentIndex(1)
        self.send("move and delete",[call("move_blocks",block_ids=[c.id],parent_id=fn.id,index=0),
                                     call("delete_blocks",block_ids=[b.id])],"done")
        def ids():
            return [v.id for v in next(s for s in self.w.current_doc.sections if s.id==fn.id).blocks]
        self.assertEqual(ids(),[a.id,b.id,c.id])
        self.assertTrue(any(b.id in self.p.nodes.itemText(i) for i in range(self.p.nodes.count())))
        fn.x += 42
        self.p.apply_button.click()
        self.assertEqual(ids(),[c.id,a.id])
        self.p.undo_button.click()
        self.assertEqual(ids(),[a.id,b.id,c.id])

    def test_delete_section_preview_apply_undo(self):
        from l4visual.models import Section
        fn=Section("function","OldTest")
        self.w.current_doc.sections.append(fn)
        self.p.scope.setCurrentIndex(1)
        self.send("remove OldTest",[call("delete_section",section_id=fn.id)],"done")
        self.assertIn("OldTest",self.p.nodes.currentText())
        self.assertIn(fn,self.w.current_doc.sections)
        self.w.current_doc.sections[0].x += 42
        self.p.apply_button.click()
        self.assertNotIn(fn,self.w.current_doc.sections)
        self.p.undo_button.click()
        self.assertIn(fn,self.w.current_doc.sections)

    def test_title_menu_uses_viewport_point(self):
        from PySide6.QtGui import QContextMenuEvent
        from PySide6.QtCore import QPoint
        from l4visual.ui.canvas import DragTitle
        canvas=self.w.canvas
        item=canvas.board.items_by_id[self.w.current_doc.sections[1].id]
        title=item.widget().findChild(DragTitle)
        for scale in (0.65,1.4):
            canvas.resetTransform()
            canvas.scale(scale,scale)
            center=item.mapToScene(title.mapTo(item.widget(),title.rect().center()))
            canvas.centerOn(center)
            point=canvas.mapFromScene(center)
            event=QContextMenuEvent(QContextMenuEvent.Mouse,point,QPoint(9999,9999))
            with patch.object(DragTitle,"show_actions") as menu:
                QApplication.sendEvent(canvas.viewport(),event)
                menu.assert_called_once_with(canvas.viewport().mapToGlobal(point))

    def test_incremental_move_and_preview(self):
        from l4visual.models import Block, ScriptDocument, Section
        view = self.p.view
        a,b = Block('return'),Block('if',{'condition':'true'},{'body':[Block('return')]})
        doc = ScriptDocument('test.nut',[Section('function','First',[a,b]),Section('function','Other')])
        view.load_document(doc)
        first, other = doc.sections
        item = view.board.items_by_id[first.id]
        panel = view.board.items_by_id[other.id].widget()
        kept = item._rows[a.id][0]
        first.blocks.reverse()
        view.board.refresh_blocks({first.id})
        self.assertIs(item._block_layout.itemAt(item._first_row+1).widget(),kept)
        draft = deepcopy(doc)
        draft.sections[0].blocks[0].branches['body'].clear()
        draft.sections.append(Section('function','More'))
        view.sync_preview(draft)
        self.assertIs(item._rows[a.id][0],kept)
        self.assertFalse(item._rows[b.id][0].block.branches['body'])
        self.assertIs(view.board.items_by_id[other.id].widget(),panel)
        self.assertIn(draft.sections[-1].id,view.board.items_by_id)
        self.assertEqual(len(b.branches['body']),1)

    def test_selected_draft_preview_commit_undo_and_network_loss(self):
        sample = ROOT/'examples'/'TraceLine_Statement_Demo.l4vp'
        with patch.object(QFileDialog,'getOpenFileName',return_value=(str(sample),'')):
            self.w.open_project()
        section = next(s for s in self.w.current_doc.sections if s.kind=='function')
        self.select(section)
        before = deepcopy(self.w.project)
        with patch.object(self.p,'render',wraps=self.p.render) as render:
            self.send('annotate and append',
            [call('set_comment',target_id=section.id,comment='demo check'),
             call('add_block',parent_id=section.id,kind='call',args={'function':'printl','parameters':['"proof"']})], None)
        render.assert_called_once()
        self.assertEqual(self.w.project,before)
        self.assertIn('demo check',self.p.code.toPlainText(),self.p.log.toPlainText())
        self.assertIn('printl("proof")',self.p.code.toPlainText())
        self.assertIsNone(self.p.usage.total)
        self.assertEqual(self.p.usage.requests,2)
        self.assertTrue(self.p.apply_button.isEnabled(),self.p.log.toPlainText())
        self.p.apply_button.click()
        self.assertIn('demo check',self.w.preview.toPlainText())
        self.assertTrue(self.w.dirty)
        self.p.undo_button.click()
        self.assertEqual(self.w.project,before)

    def test_manual_layout_and_followup_survive_apply_and_undo(self):
        section = self.w.current_doc.sections[1]
        self.select(section)
        self.send('note',[call('set_comment',target_id=section.id,comment='annotated')],'done')
        section.x += 270
        section.name = 'Manual'
        self.send('more',[call('set_comment',target_id=section.id,comment='final')],'done')
        section.y += 140
        self.w.current_doc.sections[0].comment='manual'
        self.p.apply_button.click()
        after = self.w.current_doc.sections[1]
        self.assertEqual((after.x,after.y,after.name,after.comment),(section.x,section.y,'Manual','final'))
        self.p.undo_button.click()
        self.assertEqual(self.w.current_doc.sections[1],section)
        self.assertEqual(self.w.current_doc.sections[0].comment,'manual')

    def test_conflict_keeps_both_and_allows_retry(self):
        section = self.w.current_doc.sections[1]
        self.select(section)
        original = section.comment
        self.send('note',[call('set_comment',target_id=section.id,comment='annotated')],'done')
        section.comment='Manual'
        self.p.apply_button.click()
        self.assertEqual(self.w.current_doc.sections[1].comment,'Manual')
        self.assertTrue(self.p.changes)
        section.comment=original
        self.p.apply_button.click()
        self.w.current_doc.sections[1].name='Later'
        self.p.undo_button.click()
        self.assertEqual(self.w.current_doc.sections[1].name,'Later')
        self.assertEqual(self.w.current_doc.sections[1].comment,'annotated')

    def test_canvas_click_selects_exact_nested_statement_and_switch_is_private(self):
        from l4visual.ui.canvas import BlockWidget
        canvas = self.w.canvas
        section = self.w.current_doc.sections[2]
        node = section.blocks[0].branches['body'][0]
        canvas.focus_diagnostic(section.id,node.id)
        QTest.qWait(40)
        proxy = canvas.board.items_by_id[section.id]
        panel = proxy.widget()
        widget = next(b for b in panel.findChildren(BlockWidget) if b.block.id==node.id)
        point = canvas.mapFromScene(proxy.mapToScene(widget.mapTo(panel,QPoint(7,7))))
        QTest.mouseClick(canvas.viewport(),Qt.LeftButton,pos=point)
        self.assertEqual(self.p.target.currentData(),node.id)
        self.p.mode.setCurrentIndex(1)
        self.send('where is this called?', 'inside round_start')
        self.assertNotIn('MyScript] Loaded',json.dumps(self.server.requests[-1]))
        self.assertIn('round_start',json.dumps(self.server.requests[-1]))

    def test_undo_marks_clean_when_returning_to_unsaved_unchanged_starter(self):
        from l4visual.models import ScriptDocument, Section, Block
        self.w.project.documents.append(ScriptDocument('second.nut',[
            Section('init','Init',[Block('var',{'name':'counter','value':1})])]))
        section = self.w.current_doc.sections[1]
        self.select(section)
        self.send('note',[call('set_comment',target_id=section.id,comment='added')],'done')
        self.p.apply_button.click()
        self.assertTrue(self.w.dirty)
        self.w.load_document(self.w.project.documents[1])
        self.p.undo_button.click()
        self.assertFalse(self.w.dirty)

    def test_scope_privacy_catalog_and_chat_only(self):
        config = ai_provider.load_config(self.prefs)
        ai_provider.save_config(self.prefs,{**config,'supports_tools':False})
        self.p.scope.setCurrentIndex(1)
        self.p.mode.setCurrentIndex(1)
        self.send('global secret','private result')
        self.select(self.w.current_doc.sections[2])
        self.p.mode.setCurrentIndex(2)
        self.send('Explain GetPlayerFromUserID','lookup complete')
        self.assertEqual(len(self.server.requests),2,self.p.log.toPlainText())
        last = self.server.requests[-1]
        self.assertNotIn('global secret',json.dumps(last))
        self.assertNotIn('private result',json.dumps(last))
        self.assertNotIn('MyScript] Loaded',json.dumps(last))
        self.assertIn('signature',json.dumps(last))
        self.assertFalse(last.get('tools'))
        self.send('Explain CBaseEntity.GetOrigin and OnGameEvent_player_hurt','details')
        content = json.loads(self.server.requests[-1]['messages'][-1]['content'])
        names = [r['name'] for r in content['snapshot']['local_catalog']]
        self.assertIn('GetOrigin',names)
        self.assertIn('player_hurt',names)
        self.p.mode.setCurrentIndex(0)
        self.send('try to edit')
        self.assertEqual(len(self.server.requests),3)

    def test_settings_probe_unlocks_build_without_project_in_probe(self):
        config = ai_provider.load_config(self.prefs)
        ai_provider.save_config(self.prefs,{**config,'tools_verified':False})
        self.p.scope.setCurrentIndex(1)
        self.server.replies = ['OK',[call('editor_ping')]]
        self.send('private request')
        self.assertFalse(self.server.requests)
        from l4visual.ui.ai_settings import AISettingsDialog
        dialog = AISettingsDialog(self.prefs,self.w)
        dialog.show()
        dialog.test_button.click()
        self.wait(lambda:dialog._probe is None)
        dialog.buttons.button(QDialogButtonBox.Save).click()
        self.assertTrue(ai_provider.load_config(self.prefs)['tools_verified'])
        self.assertNotIn('private request',json.dumps(self.server.requests))
        self.assertNotIn('MyScript',json.dumps(self.server.requests))
        self.send('private request','ok')
        self.assertTrue(self.server.requests[-1]['tools'])

    def test_stop_before_next_round_keeps_validated_draft(self):
        section = self.w.current_doc.sections[1]
        self.select(section)
        gate = Event()
        self.addCleanup(gate.set)
        self.server.replies = [[call('set_comment',target_id=section.id,comment='kept')],gate]
        self.p.input.setPlainText('annotate')
        self.p.send_button.click()
        self.wait(lambda:len(self.server.requests)==2)
        self.p.stop_button.click()
        gate.set()
        QTest.qWait(100)
        self.assertFalse(self.p.busy)
        self.assertNotIn('late response',self.p.log.toPlainText())
        self.assertIn('kept',self.p.code.toPlainText())
        self.assertFalse(section.comment)

    def test_switch_file_during_read_only_request_detaches_history(self):
        from l4visual.models import ScriptDocument, Section
        other = ScriptDocument('second.nut',[Section('init','Another')])
        self.w.project.documents.append(other)
        self.p.mode.setCurrentIndex(1)
        self.p.scope.setCurrentIndex(1)
        gate = Event()
        self.addCleanup(gate.set)
        self.server.replies = [gate]
        self.p.input.setPlainText('earlier instruction')
        self.p.send_button.click()
        self.wait(lambda:len(self.server.requests)==1)
        self.w.load_document(other)
        gate.set()
        self.wait(lambda:not self.p.busy)
        self.send('current script','ok')
        self.assertFalse(any('earlier instruction' in m['content'] for m in self.server.requests[-1]['messages']))
        self.assertNotEqual(self.p.target.findData(other.sections[0].id),-1)

    def test_explicit_expansion_preserves_draft_then_streams_multi_script(self):
        config = ai_provider.load_config(self.prefs)
        ai_provider.save_config(self.prefs,{**config,'stream':True})
        doc = self.w.current_doc
        self.select(doc.sections[1])
        self.send('section only',[call('set_comment',target_id=doc.sections[1].id,comment='preserved')],'ok')
        self.assertEqual(len(self.server.requests),2,self.p.log.toPlainText())
        self.assertTrue(self.p.expand_button.isEnabled())
        self.p.expand_button.click()
        self.assertEqual(self.p.scope.currentIndex(),1)
        def link(request):
            helper = json.loads(request['messages'][-1]['content'])['id']
            return [call('include_script',document_id=doc.id,target_id=helper)]
        self.send('now add a helper',[call('create_script',name='helper/module.nut')],link,'done')
        self.assertEqual(self.p.paths.count(),2,self.p.log.toPlainText())
        self.assertNotIn('section only',json.dumps(self.server.requests[-1]))
        self.assertEqual(len(self.w.project.documents),1)
        self.p.apply_button.click()
        self.assertEqual(len(self.w.project.documents),2,self.p.log.toPlainText())
        self.assertIn('helper/module.nut',self.w.project.documents[0].includes)
        self.assertEqual(self.w.project.documents[0].sections[1].comment,'preserved')
        self.export_copy(self.folder/'multifile')
        self.p.undo_button.click()
        self.assertEqual(len(self.w.project.documents),1)
        self.assertFalse(self.w.project.documents[0].includes)

    def export_copy(self, folder):
        folder.mkdir()
        dismiss = QTimer()
        def accept_export():
            dialog = self.app.activeModalWidget()
            if isinstance(dialog,QMessageBox):
                button = dialog.button(QMessageBox.No) or dialog.button(QMessageBox.Ok)
                button.click()
        dismiss.timeout.connect(accept_export)
        dismiss.start(15)
        try:
            with patch.object(QFileDialog,'getExistingDirectory',return_value=str(folder)):
                self.w.export_all()
        finally:
            dismiss.stop()
        for doc in self.w.project.documents:
            exported = folder/'scripts'/'vscripts'/doc.name
            self.assertEqual(exported.read_text(encoding='utf8'),main_window.SquirrelGenerator().compile_runtime(self.w.project,doc))

    def test_file_menu_all_examples_are_editable_copies(self):
        file_action = self.w.menuBar().actions()[0]
        menu = file_action.menu()
        action = next(a for a in menu.actions() if 'example' in a.text().lower())
        for i in range(4):
            def choose():
                dialog = self.app.activeModalWidget()
                dialog.findChild(QListWidget,'builtinExampleList').setCurrentRow(i)
                dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Open).click()
            QTimer.singleShot(30,choose)
            action.trigger()
            self.assertTrue(self.w.dirty)
            self.assertIsNone(self.w.file_path)
            self.assertTrue(self.w.preview.toPlainText().strip())
            path = self.folder/f'copy{i}.l4vp'
            save_project(path,self.w.project)
            self.assertEqual(load_project(path),self.w.project)
            self.export_copy(self.folder/f'exports{i}')
            self.w.dirty=False
