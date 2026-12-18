import unittest
from collections import Counter
from l4visual.models import Project, ScriptDocument, Section
from l4visual.ai_tools import ToolSession
from l4visual.codegen import SquirrelGenerator
from l4visual.local_rag import context_for
from tools.audit_catalog_calls import probe, probe_aux


class CatalogAccessTests(unittest.TestCase):
    def setUp(self):
        self.fn = Section("function", "Work", args={"params":["obj","kv"]})
        self.doc = ScriptDocument("sample.nut",[Section("function","OnExample"),self.fn])
        self.session = ToolSession(Project(documents=[self.doc]),self.doc.id)
        self.addCleanup(self.session.close)

    def add(self, kind, **args):
        return self.session.execute("add_block",dict(parent_id=self.fn.id,kind=kind,args=args))

    def test_member_table_and_scope(self):
        self.add("var",name="marks",container_type="Table",value={"kind":"table","items":{}})
        slot=dict(kind="index",base="marks",index="obj")
        self.add("member",target=slot,value=1)
        self.add("var",name="count",value=slot)
        self.add("member",target=slot,assignment="+=",value=1)
        self.add("method",target="obj",owner="CBaseEntity",method="GetScriptScope",output="sc")
        self.add("member",target=dict(kind="index",base="sc",index='"mash_count"'),value="count")
        src=SquirrelGenerator().compile(self.session.draft,self.session.draft.documents[0])
        for line in ['marks[obj] <- 1;', 'local count = marks[obj];','marks[obj] += 1;', 'sc["mash_count"] <- count;']:
            self.assertIn(line,src)
        self.assertFalse(self.session.diagnostics())
        self.assertIn('member',context_for('按玩家记录挣脱次数')[0])
        for base,key in [('count','obj'),('missing','obj'),('marks','obj]; evil()'),('marks',None)]:
            with self.assertRaises(ValueError):
                self.add("member",target=dict(kind="index",base=base,index=key),value=1)
        with self.assertRaises(ValueError):
            self.add("raw",source="marks[obj] <- 1;")

    def test_member_persistent_counter(self):
        run=self.session.execute
        ns=run("create_section",dict(document_id=self.doc.id,kind="namespace",name="Mash",args={}))
        marks=run("add_block",dict(parent_id=ns["id"],kind="var",args=dict(name="marks",container_type="Table",value={"kind":"table","items":{}})))
        slot=dict(kind="index",base=marks["path"],index="obj")
        self.add("rawin",target=marks["path"],key="obj",output="seen")
        branch=self.add("if",condition="seen")
        for side,op in [("body","+="),("else","<-")]:
            run("add_block",dict(parent_id=branch["id"],branch=side,kind="member",args=dict(target=slot,assignment=op,value=1)))
        self.add("var",name="scope",container_type="ScriptScope",value="obj")
        self.add("member",target=dict(kind="index",base="scope",index={"kind":"literal","value":"attempts"}),value=slot)
        src=SquirrelGenerator().compile(self.session.draft,self.session.draft.documents[0])
        for line in ['Mash.marks.rawin(obj)', 'Mash.marks[obj] += 1;', 'Mash.marks[obj] <- 1;', 'scope["attempts"] <- Mash.marks[obj];']:
            self.assertIn(line,src)
        self.assertFalse(self.session.diagnostics())

    def test_create_ems_config(self):
        for query in ("创建配置文件","首次运行自动生成默认配置","新建文件夹","自动创建 mod/config.txt","create a config file"):
            text=context_for(query)[0]
            self.assertIn("StringToFile",text,query)
            self.assertIn("missing folders",text,query)
            row=self.session.execute("search_catalog",dict(query=query,category="api"))["results"][0]
            self.assertEqual(row["name"],"StringToFile")
            self.assertIn("missing folders",row["ai_access"]["hint"])
        self.assertIn("FileToString",context_for("读取配置文件")[0])
        self.add("call",function="FileToString",parameters=['"mod/settings/config.txt"'],output="cfg")
        branch=self.add("if",condition="cfg == null")
        self.session.execute("add_block",dict(parent_id=branch["id"],kind="call",
            args=dict(function="StringToFile",parameters=['"mod/settings/config.txt"','"debug=0"'])))
        self.assertFalse(self.session.diagnostics())
        src=SquirrelGenerator().compile_runtime(self.session.draft,self.session.draft.documents[0])
        self.assertIn('StringToFile("mod/settings/config.txt", "debug=0");',src)
        self.assertIn('cfg == null',src)

    def test_all_wrapper_routes_and_retrieval(self):
        from l4visual.utility_blocks import UTILITY_BLOCKS
        def lookup(name, category):
            return self.session.execute("search_catalog",dict(query=name,category=category,limit=1))
        for op,info in UTILITY_BLOCKS.items():
            with self.subTest(op=op):
                for category in ("api","netprop","event","utility","all"):
                    response=lookup(op,category)
                    row=response["results"][0]
                    if op == "tostring" and category == "api":
                        self.assertEqual((row["kind"],row["owner"]), ("api","Vector"))
                        continue
                    self.assertEqual((row["name"],row["kind"],row["evidence"]),(op,"utility","editor_wrapper"))
                    self.assertEqual("fallback" in response,category not in ("utility","all"))
                    self.assertEqual(row["ai_access"]["operation"],op)
                    self.assertTrue(row["value"])
                    self.assertEqual([p["name"] for p in row["parameters"]],[p["name"] for p in info["params"]])
                self.assertEqual(lookup("utility."+op,"api")["results"][0]["name"],op)
                for label in ("zh","en","professional"):
                    self.assertEqual(lookup(info[label],"utility")["results"][0]["name"],op)
                    self.assertIn("operation="+op+" ",context_for(info[label])[0])
                text=context_for(op)[0]
                self.assertIn("operation="+op+" ",text)
                self.assertIn("parameters=[",text)
        self.assertIn("Table",lookup("ClaimWindow","api")["results"][0]["ai_access"]["hint"])
        self.assertEqual(lookup("GetPlayerName","api")["results"][0]["kind"],"api")
        self.assertFalse(lookup("no_such_wrapper","api")["results"])
        self.assertIn("operation=claim_window",context_for("按玩家设置冷却")[0])

    def test_catalog_matches_admission(self):
        from l4visual.ai_capabilities import access
        rows=list(probe())
        self.assertEqual(len(rows),632)
        for row in rows:
            owner,name=row["api"].split(".",1)
            self.assertIn(row["api"],context_for(row["api"])[0],row["api"])
            blocked=access(owner,name)["status"] in ("restricted","structured")
            self.assertEqual(row["status"],"rejected" if blocked else "ok",row)
        self.assertEqual(Counter((r["kind"],r["status"]) for r in probe_aux()),
                         {("netprop","ok"):1682,("netprop_set","ok"):1682,("event","ok"):302,("utility","ok"):45})

    def test_defaults_variadic_receivers_and_helpers(self):
        self.add("call",function="UniqueString",parameters=[])
        self.add("call",function="format",parameters=['"%s %d"','"abc"',1],output="message")
        self.add("method",method="GetClientConvarValue",target="Convars",owner="Convars",parameters=['"name"',1])
        self.add("method",method="HasOutput",target="EntityOutputs",owner="EntityOutputs",parameters=["obj",'"OnTrigger"'])
        self.add("method",method="Length",owner="Vector2D",target="obj")
        self.add("call",function="ScriptedMode_AddUpdate",parameters=["OnExample"])
        self.add("call",function="SpawnEntityFromTable",parameters=['"info_target"',{"kind":"table","items":{"targetname":'"marker"'}}])
        self.add("call",function="EntFire",parameters=['"door"','"Open"'])
        self.add("utility",operation="player_name",value="obj")
        self.assertEqual(self.session.diagnostics(),[])
        src=SquirrelGenerator().compile(self.session.draft,self.session.draft.documents[0])
        self.assertIn('EntFire("door", "Open")',src)
        self.assertIn('ScriptedMode_AddUpdate(OnExample)',src)
        self.assertIn('format("%s %d", "abc", 1)',src)

    def test_restrictions_and_rag(self):
        for symbol,params in [("EntFire",['"door"','"RunScriptCode"']),("EntFire",['"door"',"obj"]),
                              ("SendToConsole",['"hello"']),("StringToFile",['"../x.txt"','"x"']),
                              ("ScriptedMode_AddUpdate",['"notAFunction"']),("compilestring",['"x"']),
                              ("DoIncludeScript",['"file"',None]),("format",[])]:
            with self.subTest(symbol=symbol),self.assertRaises(ValueError):
                self.add("call",function=symbol,parameters=params)
        for name,status in [("HasOutput","direct"),("IncludeScript","structured"),
                            ("EntFire","guarded"),("SendToConsole","restricted")]:
            row=self.session.execute("search_catalog",dict(query=name,category="api"))["results"][0]
            self.assertEqual(row["ai_access"]["status"],status)
            self.assertIn(status,context_for(name)[0])
