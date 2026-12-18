"""Closed input grammar for AI edits. Never evaluate model text or parse a project as code."""
from __future__ import annotations

import json
import math
import re

from .array_ops import new_array_operation
from .ai_capabilities import (access, check_arguments, GLOBALS as CALL_OWNERS, SCRIPT_CALLBACKS,
                              VECTOR_GROUP, VECTOR_NAMES, RESTRICTED, STRUCTURED)
from .catalog_info import method_info
from .block_reorder import locate_block
from .codegen import IDENT, QUALIFIED, expression
from .data_definitions import container_kind, is_script_scope
from .event_metadata import EVENT_FIELDS
from .expressions import GLOBAL_OBJECTS, can_embed, unpack_embedded
from .math_blocks import MATH_FUNCTIONS, OPERATOR_SET
from .models import Block
from .netprop_catalog import api_type, resolve_property
from .scope_visibility import _locations

# Required arguments, optional arguments and supported statement branches. These
# are also the model's block reference, so unsupported fields never become code.
BLOCKS = {
    "event": ("event", "env", "body"),
    "var": ("name", "value scope container_type init_mode", ""),
    "member": ("target value", "assignment", ""),
    "assign": ("target value", "assignment", ""),
    "call": ("function", "parameters output", ""),
    "method": ("target method", "owner parameters output", ""),
    "netprop": ("target table property", "mode index value output", ""),
    "utility": ("operation value", "parameters output", ""),
    "array_op": ("target operation", "parameters output", ""),
    "operator": ("operator left", "right output", ""),
    "math_call": ("function parameters", "output", ""),
    "rawin": ("target key", "output", ""),
    "expr": ("value", "", ""),
    "if": ("condition", "", "body else"),
    "while": ("condition", "", "body"),
    "foreach": ("variable source", "key", "body"),
    "for": ("variable stop", "start step", "body"),
    "try": ("", "error", "body catch"),
    "return": ("", "value", ""),
    "throw": ("value", "", ""),
    "break": ("", "", ""),
    "continue": ("", "", ""),
    "raw": ("source", "", ""),
}
SECTIONS = {
    "init": "", "events": "", "namespace": "",
    "function": "params owner return_type",
    "think": "auto_attach interval entity_name",
    "data": "container source_id owner",
}
SOCKETS = {"value", "target", "condition", "parameters", "left", "right", "source",
           "start", "stop", "step", "index", "key"}
RESERVED = set(("base break case catch class clone const constructor continue default delete do else "
                "enum extends false for foreach function if in instanceof local null resume return "
                "static switch this throw true try typeof while yield __LINE__ __FILE__").split())
GLOBALS = frozenset(GLOBAL_OBJECTS.values())
FREQUENT_EVENTS = {"player_hurt", "infected_hurt", "weapon_fire", "player_footstep"}
BINARY = (OPERATOR_SET - {"!"}) | {"in"}
NAME = r"[A-Za-z_][A-Za-z_0-9]*"
PATH = NAME + r"(?:\." + NAME + r")*"
ATOM = re.compile(
    r'"(?:[^"\\\x00-\x1f]|\\["\\nrtbf])*"|'
    r'-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?|' + PATH)
OP = re.compile("|".join(map(re.escape, sorted(BINARY, key=len, reverse=True))) + r"(?![=])")
PRECEDENCE = {op: level for level, group in enumerate((
    "||", "&&", "|", "^", "&", "== !=", "< > <= >= in", "<< >>", "+ -", "* / %"
)) for op in group.split()}


def visual_operator(op, left, right=None):
    if op == "in":
        return {"kind": "binary", "op": op, "left": left, "right": right}
    args = {"operator": op, "left": left}
    if op != "!":
        args["right"] = right
    return {"kind": "embedded_block", "block": Block("operator", args).to_dict()}


RAW_CALL = re.compile(r"(" + PATH + r")\((.*)\)")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def identifier(value, qualified=False):
    require(isinstance(value, str) and (QUALIFIED if qualified else IDENT).fullmatch(value)
            and not value.startswith("::") and not RESERVED.intersection(value.split(".")),
            "请使用合法的非保留标识符")
    return value


