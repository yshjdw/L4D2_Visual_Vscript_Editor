import os
import unittest
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication, QComboBox
from l4visual.models import Block, Section
from l4visual.expressions import as_embedded
from l4visual.codegen import expression
from l4visual.ui.dialogs import new_statement
from l4visual.ui.canvas import BlockWidget
from l4visual.utility_blocks import UTILITY_BLOCKS, UTILITY_GROUPS, create_utility_args


class ConversionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_conversions(self):
        cases = {
            'tointeger': ('int', 'a + b', '(a + b).tointeger()'),
            'tointeger_base': ('int', '"101"', '("101").tointeger(10)'),
            'tofloat': ('float', '"3.5"', '("3.5").tofloat()'),
            'tochar': ('string', 65, '(65).tochar()'),
            'tostring': ('string', 42, '(42).tostring()'),
            'tobool': ('bool', 'a || b', '(!!(a || b))'),
            'typeof': ('string', 'a + b', '(typeof (a + b))'),
        }
        self.assertEqual(UTILITY_GROUPS['conversion'][0], '数据类型转换')
        self.assertEqual({k for k,v in UTILITY_BLOCKS.items() if v['group']=='conversion'},set(cases))
        for op,(kind,value,code) in cases.items():
            b=new_statement('utility:'+op,Section('function','Test'))
            b.args['value']=value
            self.assertNotEqual(b.args['output'],'typeof')
            self.assertEqual(b.args['return_type'],kind)
            self.assertEqual(expression(as_embedded(b)),code)

    def test_invalid_inputs(self):
        for op,value,params in [('tointeger_base',1,[16]),('tointeger_base','"123"',[1]),
                                ('tochar','"A"',[]),('tofloat','null',[]),('tointeger','"abc"',[])]:
            with self.assertRaises(ValueError):
                expression(as_embedded(Block('utility',dict(create_utility_args(op),value=value,parameters=params))))

    def test_base_selector_in_both_layouts(self):
        for nested in (False,True):
            b=Block('utility',create_utility_args('tointeger_base'))
            b.args['value']='"101"'
            owner=Block('return',dict(value=as_embedded(b))) if nested else b
            w=BlockWidget(None,owner,[owner],lambda:None,lambda:None)
            combo=w.findChild(QComboBox,'integerBase')
            self.assertIsNotNone(combo)
            combo.setCurrentIndex(combo.findData(2))
            self.assertEqual(expression(owner.args['value'] if nested else as_embedded(b)), '("101").tointeger(2)')
            w.close()

    def test_palette_group_and_search(self):
        from l4visual.ui.palette import BlockPalette
        palette = BlockPalette()
        _,toggle,holder,items = next(g for g in palette.utility_groups if g[0]=='conversion')
        palette.filter('数据类型转换')
        self.assertTrue(toggle.isChecked())
        self.assertFalse(holder.isHidden())
        self.assertEqual(len([i for i in items if not i.isHidden()]),7)
        palette.filter('tofloat')
        self.assertEqual([i.operation for i in items if not i.isHidden()],['tofloat'])
        palette.close()

    def test_ai_conversion_and_guard(self):
        from l4visual.ai_tools import ToolSession
        from l4visual.models import Project, ScriptDocument
        fn=Section('function','Demo')
        doc=ScriptDocument('main.nut',[fn])
        tools=ToolSession(Project(documents=[doc]),doc.id)
        self.addCleanup(tools.close)
        args=dict(operation='tointeger_base',value='"FF"',parameters=[16],output='parsed')
        tools.execute('add_block',dict(parent_id=fn.id,kind='utility',args=args))
        self.assertFalse(tools.diagnostics())
        for bad in [dict(parameters=[1]),dict(value=65),dict(value='"ZZ"')]:
            with self.assertRaises(ValueError):
                tools.execute('add_block',dict(parent_id=fn.id,kind='utility',args={**args,**bad,'output':'other'}))
        self.assertEqual(len(tools.draft.documents[0].sections[0].blocks),1)
