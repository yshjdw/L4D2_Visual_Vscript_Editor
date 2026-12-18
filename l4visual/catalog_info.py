"""Shared catalog descriptions for the desktop and model. No inferred runtime guarantees."""
from .catalog_notes import editor_note
from .display_profile import current_profile
from .expressions import GLOBAL_OBJECTS, parse_signature
from .netprop_catalog import load_netprops, list_properties, runtime_property_name
from .official_docs import official_events, official_functions, payload_fields

from .ai_capabilities import creates_ems_file, access, UNCERTAIN_RECEIVER, VECTOR_GROUP, VECTOR_NAMES


def tr(zh, en):
    return en if current_profile().language == 'en' else zh


def method_info(record):
    owner, name = record['owner'], record['name']
    key = owner + '.' + name
    docs = official_functions()
    doc = docs.get(key) or (docs.get('Globals.'+name) if owner=='Global' else None)
    row = {**record, **(doc or {}), 'kind':'api'}
    row['parameters'] = row.get('parameters',[]) if doc else parse_signature(record.get('parameters'))
    if not doc:
        args = ', '.join(p['type']+' '+p['name'] for p in row['parameters'])
        row['signature'] = f"{row.get('returns','unknown')} {name}({args})"
    row['ai_access'] = access(row['owner'],name)
    row['receiver'] = ('' if owner in ('Global','Globals','Strings','Math')
                       else GLOBAL_OBJECTS.get(owner, '<'+owner+'>'))
    row['evidence'] = 'documented' if row.get('description') else 'signature_only'
    if not row.get('description'):
        row['description'] = tr('仅收录签名。具体行为、失败返回值及副作用未核实。',
                                'Signature only. Behavior, failure values and side effects are unverified.')
    if note := editor_note(row['owner']+'.'+name):
        row['editor_note'] = note
    if owner == 'Quaternion' and name in UNCERTAIN_RECEIVER:
        row['receiver'] = None
        row['editor_note'] = tr('资料分组可疑。请在当前模式核对函数所在的脚本作用域，不要据此生成四元数方法调用。',
                                'Unverified grouping. Check the script scope in the current mode. Do not infer a quaternion method call.')
    return row


def method_rows(catalog, query=''):
    """Compact records for the palette, drag payloads and offline browser."""
    prefix, _, word = query.strip().rpartition('.')
    seen = set()
    for raw in catalog.methods(word):
        row = method_info(raw)
        if prefix and not (row['owner']==VECTOR_GROUP and prefix in VECTOR_NAMES) and prefix.lower() not in (raw['owner'].lower(),row['owner'].lower(),(row['receiver'] or '').lower()):
            continue
        key = row['owner'],row['name']
        if key in seen:
            continue
        seen.add(key)
        yield dict(owner=row['owner'],name=row['name'],returns=row['returns'],source=row['source'],
                   parameters=','.join(p['name']+':'+p['type'] for p in row['parameters']))


def event_info(record):
    name = record['name']
    doc = official_events().get(name,{})
    fields = payload_fields(name) if doc else [
        dict(name=k.strip(), type='unknown', description='') for k in record.get('fields','').split(',') if k.strip()]
    result = {**record, **doc, 'kind':'event', 'signature':f'OnGameEvent_{name}(env)',
              'fields':[{**p,'evidence':'documented' if p['description'] else 'undocumented'} for p in fields]}
    result['evidence'] = ('documented' if doc.get('description') else 'schema_only') if doc else 'legacy'
    if not doc:
        result['description'] = tr('旧版索引保留的事件。字段和触发时机需在游戏内核对。',
                                   'Legacy index entry. Verify fields and trigger in game.')
    elif not doc.get('description'):
        result['description'] = tr('原资料没有说明触发条件。请记录实际回调并检查字段是否存在。',
                                   'Trigger not documented. Log the callback and check field presence.')
    if note := editor_note(name):
        result['editor_note'] = note
    return result


def prop_info(cls, prop):
    path = prop.get('document_path',prop['name'])
    name = runtime_property_name(path)
    declaring = prop.get('declaring_class',cls)
    kind = prop['type']
    detail = kind
    if kind=='array':
        detail = f"{prop.get('element_type','?')}[{prop.get('length','?')}]"
    message = f"{cls} / {name} · {detail}\n" + tr('声明类','Declared by') + f' {declaring} · {path}'
    if 'offset' in prop:
        message += ' · '+tr('偏移','Offset')+' '+str(prop['offset'])
    if kind=='array':
        message += tr('。使用数组接口，先核对索引范围。','. Use an array accessor and check index bounds.')
    if name.startswith('m_h') and kind=='integer':
        message += tr('。名称提示可能是句柄。先核对类型，不要把存储整数当成用户 ID。',
                      '. Name suggests a handle. Verify its type. Never assume a stored integer is a user ID.')
    if name in ('m_healthBuffer','m_healthBufferTime'):
        message += tr('。查询幸存者当前临时生命值优先使用 GetHealthBuffer()。',
                      '. Prefer GetHealthBuffer() for current temporary survivor health.')
    if not kind.isalpha():
        message += tr('。未知类型编码，不推断访问器。','. Unknown type code. Accessor unverified.')
    message += tr('。网络表记录不能证明可写。','. SendTable metadata does not establish writability.')
    return {**prop,'name':name,'document_path':path,'table':cls,'declaring_class':declaring,
            'kind':'netprop','description':message,'evidence':'schema_only',
            'source':'resources/netprops_2024.json'}


def search(catalog, query, category, limit):
    prefix, _, word = query.strip().rpartition('.')
    if word.lower().startswith('ongameevent_'):
        word = word[len('OnGameEvent_'):]
    if not word:
        raise ValueError('Missing symbol')
    rows = []
    exact = None
    if category in ('all','api'):
        rows.extend(method_info(r) for r in method_rows(catalog,query))
        if not rows and creates_ems_file(query):
            rows.extend(method_info(r) for r in method_rows(catalog,'StringToFile'))
    if not prefix and category in ('all','event'):
        rows.extend(event_info(r) for r in catalog.events(word))
    if category in ('all','netprop'):
        classes = load_netprops()
        first, dot, suffix = query.partition('.')
        cls = next((k for k,v in classes.items() if dot and first.lower() in
                    (k.lower(),v['sendtable'].lower())),None)
        if cls:
            rows.extend(prop_info(cls,p) for p in list_properties(cls,suffix))
        else:
            for owner,data in classes.items():
                for p in data['props']:
                    if query.lower() in p['name'].lower():
                        rows.append(prop_info(owner,p))
    if category in ('all','utility'):
        from .utility_blocks import UTILITY_BLOCKS, utility_contract, utility_matches
        exact = utility_matches(query)
        for op,info in UTILITY_BLOCKS.items():
            if op == exact or (not prefix and word.lower() in (op+' '+info['zh']+' '+info['en']+' '+info['professional']).lower()):
                rows.append(dict(kind='utility',name=op,source='l4visual/utility_blocks.py',
                    description=tr(info['description'],info['description_en']), **utility_contract(op),
                    evidence='editor_wrapper', label=tr(info['zh'],info['en'])))
    rows.sort(key=lambda r:(r['name'].lower()!=word.lower() and not (r['kind']=='utility' and r['name']==exact),
                            (r['kind']!='utility' if exact == word.lower() else r['kind']=='utility'),
                            r['evidence'] not in ('documented','editor_wrapper')))
    return rows[:limit]
