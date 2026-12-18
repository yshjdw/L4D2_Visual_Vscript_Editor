"""Replay the AI's edits, moves and deletions on a detached copy of the live project."""
from copy import deepcopy
from .models import Block, Section, ScriptDocument
from .ai_session import walk_blocks
from .variable_types import reconcile_variable_cache


class DraftConflict(ValueError):
    pass


def merge_draft(base, live, draft):
    result = deepcopy(live)
    missing = object()

    def merge_value(old, current, proposed, path):
        if proposed == old or current == proposed:
            return current
        if current == old:
            return deepcopy(proposed) if proposed is not missing else missing
        if all(isinstance(x, dict) for x in (old, current, proposed)):
            for key in old.keys() | proposed.keys():
                value = merge_value(old.get(key, missing), current.get(key, missing),
                                    proposed.get(key, missing), path + '.' + key)
                if value is missing:
                    current.pop(key, None)
                else:
                    current[key] = value
            return current
        raise DraftConflict(path)

    def index(project):
        nodes = {}
        for doc in project.documents:
            for node in (doc, *doc.sections, *(b for s in doc.sections for b in walk_blocks(s.blocks))):
                if node.id in nodes:
                    raise DraftConflict(node.id)
                nodes[node.id] = node
        return nodes

    # Remove whole sections only when the live content is unchanged. A layout
    # move is harmless, but a manual edit inside the removed section is not.
    retained = {s.id for d in draft.documents for s in d.sections}
    deleted = {s.id:s for d in base.documents for s in d.sections if s.id not in retained}
    if deleted:
        base = deepcopy(base)
        live_ids = index(result)
        for sid, old in deleted.items():
            section = live_ids.get(sid)
            if section is None:
                continue
            if not isinstance(section, Section):
                raise DraftConflict(sid)
            snapshot = deepcopy(section)
            snapshot.x, snapshot.y = old.x, old.y
            if snapshot != old:
                raise DraftConflict(old.name+' · '+sid)
        for project in (base, result):
            for doc in project.documents:
                doc.sections[:] = [s for s in doc.sections if s.id not in deleted]

    initial, current, proposed = map(index, (base, result, draft))
    removed = initial.keys() - proposed.keys()
    if (proposed.keys() - initial.keys()) & current.keys():
        raise DraftConflict("id")
    for key in removed:
        if not isinstance(initial[key], Block) or current.get(key) != initial[key]:
            raise DraftConflict(key)

    def materialize(item):
        # Retain concurrent field edits even when a block moves under a new parent.
        if item.id in initial:
            if item.id not in current:
                raise DraftConflict(item.id)
            return current[item.id]
        copy = deepcopy(item)
        if isinstance(item, Block):
            copy.branches = {k:[materialize(b) for b in v] for k,v in item.branches.items()}
        elif isinstance(item, Section):
            copy.blocks = [materialize(b) for b in item.blocks]
        else:
            copy.sections = [materialize(s) for s in item.sections]
        return copy

    def insertions(old, target, new, path):
        existing = [n.id for n in new if n.id in initial]
        if existing != [n.id for n in old]:
            # A competing change to the same order is ambiguous. Layout and
            # independent field changes are safe because we reuse live nodes.
            if [n.id for n in target] != [n.id for n in old]:
                raise DraftConflict(path)
            target[:] = [materialize(n) for n in new]
            return
        if len(new) == len(old):
            return
        positions = {n.id:i for i,n in enumerate(target)}
        groups = {}
        previous = None
        pending = []
        for node in new:
            if node.id not in initial:
                pending.append(materialize(node))
                continue
            if pending:
                if node.id not in positions or (previous is not None and
                        (previous not in positions or positions[previous] >= positions[node.id])):
                    raise DraftConflict(path + '.' + node.id)
                groups[node.id] = pending
                pending = []
            previous = node.id
        if groups:
            target[:] = [x for n in target for x in (*groups.get(n.id, ()), n)]
        target.extend(pending)

    insertions(base.documents, result.documents, draft.documents, 'documents')
    for key, old in initial.items():
        if key in removed:
            continue
        new = proposed[key]
        node = current.get(key)
        if node is None or type(old) is not type(node) or getattr(old,'kind',None) != getattr(node,'kind',None):
            if old != new:
                raise DraftConflict(key)
            continue
        if isinstance(old, ScriptDocument):
            insertions(old.sections,node.sections,new.sections,key)
            if old.includes != new.includes:
                if new.includes[:len(old.includes)] != old.includes:
                    raise DraftConflict(key+'.includes')
                for name in new.includes[len(old.includes):]:
                    if name not in node.includes:
                        node.includes.append(name)
            continue
        if isinstance(old, Section):
            insertions(old.blocks,node.blocks,new.blocks,key)
            node.name = merge_value(old.name,node.name,new.name,key+'.name')
        elif isinstance(old, Block):
            for branch, children in new.branches.items():
                before = old.branches.get(branch, [])
                if before == children:
                    continue
                if branch in old.branches and branch not in node.branches:
                    raise DraftConflict(key+'.'+branch)
                insertions(before,node.branches.setdefault(branch,[]),children,key+'.'+branch)
        node.comment = merge_value(old.comment,node.comment,new.comment,key+'.comment')
        if old.args != new.args:
            if old.kind == 'var':
                old, new = deepcopy(old), deepcopy(new)
                for variable in (old, node, new):
                    reconcile_variable_cache(variable)
            node.args = merge_value(old.args,node.args,new.args,key+'.args')
    final = index(result)
    if removed & final.keys() or (proposed.keys() - initial.keys()) - final.keys():
        raise DraftConflict("blocks")
    names = [doc.name.casefold() for doc in result.documents]
    if len(names) != len(set(names)):
        raise DraftConflict('documents.name')
    return result