def check_fields(args, required, optional=""):
    required = set(required.split())
    require(isinstance(args, dict) and required <= args.keys() <= required.union(optional.split()),
            f"参数不匹配。必需 {sorted(required)}，可选 {optional}")


def check_section(section, doc):
    kind, args = section.kind, section.args
    require(kind in SECTIONS, "未知分区")
    check_fields(args, "", SECTIONS[kind])
    if kind != "init":
        identifier(section.name)
    if args.get("owner") != "" and "owner" in args:
        identifier(args["owner"])
    if "return_type" in args:
        identifier(args["return_type"])
    if kind == "function":
        params = args.get("params", [])
        require(isinstance(params, list) and len(params) <= 40 and all(map(identifier, params))
                and len(params) == len(set(params)), "形参必须为不重复的标识符")
    if kind == "think":
        interval = args.get("interval", 0.5)
        require(type(interval) in (int, float) and math.isfinite(interval) and interval > 0,
                "Think 间隔应为大于零的秒数")
        require(isinstance(args.get("auto_attach", False), bool)
                and isinstance(args.get("entity_name", ""), str), "无效的 Think 配置")
    if kind == "data":
        require(args.get("container") in ("Table", "Set"), 'data 需要 args.container 为 Table 或 Set。共享标量请在 namespace 分区添加 var')
        if "source_id" in args:
            found = locate_block(doc, args["source_id"])
            require(found and found[0].kind != "data" and container_kind(found[2]) == args["container"]
                    and found[2].args.get("name") == section.name, "绑定的变量名称或容器类型不匹配")
            require(not any(s.id != section.id and s.args.get("source_id") == args["source_id"]
                            for s in doc.sections), "该变量已有数据分区")


def dependencies(project, doc):
    documents = {d.name: d for d in project.documents}
    todo, seen = [doc], set()
    while todo:
        current = todo.pop()
        if current.id in seen:
            continue
        yield current
        seen.add(current.id)
        todo.extend(documents[name] for name in current.includes if name in documents)


def declaration(block):
    return block.args.get("name") if block.kind == "var" else block.args.get("output")


def preceding(section, locations, statement):
    """Visit each lexically preceding sibling, outermost scope first."""
    _, ancestors, index, items = locations[statement.id][1:]
    for ancestor_id, ancestor_index in ancestors:
        yield from locations[ancestor_id][4][:ancestor_index]
    yield from items[:index]


def argument_type(value, spec):
    """Reject provably wrong literals. Dynamic expressions remain runtime-typed."""
    code = expression(value)
    expected = spec["type"].casefold()
    numeric = expected in ("int", "integer", "float", "number")
    if numeric and (code.startswith('"') or code in ("true", "false", "null")):
        raise ValueError(f"{spec['name']} 需要 {expected} 参数")
    if expected in ("int", "integer") and re.fullmatch(r"-?\d+\.\d+", code):
        raise ValueError(f"{spec['name']} 需要整数")


