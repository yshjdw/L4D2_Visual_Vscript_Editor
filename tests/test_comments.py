import os
import sys
import tempfile
import unittest
from pathlib import Path

from l4visual.codegen import SquirrelGenerator
from l4visual.expressions import as_embedded
from l4visual.models import Block, Project, ScriptDocument, Section, clone_block
from l4visual.storage import load_project, save_project
from l4visual.variable_types import reconcile_variable_cache


def compile_sections(*sections):
    document = ScriptDocument('sample.nut', list(sections))
    generator = SquirrelGenerator()
    code = generator.compile(Project(documents=[document]), document)
    if generator.errors:
        raise AssertionError(generator.errors)
    return code


class Comments(unittest.TestCase):
    def test_single_block_preview_includes_its_comment(self):
        block = Block('return', {'value': 12}, comment='Return the result')
        self.assertEqual(SquirrelGenerator().emit_block(block),
                         ['    // Return the result', '    return 12;'])

    def test_old_project_and_annotated_copies_round_trip(self):
        section = Section.from_dict({'kind': 'init', 'name': 'Init', 'blocks': [
            {'kind': 'if', 'branches': {'body': [{'kind': 'call'}]}},
        ]})
        block = section.blocks[0]
        self.assertEqual(section.comment, '')
        self.assertEqual(block.comment, '')
        section.comment = '初始化'
        block.comment = '条件'
        block.branches['body'][0].comment = '第一行\n第二行'
        section.blocks.append(clone_block(block))
        project = Project(documents=[ScriptDocument('sample.nut', [section])])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'demo.l4vp'
            save_project(path, project)
            copy = load_project(path).documents[0].sections[0]
        self.assertEqual(copy.comment, '初始化')
        self.assertNotEqual(copy.blocks[0].id, copy.blocks[1].id)
        for b in copy.blocks:
            self.assertEqual(b.comment, '条件')
            self.assertEqual(b.branches['body'][0].comment, '第一行\n第二行')

    def test_comments_never_execute_or_activate_utility_helpers(self):
        action = Block('call', {'function': 'printl', 'parameters': ['1']})
        action.comment = 'First\r\nprintl(2);\r*/\x00\u2028::L4VP_Utils.Missing('
        event = Block('event', {'event': 'round_start'}, {'body': [action]})
        event.comment = 'Callback'
        section = Section('events', 'Events', [event])
        section.comment = 'See ::L4VP_Utils.Valid('
        code = compile_sections(section)
        self.assertIn('// See ::L4VP_Utils.Valid(\n::Events <- {};', code)
        self.assertNotIn('::L4VP_Utils <-', code)
        self.assertIn('// Callback\n::Events.OnGameEvent_round_start', code)
        self.assertNotIn('\x00', code)
        self.assertIn('    // First\n    // printl(2);\n    // */', code)
        self.assertIn('    // ::L4VP_Utils.Missing(\n    printl(1);', code)

    def test_special_declarations_and_embedded_expression_comments_appear_once(self):
        nested = Block('call', {'function': 'GetValue'})
        nested.comment = 'calculate'
        member = Block('var', {'name': 'value', 'value': as_embedded(nested)})
        reconcile_variable_cache(member)
        member.comment = 'field'
        ns = Section('namespace', 'State', [member])
        ns.comment = 'namespace'
        table = Block('var', {'name': 'config', 'value': '{}'})
        table.comment = 'options'
        init = Section('init', 'Init', [table])
        init.comment = 'initialize'
        elem = Block('var', {'name': 'enabled', 'value': True})
        elem.comment = 'toggle'
        data = Section('data', 'config', [elem], {'container': 'Table', 'source_id': table.id})
        data.comment = 'values'
        code = compile_sections(ns, init, data)
        for note in ['namespace', 'field', 'calculate', 'initialize', 'options', 'values', 'toggle']:
            self.assertEqual(code.count('// ' + note + '\n'), 1, code)
        self.assertLess(code.index('// calculate'), code.index('::State.value'))
        self.assertLess(code.index('// values'), code.index('::config <-'))


