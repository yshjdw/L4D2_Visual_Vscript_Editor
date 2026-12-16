"""Imported Valve/AlliedModders documentation with curated signature corrections."""
import json
from functools import lru_cache
from pathlib import Path
_RESOURCE=Path(__file__).resolve().parent.parent/'resources'
@lru_cache(maxsize=1)
def official_functions():
    with (_RESOURCE/'official_functions.json').open(encoding='utf-8') as inp:
        docs = json.load(inp)
    # Preserve the original page snapshot on disk. The original importer
    # treated default expressions as parameter names (e.g. "scope = null").
    for key, doc in docs.items():
        signature = doc['signature']
        if key == 'Vector.Cross':
            doc['source_signature'] = signature
            doc['returns'] = 'Vector'
            doc['signature'] = signature.replace('float Cross(', 'Vector Cross(')
        if key == 'Globals.DebugDrawLine':
            doc['source_signature'] = signature
            doc['signature'] = signature = signature.replace("blue'", "blue")
        if '=' in signature or key == 'Globals.DebugDrawLine':
            args = signature.partition('(')[2].rpartition(')')[0].split(',')
            if len(args) != len(doc['parameters']):
                raise ValueError('Check parameter extraction for '+key)
            for raw, param in zip(args,doc['parameters']):
                decl, sep, default = raw.partition('=')
                head, _, name = decl.strip().rpartition(' ')
                param.update(name=name,type=head or 'any')
                if sep:
                    param.update(default=default.strip(),optional=True)
    return docs
@lru_cache(maxsize=1)
def official_events():
    with (_RESOURCE/'official_events.json').open(encoding='utf-8') as inp:return json.load(inp)
def payload_fields(name):
    """Exclude event delivery flags while retaining the raw import for audit."""
    return [p for p in official_events().get(name,{}).get('fields',[])
            if not (p['name']=='reliable' and p['type']=='1')]


def event_fields(name):
    doc=official_events().get(name)
    return [field['name'] for field in payload_fields(name)] if doc is not None else None
@lru_cache(maxsize=1)
def event_field_translations():
    with (_RESOURCE/'event_field_help_zh.json').open(encoding='utf-8') as inp:
        return json.load(inp)


def event_field_help(name, field, language=None):
    from .catalog_notes import editor_note
    note = editor_note(name,language) if field in event_field_translations().get(name,{}) else ''
    return _event_field_help(name,field,language) + ('\n'+note if note else '')


def _event_field_help(name, field, language=None):
    """Event-specific bilingual field help; unknown fields are never invented."""
    from .display_profile import current_profile
    language=language or current_profile().language
    item=event_field_translations().get(name,{}).get(field)
    if item is None:
        return (f'{name}.env.{field} — '+
                ('No such field is documented for this event.' if language=='en'
                 else '该事件文档没有收录这个成员。'))
    english=item['en'].strip()
    chinese=item['zh'].strip()
    typ=item['type']
    status=item['source']
    if language=='en':
        return (f'{name}.env.{field} ({typ})\n'
                +(english if english else 'Inferred from field name: '+item.get('en_inferred','')+'\nThe source document does not explain this field.'))
    if status=='inferred':
        return (f'{name}.env.{field} ({typ})\n'
                +'根据字段名推断：'+chinese+'\n原始文档未说明该字段的具体含义。')
    if status=='source_inferred':
        return (f'{name}.env.{field} ({typ})\n'
                +'字段名推断：'+chinese+'\nOriginal: '+english)
    return f'{name}.env.{field} ({typ})\n{chinese}\nOriginal: {english}'
