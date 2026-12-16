"""Qualify editor-owned root slots at export, leaving engine API names alone."""
import re

# Keep string data, comments and instance members intact. The generator emits
# one declaration per statement and braces on their own lines.
_TOKEN = re.compile(r'''//[^\n]*|/\*.*?\*/|@"(?:""|[^"])*"|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|::|[A-Za-z_]\w*|\s+|.''',re.S)
_ENGINE = {'Precache','OnPostSpawn','OnGameplayStart','OnActivate','Update',
           'AllowTakeDamage','DirectorOptions','MutationOptions','MutationState',
           'DirectorScript','SessionOptions','SessionState','GetNextStage',
           'OnShutdown','OnMapSpawn','OnGameEvent','OnScriptEvent'}


def names(project):
    result = {'L4VP_Utils'}
    for doc in project.documents:
        for section in doc.sections:
            if section.kind == 'data' and section.args.get('source_id'):
                continue
            if section.kind in ('function','think','namespace','data','events'):
                result.add(section.args.get('owner') or section.name)
            if section.kind in ('init','data','namespace'):
                for b in section.blocks:
                    if b.kind=='var' and section.kind=='init' and b.args.get('scope','auto') in ('root','auto'):
                        result.add(b.args.get('name'))
                    if b.args.get('output'):
                        result.add(b.args['output'])
            pending = list(section.blocks)
            while pending:
                block = pending.pop()
                if block.kind=='var' and block.args.get('scope')=='root':
                    result.add(block.args.get('name'))
                for children in block.branches.values():
                    pending.extend(children)
    return result - _ENGINE


def isolate(source, project):
    root = project.runtime_namespace
    owned = names(project)
    tokens = _TOKEN.findall(source)
    significant = [i for i,t in enumerate(tokens) if not t.isspace() and not t.startswith(('//','/*'))]
    scopes = [set()]
    tables = [False]
    params = set()
    header = None
    previous = ''
    for pos,i in enumerate(significant):
        t = tokens[i]
        following = tokens[significant[pos+1]] if pos+1<len(significant) else ''
        if t == '{':
            tables.append(previous in ('=', '<-', '(', ',', '[', 'return'))
            scopes.append(params)
            params = set()
        elif t == '}' and len(scopes)>1:
            scopes.pop()
            tables.pop()
        elif t in ('function','foreach','catch'):
            header = t
        elif header and t in (')','in'):
            header = None
        elif previous == 'local':
            scopes[-1].add(t)
        elif header and t.isidentifier():
            params.add(t)
        elif t in owned and previous != '.':
            if previous == '::':
                tokens[i] = root+'.'+t
            elif tables[-1] and previous in ('{',',') and following=='=':
                pass  # table literal field
            elif not any(t in s for s in scopes):
                tokens[i] = '::'+root+'.'+t
        previous = t
    code = ''.join(tokens)
    prefix = f'if (!getroottable().rawin("{root}")) ::{root} <- {{}};\n'
    # Included files may contribute different methods to the same table.
    for name in ('L4VP_Utils', *sorted({s.name for d in project.documents for s in d.sections
                                      if s.kind=='namespace'} | {s.args['owner'] for d in project.documents
                                      for s in d.sections if s.args.get('owner')})):
        if not re.fullmatch(r'[A-Za-z_]\w*',name):
            continue
        line = f'::{root}.{name} <- {{}};'
        code = re.sub('^'+re.escape(line)+'$',f'if (!::{root}.rawin("{name}")) '+line,code,flags=re.M)
    lines=code.splitlines(keepends=True)
    return ''.join(lines[:2])+prefix+''.join(lines[2:])
