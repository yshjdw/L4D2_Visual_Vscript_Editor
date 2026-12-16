"""TraceLine statement / expression configuration model (does not depend on Qt)."""

TRACE_FIELDS = ('start', 'end', 'ignore', 'mask')
TRACE_DEFAULTS = ('Vector(0, 0, 0)', 'Vector(1000, 0, 0)', 'null', '33579137')


def current_trace_values(block):
    if block.kind == 'trace_line':
        return [block.args.get(k, v) for k, v in zip(TRACE_FIELDS, TRACE_DEFAULTS)]
    if block.kind == 'utility' and block.args.get('operation') == 'trace_ray':
        params = list(block.args.get('parameters', []))
        return [block.args.get('value', TRACE_DEFAULTS[0])] + [
            params[i] if i < len(params) else TRACE_DEFAULTS[i + 1] for i in range(3)]
    raise ValueError('Unsupported TraceLine block')


def update_trace_values(block, values):
    """Keep embedded expression AST values intact when dialog fields are unchanged."""
    if len(values) != 4:
        raise ValueError('TraceLine requires four expressions')
    if block.kind == 'trace_line':
        block.args.update(zip(TRACE_FIELDS, values))
    elif block.kind == 'utility' and block.args.get('operation') == 'trace_ray':
        block.args['value'] = values[0]
        block.args['parameters'] = list(values[1:])
    else:
        raise ValueError('Unsupported TraceLine block')

# Source SDK bspflags.h. Editing a flag leaves unlisted bits untouched.
TRACE_FLAGS = (
    (0x1, '实体', 'Solid'), (0x2, '窗户', 'Window'), (0x8, '格栅', 'Grate'),
    (0x10, '黏液', 'Slime'), (0x20, '水', 'Water'), (0x40, '阻挡视线', 'Block LOS'),
    (0x80, '不透明', 'Opaque'), (0x2000, '忽略不绘制面', 'Ignore nodraw'),
    (0x4000, '可移动物体', 'Moveable'), (0x10000, '玩家阻挡', 'Player clip'),
    (0x20000, 'NPC 阻挡', 'NPC clip'), (0x2000000, '角色 / NPC', 'Monster'),
    (0x4000000, '碎片', 'Debris'), (0x10000000, '半透明', 'Translucent'),
    (0x20000000, '梯子', 'Ladder'), (0x40000000, '命中框', 'Hitbox'),
)


def mask_bits(text):
    """Return a 32-bit pattern, or None for an expression."""
    text = text.strip()
    try:
        value = int(text, 16 if text.lower().startswith('0x') else 10)
    except ValueError:
        return None
    return value & 0xffffffff if -(1 << 31) <= value <= 0xffffffff else None


def signed_mask(bits):
    return str(bits if bits < 0x80000000 else bits - 0x100000000)
