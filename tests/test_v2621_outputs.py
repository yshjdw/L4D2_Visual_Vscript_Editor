import os
import unittest
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication
from l4visual.ui import dialogs
from l4visual.ui.canvas import BlockWidget, VariableToken
from l4visual.ui.trace_dialog import TraceLineConfigDialog
from l4visual.utility_blocks import UTILITY_BLOCKS
from l4visual.trace_config import current_trace_values
from l4visual.codegen import SquirrelGenerator
from l4visual.expressions import as_embedded
from l4visual.models import Block, Section


class ManualResults(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_statement_outputs(self):
        section = Section('function', 'Demo')
        for payload in ['utility:'+op for op in UTILITY_BLOCKS] + [
                'math:min', 'operator:==', 'rawin', 'summon', 'trace_line', 'trace_line', 'netprop', 'netprop']:
            with self.subTest(payload=payload):
                b = dialogs.new_statement(payload, section)
                name = b.args['output']
                self.assertTrue(name)
                self.assertNotIn(name, [prev.args['output'] for prev in section.blocks])
                section.blocks.append(b)
                self.assertIn('local '+name+' = ', '\n'.join(SquirrelGenerator().emit_block(b, 1, 'function')))
        for payload in ('call', 'array_op', 'boolean:true'):
            self.assertFalse(dialogs.new_statement(payload, section).args.get('output'))
        self.assertNotIn('output', dialogs.new_block_payload('utility:trace_ray').args)

    def test_real_tokens(self):
        for op in ('player_from_event', 'trace_ray', 'trace_hit'):
            section = Section('function', 'Demo')
            b = dialogs.new_statement('utility:'+op, section)
            w = BlockWidget(None, b, [b], lambda: None, lambda: None)
            self.assertEqual([t.text() for t in w.findChildren(VariableToken)], ['● '+b.args['output']])
            w.close()

    def test_masks(self):
        for payload in ('trace_line', 'utility:trace_ray'):
            b = dialogs.new_block_payload(payload)
            d = TraceLineConfigDialog(b)
            d.preset.setCurrentIndex(d.preset.findData('16432'))
            self.assertEqual(d.fields[3].text(), '16432')
            d.flags[1].click()
            self.assertEqual(d.fields[3].text(), '16433')
            d.fields[3].setText('0x80000001')
            self.assertTrue(d.flags[1].isChecked())
            d.flags[1].click()
            self.assertEqual(int(d.fields[3].text()) & 0xffffffff, 0x80000000)
            d.fields[3].setText('-1')
            self.assertEqual(d.preset.currentData(), '-1')
            d.accept()
            self.assertEqual(current_trace_values(b)[3], '-1')

    def test_expression_and_cancel(self):
        b = dialogs.new_block_payload('trace_line')
        old = as_embedded(Block('expr', {'value':'userMask'}))
        b.args['mask'] = old
        d = TraceLineConfigDialog(b)
        self.assertFalse(d.flags[1].isEnabled())
        d.accept()
        self.assertIs(b.args['mask'], old)
        d = TraceLineConfigDialog(b)
        d.preset.setCurrentIndex(d.preset.findData('-1'))
        d.reject()
        self.assertIs(b.args['mask'], old)

    def test_restore_and_name_collisions(self):
        from types import SimpleNamespace
        from PySide6.QtWidgets import QPushButton
        b = dialogs.new_block_payload('utility:player_from_event')
        s = Section('function', 'Demo', [b], args={'params':['player_from_event']})
        w = BlockWidget(SimpleNamespace(model=s,widget=lambda: None), b, [b], lambda: None, lambda: None)
        self.assertNotIn('output', b.args)
        next(btn for btn in w.findChildren(QPushButton) if btn.text().startswith('+ ')).click()
        self.assertEqual(b.args['output'], 'player_from_event_2')
        w.close()

    def test_typed_calls_and_array(self):
        from l4visual.array_ops import new_array_operation
        s = Section('function', 'Demo')
        for b in (Block('call', {'return_type':'int'}), new_array_operation('len')):
            self.assertTrue(dialogs.with_statement_output(b, s).args['output'])
        for b in (Block('call', {'return_type':'void'}), new_array_operation('clear')):
            self.assertFalse(dialogs.with_statement_output(b, s).args.get('output'))

    def test_canvas_drop(self):
        from PySide6.QtCore import Qt, QMimeData, QPointF
        from PySide6.QtGui import QDropEvent
        from l4visual.ui.canvas import Canvas, MIME_BLOCK
        from l4visual.models import ScriptDocument
        s = Section('function', 'Demo')
        view = Canvas(None)
        view.load_document(ScriptDocument('demo.nut', [s]))
        item = view.board.items_by_id[s.id]
        for op in ('player_from_event', 'trace_ray', 'trace_hit'):
            mime = QMimeData()
            mime.setData(MIME_BLOCK, ('utility:'+op).encode())
            pos = view.mapFromScene(item.mapToScene(QPointF(20, 18)))
            event = QDropEvent(QPointF(pos), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
            view.dropEvent(event)
            self.assertTrue(event.isAccepted())
            self.app.processEvents()
            self.assertEqual(len(item.widget().findChildren(VariableToken)), len(s.blocks))
        self.assertEqual([b.args['output'] for b in s.blocks], ['player_from_event', 'trace', 'trace_hit'])
        view.close()
