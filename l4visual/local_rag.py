"""Local lexical retrieval. Only packaged, reviewed strings can become model context."""
from collections import Counter
from hashlib import sha256
from contextlib import closing
import os
from pathlib import Path
import re
import sqlite3
from threading import local

from .ai_capabilities import access, creates_ems_file
from .catalog import Catalog
from .catalog_info import method_rows, UNCERTAIN_RECEIVER
from .official_docs import official_functions, official_events
from .event_metadata import EVENT_FIELDS
from .netprop_catalog import load_netprops, runtime_property_name
from .utility_blocks import UTILITY_BLOCKS, utility_contract, utility_matches

# Trusted subjects and relationships. A match describes an option, not a request to add it.
ALIASES = {
    'tostring': '转换为字符串 转字符串 数字转文本',
    'tointeger': '转整数 转整型 取整 字符串转整数',
    'tointeger_base': '进制转换 二进制 八进制 十六进制 radix',
    'tofloat': '转浮点数 转小数 字符串转浮点',
    'tochar': '字符码转字符 ASCII',
    'tobool': '转布尔值 转布尔',
    'typeof': '类型查询 查询类型 判断类型',
    'projectscope': '命名空间冲突 独立命名空间 脚本冲突 全局冲突 模组冲突 命名隔离 多个mod l4vp_utils',
    'playerstate': '挣脱 连按 玩家状态 按玩家 独立计数 位打包 按槽位',
    'tablewrite': '按玩家 按实体 记录次数 挣脱次数 独立计数 表写入 写入表 写入器 作用域写入 写入作用域 动态键 rawset scriptscope',
    'stringtofile': '保存配置 写入配置 写配置 写入文件 写文件',
    'entfire': '实体输入 触发实体 开门 关门',
    'hasoutput': '检查输出 是否有输出',
    'getoutputtable': '读取输出 输出表',
    'getclientconvarvalue': '客户端变量 客户端参数',
    'spawnentityfromtable': '创建实体 生成实体',
    'precacheentityfromtable': '预缓存实体 预加载实体',
    'addthinktoent': '挂接思考 挂载思考',
    'sendtoconsole': '控制台命令 控制台指令',
    'filetostring': '配置文件 读取配置 读配置 配置文本 config.txt config.ini ems',
    'entity_shoved': '推牛 推人 推开 推搡 被推 推特感 右键推 shove shoved',
    'charger': '牛冲 牛撞 牛推 推牛 铁臂 charger',
    'pills_used': '止痛药 吃药 服药 药丸 服用者 pills',
    'player_hurt': '玩家受伤 受伤 受击 伤害加成 受伤者 扣血 hurt',
    'infected_hurt': '普通感染者 普感 小僵尸 小丧尸',
    'round_start': '回合开始 开局 开场 roundstart',
    'round_end': '回合结束 结束回合',
    'player_spawn': '出生 重生 复活 spawn',
    'map_transition': '换图 过图 跨图 切图',
    'think': '计时器 定时器 定时 每隔 每秒 循环计数 timer interval',
    'includescript': '公共函数 公用函数 跨脚本 加载脚本 引入脚本 公共库 include utility.nut',
    'getplayername': '玩家名 名字 昵称 姓名 名称',
    'm_ihealth': '当前血量 生命值 血量',
    'stagger': '踉跄 击退 硬直',
    'claim_window': '防重入 重入保护 限频 冷却 去重 cooldown',
    'string_contains': '子串 字符串包含 查找字符串 substring',
    'isadrenalineactive': '肾上腺素 加速状态',
    'melee': '近战 砍中 砍杀',
    'traceline': '射线 视线 瞄准',
    'scriptscope': '独立计数 各自累计 实体作用域',
    'heal_success': '治疗成功 包扎完成',
    'revive_success': '扶起 救起 拉起',
}
RELATED = {
    'filetostring': 'parse_config config_number',
    'entity_shoved': 'EntIndexToHScript IsPlayer IsValid',
    'charger': 'GetZombieType IsPlayer',
    'pills_used': 'GetPlayerFromUserID',
    'player_hurt': 'GetPlayerFromUserID',
    'player_spawn': 'GetPlayerFromUserID',
    'infected_hurt': 'EntIndexToHScript',
    'melee': 'player_hurt infected_hurt claim_window',
    'map_transition': 'SaveTable RestoreTable round_start_post_nav',
}
# S is reserved for separately reviewed, game-proven records. Tests verify patterns, never whole mods.
PATTERNS = [
    ('create_config', 'stringtofile', 'catalog:Globals.StringToFile',
     'StringToFile creates missing folders and the file under left4dead2/ems/ at game runtime. Existing content is overwritten. For requested first-run defaults use FileToString on the same path first. Only in the missing-file branch (cfgText == null) use call {"function":"StringToFile","parameters":[{"kind":"literal","value":"mod/config.txt"},{"kind":"literal","value":"debug=0"}]}. No output. Keep defaults in memory and preserve existing files, including empty ones.'),
    ('projectscope', 'projectscope', 'editor:runtime_scope',
     'The exporter qualifies managed names, helper tables, events and auto Think entities with a stable project ID. Keep logical names like MyScript in blocks. Do not hardcode the prefix or replace shared globals. Re-export older mods.'),
    ('playerstate', 'playerstate', 'editor:member',
     'Use namespace Tables keyed by player handle with rawin and member. Track controller, attempts, held and nextTry. Initialize on capture, reset on release or controller change and clear tables at round_start. Count only a fresh press. Compare Time() with nextTry, never pack slots or ticks.'),
    ('tablewrite', 'tablewrite', 'blocks:member',
     'Use var container_type=Table value={"kind":"table","items":{}} named marks, namespace auto for persistent state. For entity scope use var container_type=ScriptScope value=validEntity and check scope != null. Use member args={"target":{"kind":"index","base":"marks","index":"player"},"value":1} to create or replace. Use returned variable path. For fixed keys use literal strings. Check rawin(target,key) before reading the same index or +=. Reset per player on release. No rawset or bit packing.'),
    ('config', 'filetostring', 'catalog:FileToString',
     'Read once at round_start with call {"function":"FileToString","parameters":[{"kind":"literal","value":"mod/config.txt"}],"output":"configText"}. Use the requested EMS-relative path. Then utility operation=parse_config value=configText output=cfg; utility operation=config_number value=cfg parameters=[{"kind":"literal","value":"key"},0.5] output=n. Assign n to a declared setting, clamp it and keep the original default each round. No raw or dynamic code. Only save on explicit request with StringToFile to a fixed EMS subfolder.'),
    ('include', 'includescript', 'tests/test_mod_scenarios.py#R1',
     'create_script name=library.nut (use requested path). include_script document_id=entry.id target_id=library.id. create_section document_id=library.id kind=function name=Announce args={"params":[],"return_type":"void"}. Add its body under section.id. Then call Announce from the event in entry. No init call.'),
    ('player', 'player_hurt player_spawn', 'tests/test_mod_scenarios.py#R2',
     'Event body: if {"condition":"\\"userid\\" in env"} then inside its body call {"function":"GetPlayerFromUserID","parameters":["env.userid"],"output":"p"}. Add if {"condition":"p != null"} then player methods in that body. Absent key or disconnected player must not dereference.'),
    ('timer', 'think', 'tests/test_mod_scenarios.py#R3',
     'Initialize once in init: var {"name":"ticks","value":0,"scope":"auto"}. create_section kind=think name=Tick args={"auto_attach":true,"interval":0.5,"entity_name":"timer"}. Inside Tick: assign {"target":"ticks","assignment":"+=","value":1}. Adapt interval and step. Generator adds the interval return and attachment.'),
    ('state', 'scriptscope', 'tests/test_mod_scenarios.py#R4',
     'Use one ScriptScope per valid entity. Initialize only missing members, increment before checking exact threshold. Test interleaved entities.'),
    ('transition', 'map_transition', 'tests/test_mod_scenarios.py#R6',
     'SaveTable on map_transition and RestoreTable into an initialized table on round_start_post_nav with identical keys. Missing save must work.'),
    ('consumer', 'pills_used', 'catalog:pills_used',
     'Check if {"condition":"\\"subject\\" in env"} then call {"function":"GetPlayerFromUserID","parameters":["env.subject"],"output":"p"} inside it. Only use p inside if {"condition":"p != null"}. userid may be the holder.'),
    ('name', 'getplayername', 'catalog:CTerrorPlayer.GetPlayerName',
     'After guarding p, method {"target":"p","owner":"CTerrorPlayer","method":"GetPlayerName","parameters":[],"output":"who"} then call {"function":"printl","parameters":["who"]} if requested.'),
    ('shove', 'entity_shoved', 'catalog:entity_shoved',
     'Target only: call {"function":"EntIndexToHScript","parameters":["env.entityid"],"output":"p"}. In if p != null, method IsValid output valid; in if valid, method IsPlayer output player. Both owner CBaseEntity. Only then use player methods. Do not resolve attacker unless needed.'),
    ('charger', 'charger', 'catalog:CTerrorPlayer.GetZombieType',
     'After IsPlayer, method {"target":"p","owner":"CTerrorPlayer","method":"GetZombieType","parameters":[],"output":"z"}; Charger condition z == 6.'),
    ('ray', 'traceline', 'examples/TraceLine_Statement_Demo.l4vp',
     'Native TraceLine takes a table, returns bool and updates that table. Check for optional output keys before reading. Use an unquoted integer mask (default 33579137). Combine CONTENTS bits with OR. Drag the standalone trace result into trace_hit or trace_pos.'),
]
# Full content fingerprints. No filename, local comment, script text or user-defined identifier is indexed.
CURATED = {
    'ef2be7bb4fc822b3087989e147955e9b3f2a89fdf19b84b7687dc645fb75b6fd':
        ('C','player_hurt','Missing entity guard: a present userid can resolve to null.'),
    'ba96efc3534c3328236da215f73f999e3176dd971ca8f11946d439b1239ab5dc':
        ('C','revive_success','Experimental dependency QUICK_REVIVE must not be assumed installed.'),
    '1d70fcbdce256b76d71dab8483cb25dfd8299d4d5313d4c13eabe324c3c5a200':
        ('B','vslib','External VSLib dependency requires separate confirmation.'),
    'a423877dcd20103f33f7856546b8c8aaf14b98b897c228388a9ab20e6d339aef':
        ('B','scriptscope','Test independent counters with interleaved targets.'),
    '9e5780921fd2180b38fbc40408eea7a52e8d2cdec00abcddf592ad1822bc7161':
        ('B','map_transition','Check fresh start separately from restore after transition.'),
    'fcbf8ce8b934a355546aaf09183b297157a0f8c677b18e9504b0ec34ebc185f8':
        ('B','round_start player_hurt','Check callback timing independently of numeric settings.'),
}


