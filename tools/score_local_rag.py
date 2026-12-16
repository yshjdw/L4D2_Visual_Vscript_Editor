"""Offline Squirrel replay. Executes only the reviewed benchmark scripts, never mod sources."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests')]
from test_mod_scenarios import GAME_BOUNDARY
from compare_local_rag import CASES
from l4visual.storage import load_project
from l4visual.codegen import SquirrelGenerator

OUT = ROOT/'reports'/'rag-2026-12-16'
REVIEWED = "51d0ad38746ef0b177df91049d2d315a00e96a4a0992c757e7905d13ec845724"
STIMULI = {
    'include': ('printl("loaded"); fire("round_start",{}); printl("next"); fire("round_start",{});',
                ['loaded','READY','next','READY']),
    'hurt': ('fire("player_hurt",{}); fire("player_hurt",{userid=99}); fire("player_hurt",{userid=7,attacker=8});',['Zoey']),
    'think': ('printl(tick());printl(tick());',['1','0.5','2','0.5']),
    'pills': ('fire("pills_used",{userid=8,subject=7});fire("pills_used",{userid=8,subject=99});',['Zoey']),
    'shove': ('foreach(i in [0,1,2,3,4]) fire("entity_shoved",{entityid=i});',['CHARGER']),
}
BOUNDARY = GAME_BOUNDARY + """
::GetPlayerFromUserID = function(id) {
    if (id!=7 && id!=8) return null;
    return { IsValid=function(){return true;}, IsPlayer=function(){return true;},
             GetPlayerName=function(){return id==7 ? "Zoey" : "Other";} };
};
::EntIndexToHScript = function(i) {
    if(i==0) return null;
    return { IsValid=function(){return i!=1;},
             IsPlayer=function(){if(i==1) throw "invalid";return i!=2;},
             GetZombieType=function(){if(i<=2) throw "not player";return i==3 ? 1 : 6;} };
};
"""


def score(sq):
    files = sorted(OUT.glob('*.nut'))
    contents = {p.name:p.read_text(encoding='utf8') for p in files}
    digest = hashlib.sha256(json.dumps(contents,sort_keys=True).encode()).hexdigest()
    if digest != REVIEWED:
        raise ValueError("Unreviewed or missing benchmark script")
    results = []
    for arm in ['before','after']:
        for case in CASES:
            prefix = OUT / (arm+'-'+case)
            row = json.loads(prefix.with_suffix('.json').read_text(encoding='utf8'))
            project = load_project(prefix.with_suffix('.l4vp'))
            with tempfile.TemporaryDirectory() as folder:
                for i,doc in enumerate(project.documents):
                    code = contents[prefix.name+f'-{i}.nut']
                    if doc.name not in ('director_base_addon.nut','utility.nut') or SquirrelGenerator().compile(project,doc)!=code:
                        raise ValueError("Unexpected project data")
                    (Path(folder)/doc.name).write_text(code,encoding='utf8')
                action, expected = STIMULI[case]
                (Path(folder)/'runner.nut').write_text(BOUNDARY+'\ndofile("director_base_addon.nut");\n'+action+'\nprintl("DONE");',encoding='utf8')
                vm = subprocess.run([sq,'runner.nut'],cwd=folder,capture_output=True,timeout=5,text=True,encoding='utf8')
                output = vm.stdout.splitlines()
                ok = vm.returncode == 0 and not vm.stderr.strip() and row['static_pass']
                row.update(observed=output, strict_pass=bool(ok and output==expected+['DONE']),
                           behavior_pass=bool(ok and (output==expected+['DONE'] or
                               case=='think' and output==['ticks: 1','0.5','ticks: 2','0.5','DONE'])))
                results.append(row)
    report = {}
    for arm in ['before','after']:
        rows = [r for r in results if r['arm']==arm]
        report[arm]={k:sum(r[k] for r in rows) if all(r[k] is not None for r in rows) else None
                     for k in ['strict_pass','behavior_pass','input_tokens','output_tokens','total_tokens','cached_tokens','initial_bytes','requests','tool_errors']}
    print(json.dumps(report,indent=2))
    for row in results:
        print(row['arm'],row['case'],row['observed'])
    (OUT/'comparison.json').write_text(json.dumps(dict(tasks=CASES,summary=report,runs=results),indent=2,ensure_ascii=False),encoding='utf8')


if __name__ == '__main__':
    score(os.environ['L4V_SQUIRREL'])