class CanvasComments(unittest.TestCase):
    def test_legacy_empty_else_is_hidden_until_requested(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication, QFrame
        from l4visual.ui.canvas import SectionItem, BlockWidget
        app = QApplication.instance() or QApplication([])
        block = Block('if',{'condition':'true'},{'body':[],'else':[]})
        item = SectionItem(Section('function','Demo',[block]),None)
        def visible():
            return [w._branch_target[1] for w in item.widget().findChildren(QFrame,'branch_drop_zone')]
        self.assertEqual(visible(),['body'])
        item.widget().findChild(BlockWidget)._add_if_branch()
        app.processEvents()
        self.assertEqual(visible(),['body','else'])
        self.assertEqual(list(block.branches),['body','else'])

    def test_nested_method_fits_after_wrapped_comment(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication, QLabel
        from PySide6.QtGui import QFontDatabase
        from PySide6.QtTest import QTest
        from l4visual.ui.canvas import Canvas, BlockWidget
        app = QApplication.instance() or QApplication([])
        for name in ('segoeui.ttf','msyh.ttc'):
            QFontDatabase.addApplicationFont(os.path.join(os.getenv('WINDIR',''),'Fonts',name))
        method = Block('method', {'method':'TakeDamage','target':'victim','parameters':['1','2','attacker'],
            'parameter_specs':[{'name':n,'type':'any'} for n in ('damage','damageType','attacker')],'return_type':'void'},
            comment='Verify victim and parameters before the call. ' * 7)
        body = [method,Block('call',{'function':'printl','parameters':['null']})]
        for _ in range(4):
            body = [Block('if',{'condition':'true'},{'body':body})]
        canvas = Canvas(None)
        self.addCleanup(canvas.close)
        canvas.setStyleSheet('QWidget {font-family:Segoe UI; font-size:11pt;}')
        canvas.show()
        section = Section('function','Demo',body)
        canvas.load_document(ScriptDocument('demo.nut',[section]))
        QTest.qWait(200)
        panel = canvas.board.items_by_id[section.id].widget()
        widget = next(w for w in panel.findChildren(BlockWidget) if w.block is method)
        note = widget.findChild(QLabel,'visualComment')
        self.assertGreaterEqual(note.height(),note.heightForWidth(note.width()))
        self.assertLess(widget._fields_host.geometry().bottom(),widget.height())
        parent = widget
        while parent is not panel:
            self.assertLess(parent.geometry().bottom(),parent.parentWidget().height())
            parent = parent.parentWidget()

    def test_switching_draft_before_layout_does_not_call_deleted_section(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication
        from l4visual.ui.canvas import Canvas
        app = QApplication.instance() or QApplication([])
        canvas = Canvas(None)
        errors = []
        old_hook = sys.excepthook
        try:
            sys.excepthook = lambda kind, value, trace: errors.append(str(value))
            section = Section('init', 'Init', [Block('return')], comment='First draft')
            canvas.load_document(ScriptDocument('demo.nut', [section]))
            canvas.load_document(None)
            app.processEvents()
        finally:
            sys.excepthook = old_hook
            canvas.close()
        self.assertEqual(errors, [])

    def test_edit_and_remove_plain_text_comments(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import Qt, QTimer
        from PySide6.QtWidgets import QApplication, QLabel, QInputDialog
        from l4visual.ui.canvas import SectionItem
        app = QApplication.instance() or QApplication([])
        section = Section('init', 'Init', [Block('return')])
        item = SectionItem(section, None)
        changed = []
        item.changed.connect(lambda: changed.append(True))
        for target in (section, section.blocks[0]):
            def enter_text(text):
                dialog = app.activeModalWidget()
                if isinstance(dialog, QInputDialog):
                    dialog.setTextValue(text)
                    dialog.accept()

            QTimer.singleShot(0, lambda: enter_text('<b>Note</b>\nnext line'))
            item.edit_comment(target)
            app.processEvents()
            notes = item.widget().findChildren(QLabel, 'visualComment')
            self.assertEqual(len(notes), 1)
            self.assertEqual(notes[0].textFormat(), Qt.PlainText)
            self.assertIn('<b>Note</b>\nnext line', notes[0].text())
            QTimer.singleShot(0, lambda: enter_text(''))
            item.edit_comment(target)
            app.processEvents()
            self.assertFalse(item.widget().findChildren(QLabel, 'visualComment'))
        self.assertEqual(len(changed), 4)
