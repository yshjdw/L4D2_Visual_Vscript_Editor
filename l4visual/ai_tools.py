"""Project-scoped, GUI-thread visual editing tools for model conversations."""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
import json
import re

from .ai_guard import FREQUENT_EVENTS, BLOCKS, SECTIONS, SOCKETS, Guard, check_fields, check_section, dependencies, require
from .block_reorder import accepts_block
from .catalog import Catalog
from .catalog_notes import editor_note
from .expressions import is_embedded
from .variable_types import sync_active_variable_value
from .models import Block, ScriptDocument, Section
from .project_files import norm_path
from .validation import Validator

READ = {
    "read_context": ("Read the scoped draft, or one full allowed node by ID.", "", "target_id"),
    "list_blocks": ("Learn native block/section slots and safe values before editing.", "", "kind"),
    "search_catalog": ("Search all by default. Editor wrappers use category=utility. Follow returned kind and ai_access even on fallback.", "query", "category limit"),
    "check_draft": ("Review new blocking errors and scoped static diagnostics.", "", ""),
}
GLOBAL = {
    "create_script": ("Create a relative .nut path in this project.", "name", ""),
    "include_script": ("Load target_id from document_id via IncludeScript.", "document_id target_id", ""),
    "create_section": ("Add a section. See list_blocks for arguments.", "document_id kind name", "args"),
}
EDIT = {
    "move_blocks": ("Move one or more statement stacks in supplied ID order, keeping descendants and IDs. "
                    "parent_id is a section or enclosing block. branch defaults to body. "
                    "Zero-based index AFTER removal; omit to append. Never list a child with its ancestor.",
                    "block_ids parent_id", "branch index"),
    "delete_blocks": ("Delete one or more requested statement IDs with all their descendants from the draft. "
                      "Pass only root IDs. Then check_draft for broken references.", "block_ids", ""),
    "delete_section": ("Delete a requested section and its contents from the draft by section_id. Not init/data. Check remaining callers.", "section_id", ""),
    "update_section": ("Patch a section's arguments or name.", "section_id", "args name"),
    "add_block": ("Insert in section or branch (default body). Returns id. "
                  "Use list_blocks for args. For raw only give gap explaining missing capability.",
                  "parent_id kind args", "branch index gap"),
    "update_block": ("Patch arguments of an existing statement.", "block_id args", "gap"),
    "connect_expression": ("Connect a new nested value block to an argument slot, "
                           "using index for parameters.", "block_id slot kind args", "index"),
    "set_comment": ("Set a block or section's plain text comment.", "target_id comment", ""),
}
SCHEMA = {
    "block_ids": {"type":"array", "items":{"type":"string"}, "minItems":1},
    "args": {"type": "object", "description": "Native fields only. See list_blocks(kind)."},
    "index": {"type": "integer", "minimum": 0},
    "limit": {"type": "integer", "minimum": 1, "maximum": 20},
    "category": {"type": "string", "enum": ["all", "api", "event", "netprop", "utility"]},
}
OUTSIDE = "目标不在授权范围内。如需访问其他内容，请由用户切换到全局工程。"
RESERVED_PATH = re.compile(r"^(?:CON|PRN|AUX|NUL|COM[0-9¹²³]|LPT[0-9¹²³])(?:\.|$)", re.I)


def _blocks(blocks):
    for block in blocks:
        yield block
        for children in block.branches.values():
            yield from _blocks(children)


def _visible_data(value):
    """Type-switch history is local UI state even in a full-project request."""
    if isinstance(value, dict):
        return {k:_visible_data(v) for k,v in value.items() if k != "_type_value_cache"}
    if isinstance(value, list):
        return [_visible_data(v) for v in value]
    return value


def _compact(value):
    if isinstance(value, dict):
        ignored = {"parameter_specs"}
        if "blocks" in value and value.get("kind") in SECTIONS:
            ignored.update(("x", "y"))
        return {k: _compact(v) for k, v in value.items()
                if k not in ignored and not (k in ("branches", "args") and not v)}
    if isinstance(value, list):
        return [_compact(v) for v in value]
    return value