class Guard:
    """One statement's lexical environment, including enclosing event and loops."""
    def __init__(self, project, doc, section, statement, catalog):
        self.catalog = catalog
        self.names = {}
        self.namespaces = set()
        self.functions = {}
        self.events = {}
        self.loops = 0
        self.doc = doc
        self.section = section
        self.statement = statement
        bound = {}
        for other in dependencies(project, doc):
            for entry in other.sections:
                owner = entry.args.get("owner")
                path = (owner + "." if owner else "") + entry.name
                if entry.kind in ("function", "think"):
                    self.functions[path] = entry
                if entry.kind == "namespace":
                    self.namespaces.add(path)
                if entry.kind in ("namespace", "data") and not entry.args.get("source_id"):
                    self.names[path] = entry.id
                if entry.kind in ("namespace", "init", "data"):
                    if entry.args.get("source_id"):
                        bound[entry.args["source_id"]] = entry
                        continue
                    for b in entry.blocks:
                        if b is statement:
                            break
                        var = declaration(b)
                        if var and (entry.kind == "namespace" or b.args.get("scope") != "local"):
                            self.names[(path + "." if entry.kind != "init" else "") + var] = b.id
        for name in section.args.get("params", []):
            self.names[name] = f"parameter:{section.id}:{name}"
        locations = _locations(section)
        for ancestor_id, branch in locations[statement.id][1]:
            ancestor = locations[ancestor_id][0]
            a = ancestor.args
            if ancestor.kind == "event":
                name = a.get("env", "env")
                self.names[name] = ancestor_id
                self.events[name] = a.get("event")
            elif ancestor.kind in ("for", "foreach", "while", "entity_for"):
                self.loops += 1
                for key in ("key", "variable"):
                    if a.get(key):
                        self.names[a[key]] = ancestor_id
            elif ancestor.kind == "try" and branch == "catch":
                self.names[a.get("error", "e")] = ancestor_id
        if section.kind in ("events", "function", "think", "init"):
            for b in preceding(section, locations, statement):
                name = declaration(b)
                if name:
                    self.names[name] = b.id
        for name, source in list(self.names.items()):
            if source in bound:
                for b in bound[source].blocks:
                    if b.kind == "var":
                        self.names[name + "." + b.args["name"]] = b.id

    def reference(self, name, symbol_id=None, write=False):
        identifier(name, True)
        base, _, field = name.partition(".")
        if not write and name in GLOBALS:
            return
        if not write and base in self.events and field:
            require(field in EVENT_FIELDS.get(self.events[base], ()), "未收录的事件字段 " + name)
        elif (write or base not in self.names or
              (base in self.namespaces and field and base + "." + field.split(".")[0] not in self.names)):
            require(name in self.names, "无法确认可见的绑定 " + name + "。请核对 var 返回的 path，局部变量须在同一作用域提前声明")
        if symbol_id is not None:
            require(symbol_id and symbol_id == self.names.get(name, self.names.get(base)),
                    "符号引用超出作用域或与名称不符")

    def draft_risk(self, block, frequent_helper=False):
        """Flag concrete cross-block patterns, without treating guesses as export errors."""
        a = block.args
        call = a.get("function")
        method = a.get("method")
        if call == "StringToFile":
            return "StringToFile 会自动创建缺失的目录和文件。已有文件会被覆盖，首次初始化请先检查文件是否已存在。"
        if call not in ("printl", "GetPlayerFromUserID", "EntIndexToHScript") and method != "TakeDamage":
            return
        locations = _locations(self.section)
        parents = [(locations[node][0], branch) for node, branch in locations[self.statement.id][1]]
        def flat(value):
            return re.sub(r"[\s()]", "", expression(value))
        if call == "printl":
            if not frequent_helper and FREQUENT_EVENTS.isdisjoint(self.events.values()) and self.section.kind != "think":
                return
            if not any(parent.kind == "if" for parent,_ in parents):
                return "高频回调直接输出 printl。除非要求逐次输出，使用默认关闭的 debug 条件或限频。"
        elif method == "TakeDamage":
            # A shared numeric deadline checked and written on this path suppresses unrelated targets.
            before = list(preceding(self.section, locations, self.statement))
            clocks = {declaration(b) for b in before if b.kind == "call" and b.args.get("function") == "Time"}
            for b in before:
                if b.kind != "assign":
                    continue
                name = expression(b.args.get("target"))
                if "." not in name:
                    continue
                for clock in clocks - {None, ""}:
                    if not flat(b.args.get("value")).startswith(clock + "+"):
                        continue
                    if any(g.kind == "if" and flat(g.args.get("condition")) in (clock+"<"+name, name+">"+clock)
                           and any(child.kind == "return" for child in g.branches.get("body", [])) for g in before):
                        return "共享截止时间可能拦截其他目标。按目标使用独立 Table 和 utility claim_window，检查同一时刻的两个目标。"
        elif a.get("parameters"):
            path = expression(a["parameters"][0])
            env, _, field = path.partition(".")
            if field != "attacker" or self.events.get(env) != "entity_shoved":
                return
            for parent, branch in parents:
                if parent.kind != "if" or branch != "body":
                    continue
                check = flat(parent.args.get("condition"))
                for prior in preceding(self.section, locations, parent):
                    name = declaration(prior)
                    if not name or check not in (name+"==null", "null=="+name):
                        continue
                    source = prior.args
                    val = source.get("value")
                    if prior.kind == "var" and isinstance(val, dict) and val.get("kind") == "embedded_block":
                        source = val["block"]["args"]
                    if ({call,source.get("function")} == {"GetPlayerFromUserID","EntIndexToHScript"}
                            and source.get("parameters") and expression(source["parameters"][0]) == path):
                        return "entity_shoved.attacker 不应判空后换另一种 ID 解析，可能误认其他玩家。使用已核实的约定或显式配置。"

    def nullable_target(self, block):
        """Warn on the common lookup-to-dereference path; this is not a proof of safety."""
        if block.kind not in ("method", "netprop") and not (
                block.kind == "var" and block.args.get("container_type") == "ScriptScope"):
            return None
        target = expression(block.args.get("target", block.args.get("value")))
        locations = _locations(self.section)
        origin = locations.get(self.names.get(target))
        if not origin:
            return None
        source = origin[0].args
        if origin[0].kind == "var" and isinstance(source.get("value"), dict) and source["value"].get("kind") == "embedded_block":
            source = source["value"]["block"]["args"]
        if source.get("function") not in ("GetPlayerFromUserID", "EntIndexToHScript") and not (
                str(source.get("method", "")).startswith("FindBy")):
            return None
        def changes(b):
            return (b.kind == "assign" and expression(b.args.get("target")) == target
                    or declaration(b) == target or b.kind == "raw"
                    or any(changes(c) for group in b.branches.values() for c in group))

        def proves(block, branch):
            check = re.sub(r"[\s()]", "", expression(block.args.get("condition")))
            condition = expression(block.args.get("condition"))
            valid_call = "::L4VP_Utils.Valid(" + target + ")"
            if condition == (f"(!{valid_call})" if branch == "else" else valid_call):
                return True
            op = "!=" if branch == "body" else "=="
            return check in (target + op + "null", "null" + op + target) or (branch == "body" and check == target)

        # Walk the actual path, excluding sibling callbacks and branches.
        safe = False
        _, containers, _, _, _ = locations[self.statement.id]
        for parent_id, branch in (*containers, (self.statement.id, None)):
            parent, _, _, index, siblings = locations[parent_id]
            for previous in siblings[:index]:
                if changes(previous):
                    safe = False
                if previous.kind == "if" and not previous.args.get("elif"):
                    for exits, survives in (("body","else"), ("else","body")):
                        body = previous.branches.get(exits, [])
                        if (body and body[-1].kind == "return" and proves(previous, survives)
                                and not any(changes(b) for b in previous.branches.get(survives, []))):
                            safe = True
            if parent.kind == "if" and branch in ("body","else") and not parent.args.get("elif"):
                safe = safe or proves(parent, branch)
        return None if safe else target

    def token(self, path):
        if path not in self.names:
            return path
        return {"kind": "variable_ref", "name": path.rsplit(".", 1)[-1],
                "path": path, "symbol_id": self.names[path]}

    def simple(self, text):
        """Parse only the closed shorthand grammar, preserving Squirrel precedence."""
        text = text.strip()
        remaining = 64

        def parse(minimum=0, depth=0):
            nonlocal text, remaining
            remaining -= 1
            require(depth <= 16 and remaining >= 0, "表达式过长，请拆成多个变量积木")
            if text.startswith(("!", "(")):
                prefix, text = text[0], text[1:].lstrip()
                if prefix == "!":
                    left = visual_operator("!", parse(10, depth + 1))
                else:
                    left = parse(0, depth + 1)
                    require(text.startswith(")"), "缺少右括号")
                    text = text[1:]
            else:
                match = ATOM.match(text)
                require(match, "需要字面量或可见变量，嵌套调用请用 connect_expression")
                left, text = match.group(), text[match.end():]
                if left.startswith('"'):
                    json.loads(left)
                elif left[0] in "-0123456789":
                    require(math.isfinite(float(left)), "无效数字")
                elif left not in ("true", "false", "null"):
                    self.reference(left)
                    left = self.token(left)
            while True:
                tail = text.lstrip()
                if not tail or tail.startswith(")"):
                    text = tail
                    return left
                match = OP.match(tail)
                require(match and not tail.startswith(("--", "++", "<-", "//", "/*"))
                        and (match.group() != "in" or text != tail and tail[2:3].isspace()),
                        "未知或不安全的运算符，请使用 == != && || ! 等，调用请用 connect_expression")
                op = match.group()
                level = PRECEDENCE[op]
                if level < minimum:
                    return left
                text = tail[match.end():].lstrip()
                left = visual_operator(op, left, parse(level + 1, depth + 1))

        result = parse()
        require(not text, "多余的右括号")
        return result

    def value(self, value):
        if value is None or type(value) in (bool, float, int):
            return value
        if isinstance(value, str):
            return self.simple(value)
        require(isinstance(value, dict), "无效的表达式类型")
        kind = value.get("kind")
        if kind == "literal":
            check_fields(value, "kind value")
            require(value["value"] is None or type(value["value"]) in (bool, int, float, str),
                    "字面量必须是 JSON 标量")
        elif kind == "multiline":
            check_fields(value, "kind value")
            require(isinstance(value["value"],str), "长字符串需要纯文本")
        elif kind == "index":
            check_fields(value, "kind base index")
            base = value["base"] = self.value(value["base"])
            require(isinstance(base, dict) and base.get("kind") == "variable_ref",
                    "索引需要可见的 Table 或 ScriptScope 变量")
            found = locate_block(self.doc, self.names.get(expression(base)))
            source = found[2] if found else None
            require(source and (is_script_scope(source)
                    or source.kind == "var" and (source.args.get("container_type") == "Table"
                        or isinstance(source.args.get("value"),dict) and source.args["value"].get("kind") == "table")
                    or source.kind == "method" and source.args.get("method") == "GetScriptScope"),
                    "请在当前脚本先声明 Table 或 ScriptScope 变量")
            value["index"] = self.value(value["index"])
            require(expression(value["index"]) != "null", "表键不能为 null")
        elif kind == "variable_ref":
            check_fields(value, "kind", "symbol_id name path section_id")
            if "section_id" in value:
                require(isinstance(value["section_id"], str), "section_id 必须是字符串")
            if "name" in value:
                identifier(value["name"], True)
            if "path" in value:
                identifier(value["path"], True)
            path = value.get("path") or value.get("name")
            self.reference(path, value.get("symbol_id"))
            if path in self.names:
                value.update(self.token(path))
        elif kind == "binary":
            check_fields(value, "kind left op right")
            require(value["op"] in BINARY, "未知二元运算符")
            return visual_operator(value["op"], self.value(value["left"]), self.value(value["right"]))
        elif kind == "unary":
            check_fields(value, "kind op value")
            require(value["op"] in ("!", "-", "~"), "未知一元运算符")
            value["value"] = self.value(value["value"])
            if value["op"] == "!":
                return visual_operator("!", value["value"])
            require(not expression(value).startswith("(--"), "禁止隐式递减")
        elif kind == "array":
            check_fields(value, "kind items")
            require(isinstance(value["items"], list), "items 必须是数组")
            value["items"] = [self.value(item) for item in value["items"]]
        elif kind == "table":
            check_fields(value, "kind items")
            require(isinstance(value["items"],dict), "table.items 必须是对象")
            value["items"] = {identifier(k):self.value(v) for k,v in value["items"].items()}
        elif kind == "embedded_block":
            check_fields(value, "kind block")
            check_fields(value["block"], "kind id args branches", "comment")
            require(value["block"]["branches"] == {}, "嵌套表达式不能包含语句")
            child = unpack_embedded(value)
            self.block(child, embedded=True)
            value["block"] = child.to_dict()
        else:
            raise ValueError("请使用 literal、variable_ref、binary、unary、array 或 connect_expression")

        return value

    def signature(self, block):
        a = block.args
        method = block.kind == "method"
        name = identifier(a["method"] if method else a["function"], not method)
        if not method and name in self.functions:
            require(access("Globals",name)["status"] != "guarded", "工程自定义函数遮蔽了受控原生接口")
            require(name not in self.names, "可见变量遮蔽了函数名")
            fn = self.functions[name]
            specs = [{"name": p, "type": "unknown"} for p in fn.args.get("params", [])]
            return specs, fn.args.get("return_type", "unknown")
        require(name.split(".")[0] not in self.names, "不允许通过变量间接调用")
        owner = a.get("owner")
        target = expression(a["target"]) if method else None
        if method:
            aliases = {v:k for k,v in GLOBAL_OBJECTS.items()}
            owner = aliases.get(owner, owner) or aliases.get(target)
            if owner in VECTOR_NAMES:
                owner = VECTOR_GROUP
            if owner and owner != VECTOR_GROUP:
                identifier(owner)
        rows = [r for r in self.catalog.methods(name, owner) if r["name"] == name
                and (r["owner"] in CALL_OWNERS) != method]
        require(rows, "目录中没有对应的签名，请使用 search_catalog 核对名称和 owner")
        record = method_info(rows[0])
        if method:
            a["owner"] = record["owner"]
            if not isinstance(a["target"], dict) or a["target"].get("kind") != "embedded_block":
                self.reference(target)
            expected = GLOBAL_OBJECTS.get(a["owner"])
            if expected:
                require(target == expected, "该方法需要对象 " + expected)
        specs = list(record["parameters"])
        size = len(a.get("parameters",[]))
        if specs and specs[-1]["name"].endswith("..."):
            vararg = specs.pop()
            specs.extend(dict(vararg,name=f"arg{i+1}") for i in range(len(specs),size))
        while len(specs) > size and specs[-1].get("optional"):
            specs.pop()
        if size == len(specs) and record["ai_access"]["status"] == "guarded":
            check_arguments(name, a["parameters"], self.functions)
        return specs, record["returns"]

    def raw(self, source):
        require(isinstance(source, str) and len(source) <= 240 and len(source.splitlines()) == 1,
                "原始代码仅允许一条短语句")
        text = source.strip().removesuffix(";").strip()
        match = re.fullmatch(r"(" + PATH + r")\s*=(?!=)\s*(.+)", text)
        if match:
            self.reference(match[1], write=True)
            text = match[2]
        call = RAW_CALL.fullmatch(text)
        if not call:
            self.simple(text)
            return
        name, args = call.groups()
        require(access("Globals",name)["status"] == "direct", "受控接口请按 search_catalog 提示使用原生积木")
        # Deliberately small set of typed scalar conversions without a native block.
        if "." in name and name.rsplit(".", 1)[1] in ("tointeger", "tofloat", "tostring"):
            self.reference(name.rsplit(".", 1)[0])
            require(not args.strip(), "转换不接受参数")
            return
        params = [arg.strip() for arg in args.split(",")] if args.strip() else []
        self.block(Block("call", {"function": name, "parameters": params}), embedded=bool(match))

    def block(self, block, embedded=False):
        kind, a = block.kind, block.args
        require(kind in BLOCKS, "不支持的积木，请用 list_blocks 查询")
        required, optional, _ = BLOCKS[kind]
        # Metadata is derived from trusted signatures and is never accepted as input.
        fields = {key: value for key, value in a.items()
                  if key not in ("return_type", "parameter_specs", "prop_type", "array")
                  and not (kind == "var" and key == "_type_value_cache")}
        check_fields(fields, required, optional)
        if kind == "raw":
            require(not embedded, "原始语句不能嵌套")
            self.raw(a["source"])
            return
        if kind == "event":
            name = identifier(a["event"])
            identifier(a.setdefault("env", "env"))
            require(any(r["name"] == name for r in self.catalog.events(name)), "事件未收录，请查阅目录")
            require(not any(b.id != block.id and b.args.get("event") == name for b in self.section.blocks),
                    "此分区已有该事件")
        if kind == "var":
            identifier(a["name"])
            if self.section.kind == "namespace" and block in self.section.blocks and a.get("scope") == "namespace":
                a["scope"] = "auto"
            require(a.get("scope", "auto") in ("auto", "local", "root"),
                    "scope 仅支持 auto/local/root。共享成员请在 namespace 分区放 var，使用 auto 和 分区名.变量名")
            require(a.get("container_type", "普通") in ("普通", "Set", "Table", "ScriptScope"), "未知容器")
            require(a.get("init_mode", "once") in ("once", "overwrite", "existing", "reference"), "未知初始化方式")
            a.setdefault("value", None)
        if kind in ("for", "foreach"):
            identifier(a["variable"])
            if "key" in a:
                identifier(a["key"])
            if kind == "for":
                require(type(a.get("step", 1)) in (int, float) and a.get("step", 1) != 0, "步长必须是非零数字")
        if kind == "try":
            identifier(a.setdefault("error", "e"))
        if kind in ("break", "continue"):
            require(self.loops, "只能在循环内部使用 " + kind)
        if kind == "return":
            require(self.section.kind in ("function", "think", "events"), "只能从函数或事件返回")
            if self.section.kind == "think":
                require(type(a.get("value")) in (float, int) and a["value"] > 0, "Think 返回间隔必须为正数")
        if kind == "member":
            require(isinstance(a["target"], dict) and a["target"].get("kind") == "index",
                    "member.target 请用结构化 index，包含 base 和 index")
            require(a.setdefault("assignment", "<-") in ("<-", "=", "+=", "-=", "*=", "/=", "%="),
                    "未知成员赋值操作")
        if kind == "assign":
            require(a.get("assignment", "=") in ("=", "+=", "-=", "*=", "/=", "%="), "声明变量请用 var，写入表键请用 member 和 index")
            self.reference(expression(a["target"]), write=True)
        if kind == "operator":
            require(a["operator"] in OPERATOR_SET and ("right" in a or a["operator"] == "!"), "运算符或操作数无效")
        for key in SOCKETS.intersection(fields) - {"parameters"}:
            if key == "key" and kind == "foreach":
                continue
            a[key] = self.value(a[key])
        if kind in ("method", "call", "math_call", "array_op", "utility"):
            params = a.setdefault("parameters", [])
            require(isinstance(params, list), "parameters 必须是数组")
            if kind == "call" and a["function"] in RESTRICTED:
                raise ValueError(a["function"] + " 不支持直接调用 · " + RESTRICTED[a["function"]])
            if kind == "call" and a["function"] in STRUCTURED:
                raise ValueError("请改用结构化工具 " + STRUCTURED[a["function"]])
            if kind == "call" and a["function"] in SCRIPT_CALLBACKS:
                require(len(params)==1 and isinstance(params[0],str) and params[0] in self.functions
                        and params[0].split(".")[0] not in self.names.keys() - self.namespaces
                        and not self.functions[params[0]].args.get("params"),
                        "请传入当前可见的无参工程函数标识符，不带引号或括号")
                identifier(params[0], True)
            else:
                params[:] = [self.value(item) for item in params]
            if kind == "math_call":
                size = MATH_FUNCTIONS.get(a["function"])
                require(size, "未知数学函数")
                specs, returns = [{"name": f"arg{i+1}", "type": "number"} for i in range(size)], "number"
            elif kind == "utility":
                from .utility_blocks import create_utility_args, UTILITY_BLOCKS
                require(a["operation"] in UTILITY_BLOCKS, "未知工具积木，请用 search_catalog(category=utility) 查询")
                if a["operation"] == "claim_window":
                    source = self.names.get(expression(a["value"]))
                    found = locate_block(self.doc, source) if source else None
                    require(found and found[2].kind == "var" and found[2].args.get("container_type") == "Table",
                            "请为 claim_window 提供独立的 Table 变量")
                if UTILITY_BLOCKS[a["operation"]]["group"] == "conversion":
                    from .utility_blocks import check_conversion
                    check_conversion(a["operation"], expression(a["value"]), [expression(v) for v in params])
                template = create_utility_args(a["operation"])
                specs, returns = template.get("parameter_specs", []), template["return_type"]
            elif kind == "array_op":
                template = new_array_operation(a["operation"])
                specs, returns = template.args["parameter_specs"], template.args["return_type"]
            else:
                specs, returns = self.signature(block)
            require(len(params) == len(specs), f"调用参数数量不匹配，需要 {len(specs)} 个参数 {specs}")
            for value, spec in zip(params, specs):
                argument_type(value, spec)
            a.update(parameter_specs=specs, return_type=returns)
            require(returns not in ("void", "none") or not a.get("output"), "void 调用不能声明结果")
        if kind == "netprop":
            prop = resolve_property(a["table"], a["property"])
            require(prop and a.get("mode", "get") in ("get", "set"), "未知网络属性或模式")
            a.update(prop_type=api_type(prop), array=prop["type"] == "array")
            require(not a["array"] or "index" in a, "数组属性需要索引")
            require(a.get("mode") != "set" or ("value" in a and not a.get("output")), "设置属性需要值且不能返回")
        if "output" in a and a["output"] != "":
            identifier(a["output"])
        if embedded:
            require(can_embed(block) and not a.get("output"), "只能连接有返回值且未声明输出变量的表达式")