def scan_mods(root):
    """Explicit offline inventory. Deduplicate content and retain only known event keys."""
    seen = {}
    for parent, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = [d for d in dirs if d not in ('.git','node_modules','__pycache__')
                   and (Path(parent)/d).resolve() != Path(__file__).resolve().parents[1]
                   and not getattr(os.path,'isjunction',lambda p:False)(Path(parent)/d)]
        for name in files:
            if not name.lower().endswith('.nut'):
                continue
            path = Path(parent)/name
            if path.is_symlink() or path.stat().st_size > 2_000_000:
                continue
            data = path.read_bytes()
            digest = sha256(data).hexdigest()
            if digest not in seen:
                found = re.findall(r'OnGameEvent_([a-z0-9_]+)',data.decode('utf8','ignore'))
                grade = CURATED[digest][0] if digest in CURATED else 'B'
                seen[digest] = dict(digest=digest, copies=0, grade=grade,
                                    events=sorted(set(found).intersection(EVENT_FIELDS)))
            seen[digest]['copies'] += 1
    return sorted(seen.values(),key=lambda x:x['digest'])


def inventory_path():
    return Path(os.environ.get("LOCALAPPDATA", Path.home()/".local/share")) / "L4Visual" / "mod-events.sqlite3"


def save_inventory(rows, path=None):
    """Local provenance only. Replacing an inventory never promotes a script."""
    path = path or inventory_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS mods(digest TEXT PRIMARY KEY,grade TEXT,copies INTEGER)")
        db.execute("CREATE TABLE IF NOT EXISTS mentions(event TEXT,digest TEXT,PRIMARY KEY(event,digest))")
        db.execute("DELETE FROM mentions")
        db.execute("DELETE FROM mods")
        db.executemany("INSERT INTO mods VALUES(?,?,?)", ((r["digest"],r["grade"],r["copies"]) for r in rows))
        db.executemany("INSERT INTO mentions VALUES(?,?)",
                       ((event,r["digest"]) for r in rows for event in r["events"]))