def _embedded(value):
    """Yield live dictionaries; unpack_embedded returns detached Block instances."""
    if is_embedded(value):
        yield value["block"]
    if isinstance(value, dict):
        for key, item in value.items():
            if key != "_type_value_cache":
                yield from _embedded(item)
    elif isinstance(value, list):
        for item in value:
            yield from _embedded(item)


def _path(name):
    require(name == name.strip() and 4 < len(name) <= 240 and name.lower().endswith(".nut")
            and norm_path(name) == name and not re.search(r'[<>:"|?*\x00-\x1f]', name), "无效的 .nut 相对路径")
    for part in name.split("/"):
        require(not RESERVED_PATH.match(part) and part[-1] not in ". " and part[0] != ".",
                "脚本路径含无效的文件名")
    return name


def _native_args(kind, args):
    require(kind in BLOCKS, "请使用 list_blocks 查询支持的积木")
    check_fields(args, "", " ".join(BLOCKS[kind][:2]))

    def inspect(value, depth):
        require(depth <= 12, "表达式嵌套过深")
        if isinstance(value, dict):
            require(value.get("kind") != "embedded_block", "请用 connect_expression 连接表达式")
            for child in value.values():
                inspect(child, depth + 1)
        elif isinstance(value, list):
            for child in value:
                inspect(child, depth + 1)
    inspect(args, 0)


