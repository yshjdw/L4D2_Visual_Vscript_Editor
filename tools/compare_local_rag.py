"""Fixed paired benchmark. --live sends billable requests for synthetic projects only."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import argparse
import json
import sys
import time
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from l4visual import ai_provider as provider
from l4visual.ai_session import Conversation, Usage, compact, initial_request
from l4visual.ai_tools import ToolSession
from l4visual.models import Project, Section, ScriptDocument
from l4visual.storage import save_project
from l4visual.codegen import SquirrelGenerator

CASES = {
    "include": "把打印 READY 的公共函数放进 utility.nut，入口脚本在每次回合开始时调用它一次。",
    "hurt": "受伤时只打印受伤玩家的名字。事件缺 userid 或玩家已离开时安静结束。",
    "think": "挂接一个计时器，计数从 0 开始，每次加 1 并打印，下一次间隔为 0.5 秒。",
    "pills": "吃止痛药后，只打印实际服药者的名字，原持有者可能是另一名玩家。找不到服药者就不输出。",
    "shove": "推牛时只打印一次 CHARGER。被推目标必须是有效的玩家且是 Charger，非玩家、其他类型和空目标跳过。",
}


def trial(case, arm, folder, config, key):
    project = Project(documents=[ScriptDocument("director_base_addon.nut", [
        Section("events","MyEvents",id="ea0100000001"),
        Section("init","Init",x=650,id="ea0100000002")], id="ea0100000000")])
    session = ToolSession(project, project.documents[0].id, profile="C")
    prefix = folder / (arm + "-" + case)
    usage = Usage()
    row = dict(case=case, arm=arm, model=config["model"], effort=config["effort"],
               completed=False, tool_errors=0, static_pass=None, game_pass=None)
    started = time.monotonic()
    try:
        session.rag_enabled = arm == "after"
        messages, tools = initial_request(session,"build",CASES[case],Conversation(),config)
        row["initial_bytes"] = len(provider.build_request(config,key,messages,tools).data)
        row["retrieved"] = getattr(session, "rag_sources", [])
        if arm == "after" and not row["retrieved"]:
            raise RuntimeError("No retrieval for benchmark case")
        for _ in range(16):
            result = provider.complete(config,key,messages,tools,None,lambda:False)
            usage.add(result.get("usage") or {})
            if not result["calls"]:
                row["completed"] = True
                break
            messages.append(provider.assistant_message(result))
            previous = session.revision
            for call in result["calls"]:
                usage.calls += 1
                try:
                    payload = session.execute(call["name"],call["arguments"])
                except ValueError as error:
                    payload = {"error":str(error)[:1000]}
                    row["tool_errors"] += 1
                messages.append(dict(role="tool",tool_call_id=call["id"],content=compact(payload)))
            if session.revision != previous and "blocking" not in payload:
                review = session.diagnostics()[:5]+session.warnings()[:5]
                if review:
                    payload["draft_review"] = [str(item)[:320] for item in review]
                    messages[-1]["content"] = compact(payload)
        row["static_pass"] = (row["completed"] and not session.diagnostics()
                              and any(s.blocks for d in session.draft.documents for s in d.sections))
        row["warnings"] = len(session.warnings())
        save_project(prefix.with_suffix(".l4vp"),session.draft)
        for i, doc in enumerate(session.draft.documents):
            prefix.with_name(prefix.name+f"-{i}.nut").write_text(
                SquirrelGenerator().compile(session.draft,doc),encoding="utf8")
    except provider.ProviderError as error:
        row["transport_error"] = str(error)[:180]
    finally:
        session.close()
    row.update(requests=usage.requests, tool_calls=usage.calls, seconds=round(time.monotonic()-started,1),
               input_tokens=usage.inputs, output_tokens=usage.outputs, cached_tokens=usage.cached,
               total_tokens=usage.total if "transport_error" not in row else None)
    prefix.with_suffix(".json").write_text(compact(row),encoding="utf8")
    print(compact(row),flush=True)
    return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live",action="store_true",required=True)
    parser.add_argument("--arm",choices=["before","after"],required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--case",choices=list(CASES),action="append")
    args = parser.parse_args()
    from PySide6.QtCore import QSettings
    cfg = provider.load_config(QSettings("VScript Visual Maker","L4D2 Visual VScript"))
    if not cfg.get("tools_verified") or not cfg.get("supports_tools"):
        parser.error("A verified tool profile is required.")
    secret = provider.get_api_key(cfg)
    args.output.mkdir(parents=True,exist_ok=True)
    jobs = args.case or list(CASES)
    if any(list(args.output.glob(args.arm+"-"+case+".*")) for case in jobs):
        parser.error("Use a fresh output directory or a new arm.")
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(lambda c:trial(c,args.arm,args.output,cfg,secret),jobs))
