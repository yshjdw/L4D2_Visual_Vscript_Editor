"""One capability map for AI editing, catalog results and local retrieval."""
import json
import re
from .codegen import expression
from .expressions import GLOBAL_OBJECTS

GLOBALS = ("Global","Globals","Math","Strings")
VECTOR_GROUP = "Vector2D, Vector4D"
VECTOR_NAMES = ("Vector2D","Vector4D")
UNCERTAIN_RECEIVER = frozenset((
    'CheckOrSetMapCallback','DeepPrintTable','DuplicateTable','InjectTable',
    'SpawnStartBox','TeleportPlayersToStartPoints','Ticker_AddToHud',
    'Ticker_NewStr','TimeToDisplayString',
))

STRUCTURED = {
    "IncludeScript":"include_script(document_id,target_id)",
    "DoIncludeScript":"include_script(document_id,target_id)",
    "__CollectGameEventCallbacks":"events + event (automatic registration)",
}
RESTRICTED = {}
for reason, names in [
    ("动态执行或控制台命令 / dynamic execution or console commands",
     "compilestring SendToConsole SendToServerConsole"),
    ("虚拟机控制或全局环境替换 / VM control or environment replacement",
     "setroottable setconsttable seterrorhandler newthread suspend resurrectunreachable callee ScriptDebugHook __ReplaceClosures"),
    ("影响全局回调 / global callback dispatch or reset",
     "ClearGameEventCallbacks __RunEventCallbacks __CollectEventCallbacks"),
]:
    RESTRICTED.update(dict.fromkeys(names.split(),reason))

SCRIPT_CALLBACKS = frozenset("ScriptedMode_AddSlowPoll ScriptedMode_RemoveSlowPoll ScriptedMode_AddUpdate ScriptedMode_RemoveUpdate ScriptedMode_CallNextUpdate".split())
NAMED_CALLBACKS = {"ConnectOutput":1,"DisconnectOutput":1,"AddThinkToEnt":1}
INPUT_SLOTS = {"EntFire":1,"DoEntFire":1,"AddOutput":3}
INPUTS = frozenset(("Open Close Toggle Enable Disable TurnOn TurnOff Start Stop PlaySound StopSound "
                    "Lock Unlock Trigger Use Kill KillHierarchy Break Press InValue SetValue SetText Display "
                    "Show Hide StartForward StartBackward SetSpeed SetHealth Color Alpha SetParent ClearParent "
                    "Activate Deactivate EnableMotion DisableMotion StartTouch EndTouch SetAnimation").casefold().split())


def creates_ems_file(query):
    """Recognize file creation requests even without an explicit API name."""
    return bool(re.search(
        r"(?:创建|新建|生成|建立|写入|保存|初始化).{0,32}(?:文件|目录|配置|\.(?:txt|cfg|ini)\b)"
        r"|(?:配置|文件|目录|\.(?:txt|cfg|ini)).{0,20}(?:创建|新建|生成|不存在|缺失)"
        r"|\b(?:create|write|save|generate|initialize)\b.{0,40}\b(?:file|folder|directory|config|txt|cfg|ini)s?\b",
        query, re.I))


def access(owner, name):
    """Classify exact catalog entries. A similarly named user function is unrelated."""
    status, hint = "direct", ""
    if owner in GLOBALS and name in STRUCTURED:
        status,hint = "structured",STRUCTURED[name]
    elif owner in GLOBALS and name in RESTRICTED:
        status,hint = "restricted",RESTRICTED[name]
    elif name in ("FileToString","StringToFile"):
        status,hint = "guarded","Fixed EMS path .txt/.cfg/.ini, e.g. mod/config.txt"
        if name == "StringToFile":
            hint += ". Requires a subfolder. At runtime creates missing folders and the file, overwrites an existing file. Returns void"
    elif name in INPUT_SLOTS:
        status,hint = "guarded","Fixed entity input only, e.g. Open, Close, Enable, Disable, Trigger. No scripts/commands"
    elif name in SCRIPT_CALLBACKS:
        status,hint = "guarded","Pass a visible zero-argument project function by identifier, not quoted text"
    elif name in NAMED_CALLBACKS:
        status,hint = "guarded","Fixed project callback name in quotes. Verify entity scope"
    elif name == "RegisterScriptGameEventListener":
        status,hint = "guarded","Fixed catalog event name. Prefer events + event"
    elif owner == "Quaternion" and name in UNCERTAIN_RECEIVER:
        status,hint = "uncertain","Unverified receiver. Check actual script scope. Do not assume a quaternion"
    result = {"status":status, "kind":"call" if owner in GLOBALS else "method"}
    if owner in GLOBAL_OBJECTS:
        result["target"]=GLOBAL_OBJECTS[owner]
    if name in INPUT_SLOTS:
        result["allowed_inputs"] = sorted(INPUTS)
    if hint:
        result["hint"]=hint
    return result


def literal(value):
    text = expression(value)
    return json.loads(text) if text.startswith('"') else None


def check_arguments(name, params, functions):
    if name in ("FileToString","StringToFile"):
        path = literal(params[0])
        if not (isinstance(path,str) and 0 < len(path) <= 240
                and re.fullmatch(r"[\w.-]+(?:/[\w.-]+)*\.(?:txt|cfg|ini)",path,re.I)
                and not any(part.startswith(".") or part.endswith(".") for part in path.split("/"))
                and path.split("/")[0].casefold() not in ("ems","left4dead2")
                and (name != "StringToFile" or "/" in path)):
            raise ValueError(name+" 需要固定 EMS 相对文本路径，如 mod/config.txt；写入须在子目录内")
    elif name in INPUT_SLOTS:
        action = literal(params[INPUT_SLOTS[name]])
        if not isinstance(action,str) or action.casefold() not in INPUTS:
            raise ValueError("实体输入须为固定的常规操作，如 Open、Close、Enable、Disable、Trigger，不能动态执行脚本或命令")
    elif name in NAMED_CALLBACKS:
        callback = literal(params[NAMED_CALLBACKS[name]])
        if not callback or callback not in functions:
            raise ValueError("请传入已声明的工程回调函数名字符串，并确认实体作用域")
    elif name == "RegisterScriptGameEventListener":
        from .event_metadata import EVENT_FIELDS
        if literal(params[0]) not in EVENT_FIELDS:
            raise ValueError("请传入已收录的固定事件名，通常用 events + event 自动注册")