def workspace_matches(question, path=None):
    """Display local match counts only. Never add them to a provider message."""
    path = path or inventory_path()
    direct, related = terms(question)
    events = (direct | related).intersection(EVENT_FIELDS)
    if not events or not path.is_file():
        return {}
    placeholders = ",".join("?" for _ in events)
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True,timeout=0.1)) as db:
            return dict(db.execute("SELECT grade,COUNT(DISTINCT digest) FROM mentions JOIN mods USING(digest) "
                                   f"WHERE event IN ({placeholders}) AND grade IN ('B','C') GROUP BY grade",tuple(events)))
    except sqlite3.Error:
        return {}


def records():
    for key, tags, source, text in PATTERNS:
        yield 'pattern', key, tags, 'A', source, text
    for digest,(grade,tags,text) in CURATED.items():
        yield ('warning' if grade=='C' else 'case'), digest[:12], tags, grade, 'mod:'+digest[:12], text
    docs = official_events()
    for event,fields in EVENT_FIELDS.items():
        yield 'event', event, event, 'A' if event in docs else 'B', 'catalog:'+event, event+'('+','.join(fields)+')'
    catalog = Catalog()
    try:
        docs = official_functions()
        for row in method_rows(catalog):
            name = row['owner']+'.'+row['name']
            documented = docs.get(name,{}).get("description")
            uncertain = row['owner']=='Quaternion' and row['name'] in UNCERTAIN_RECEIVER
            grade = 'A' if documented and not uncertain else 'B'
            rule = access(row['owner'],row['name'])
            status = rule['status']
            target = ' target='+rule['target'] if 'target' in rule else ''
            hint = ' '+rule.get('hint','')
            signature = docs.get(name,{}).get('signature') or row['name']+'('+row['parameters']+')->'+row['returns']
            route = status + ' ' + rule['kind'] + target
            if status in ('restricted','structured'):
                route = status
                signature = row['name']
            yield 'api',name,row['name'],grade,'catalog:'+name,(
                row['owner']+'.'+row['name']+' ['+route+'] '+signature+hint)
    finally:
        catalog.close()
    for owner, cls in load_netprops().items():
        for prop in cls['props']:
            field = runtime_property_name(prop['name'])
            name = owner+'.'+field
            yield 'netprop',name,field,'A','netprops:'+name,name+' '+prop['type']+' (declaring class; verify writes)'
    for op, info in UTILITY_BLOCKS.items():
        spec = utility_contract(op)
        params = ','.join(p['name']+':'+p['type'] for p in spec['parameters'])
        body = (f"kind=utility operation={op} value={spec['value']} parameters=[{params}]"
                f" -> {spec['returns']}. {spec['ai_access'].get('hint') or info['description_en']}")
        yield 'utility',op,op,'A','utility:'+op,body

