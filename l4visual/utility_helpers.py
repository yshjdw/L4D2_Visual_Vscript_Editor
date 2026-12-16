"""Named Squirrel helpers for multi-statement utility blocks.

Only helpers referenced by a document are emitted. All inputs are evaluated
once. No anonymous immediately-invoked functions are generated.
"""
from __future__ import annotations
import re

PREFIX = '::L4VP_Utils.'
FUNCTIONS = {
    'ParseConfig': ((), r"""local values = {};
if (typeof text != "string") return values;
if (text.len() >= 3 && (text[0] & 255) == 239 && (text[1] & 255) == 187 && (text[2] & 255) == 191)
    text = text.slice(3);
foreach (line in split(text, "\n"))
{
    local entry = strip(line);
    if (entry.len() == 0 || entry[0] == 35 || entry[0] == 59 || entry.find("//") == 0) continue;
    local sep = entry.find("=");
    if (sep == null || sep == 0) continue;
    local key = strip(entry.slice(0, sep));
    local val = strip(entry.slice(sep + 1));
    foreach (marker in ["#", ";", "//"])
    {
        local pos = val.find(marker);
        if (pos != null) val = strip(val.slice(0, pos));
    }
    if (!key.len() || !val.len() || val.len() > 24) continue;
    local dot = false, digits = 0, whole = 0, ok = true;
    foreach (i, c in val)
    {
        if (i == 0 && (c == 45 || c == 43)) continue;
        if (c == 46 && !dot) { dot = true; continue; }
        if (c < 48 || c > 57) { ok = false; break; }
        digits++;
        if (!dot) whole++;
    }
    if (!ok || !digits || whole > 9) continue;
    values[key] <- dot ? val.tofloat() : val.tointeger(10);
}
return values;""", 'text'),
    'ConfigNumber': ((), """if (typeof values != "table" || !values.rawin(key)) return fallback;
local n = values[key];
if (typeof n != "integer" && typeof n != "float") return fallback;
if (typeof fallback == "bool") return (n == 0 || n == 1) ? (n == 1) : fallback;
if (typeof fallback == "integer") return n == n.tointeger() ? n.tointeger() : fallback;
return n.tofloat();""", 'values, key, fallback'),
    'StringContains': ((), 'return typeof text == "string" && typeof needle == "string" && text.find(needle) != null;', 'text, needle'),
    'ClaimWindow': ((), """if (typeof marks != "table" || key == null || duration <= 0) return false;
if (marks.rawin(key) && marks[key] > now) return false;
local expired = [];
foreach (k, untilTime in marks)
    if (untilTime <= now) expired.append(k);
foreach (k in expired) delete marks[k];
marks[key] <- now + duration;
return true;""", 'marks, key, now, duration'),
    'TraceRay': ((), 'if (start == null || finish == null) return null;\nlocal tr = {start = start, end = finish, ignore = ignored, mask = mask};\nif (!TraceLine(tr)) return null;\nreturn tr;', 'start, finish, ignored, mask'),
    'TraceRead': ((), 'return tr != null && tr.rawin(key) ? tr[key] : fallback;', 'tr, key, fallback'),
    'TraceHit': (('TraceRead',), 'return ::L4VP_Utils.TraceRead(tr, "hit", false);', 'tr'),
    'TracePosition': (('TraceRead',), 'return ::L4VP_Utils.TraceRead(tr, "pos", null);', 'tr'),
    'TraceEntity': (('TraceRead',), 'return ::L4VP_Utils.TraceRead(tr, "enthit", null);', 'tr'),
    'TraceFraction': (('TraceRead',), 'return ::L4VP_Utils.TraceRead(tr, "fraction", 1.0);', 'tr'),
    'TraceNormal': (('TraceRead',), 'return ::L4VP_Utils.TraceRead(tr, "plane_normal", null);', 'tr'),
    'TraceStartSolid': (('TraceRead',), 'return ::L4VP_Utils.TraceRead(tr, "startsolid", false);', 'tr'),
    'TraceField': (('TraceRead',), 'return ::L4VP_Utils.TraceRead(tr, key, null);', 'tr, key'),
    'Max': ((), 'return a >= b ? a : b;', 'a, b'),
    'Min': ((), 'return a <= b ? a : b;', 'a, b'),
    'Valid': ((), 'return e != null && e.IsValid();', 'e'),
    'RemoveWeaponPrefix': ((), 'if (s == null || s.len() < 7 || s.slice(0, 7) != "weapon_") return s;\nreturn s.slice(7);', 's'),
    'SafeActiveWeapon': (('Valid',), 'return ::L4VP_Utils.Valid(e) ? e.GetActiveWeapon() : null;', 'e'),
    'SafeClassname': (('Valid',), 'return ::L4VP_Utils.Valid(e) ? e.GetClassname() : null;', 'e'),
    'WeaponClip': (('Valid',), 'return ::L4VP_Utils.Valid(e) ? e.Clip1() : null;', 'e'),
    'WeaponMaxClip': (('Valid',), 'return ::L4VP_Utils.Valid(e) ? e.GetMaxClip1() : null;', 'e'),
    'PlayerName': (('Valid',), 'return ::L4VP_Utils.Valid(e) ? e.GetPlayerName() : null;', 'e'),
    'PlayerUserId': (('Valid',), 'return ::L4VP_Utils.Valid(e) ? e.GetPlayerUserId() : null;', 'e'),
    'PlayerHealth': (('Valid',), 'return ::L4VP_Utils.Valid(e) ? e.GetHealth() : null;', 'e'),
    'EntityScope': (('Valid',), 'return ::L4VP_Utils.Valid(e) ? e.GetScriptScope() : null;', 'e'),
    'PlayerButton': (('Valid',), 'return ::L4VP_Utils.Valid(p) && ((p.GetButtonMask() & mask) != 0);', 'p, mask'),
    'InventorySlot': (('Valid',), 'if (!::L4VP_Utils.Valid(p) || s < 0 || s > 5) return null;\nlocal inv = {};\nGetInvTable(p, inv);\nlocal key = "slot" + s;\nif (!inv.rawin(key)) return null;\nlocal item = inv[key];\nreturn ::L4VP_Utils.Valid(item) ? item : null;', 'p, s'),
    'InventoryHasSlot': (('InventorySlot',), 'return ::L4VP_Utils.InventorySlot(p, s) != null;', 'p, s'),
    'InventorySlotClassname': (('InventorySlot',), 'local item = ::L4VP_Utils.InventorySlot(p, s);\nreturn item != null ? item.GetClassname() : null;', 'p, s'),
    'InventoryTable': (('Valid',), 'if (!::L4VP_Utils.Valid(p)) return null;\nlocal inv = {};\nGetInvTable(p, inv);\nreturn inv;', 'p'),
    'InventoryHasClassname': (('InventoryTable', 'Valid'), 'local inv = ::L4VP_Utils.InventoryTable(p);\nif (inv == null) return false;\nforeach (key, item in inv)\n{\n    if (::L4VP_Utils.Valid(item) && item.GetClassname() == classname) return true;\n}\nreturn false;', 'p, classname'),
    'ScopeHasMember': (('EntityScope',), 'local scope = ::L4VP_Utils.EntityScope(e);\nreturn scope != null && scope.rawin(key);', 'e, key'),
    'ScopeGetMember': (('EntityScope',), 'local scope = ::L4VP_Utils.EntityScope(e);\nreturn scope != null && scope.rawin(key) ? scope[key] : null;', 'e, key'),
}