class ToolSession:
    def __init__(self, project, document_id, selection_id=None, read_only=False, profile="C"):
        require(profile in ("A", "B", "C"), "上下文方案应为 A、B 或 C")
        self.draft = deepcopy(project)
        self.document_id = document_id
        self.selection_id = selection_id
        self.read_only = read_only
        self.rag_enabled = True
        self.rag_sources = []
        self.profile = profile
        self.revision = 0
        self._edits = set()
        self._deleted = set()
        self._gaps = {}
        self._doc(document_id)
        self._selected_block = selection_id is not None and isinstance(self._find(selection_id)[2], Block)
        self.catalog = Catalog()
        try:
            self._baseline = self._issues()
            self._legacy = self._invalid_references()
        except Exception:
            self.close()
            raise

    def close(self):
        self.catalog.close()

    def rebase(self, live, merged):
        """Recompute the validation baseline without touching the active session on failure."""
        candidate = ToolSession(live, self.document_id, self.selection_id, self.read_only, self.profile)
        try:
            candidate.draft = merged
            candidate._edits = self._edits.copy()
            candidate._deleted = self._deleted.copy()
            candidate._gaps = self._gaps.copy()
            problems = candidate.diagnostics()
            if problems:
                raise ValueError(problems[0])
            self._baseline, self._legacy = candidate._baseline, candidate._legacy
            self.draft = merged
            self.revision += 1
        finally:
            candidate.close()

    @property
    def selection_deleted(self):
        return self.selection_id in self._deleted

    def expand_scope(self):
        """UI-only. Never exposed to a provider as a function tool."""
        require(not self.read_only and self.selection_id is not None, "仅可扩大编辑选区")
        require(self.selection_deleted or not self.diagnostics(), "请先解决当前草稿的阻塞错误")
        self.selection_id = None

    def _doc(self, doc_id):
        doc = next((d for d in self.draft.documents if d.id == doc_id), None)
        require(doc and (self.selection_id is None or doc.id == self.document_id), OUTSIDE)
        return doc

    def _find(self, node_id, *, expression=False):
        for doc in self.draft.documents:
            if self.selection_id is not None and self.document_id != doc.id:
                continue
            for section in doc.sections:
                root = self.selection_id
                if root is None or root == section.id:
                    if node_id == section.id:
                        return doc, section, section
                    allowed = section.blocks
                else:
                    allowed = [b for b in _blocks(section.blocks) if b.id == root]
                for block in _blocks(allowed):
                    if node_id == block.id:
                        return doc, section, block
                    if expression and any(item["id"] == node_id for item in _embedded(block.args)):
                        return doc, section, block
        raise ValueError(OUTSIDE)

    def _target(self, node_id):
        doc, section, statement = self._find(node_id, expression=True)
        nested = None if node_id == statement.id else next(
            item for item in _embedded(statement.args) if item["id"] == node_id)
        return doc, section, statement, nested

    def _available(self):
        result = dict(READ)
        if self.selection_id in self._deleted:
            return result
        if not self.read_only:
            result.update(EDIT)
            if self.selection_id is None:
                result.update(GLOBAL)
            elif isinstance(self._find(self.selection_id)[2], Block):
                result.pop("update_section")
                result.pop("delete_section")
        return result

    def tools(self):
        schemas = []
        for name, (description, required, optional) in self._available().items():
            fields = {k: SCHEMA.get(k, {"type": "string"}) for k in (required + " " + optional).split()}
            schemas.append({"type": "function", "function": {"name": name, "description": description,
                            "parameters": {"type": "object", "properties": fields,
                                           "required": required.split(), "additionalProperties": False}}})
        return deepcopy(schemas)

    def context(self):
        result = {"document_id": self.document_id, "revision": self.revision, "profile": self.profile}
        if self.selection_id in self._deleted:
            key = "deleted_block_id" if self._selected_block else "deleted_section_id"
            return dict(result,scope="selection",**{key:self.selection_id})
        if self.selection_id is None:
            result["scope"] = "project"
            result["documents"] = [d.to_dict() for d in self.draft.documents]
            if self.profile == "A":
                result.update(name=self.draft.name, event_namespace=self.draft.event_namespace,
                              library=self.draft.library)
            elif self.draft.library.get("functions"):
                result["external_signatures"] = self.draft.library["functions"]
        else:
            doc, section, node = self._find(self.selection_id)
            result.update(scope="selection", selection=node.to_dict())
            statements = list(_blocks(node.blocks if isinstance(node, Section) else [node]))
            used = set()
            references = set()
            for block in statements:
                for b in (block, *(Block.from_dict(item) for item in _embedded(block.args))):
                    if b.kind == "call" and isinstance(b.args.get("function"), str):
                        used.add(b.args["function"])
                    references.update(re.findall(r"[a-zA-Z_]\w*(?:\.\w+)*", json.dumps(_visible_data(b.args))))
            if isinstance(node, Block):
                guard = Guard(self.draft, doc, section, node, self.catalog)
                result["enclosing"] = {"kind": section.kind, "name": section.name,
                                       "events": guard.events}
                result["symbols"] = {name: ref for name, ref in guard.names.items() if name in references}
            result["functions"] = [{"name": key, "params": s.args.get("params", []),
                                    "returns": s.args.get("return_type", "unknown")}
                                   for d in dependencies(self.draft, doc) for s in d.sections
                                   if s.kind in ("function", "think")
                                   and (key := (s.args.get("owner") + "." if s.args.get("owner") else "") + s.name) in used]
        result = _visible_data(result)
        if self.profile != "A":
            result = _compact(result)
        queries = set(result.get("enclosing", {}).get("events", {}).values())
        queries.discard(None)

        def collect(value):
            if isinstance(value, dict):
                for field in ("function", "method", "event", "property"):
                    if isinstance(value.get(field), str) and value[field]:
                        queries.add(value[field])
                for item in value.values():
                    collect(item)
            elif isinstance(value, list):
                for item in value:
                    collect(item)

        collect(result)
        if self.profile == "C":
            notes = {q:note for q in sorted(queries) if (note := editor_note(q))}
            if notes:
                result["editor_notes"] = notes
        else:
            result["catalog"] = [row for query in sorted(queries)[:32]
                                 for row in self._search_catalog(query, limit=2)["results"]
                                 if row["name"] == query]
            if self.profile == "A":
                result["blocks"] = self._list_blocks()
        return deepcopy(result)

    def _read_context(self, target_id=None):
        if target_id is None:
            return self.context()
        if self.selection_id is None and any(d.id == target_id for d in self.draft.documents):
            return _visible_data(self._doc(target_id).to_dict())
        _, _, statement, nested = self._target(target_id)
        return _visible_data(nested or statement.to_dict())

    def _search_catalog(self, query, category="all", limit=8):
        require(query.strip() and len(query) <= 160 and 1 <= limit <= 20, "请输入名称并限制为 1–20 项")
        require(category in ("all", "api", "event", "netprop", "utility"), "未知资料类别")
        from .catalog_info import search
        from .utility_blocks import utility_matches
        query = query.strip()
        results = search(self.catalog, query, category, limit)
        if not results and category not in ("all","utility") and (op := utility_matches(query)):
            return {"results": search(self.catalog, op, "utility", limit),
                    "fallback": {"requested": category, "matched": "utility",
                                 "hint": "Available editor wrapper. Use add_block kind=utility with its operation."}}
        return {"results": results}

    def _list_blocks(self, kind=None):
        require(not kind or kind in BLOCKS or kind in SECTIONS, "未知积木或分区")
        hints = {
            "call": 'Use member with an index target for table writes, not rawset. Use search_catalog ai_access. Fixed EMS .txt/.cfg/.ini paths e.g. mod/config.txt. StringToFile(path,text) creates missing folders and files or overwrites. Use only on request, guard first-run defaults with FileToString.',
            "method": 'Use the catalog owner and actual target, e.g. CScriptEntityOutputs + EntityOutputs. Omit trailing optional args. Variadic parameters are separate array elements.',
            "utility": 'All catalog utility operations are available. value=first input; parameters=remaining inputs in order. claim_window requires a dedicated Table var.',
            "member": 'Table or ScriptScope upsert: target={"kind":"index","base":"marks","index":"player"}, value=1. Default <- creates or replaces. Use rawin before reading the same index or applying +=.',
            "var": "scope=auto (default), local or root. For shared flags add var to namespace with auto, then reuse returned path.",
            "data": "args.container must be Table or Set. For scalar fields use namespace.",
            "operator": "operator: + - * / % == != < <= > >= && || ! & | ^ << >>. ! uses left only.",
            "if": "condition accepts grouped comparisons such as !(a == null || b == null). Omit index to append.",
        }
        return {"hints": {k:v for k,v in hints.items() if not kind or k == kind},
                "blocks": {k: {"required": req.split(), "optional": opt.split(), "branches": branches.split()}
                           for k, (req, opt, branches) in BLOCKS.items() if not kind or kind == k},
                "sections": {k: v.split() for k, v in SECTIONS.items() if not kind or kind == k},
                "values": 'Use numbers, bool, null, visible names, {"kind":"literal","value":"text"}, '
                          'simple comparisons, {"kind":"binary","left":1,"op":"+","right":2}, '
                          '{"kind":"index","base":"marks","index":"player"} or {"kind":"array","items":[]}. Nested calls use connect_expression. '
                          'Long text: {"kind":"multiline","value":"text"}. Table literal: {"kind":"table","items":{"key":1}}. Declare bindings via var or output. events accepts only event; put statements in body.'}

    def execute(self, name, arguments):
        options = self._available()
        if name not in options:
            raise ValueError("只读模式不允许编辑" if self.read_only else OUTSIDE if name in GLOBAL or name in EDIT else "未知工具")
        _, required, optional = options[name]
        check_fields(arguments, required, optional)
        try:
            require(len(json.dumps(arguments, ensure_ascii=False, allow_nan=False).encode()) <= 32768, "单次操作过大")
            for key, value in arguments.items():
                if key in ("limit", "index"):
                    require(type(value) is int and value >= 0, "需要非负整数")
                elif key == "block_ids":
                    require(isinstance(value,list) and value and
                            all(isinstance(k,str) and k.strip() for k in value) and len(set(value))==len(value),
                            "block_ids 应为不重复的积木 ID 数组")
                elif key == "args":
                    require(isinstance(value, dict), "args 必须是对象")
                else:
                    require(isinstance(value, str) and (value.strip() or key == "comment")
                            and len(value) <= 4096 and "\0" not in value, f"无效字段 {key}")
            action = getattr(self, "_" + name)
            if name in READ:
                return deepcopy(action(**arguments))
            previous = self.draft, self._edits, self._gaps, self._deleted
            self.draft, self._edits, self._gaps, self._deleted = deepcopy(previous)
            try:
                result = action(**deepcopy(arguments))
            except Exception:
                self.draft, self._edits, self._gaps, self._deleted = previous
                raise
        except (TypeError, IndexError, KeyError, AttributeError, OverflowError, RecursionError) as exc:
            raise ValueError("操作参数或嵌套结构无效") from exc
        self.revision += 1
        return {"ok": True, "revision": self.revision, **result}

    def _create_script(self, name):
        _path(name)
        for doc in self.draft.documents:
            other, new = doc.name.casefold(), name.casefold()
            require(other != new and not other.startswith(new + "/") and not new.startswith(other + "/"),
                    "工程中已有此路径")
        doc = ScriptDocument(name)
        self.draft.documents.append(doc)
        return {"id": doc.id, "name": name}

    def _include_script(self, document_id, target_id):
        doc, target = self._doc(document_id), self._doc(target_id)
        _path(target.name)
        require(target.name not in doc.includes, "已加载该脚本")
        require(not any(d.id == doc.id for d in dependencies(self.draft, target)), "IncludeScript 循环依赖")
        doc.includes.append(target.name)
        return {"id": doc.id, "includes": list(doc.includes)}

    def _create_section(self, document_id, kind, name, args=None):
        doc = self._doc(document_id)
        section = Section(kind, name, args=args or {}, x=max((s.x for s in doc.sections), default=-530) + 570)
        check_section(section, doc)
        doc.sections.append(section)
        self._edits.add(section.id)
        return {"id": section.id}

    def _delete_section(self, section_id):
        doc, section, node = self._find(section_id)
        require(node is section and section.kind not in ("init","data"), "初始化及数据分区不能直接删除，请检查分区 ID")
        members = {b.id for b in _blocks(section.blocks)}
        count = self._discard(doc, members, {section.id})
        return dict(id=section_id,deleted=section.name,sections=count,blocks=len(members))

    def _discard(self, doc, members, removed):
        # Only attached data workspaces follow their owner. Never delete sibling functions.
        while True:
            linked = [s for s in doc.sections if s.kind=="data" and s.id not in removed
                      and s.args.get("source_id") in members]
            if not linked:
                break
            require(self.selection_id is None, "分区关联数据工作区，请先扩大至全局工程")
            for child in linked:
                removed.add(child.id)
                members.update(b.id for b in _blocks(child.blocks))
        doc.sections[:] = [s for s in doc.sections if s.id not in removed]
        self._edits.difference_update(removed | members)
        for key in members:
            self._gaps.pop(key,None)
        self._deleted.update(removed | members)
        return len(removed)

    def _update_section(self, section_id, name=None, args=None):
        doc, section, node = self._find(section_id)
        require(node is section and (name or args), "请选择分区并指定要修改的名称或参数")
        if self.selection_id is not None and args and "source_id" in args:
            require(args["source_id"] == section.args.get("source_id"), OUTSIDE)
        section.name = name or section.name
        section.args.update(args or {})
        check_section(section, doc)
        self._edits.add(section.id)
        return {"id": section.id}

    def _set_comment(self, target_id, comment):
        _, _, node, nested = self._target(target_id)
        if nested is not None:
            nested["comment"] = comment
        else:
            node.comment = comment
        return {"id": target_id}

    def _validate(self, doc, section, block, gap=None):
        if block.kind == "raw":
            require(gap and gap.strip(), "请先说明原生积木的具体能力缺口 gap")
            self._gaps[block.id] = gap
            block.comment = "AI 原始代码缺口：" + gap
        Guard(self.draft, doc, section, block, self.catalog).block(block)
        if block.kind == "var" and "_type_value_cache" in block.args:
            sync_active_variable_value(block)
        self._edits.add(block.id)
        result = {"id": block.id}
        if block.kind == "var":
            prefix = section.name + "." if section.kind in ("namespace", "data") else ""
            if not section.args.get("source_id"):
                result["path"] = prefix + block.args["name"]
        key = {"event":"event","method":"method","call":"function"}.get(block.kind)
        if key and (note := editor_note(block.args[key])):
            result["editor_note"] = note
        return result

    def _destination(self, parent_id, branch):
        doc, section, parent = self._find(parent_id)
        if parent is section:
            require(branch == "body", "分区不支持此分支")
            target = section.blocks
        else:
            require(branch in BLOCKS.get(parent.kind, ("", "", ""))[2].split() or (parent.kind == "if" and branch.startswith("elif__") and branch in parent.branches), "该积木不支持此分支")
            target = parent.branches.setdefault(branch, [])
        return doc, section, target

    def _detach(self, block_ids):
        """Index scoped statements once. Reject overlapping roots before mutation."""
        wanted = set(block_ids)
        found, collections = {}, {}
        def visit(doc, items, allowed, inside=False):
            for block in items:
                visible = allowed or block.id == self.selection_id
                picked = visible and block.id in wanted
                if picked:
                    require(not inside, "请只传入积木堆顶层 ID，子积木会随父积木一起处理")
                    found[block.id] = (doc, block)
                    collections[id(items)] = items
                for children in block.branches.values():
                    visit(doc, children, visible, inside or picked)
        for doc in self.draft.documents:
            if self.selection_id is not None and doc.id != self.document_id:
                continue
            for section in doc.sections:
                visit(doc, section.blocks, self.selection_id in (None,section.id))
        require(found.keys() == wanted, OUTSIDE)
        for items in collections.values():
            items[:] = [b for b in items if b.id not in wanted]
        return [found[k] for k in block_ids]

    def _delete_blocks(self, block_ids):
        groups = {}
        for doc, block in self._detach(block_ids):
            groups.setdefault(doc.id,set()).update(b.id for b in _blocks([block]))
        count = sum(self._discard(self._doc(key), ids, set()) for key,ids in groups.items())
        return dict(id=block_ids[0],deleted=block_ids,blocks=sum(map(len,groups.values())),sections=count)

    def _move_blocks(self, block_ids, parent_id, branch="body", index=None):
        doc, section, target = self._destination(parent_id, branch)
        roots = self._detach(block_ids)
        blocks = [b for _,b in roots]
        members = {b.id for b in _blocks(blocks)}
        require(parent_id not in members, "不能把积木移入自身或其子分支")
        require(all(accepts_block(section,target,b.kind) for b in blocks), "目标不接受此类积木")
        for source_id in {src.id for src,_ in roots} - {doc.id}:
            require(not any(s.kind=="data" and s.args.get("source_id") in members
                            for s in self._doc(source_id).sections), "关联数据工作区的积木不能跨脚本移动")
        if index is None:
            index = len(target)
        require(index <= len(target), f"移出后 index 可用 0–{len(target)}，追加请省略 index")
        target[index:index] = blocks
        # Manual projects can contain fields outside the AI creation schema.
        # Keep legacy nodes on baseline validation rather than rewriting them.
        self._edits.update(b.id for b in _blocks(blocks)
                           if b.kind in BLOCKS and b.kind != "raw"
                           and (doc.id,section.id,b.id) not in self._legacy)
        return dict(id=block_ids[0],moved=block_ids,parent_id=parent_id,branch=branch,index=index)

    def _add_block(self, parent_id, kind, args, branch="body", index=None, gap=None):
        _native_args(kind, args)
        doc, section, target = self._destination(parent_id, branch)
        require(accepts_block(section, target, kind), "不能在此位置放入该积木")
        if index is None:
            index = len(target)
        require(index <= len(target), f"插入位置超出范围，index 可用 0–{len(target)}，追加请省略 index")
        # The schema lists allowed destinations. Create the optional else
        # only when a statement actually targets it.
        branches = ("body",) if kind == "if" else BLOCKS[kind][2].split()
        block = Block(kind, args, {k: [] for k in branches})
        target.insert(index, block)
        return self._validate(doc, section, block, gap)

    def _update_block(self, block_id, args, gap=None):
        doc, section, block, nested = self._target(block_id)
        require(isinstance(block, Block), "请选择语句积木")
        _native_args(nested["kind"] if nested else block.kind, args)
        (nested["args"] if nested else block.args).update(args)
        if nested:
            child = Block.from_dict(nested)
            Guard(self.draft, doc, section, block, self.catalog).block(child, embedded=True)
            nested.update(child.to_dict())
        return self._validate(doc, section, block, gap)

    def _connect_expression(self, block_id, slot, kind, args, index=None):
        doc, section, block, nested = self._target(block_id)
        require(isinstance(block, Block) and block.kind in BLOCKS and block.kind != "raw", "请选择受支持的语句积木")
        owner_kind = nested["kind"] if nested else block.kind
        owner_args = nested["args"] if nested else block.args
        fields = " ".join(BLOCKS[owner_kind][:2]).split()
        require(slot in SOCKETS and slot in fields and not (slot == "key" and owner_kind == "foreach"),
                "不是表达式插槽")
        _native_args(kind, args)
        child = Block(kind, args)
        Guard(self.draft, doc, section, block, self.catalog).block(child, embedded=True)
        value = {"kind": "embedded_block", "block": child.to_dict()}
        if slot == "parameters":
            require(index is not None and index < len(owner_args.get(slot, [])), "请选择有效的参数位置 index")
            owner_args[slot][index] = value
        else:
            require(index is None, "只有 parameters 接受 index")
            owner_args[slot] = value
        self._validate(doc, section, block)
        return {"id": child.id, "block_id": block_id}

    def _issues(self):
        issues = Counter()
        validator = Validator(self.catalog)
        # Code generation normalizes legacy NetProp sockets. Never let a read or
        # a validation pass change unrelated statements, even in the draft.
        project = deepcopy(self.draft)
        for doc in project.documents:
            for issue in validator.check(project, doc):
                issues[doc.id, issue.section_id, issue.block_id, issue.level, issue.text] += 1
        return issues

    def _invalid_references(self):
        """Protect pre-existing consumers when edits change a declaration or signature.

        Previous projects may contain free-form expressions and hand-written code.
        Compare only statements that were understood before the draft started.
        """
        invalid = set()
        for doc in self.draft.documents:
            for section in doc.sections:
                for block in _blocks(section.blocks):
                    if block.kind not in BLOCKS or block.kind == "raw" or block.id in self._edits:
                        continue
                    try:
                        guard = Guard(self.draft, doc, section, block, self.catalog)
                        guard.block(Block(block.kind, deepcopy(block.args), id=block.id))
                    except (ValueError, TypeError, KeyError, AttributeError, IndexError):
                        invalid.add((doc.id, section.id, block.id))
        return invalid

    def _visible(self, issue):
        if self.selection_id is None:
            return True
        doc_id, section_id, block_id, _, _ = issue
        if doc_id != self.document_id or not (block_id or section_id):
            return False
        try:
            self._find(block_id or section_id)
            return True
        except ValueError:
            return False

    def _blocking(self, issues):
        result = []
        if self.revision or self._edits or self._deleted:
            for key in sorted(self._invalid_references() - self._legacy):
                result.append(key[2] + " 原有引用或调用签名失效" if self._visible(key + ("", ""))
                              else "选区外已有引用失效，请检查本次声明修改")
        for issue in (issues - self._baseline):
            doc_id, section_id, block_id, level, text = issue
            if level == "错误":
                result.append(f"{block_id or section_id or doc_id} {text}" if self._visible(issue)
                              else "改动在选区外引入了错误，请切换至全局工程查看")
        for node_id in sorted(self._edits):
            try:
                doc, section, node = self._find(node_id)
                if node is section:
                    check_section(section, doc)
                else:
                    Guard(self.draft, doc, section, node, self.catalog).block(deepcopy(node))
            except (ValueError, TypeError, KeyError) as exc:
                result.append(f"{node_id} {exc}")
        return result

    def diagnostics(self):
        return self._blocking(self._issues())

    def warnings(self):
        result = []
        frequent = set()
        if self.selection_id is None:
            for doc in self.draft.documents:
                for section in doc.sections:
                    if section.kind != "events":
                        continue
                    for event in section.blocks:
                        if event.kind == "event" and event.args.get("event") in FREQUENT_EVENTS:
                            frequent.update((doc.id, b.args.get("function")) for b in _blocks(event.branches.get("body", []))
                                            if b.kind == "call" and isinstance(b.args.get("function"), str))
        for node_id in sorted(self._edits):
            doc, section, node = self._find(node_id)
            if node is section:
                continue
            guard = Guard(self.draft, doc, section, node, self.catalog)
            for block in (node, *(Block.from_dict(item) for item in _embedded(node.args))):
                owner = section.args.get("owner")
                path = f"{owner}.{section.name}" if owner else section.name
                helper = section.kind == "function" and (doc.id, path) in frequent
                if risk := guard.draft_risk(block, helper):
                    result.append(f"{node_id} {risk}")
                target = guard.nullable_target(block)
                if target:
                    result.append(f"{node_id} 请确认实体 {target} 非空且有效后再使用")
        return result

    def _check_draft(self):
        issues = self._issues()
        return {"blocking": self._blocking(issues),
                "issues": self.warnings() + [f"{level} {block_id or section_id or doc_id} {text}"
                           for issue in issues if self._visible(issue)
                           for doc_id, section_id, block_id, level, text in (issue,)][:40],
                "gaps": dict(self._gaps)}