_state = local()


def index():
    if not hasattr(_state,'db'):
        db = sqlite3.connect(':memory:')
        db.row_factory = sqlite3.Row
        db.execute("""CREATE VIRTUAL TABLE docs USING fts5(kind UNINDEXED, name, tags,
                    grade UNINDEXED, source UNINDEXED, body UNINDEXED, tokenize="unicode61 tokenchars '_'")""")
        db.executemany("INSERT INTO docs VALUES(?,?,?,?,?,?)", records())
        db.commit()
        _state.db = db
    return _state.db


def terms(question):
    text = question.casefold()[:8192]
    words = re.findall(r'[a-z_][a-z_0-9]{1,75}',text)
    direct = {w.removeprefix('ongameevent_') for w in words[:48]}
    for name, synonyms in ALIASES.items():
        if any(s in text if not s.isascii() or '.' in s else s in direct for s in synonyms.split()):
            direct.add(name)
    if creates_ems_file(text):
        direct.add('stringtofile')
    if op := utility_matches(text):
        direct.add(op)
    for op, info in UTILITY_BLOCKS.items():
        if op.replace('_','') in direct or info['zh'].casefold() in text:
            direct.add(op)
    related = {term.lower() for name in direct for term in RELATED.get(name,'').split()}
    return direct,related-direct


