"""Test the same structured operations used by the sidebar, without a model."""
import json
import unittest

from l4visual.ai_tools import ToolSession
from l4visual.codegen import SquirrelGenerator
from l4visual.models import Block, Project, ScriptDocument, Section


def call(message):
    return Block("call", {"function": "printl", "parameters": [json.dumps(message)]})


class ToolTests(unittest.TestCase):
    def test_move_stack_and_delete_batch(self):
        h = self.hat.id
        first = self.hat.branches["body"][0].id
        stack = self.add(h, "if", condition=True)
        child = self.add(stack, "return", value=True)
        self.tools.execute("set_comment", dict(target_id=child, comment="keep"))
        tail = self.add(h, "return", value=False)
        self.tools.execute("move_blocks", dict(block_ids=[stack,tail], parent_id=h, index=0))
        body = self.tools.execute("read_context",dict(target_id=h))["branches"]["body"]
        self.assertEqual([b["id"] for b in body], [stack,tail,first])
        self.assertEqual(body[0]["branches"]["body"][0]["comment"],"keep")
        self.tools.execute("move_blocks", dict(block_ids=[first],parent_id=stack,branch="else"))
        self.assertIn("else",self.code())
        self.assertFalse(self.tools.diagnostics())
        self.tools.execute("delete_blocks",dict(block_ids=[stack,tail]))
        self.assertNotIn("selected",self.code())
        self.assertFalse(self.tools.diagnostics())
        self.assertEqual(len(self.hat.branches["body"]),1)

    def test_stack_failures_are_atomic(self):
        h = self.hat.id
        stack = self.add(h,"if",condition=True)
        child = self.add(stack,"if",condition=True)
        for ids in ([],[stack,child],[stack,stack],[stack,"missing"],[1],stack):
            self.reject("delete_blocks",block_ids=ids)
        for target in (stack,child,self.events.id):
            self.reject("move_blocks",block_ids=[stack],parent_id=target)
        self.reject("move_blocks",block_ids=[stack],parent_id=h,index=99)
        self.reject("move_blocks",block_ids=[stack],parent_id=h,branch="else")
        self.tools=self.session(selection_id=h)
        self.reject("delete_blocks",block_ids=[h,self.other.blocks[0].id])
        self.reject("move_blocks",block_ids=[h],parent_id=self.other.id)
        self.tools.execute("delete_blocks",dict(block_ids=[h]))
        self.assertEqual(self.tools.context()["deleted_block_id"],h)
        self.assertNotIn("delete_blocks",str(self.tools.tools()))
        self.assertFalse(self.tools.diagnostics())
        self.tools=self.session(read_only=True)
        self.reject("delete_blocks",block_ids=[h])

    def test_stack_move_invalidates_scoped_bindings(self):
        h = self.hat.id
        var = self.add(h,"var",name="points",value=10)
        consumer = self.add(h,"call",function="printl",parameters=["points"])
        self.tools.execute("move_blocks",dict(block_ids=[var],parent_id=h))
        self.assertTrue(self.tools.diagnostics())
        self.tools.execute("move_blocks",dict(block_ids=[consumer],parent_id=h))
        self.assertFalse(self.tools.diagnostics())
        self.tools.execute("delete_blocks",dict(block_ids=[var]))
        self.assertTrue(self.tools.diagnostics())

    def test_stack_linked_data(self):
        table=Block("var",dict(name="counts",container_type="Table",value="{}"))
        self.other.blocks.append(table)
        data=Section("data","counts",args=dict(source_id=table.id,container="Table"))
        self.doc.sections.append(data)
        self.tools=self.session(selection_id=self.other.id)
        self.reject("delete_blocks",block_ids=[table.id])
        self.tools.expand_scope()
        self.tools.execute("delete_blocks",dict(block_ids=[table.id]))
        self.assertNotIn(data,self.tools.draft.documents[0].sections)

    def test_delete_section_scoped_and_rollback(self):
        sid = self.events.id
        for opts in [dict(read_only=True),dict(selection_id=self.hat.id)]:
            with self.assertRaises(ValueError):
                self.session(**opts).execute("delete_section",dict(section_id=sid))
        self.reject("delete_section",section_id=self.other.id)
        self.tools = self.session(selection_id=sid)
        self.reject("delete_section",section_id=self.lib.sections[0].id)
        self.add(self.hat.id,"return",value=True)
        self.tools.execute("delete_section",dict(section_id=sid))
        self.assertNotIn("selected", self.code())
        self.assertNotIn("PRIVATE_MARKER",str(self.tools.context()))
        self.assertFalse(self.tools.execute("check_draft",{})["blocking"])
        self.assertEqual(len(self.doc.sections),2)

    def test_delete_section_blocks_broken_calls(self):
        fn=Section("function","Old")
        self.doc.sections.append(fn)
        self.other.blocks.append(Block("call",dict(function="Old",parameters=[])))
        session=self.session()
        session.execute("delete_section",dict(section_id=fn.id))
        self.assertTrue(session.diagnostics())
        selected=self.session(selection_id=fn.id)
        selected.execute("delete_section",dict(section_id=fn.id))
        self.assertTrue(selected.diagnostics())
        selected.expand_scope()
        self.assertIsNone(selected.selection_id)

    def test_delete_section_attached_data_requires_project_scope(self):
        table=Block("var",dict(name="counts",container_type="Table",value="{}"))
        fn=Section("function","Old",[table])
        data=Section("data","counts",args=dict(source_id=table.id,container="Table"))
        self.doc.sections.extend([fn,data])
        self.tools=self.session(selection_id=fn.id)
        self.reject("delete_section",section_id=fn.id)
        self.tools.expand_scope()
        self.reject("delete_section",section_id=data.id)
        result=self.tools.execute("delete_section",dict(section_id=fn.id))
        self.assertEqual(result["sections"],2)
        self.assertNotIn(data,self.tools.draft.documents[0].sections)

    def test_catalog_runtime_notes_reach_ai_and_canvas(self):
        from l4visual.api_docs import event_tooltip, method_tooltip
        from l4visual.official_docs import event_field_help
        from l4visual.event_metadata import event_tip
        for name, token in [('entity_shoved','GetPlayerFromUserID(env.attacker)'),
                            ('player_hurt','weapon_melee'), ('pills_used','subject'),
                            ('Stagger','Stagger'), ('TakeDamage','player_hurt')]:
            row = self.tools.execute('search_catalog',{'query':name})['results'][0]
            self.assertIn(token,row['editor_note'])
            if row['kind']=='event':
                self.assertIn(token,event_tooltip(row))
                self.assertIn(token,event_tip(name))
            else:
                self.assertIn(token,method_tooltip(row))
        for lang in ('zh','en'):
            self.assertIn('GetPlayerFromUserID(env.attacker)',event_field_help('entity_shoved','attacker',lang))
        self.assertIn('weapon_melee',json.dumps(self.tools.context()))
        added = self.tools.execute('add_block',{'parent_id':self.events.id,'kind':'event','args':{'event':'entity_shoved'}})
        self.assertIn('EntIndexToHScript(env.entityid)',added['editor_note'])

    def test_visual_conditions_bind_and_nest(self):
        flag = Block("var", {"name":"bonus_guard", "value":False})
        self.doc.sections.append(Section("namespace", "MyScript", [flag]))
        self.tools = self.session()
        victim = self.add(self.hat.id, "var", name="victim", value=None)
        attacker = self.add(self.hat.id, "var", name="attacker", value=None)
        bid = self.add(self.hat.id, "if", condition="MyScript.bonus_guard")
        def condition():
            return self.tools._find(bid)[2].args["condition"]
        self.assertEqual(condition()["symbol_id"], flag.id)
        self.tools.execute("update_block", {"block_id":bid,"args":{"condition":"victim == null || attacker == null"}})
        root = condition()["block"]["args"]
        self.assertEqual(root["operator"], "||")
        for side, source in (("left",victim),("right",attacker)):
            cmp = root[side]["block"]["args"]
            self.assertEqual(cmp["operator"], "==")
            self.assertEqual(cmp["left"]["symbol_id"], source)
        self.assertIn("((victim == null) || (attacker == null))", self.code())
        from l4visual.symbols import rename_references
        doc = self.tools.draft.documents[0]
        self.tools._find(victim)[2].args["name"] = "renamed"
        rename_references(doc, victim, "renamed")
        self.assertIn("((renamed == null) || (attacker == null))", self.code())
        self.assertEqual(self.tools.diagnostics(), [])

    def test_namespace_guard_write_and_grouped_logic(self):
        run = self.tools.execute
        ns = run("create_section", {"document_id":self.doc.id,"kind":"namespace","name":"MyScript"})["id"]
        flag = self.add(ns, "var", name="bonus_guard", value=False, scope="namespace")
        write = self.add(self.hat.id, "assign", target="MyScript.bonus_guard", value=True)
        self.assertEqual(self.tools._find(write)[2].args["target"]["symbol_id"], flag)
        bid = self.add(self.hat.id, "if", condition="!(MyScript.bonus_guard || (params.userid == 0))")
        self.assertEqual(self.tools._find(bid)[2].args["condition"]["block"]["args"]["operator"], "!")
        self.assertIn("::MyScript.bonus_guard <- false;", self.code())
        self.assertIn("MyScript.bonus_guard = true;", self.code())
        self.assertEqual(self.tools.diagnostics(), [])
        for bad in ("(true", "true)", "true || evil()", "MyScript.missing", "true || (false = true)"):
            self.reject("add_block", parent_id=self.hat.id, kind="if", args={"condition":bad})

    def test_structured_logic_uses_real_variable_tokens(self):
        ref = self.add(self.hat.id, "var", name="n", value=0)
        bid = self.add(self.hat.id, "if", condition={"kind":"binary","left":"n","op":"==","right":0})
        node = self.tools._find(bid)[2].args["condition"]["block"]
        self.assertEqual(node["args"]["left"]["symbol_id"], ref)
        self.assertEqual(node["kind"], "operator")
        self.reject("add_block", parent_id=self.hat.id, kind="var", args={"name":"x","scope":"namespace"})

    def test_early_null_return_and_reassignment(self):
        self.add(self.hat.id, "call", function="EntIndexToHScript", parameters=[1], output="target")
        guard = self.add(self.hat.id, "if", condition="target == null")
        def use(parent):
            return self.add(parent, "method", target="target", method="IsValid", output="")
        unsafe = use(self.hat.id)
        self.assertIn(unsafe, str(self.tools.warnings()))
        self.add(guard, "return")
        nested = use(self.add(self.hat.id, "if", condition=True))
        self.assertNotIn(unsafe, str(self.tools.warnings()))
        self.assertNotIn(nested, str(self.tools.warnings()))
        self.add(self.hat.id, "assign", target="target", value=None)
        reassigned = use(self.hat.id)
        self.assertIn(reassigned, str(self.tools.warnings()))

    def test_string_contains_and_entity_window(self):
        self.add(self.hat.id, "utility", operation="string_contains", value='"melee"', parameters=['"mel"'], output="matched")
        self.add(self.hat.id, "var", name="marks", value={"kind":"table","items":{}}, container_type="Table")
        self.add(self.hat.id, "utility", operation="claim_window", value="marks", parameters=[1, 2, 0.2], output="ok")
        self.assertIn("StringContains", self.code())
        self.assertIn("ClaimWindow", self.code())
        self.assertEqual(self.tools.diagnostics(), [])
        self.reject("add_block", parent_id=self.hat.id, kind="utility", args={"operation":"claim_window","value":"params","parameters":[1,2,0.2]})

    def test_first_build_supplies_relevant_contracts_without_catalog_roundtrip(self):
        from l4visual.ai_session import Conversation, initial_request
        def prompt(question, mode="build"):
            cfg = {"supports_tools":True, "tools_verified":True, "templates":{mode:""}}
            messages,_ = initial_request(self.tools, mode, question, Conversation(), cfg)
            return messages[0]["content"]
        text = prompt("肾上腺素近战伤害加成，对普感也生效，推开牛")
        for term in ("entity_shoved", "infected_hurt", "player_hurt", "dmg_health",
                     "claim_window", "container_type", "string_contains", "entity_valid"):
            self.assertIn(term, text)
        self.assertNotIn("infected_hurt", prompt("新建空函数"))
        self.assertNotIn("claim_window", prompt("讲解近战", "logic"))
        self.assertIn("subject", prompt("pills_used"))
        self.assertNotIn("untrusted-marker", prompt("player_hurt untrusted-marker"))

    def test_review_detects_shared_window_and_debug_spam(self):
        ns = self.tools.execute("create_section", {"document_id":self.doc.id,"kind":"namespace","name":"State"})["id"]
        self.add(ns,"var",name="untilTime",value=0)
        self.add(self.hat.id,"call",function="Time",output="now",parameters=[])
        guard = self.add(self.hat.id,"if",condition="now < State.untilTime")
        self.add(guard,"return")
        self.add(self.hat.id,"assign",target="State.untilTime",value="now + 0.2")
        self.add(self.hat.id,"var",name="target",value=None)
        hit = self.add(self.hat.id,"method",target="target",method="TakeDamage",parameters=[1,0,None])
        log = self.add(self.hat.id,"call",function="printl",parameters=['"debug"'])
        warnings = str(self.tools.execute("check_draft",{})["issues"])
        self.assertIn(hit, warnings)
        self.assertIn("claim_window",warnings)
        self.assertIn(log,warnings)
        self.assertIn("debug",warnings)
        self.assertEqual(self.tools.diagnostics(), [])

    def test_debug_output_in_hurt_helper_is_checked_only_in_scope(self):
        fn = self.tools.execute("create_section", {"document_id":self.doc.id,"kind":"function","name":"Bonus"})["id"]
        self.add(self.hat.id,"call",function="Bonus",parameters=[])
        bare = self.add(fn,"call",function="printl",parameters=['"spam"'])
        gate = self.add(fn,"if",condition=False)
        quiet = self.add(gate,"call",function="printl",parameters=['"quiet"'])
        warnings = str(self.tools.warnings())
        self.assertIn(bare, warnings)
        self.assertNotIn(quiet,warnings)

    def test_review_distinguishes_explicit_id_mode_from_null_fallback(self):
        event = self.add(self.events.id,"event",event="entity_shoved")
        self.add(event,"call",function="GetPlayerFromUserID",parameters=["env.attacker"],output="shover")
        guard = self.add(event,"if",condition="shover == null")
        alt = self.add(guard,"call",function="EntIndexToHScript",parameters=["env.attacker"],output="fallback")
        self.assertIn(alt, str(self.tools.warnings()))
        self.tools.execute("update_block",{"block_id":guard,"args":{"condition":False}})
        self.assertNotIn(alt, str(self.tools.warnings()))

    def test_config_helpers_execute_decimal_fallbacks(self):
        import os, subprocess, tempfile
        from pathlib import Path
        from l4visual.utility_helpers import insert_named_helpers
        sq = os.getenv("L4V_SQUIRREL")
        if not sq:
            self.skipTest("Requires Squirrel CLI")
        source = insert_named_helpers("""
local data = ::L4VP_Utils.ParseConfig("debug=1\\r\\nrate=0.2 # note\\ntries=4.2\\nbad=5x\\nrate=0.5\\n// comment");
assert(::L4VP_Utils.ConfigNumber(data,"debug",false)==true);
assert(::L4VP_Utils.ConfigNumber(data,"rate",0.1)==0.5);
assert(::L4VP_Utils.ConfigNumber(data,"tries",8)==8);
assert(::L4VP_Utils.ConfigNumber(data,"bad",7)==7);
assert(::L4VP_Utils.ConfigNumber(::L4VP_Utils.ParseConfig(null),"rate",3)==3);
print("CONFIG_OK");
""")
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp)/"test.nut"
            script.write_text(source, encoding="utf8")
            run = subprocess.run([sq,str(script)],capture_output=True,text=True,timeout=5)
            self.assertEqual(run.stdout,"CONFIG_OK",run.stderr)

    def test_ems_read_and_config_numbers(self):
        self.add(self.hat.id, "call", function="FileToString",parameters=[{"kind":"literal","value":"l4d2_mash/config.txt"}],output="cfgText")
        self.add(self.hat.id, "utility",operation="parse_config",value="cfgText",output="cfg")
        self.add(self.hat.id, "utility",operation="config_number",value="cfg",parameters=['"max_attempts"',8],output="attempts")
        self.assertIn('FileToString("l4d2_mash/config.txt")', self.code())
        self.assertIn('::L4VP_Utils.ConfigNumber(cfg, "max_attempts", 8)',self.code())
        self.assertEqual(self.tools.diagnostics(),[])
        for bad in ("../a.txt","d:/x.txt","/x.txt","a/../x.txt","a\\x.txt","a.nut","a/./x.txt","bad\\n.txt","ems/foo.txt"):
            self.reject("add_block",parent_id=self.hat.id,kind="call",args={"function":"FileToString","parameters":[{"kind":"literal","value":bad}]})
        for fn, params in [("FileToString",["cfgText"]), ("StringToFile",['"config.txt"','"abc"']), ("DoIncludeScript",[])]:
            self.reject("add_block",parent_id=self.hat.id,kind="call",args={"function":fn,"parameters":params})
        self.reject("add_block",parent_id=self.hat.id,kind="raw",gap="test",args={"source":'FileToString("config.txt");'})

    def setUp(self):
        self.hat = Block("event", {"event": "player_hurt", "env": "params"},
                         {"body": [call("selected")]})
        self.events = Section("events", "RoundEvents", [self.hat])
        self.other = Section("init", "Other", [call("PRIVATE_MARKER")])
        self.doc = ScriptDocument("director_base_addon.nut", [self.events, self.other])
        self.lib = ScriptDocument("private.nut", [Section("function", "Private", [call("SECRET")])])
        self.original = Project(documents=[self.doc, self.lib])
        self.tools = self.session()

    def session(self, **options):
        session = ToolSession(self.original, self.doc.id, **options)
        self.addCleanup(session.close)
        return session

    def add(self, parent, kind, **args):
        return self.tools.execute("add_block", {"parent_id": parent, "kind": kind, "args": args})["id"]

    def code(self):
        return SquirrelGenerator().compile(self.tools.draft, self.tools.draft.documents[0])

    def reject(self, tool, **request):
        before = json.dumps(self.tools.draft.to_dict())
        with self.assertRaises(ValueError):
            self.tools.execute(tool, request)
        self.assertEqual(before, json.dumps(self.tools.draft.to_dict()))

    def test_scoped_isolation_all_profiles_and_tool_permissions(self):
        self.lib.includes.append("missing_secret.nut")
        self.original.library["functions"] = [{"name": "secret_api"}]
        for profile in "ABC":
            self.tools = self.session(selection_id=self.hat.id, profile=profile)
            self.add(self.hat.id, "call", function="printl", parameters=["params.userid"])
            for result in (self.tools.context(), self.tools.execute("read_context", {}),
                           self.tools.execute("check_draft", {}), self.tools.diagnostics()):
                self.assertNotRegex(json.dumps(result), "PRIVATE_MARKER|SECRET|private.nut|secret_api|missing_secret")
            self.reject("create_script", name="new.nut")
            self.reject("set_comment", target_id=self.other.id, comment="leak")
            self.reject("read_context", target_id=self.events.id)
            self.reject("read_context", target_id=self.lib.id)
            self.reject("add_block", parent_id=self.other.id, kind="return", args={})
            self.assertIn("selected", json.dumps(self.tools.context()))
        with self.assertRaises(ValueError):
            self.session(selection_id="stale")
        self.assertEqual(len(self.hat.branches["body"]), 1)

    def test_read_only_and_schema(self):
        self.tools = self.session(selection_id=self.events.id, read_only=True)
        names = [row["function"]["name"] for row in self.tools.tools()]
        self.assertIn("search_catalog", names)
        self.assertNotIn("add_block", names)
        self.reject("set_comment", target_id=self.hat.id, comment="no")
        self.reject("__class__")
        self.reject("read_context", extra=True)
        json.dumps(self.tools.tools())

    def test_retrieval_and_context_profiles(self):
        for query, expected in (("CBaseEntity.GetOrigin","GetOrigin"),("OnGameEvent_player_hurt","player_hurt")):
            found = self.tools.execute("search_catalog",{"query":query})["results"]
            self.assertEqual(found[0]["name"] if found else None,expected)
        for query in ("GetPlayerFromUserID", "round_start", "m_iHealth"):
            rows = self.tools.execute("search_catalog", {"query": query, "limit": 2})["results"]
            self.assertLessEqual(len(rows), 2)
            self.assertEqual(rows[0]["name"], query)
            self.assertTrue(rows[0]["source"])
        profiles = [json.dumps(self.session(profile=key).context()) for key in "ABC"]
        self.assertGreater(len(profiles[0]), len(profiles[1]))
        self.assertGreater(len(profiles[1]), len(profiles[2]))
        self.assertIn("SECRET", profiles[2])

    def test_multifile_script_and_applied_comments(self):
        run = self.tools.execute
        library = run("create_script", {"name": "mods/utility.nut"})["id"]
        run("include_script", {"document_id": self.doc.id, "target_id": library})
        fn = run("create_section", {"document_id": library, "kind": "function", "name": "Ready"})["id"]
        say = self.add(fn, "call", function="printl", parameters=[{"kind": "literal", "value": "READY"}])
        run("set_comment", {"target_id": say, "comment": "log"})
        run("set_comment", {"target_id": fn, "comment": "helper"})
        event = self.add(self.events.id, "event", event="round_start")
        self.add(event, "call", function="Ready")
        self.assertIn('IncludeScript("mods/utility", getroottable());', self.code())
        self.assertIn("Ready();", self.code())
        self.assertNotIn("mods/utility.nut", self.doc.includes)
        self.assertEqual(self.tools.diagnostics(), [])
        section = self.tools.draft.documents[-1].sections[0]
        self.assertEqual(section.comment, "helper")
        self.assertEqual(section.blocks[0].comment, "log")
        self.reject("include_script", document_id=library, target_id=self.doc.id)
        for name in ("../a.nut", "/root.nut", "A:\\b.nut", "a/b.txt", "CON.nut",
                     "a//b.nut", "mods/UTILITY.nut", "a.nut:stream.nut", "A./b.nut"):
            self.reject("create_script", name=name)

    def test_nested_typed_expression_branch_and_update(self):
        run = self.tools.execute
        guard = self.add(self.hat.id, "if", condition='"userid" in params')
        self.assertEqual(self.tools.execute("read_context", {"target_id":guard})["branches"], {"body":[]})
        player = self.add(guard, "var", name="p", value=None)
        expr = run("connect_expression", {"block_id": player, "slot": "value", "kind": "call",
                  "args": {"function": "GetPlayerFromUserID", "parameters": ["params.userid"]}})["id"]
        self.assertIn(expr, json.dumps(run("read_context", {"target_id": player})))
        check = self.add(guard, "if", condition={"kind": "binary", "left": "p", "op": "!=", "right": None})
        self.add(check, "method", target="p", method="GetPlayerName", output="who")
        report = self.add(check, "call", function="printl", parameters=["who"])
        run("update_block", {"block_id": report, "args": {"parameters": ['"name: " + who']}})
        run("add_block", {"parent_id": check, "branch": "else", "kind": "return", "args": {}})
        self.assertIn('GetPlayerFromUserID(params.userid)', self.code())
        self.assertIn('printl(("name: " + who))', self.code())
        self.assertIn("else", self.code())
        self.assertEqual(self.tools.diagnostics(), [])
        self.reject("connect_expression", block_id=player, slot="name", kind="expr", args={"value": 2})
        self.reject("connect_expression", block_id=report, slot="parameters", index=0, kind="call",
                    args={"function": "printl", "parameters": [1]})
        self.reject("add_block", parent_id=guard, kind="call", args={"function": "printl", "parameters": ["who"]})

    def test_reject_malformed_structure_calls_and_raw_bypasses(self):
        for kind, args in [
            ("call", {"function": "GetPlayerFromUserID", "parameters": []}),
            ("call", {"function": "printl", "parameters": [1], "output": "x"}),
            ("call", {"function": "compilestring", "parameters": ['"return 1"']}),
            ("call", {"function": "IncludeScript", "parameters": ['"private"']}),
            ("call", {"function": "f", "parameters": []}),
            ("method", {"method": "len); bad(", "target": "params"}),
            ("var", {"name": "local", "value": 0}),
            ("var", {"name": "x", "value": {"kind": "literal", "value": {"kind": "raw", "value": "x()"}}}),
            ("assign", {"target": "params.newslot", "assignment": "<-", "value": 1}),
            ("if", {"condition": True, "elif": [{"blocks": [{"kind": "raw"}]}]}),
            ("event", {"event": "player_hurt"}),
            ("event", {"event": 2}),
            ("if", {"condition": "params.missing_field == 0"}),
            ("raw", {"source": "printl(1);"}),
        ]:
            with self.subTest(kind=kind, args=args):
                self.reject("add_block", parent_id=self.hat.id, kind=kind, args=args)
        for value in ("a <- 1", "++params.userid", "local x = 1", "x=2", "params.userid; x()",
                      "params.userid()", 'compilestring("x")()', "1 //", "1/*", "0--", "undocumented",
                      {"kind": "call", "target": "compilestring", "params": []},
                      {"kind": "binary", "left": 1, "op": "|| evil() ||", "right": 2},
                      {"kind": "variable_ref", "path": "params.userid; evil()"},
                      {"kind": "embedded_block", "block": {"kind": "raw", "args": {"source": "x"}}}):
            self.reject("add_block", parent_id=self.hat.id, kind="var", args={"name": "x", "value": value})
        self.reject("add_block", parent_id=self.events.id, kind="call",
                    args={"function": "printl", "parameters": [1]})
        self.reject("add_block", parent_id=self.hat.id, kind="if", args={"condition": True}, branch="catch")
        self.reject("create_section", document_id=self.doc.id, kind="think", name="T", args={"interval": 0})
        self.reject("create_section", document_id=self.doc.id, kind="init", name="I", args={"bad": []})

    def test_raw_requires_gap_and_existing_binding_rechecked_after_edits(self):
        self.hat.branches["body"].append(Block("raw", {"source": "local old = 1;"}))
        self.tools = self.session()
        var = self.add(self.hat.id, "var", name="n", value=0)
        for source in ("local a = 1;", "n <- 2", "missing = 3;", "n = n();", "n = 1; n=2;",
                       "n = compilestring(\"x\")();", "n = params.new;", "n = 2; //"):
            self.reject("add_block", parent_id=self.hat.id, kind="raw", args={"source": source}, gap="missing")
        self.tools.execute("add_block", {"parent_id": self.hat.id, "kind": "raw",
                           "args": {"source": "n = n + 1;"}, "gap": "test gap"})
        self.assertEqual(self.tools.diagnostics(), [])
        self.tools.execute("update_block", {"block_id": var, "args": {"name": "renamed"}})
        self.assertTrue(self.tools.diagnostics())

    def test_existing_error_is_not_reintroduced(self):
        self.doc.includes.append("missing.nut")
        self.tools = self.session()
        self.add(self.hat.id, "call", function="printl", parameters=[1])
        self.assertEqual(self.tools.diagnostics(), [])
        self.assertIn("missing.nut", json.dumps(self.tools.execute("check_draft", {})))



    def test_native_think_and_data_members_respect_visible_source(self):
        make = self.tools.execute
        tick = make("create_section", {"document_id": self.doc.id, "name": "Tick", "kind": "think",
                    "args": {"interval": 0.5, "entity_name": "timer", "auto_attach": True}})["id"]
        self.add(self.other.id, "var", name="ticks", value=0)
        self.add(tick, "assign", target="ticks", assignment="+=", value=1)
        self.add(tick, "call", function="printl", parameters=["ticks"])
        event = self.add(self.events.id, "event", event="entity_shoved", env="params")
        self.add(event, "call", function="EntIndexToHScript", parameters=["params.entityid"], output="bottle")
        scope = self.add(event, "var", name="scope", container_type="ScriptScope", value="bottle")
        data = make("create_section", {"document_id": self.doc.id, "name": "scope", "kind": "data",
                    "args": {"source_id": scope, "container": "Table"}})["id"]
        self.add(data, "var", name="count", value=0, init_mode="once")
        self.add(event, "assign", target="scope.count", assignment="+=", value=1)
        self.assertIn("scope.count += 1;", self.code())
        self.assertIn("return 0.5;", self.code())
        self.assertIn("AddThinkToEnt", self.code())
        self.assertEqual(self.tools.diagnostics(), [])
        self.reject("add_block", parent_id=tick, kind="assign", args={"target": "scope.count", "value": 7})

    def test_mode_filter_and_state_round_trip_graph(self):
        make = self.tools.execute
        fn = make("create_section", {"document_id": self.doc.id, "name": "StartMode", "kind": "function",
                  "args": {"params": ["mode"]}})["id"]
        loop = self.add(fn, "foreach", variable="excluded",
                        source={"kind": "array", "items": ['"rocketdude"', '"coop"']})
        guard = self.add(loop, "if", condition="mode == excluded")
        self.add(guard, "return")
        self.add(fn, "call", function="printl", parameters=["mode"])
        state = make("create_section", {"document_id": self.doc.id, "name": "State", "kind": "namespace"})["id"]
        self.add(state, "var", name="visits", value=0)
        for event, function in (("map_transition", "SaveTable"), ("round_start_post_nav", "RestoreTable")):
            hook = self.add(self.events.id, "event", event=event)
            self.add(hook, "call", function=function, parameters=['"Visits"', "State"])
        self.add(hook, "call", function="printl", parameters=["State.visits"])
        self.assertIn('foreach (excluded in ["rocketdude", "coop"])', self.code())
        self.assertIn('RestoreTable("Visits", State);', self.code())
        self.assertEqual(self.tools.diagnostics(), [])

    def test_invalidating_existing_bindings_blocks_apply_without_leaking_other_context(self):
        old = Block("var", {"name": "old", "value": 1})
        self.hat.branches["body"] = [old, Block("call", {"function": "printl", "parameters": ["old"]})]
        self.tools = self.session(selection_id=old.id)
        self.tools.execute("update_block", {"block_id": old.id, "args": {"name": "renamed"}})
        self.assertTrue(self.tools.diagnostics())
        self.assertNotIn(self.hat.branches["body"][-1].id, json.dumps(self.tools.execute("check_draft", {})))

    def test_loaded_variable_edits_preserve_private_type_history(self):
        from l4visual.variable_types import reconcile_variable_cache
        from l4visual.expressions import as_embedded
        hidden = Block("call", {"function":"Time","parameters":[]})
        var = Block("var", {"name":"visible", "value":1,
                    "_type_value_cache":{"Table":as_embedded(hidden)}})
        reconcile_variable_cache(var)
        hidden_id = var.args["_type_value_cache"]["Table"]["block"]["id"]
        self.hat.branches["body"] = [var]
        for profile in "ABC":
            self.tools = self.session(selection_id=var.id,profile=profile)
            run = self.tools.execute
            run("update_block", {"block_id":var.id, "args":{"value":2}})
            self.assertNotIn("_type_value_cache",json.dumps(self.tools.context()))
            self.assertNotIn(hidden_id,json.dumps(run("read_context",{"target_id":var.id})))
            self.reject("read_context",target_id=hidden_id)
            self.reject("update_block",block_id=var.id,args={"_type_value_cache":{}})
            cache = self.tools.draft.documents[0].sections[0].blocks[0].branches["body"][0].args["_type_value_cache"]
            self.assertEqual(cache["普通"],2)
            self.assertIn(hidden_id,json.dumps(cache))

    def test_selection_discloses_only_used_symbols_and_relevant_signatures(self):
        self.other.blocks.append(Block("var", {"name": "PRIVATE_MARKER", "value": "SECRET"}))
        self.hat.branches["body"].append(Block("call", {"function": "printl", "parameters": ["params.userid"]}))
        for scope in (self.hat.id, self.events.id):
            context = self.session(selection_id=scope).context()
            self.assertNotIn("PRIVATE_MARKER", json.dumps(context))
        self.assertTrue(self.session(selection_id=self.hat.id).context().get("selection"))

    def test_native_argument_value_types_and_dangerous_aliases(self):
        for args in ({"function": "GetPlayerFromUserID", "parameters": ['"not a number"']},
                     {"function": "printl", "parameters": [{"kind": "variable_ref", "path": "params.userid",
                                                            "name": {"kind": "raw", "value": "x"}}]}):
            self.reject("add_block", parent_id=self.hat.id, kind="call", args=args)
        self.reject("add_block", parent_id=self.hat.id, kind="method",
                    args={"method": "GetPlayerName", "target": '"literal"'})
        self.reject("add_block", parent_id=self.hat.id, kind="var", args={"name": "p", "value": "1in params"})
        self.reject("add_block", parent_id=self.hat.id, kind="if", args={"condition": True}, index=True)

    def test_expression_nodes_can_be_reconnected_and_annotated(self):
        run = self.tools.execute
        block = self.add(self.hat.id, "if", condition=False)
        expr = run("connect_expression", {"block_id": block, "slot": "condition", "kind": "operator",
                   "args": {"operator": "!=", "left": None, "right": None}})["id"]
        run("connect_expression", {"block_id": expr, "slot": "left", "kind": "call",
             "args": {"function": "GetPlayerFromUserID", "parameters": ["params.userid"]}})
        run("set_comment", {"target_id": expr, "comment": "test result"})
        self.assertIn("GetPlayerFromUserID(params.userid) != null", self.code())
        self.assertIn("test result", self.code())
        self.assertEqual(self.tools.diagnostics(), [])


    def test_scope_expansion_preserves_validated_draft_and_gaps(self):
        self.tools = self.session(selection_id=self.hat.id)
        self.add(self.hat.id, "var", name="n", value=1)
        self.tools.execute("add_block", {"parent_id": self.hat.id, "kind": "raw",
                           "args": {"source": "n = n.tointeger();"}, "gap": "integer conversion"})
        draft = self.tools.draft.to_dict()
        self.reject("expand_scope")
        self.assertNotIn("tools", self.session(profile="A").context())
        self.tools.expand_scope()
        self.assertEqual(self.tools.draft.to_dict(), draft)
        self.assertTrue(self.tools.execute("check_draft", {})["gaps"])
        self.assertIn("SECRET", json.dumps(self.tools.context()))
        self.tools.execute("create_script", {"name": "more.nut"})

    def test_compaction_only_removes_section_position(self):
        self.hat.args["config"] = {"x": "keep", "y": "also_keep"}
        context = self.session().context()
        section = context["documents"][0]["sections"][0]
        self.assertNotIn("x", section)
        self.assertEqual(section["blocks"][0]["args"]["config"], self.hat.args["config"])


    def test_catalog_netprop_result_usable_and_unguarded_entity_warning(self):
        result = self.tools.execute("search_catalog", {"category": "netprop", "query": "m_iHealth"})
        table = result["results"][0]["table"]
        self.add(self.hat.id, "call", function="GetPlayerFromUserID", parameters=["params.userid"], output="p")
        unsafe = self.add(self.hat.id, "method", target="p", method="GetPlayerName", output="who")
        guard = self.add(self.hat.id, "if", condition="p != null")
        safe = self.add(guard, "netprop", target="p", table=table, property="m_iHealth", output="health")
        self.assertIn(unsafe, str(self.tools.warnings()))
        self.assertNotIn(safe, str(self.tools.warnings()))
        self.assertIn("NetProps.GetPropInt(p,", self.code())
        self.assertEqual(self.tools.diagnostics(), [])

    def test_scope_request_cannot_rebind_data_to_unselected_variable(self):
        first = Block("var", {"name": "settings", "value": "{}", "container_type": "Table"})
        second = Block("var", {"name": "settings", "value": "{}", "container_type": "Table"})
        self.other.blocks.extend([first, second])
        data = Section("data", "settings", args={"source_id": first.id, "container": "Table"})
        self.doc.sections.append(data)
        self.tools = self.session(selection_id=data.id)
        self.reject("update_section", section_id=data.id, args={"source_id": second.id})

    def test_stale_preview_never_emits_raw_marker_as_code_and_fails_closed_on_bad_text(self):
        self.reject("add_block", parent_id=self.hat.id, kind="call",
                    args={"function": "printl", "parameters": [{"kind": "literal", "value": "\ud800"}]})
        self.reject("add_block", parent_id=self.hat.id, kind="var", args={"name": "a", "value": "123.0++"})
        bound = self.add(self.hat.id, "var", name="a", value=0, scope="root")
        self.assertIn(bound, json.dumps(self.tools.context()))
        self.assertIn("::a <- 0;", self.code())