def insert_named_helpers(source):
    # Visual notes are whole-line comments and may mention arbitrary helper names.
    code = re.sub(r'(?m)^[ \t]*//[^\n]*', '', source)
    required = set(re.findall(r'::L4VP_Utils\.([A-Za-z_]+)\s*\(', code))
    unknown = required - FUNCTIONS.keys()
    if unknown:
        raise ValueError('Unknown L4VP helper(s): ' + ', '.join(sorted(unknown)))
    def add_dependencies(name):
        for dep in FUNCTIONS[name][0]:
            if dep not in required:
                required.add(dep)
                add_dependencies(dep)
    for name in tuple(required):
        add_dependencies(name)
    if not required:
        return source
    definitions = ['::L4VP_Utils <- {};']
    for name in FUNCTIONS:
        if name not in required:
            continue
        _, code, params = FUNCTIONS[name]
        definitions.append('::L4VP_Utils.' + name + ' <- function(' + params + ')')
        definitions.append('{')
        definitions.extend('    ' + line if line else '' for line in code.splitlines())
        definitions.append('};')
    definitions.append('')
    lines = source.splitlines(keepends=True)
    pos = 2 if len(lines) >= 2 and lines[0].startswith('// Generated by') else 0
    return ''.join(lines[:pos]) + '\n' + '\n'.join(definitions) + ''.join(lines[pos:])