def retrieve(question):
    direct, related = terms(question)
    if not direct:
        return []
    match = ' OR '.join('"'+t+'"' for t in sorted(direct|related))
    found = []
    for row in index().execute('SELECT *,bm25(docs) AS relevance FROM docs WHERE docs MATCH ? ORDER BY relevance LIMIT 160',(match,)):
        tags = set(row['tags'].casefold().split())
        if not tags.intersection(direct|related):
            continue
        score = 4 if tags.intersection(direct) else 0
        if row['kind']=='utility' and row['name'] in direct:
            score += 8
        if row['kind']=='api' and tags.intersection(direct) and ('[restricted]' in row['body'] or '[structured]' in row['body'] or '[guarded ' in row['body']):
            score += 10
        score += dict(pattern=10,warning=6,event=4,case=0,utility=4,netprop=3,api=2)[row['kind']]
        if row['kind']=='pattern' and row['name']=='name':
            score -= 2
        if row['name'].split('.')[0].lower() in direct:
            score += 1
        found.append((-score,row['relevance'],row['name'],dict(row)))
    return [item[-1] for item in sorted(found,key=lambda x:x[:3])]


def context_for(question, budget=2400):
    try:
        rows = retrieve(question)
    except sqlite3.Error:
        return '', []
    if not rows:
        return '', []
    header = ('Local retrieval: A=reference or tested pattern, B=unverified clue only, C=pitfall only. '
              'Use only relevant parts. Patterns below count as slot inspection. Do not re-list known schemas. '
              'Use add_block(parent_id,kind,args). For events add kind=event args={"event":"EVENT","env":"env"} '
              'under existing events section. Its returned id is the body parent. if args={"condition":"p != null"} '
              'also returns a body parent. Omit index. Batch siblings with known parents in execution order. '
              'Use actual returned IDs. Calls: kind=call args={"function":"printl","parameters":[{"kind":"literal","value":"text"}]}. '
              'For variables use parameters=["ticks"]. Methods take target,owner,method,parameters,output. No read_context needed for a known empty parent. '
              'Once complete check_draft once and finish if clean.')
    parts, sources, seen = [header], [], set()
    for row in rows:
        if len(sources)>=8:
            break
        key = row['kind'], row['name'].split('.')[-1]
        if key in seen:
            continue
        line = '['+row['grade']+' '+row['kind']+'] '+row['body']
        if len('\n'.join(parts+[line]).encode()) > budget:
            continue
        seen.add(key)
        parts.append(line)
        sources.append(row['grade']+' '+row['kind']+' '+row['source'])
    return ('\n'.join(parts) if sources else ''), sources


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace',type=Path)
    parser.add_argument('--query')
    parser.add_argument('--save', action='store_true', help='Replace the local event inventory from --workspace')
    args = parser.parse_args()
    if args.workspace:
        if not args.workspace.is_dir():
            parser.error('Workspace folder not found')
        rows = scan_mods(args.workspace)
        print("Files",sum(r['copies'] for r in rows),"Unique",len(rows),"Grades",dict(Counter(r['grade'] for r in rows)))
        if args.save:
            save_inventory(rows)
    if args.query:
        print(context_for(args.query))
        print('Local matches only', workspace_matches(args.query))
