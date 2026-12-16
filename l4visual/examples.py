"""Built-in projects are rebuilt on each opening and have no backing user file."""
from dataclasses import dataclass

from .expressions import as_embedded
from .models import Block, Project, ScriptDocument, Section


@dataclass
class Example:
    project: Project
    purpose: str
    blocks: str
    trigger: str
    expected: str


def _reference(block, suffix=''):
    name = block.args.get('env') or block.args.get('output') or block.args['name']
    return {'kind': 'variable_ref', 'symbol_id': block.id, 'name': name, 'path': name + suffix}


def _print(value, comment=''):
    return Block('call', {'function': 'printl', 'parameters': [value], 'output': '',
                          'parameter_specs': [{'name': 'message', 'type': 'any'}],
                          'return_type': 'void'}, comment=comment)


def builtin_examples(language='en') -> list[Example]:
    def tr(en, zh):
        return zh if language == 'zh' else en

    def init(*blocks, x=700, y=40, comment=''):
        return Section('init', tr('File initialization', '文件初始化'), list(blocks),
                       x=x, y=y, comment=comment)

    def example(title, purpose, blocks, trigger, expected, sections, library=None):
        sections[0].comment = trigger + '\n' + expected
        entry = ScriptDocument('director_base_addon.nut', sections)
        project = Project(title, sections[0].name if sections[0].kind == 'events' else 'DemoEvents', [entry])
        if library:
            entry.includes.append(library.name)
            project.documents.append(library)
        return Example(project, purpose, blocks, trigger, expected)

    start = Block('event', {'event': 'round_start', 'env': 'env'}, {'body': [
        _print('"ROUND START"', tr('Change the quoted message to customize the log.',
                                   '修改引号内的文字即可更换日志内容。')),
    ]})
    rounds = example(
        tr('Round start log', '回合开始日志'),
        tr('Run a callback once at the start of each round.', '学习在每个回合开始时执行一次回调。'),
        'round_start · printl',
        tr('Start a new round.', '开始一个新回合。'),
        tr('The console prints ROUND START once.', '控制台输出一次 ROUND START。'),
        [Section('events', 'RoundLogEvents', [start]), init()],
    )

    hurt = Block('event', {'event': 'player_hurt', 'env': 'env'})
    lookup = Block('call', {
        'function': 'GetPlayerFromUserID', 'parameters': [_reference(hurt, '.userid')],
        'parameter_specs': [{'name': 'userid', 'type': 'int'}], 'output': 'player', 'return_type': 'hscript',
    }, comment=tr('userid identifies the hurt player.', 'userid 对应受伤的玩家。'))
    name = Block('method', {'target': _reference(lookup), 'owner': 'CTerrorPlayer',
                            'method': 'GetPlayerName', 'parameters': [], 'output': 'playerName',
                            'return_type': 'string'})
    found = Block('if', {'condition': as_embedded(Block('operator', {
        'left': _reference(lookup), 'operator': '!=', 'right': 'null',
    }))}, {'body': [name, _print(_reference(name))]},
        comment=tr('Skip a player who has already left.', '玩家已离开时跳过。'))
    has_id = as_embedded(Block('rawin', {'target': _reference(hurt), 'key': '"userid"'}))
    hurt.branches['body'] = [Block('if', {'condition': has_id}, {'body': [lookup, found]},
                                  comment=tr('Check the field before reading it.', '先检查事件是否包含该字段。'))]
    players = example(
        tr('Find a hurt player', '查找受伤玩家'),
        tr('Read the event field and check the player before calling a method.',
           '读取事件字段，确认玩家存在后再调用方法。'),
        'player_hurt · rawin · if · GetPlayerFromUserID · GetPlayerName · printl',
        tr('Watch the console when a player takes damage.', '玩家受伤时观察控制台。'),
        tr('Only the hurt player’s name appears. Missing players are skipped.',
           '只输出受伤玩家的名字，找不到玩家时跳过。'),
        [Section('events', 'PlayerLookupEvents', [hurt]), init(x=980)],
    )

    counter = Block('var', {'name': 'demoTicks', 'scope': 'root', 'value': 0, 'container_type': '普通'})
    increment = Block('assign', {'target': _reference(counter), 'assignment': '+=', 'value': 1},
                      comment=tr('Increment before printing, so the first value is 1.', '先加 1 再输出，首次结果为 1。'))
    think = Section('think', 'DemoTick', [increment, _print(_reference(counter))],
                    {'auto_attach': True, 'entity_name': 'l4vp_demo_timer', 'interval': '0.5'})
    timer = example(
        tr('Think timer', 'Think 定时计数'),
        tr('Use the Think return interval to schedule the next count.', '用 Think 的返回间隔安排下一次计数。'),
        tr('Initialization · Variable · Think · Assignment · printl', '文件初始化 · 变量 · Think · 赋值 · printl'),
        tr('Load the map and watch the console for a few seconds.', '加载地图后观察控制台几秒。'),
        tr('The count starts at 1 and increases about every 0.5 seconds.',
           '控制台从 1 开始计数，约每 0.5 秒加 1。'),
        [think, init(counter, comment=tr('Set the count to zero before attaching Think.',
                                         '挂接 Think 前将计数初始化为 0。'))],
    )

    announce = Section('function', 'DemoAnnounce', [_print('"READY"')], {'params': []},
                       comment=tr('The entry script calls this function at round start.',
                                  '入口脚本在回合开始时调用此函数。'))
    invoke = Block('call', {'function': 'DemoAnnounce', 'parameters': [], 'output': ''},
                   comment=tr('Open utility.nut in the project tree to edit the message.',
                              '打开工程树中的 utility.nut 可修改消息。'))
    callback = Block('event', {'event': 'round_start', 'env': 'env'}, {'body': [invoke]})
    shared = example(
        tr('Share a function', '跨脚本调用公共函数'),
        tr('Load a shared function from utility.nut with IncludeScript.',
           '用 IncludeScript 从 utility.nut 加载公共函数。'),
        tr('IncludeScript · Function · round_start · Call · printl',
           'IncludeScript · 函数 · round_start · 调用 · printl'),
        tr('Export both scripts together and start a round.', '一起导出两个脚本，再开始一个回合。'),
        tr('The function in utility.nut prints READY once.', 'utility.nut 中的函数输出一次 READY。'),
        [Section('events', 'SharedFunctionEvents', [callback]), init()],
        ScriptDocument('utility.nut', [announce, init()]),
    )
    return [rounds, players, timer, shared]
