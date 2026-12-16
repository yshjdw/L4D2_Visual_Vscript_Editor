from copy import deepcopy
import unittest
from l4visual.models import Project, Section, ScriptDocument, Block, default_project
from l4visual.codegen import SquirrelGenerator


class RuntimeTests(unittest.TestCase):
    def test_independent_stable_projects(self):
        a,b = default_project(), default_project()
        self.assertNotEqual(a.runtime_namespace,b.runtime_namespace)
        self.assertEqual(a.runtime_namespace,Project.from_dict(a.to_dict()).runtime_namespace)
        data = a.to_dict()
        data.pop('runtime_id')
        self.assertEqual(Project.from_dict(data).runtime_namespace,Project.from_dict(data).runtime_namespace)
        doc=a.documents[0]
        doc.sections.append(Section("think","Pulse",args={"auto_attach":True}))
        src=SquirrelGenerator().compile_runtime(a,doc)
        root="::"+a.runtime_namespace+"."
        for name in ("MyScript.Start()", "MyEvents.OnGameEvent_round_start", "Pulse;"):
            self.assertIn(root+name,src)
        self.assertIn(a.runtime_namespace+"_Pulse_thinker",src)
        self.assertIn('printl("[MyScript] Loaded")',src)
        self.assertNotIn('::MyEvents <-',src)

    def test_first_global_assignment_and_table_field(self):
        p=default_project()
        doc=p.documents[0]
        doc.sections[-1].blocks.append(Block('var',dict(name='count',value=0)))
        doc.sections.append(Section('function','Bump',[
            Block('assign',dict(target='count',value=1)),
            Block('return',dict(value={'kind':'table','items':{'count':'count'}}))]))
        src=SquirrelGenerator().compile_runtime(p,doc)
        self.assertIn('::'+p.runtime_namespace+'.count = 1;',src)
        self.assertIn('{count = ::'+p.runtime_namespace+'.count}',src)

    def test_rag_guidance(self):
        from l4visual.local_rag import context_for
        text = context_for("命名空间冲突 按玩家记录挣脱次数")[0]
        for token in ("stable project ID", "Time()", "member", "rawin"):
            self.assertIn(token,text)

    def test_include_scope_and_literals(self):
        a=default_project()
        doc=a.documents[0]
        lib=ScriptDocument("lib.nut",[Section("function","HelpMe",[
            Block("utility",dict(operation="string_contains",value='"MyScript"',parameters=['"abc"'],output='ok')),
            Block("return",dict(value="MyScript"))],args={"params":["MyScript"]})])
        a.documents.append(lib)
        doc.includes.append(lib.name)
        doc.sections[-1].blocks.append(Block('call',dict(function="HelpMe",parameters=['"HelpMe"'])))
        original=deepcopy(a)
        g=SquirrelGenerator()
        root="::"+a.runtime_namespace+"."
        self.assertIn(root+'HelpMe("HelpMe")',g.compile_runtime(a,doc))
        code=g.compile_runtime(a,lib)
        self.assertIn(root+"L4VP_Utils.StringContains",code)
        self.assertIn('function(MyScript)',code)
        self.assertIn('return MyScript;',code)
        self.assertEqual(a,original)
