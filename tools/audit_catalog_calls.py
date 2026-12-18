"""Offline admission and code generation probe. Never runs the generated game calls."""
from pathlib import Path
import sys
import csv
from collections import Counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from l4visual.catalog_info import method_rows, method_info
from l4visual.ai_tools import ToolSession
from l4visual.models import Project, ScriptDocument, Section
from l4visual.codegen import SquirrelGenerator
from l4visual.expressions import GLOBAL_OBJECTS


def sample(info):
    owner, name = info["owner"], info["name"]
    params = []
    for item in info["parameters"]:
        kind = item["type"].lower()
        params.append({"int":1, "integer":1, "float":0.5, "bool":True, "string":'"example"',
                       "cstring":'"example"', "function":"OnExample","table":"kv"}.get(kind,"obj"))
    special = {
        "FileToString":['"demo/config.txt"'], "StringToFile":['"demo/config.txt"','"config"'],
        "EntFire":['"door"','"Open"','""',0.0,None],
        "DoEntFire":['"door"','"Open"','""',0.0,None,None],
        "AddOutput":["obj",'"OnTrigger"','"door"','"Open"','""',0.0,1],
        "ConnectOutput":['"OnTrigger"','"OnExample"'],
        "DisconnectOutput":['"OnTrigger"','"OnExample"'],
        "AddThinkToEnt":["obj",'"OnExample"'],
        "SpawnEntityFromTable":['"info_target"',"kv"],
        "RegisterScriptGameEventListener":['"round_start"'],
    }
    params = special.get(name,params)
    if owner in ("Global","Globals","Math","Strings"):
        return "call",dict(function=name,parameters=params)
    return "method",dict(method=name,owner=owner,target=GLOBAL_OBJECTS.get(owner,"obj"),parameters=params)


def probe():
    fn = Section("function","Probe",args={"params":["obj","kv"]})
    doc = ScriptDocument("probe.nut",[Section("function","OnExample"),fn])
    session = ToolSession(Project(documents=[doc]),doc.id)
    base = session.draft
    try:
        for row in method_rows(session.catalog):
            info = method_info(row)
            kind,args = sample(info)
            key = info["owner"]+"."+info["name"]
            result = dict(api=key,kind=kind,status="ok",reason="",emitted="",returns=info["returns"],
                          route=info["ai_access"]["status"],hint=info["ai_access"].get("hint",""),evidence=info["evidence"])
            session.draft = base
            session._edits.clear()
            try:
                matches = session.execute("search_catalog",dict(query=key,category="api"))["results"]
                if not any((m["owner"],m["name"]) == (info["owner"],info["name"]) for m in matches):
                    raise ValueError("目录无法按完整名称检索")
                outcome = session.execute("add_block",dict(parent_id=fn.id,kind=kind,args=args))
                block = session._find(outcome["id"])[2]
                generator = SquirrelGenerator()
                text = generator.compile(session.draft,session.draft.documents[0])
                result["emitted"] = next((line.strip() for line in text.splitlines() if info["name"]+"(" in line),"")
                if not result["emitted"] or generator.errors:
                    raise ValueError("生成失败 "+str(generator.errors))
                if block.args.get("return_type") != info["returns"]:
                    result.update(status="mismatch",reason="return_type "+str(block.args.get("return_type")))
            except ValueError as e:
                result.update(status="rejected",reason=str(e))
            yield result
    finally:
        session.close()


def probe_aux():
    from l4visual.netprop_catalog import load_netprops
    from l4visual.utility_blocks import UTILITY_BLOCKS
    events = Section("events","MyEvents")
    fn = Section("function","Probe",args={"params":["obj"]})
    doc = ScriptDocument("probe.nut",[events,fn])
    session = ToolSession(Project(documents=[doc]),doc.id)
    base = session.draft

    def cases():
        for r in session.catalog.events():
            yield "event",r["name"],{"event":r["name"]}
        for op,info in UTILITY_BLOCKS.items():
            args = ["obj" if p["type"] not in ("int","float") else 1 for p in info["params"]]
            if op == "tointeger_base":
                args = [16]
            yield "utility",op,dict(operation=op,value="marks" if op=="claim_window" else "obj",parameters=args)
        for owner,data in load_netprops().items():
            for prop in data["props"]:
                attr = prop["name"]
                args = dict(table=owner, property=attr, target="obj",mode="get")
                if prop["type"]=="array":
                    args["index"]=0
                yield "netprop",owner+"."+attr,args
                yield "netprop",owner+"."+attr,dict(args,mode="set",value="obj")
    try:
        from l4visual.models import Block
        base.documents[0].sections[1].blocks.append(Block("var",dict(name="marks",value={"kind":"table","items":{}},container_type="Table")))
        for kind,key,args in cases():
            session.draft = base
            session._edits.clear()
            result = dict(kind="netprop_set" if args.get("mode")=="set" else kind,api=key,status="ok",reason="")
            try:
                session.execute("add_block",dict(parent_id=events.id if kind=="event" else fn.id,kind=kind,args=args))
                g = SquirrelGenerator()
                g.compile(session.draft,session.draft.documents[0])
                if g.errors:
                    raise ValueError(str(g.errors))
            except ValueError as exc:
                result.update(status="rejected",reason=str(exc))
            yield result
    finally:
        session.close()


if __name__ == "__main__":
    rows = list(probe())
    print(Counter(r["status"] for r in rows))
    print(Counter(r["route"] for r in rows))
    print(Counter((r["kind"],r["status"]) for r in probe_aux()))
    if len(sys.argv) > 1:
        with open(sys.argv[1],"w",encoding="utf-8-sig",newline="") as out:
            writer=csv.DictWriter(out,fieldnames=rows[0])
            writer.writeheader()
            writer.writerows(rows)
