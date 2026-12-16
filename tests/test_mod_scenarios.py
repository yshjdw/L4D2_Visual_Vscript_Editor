"""Regression cases reduced from local mods. See mod_cases/README.md for provenance."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from l4visual.models import Block, Project, ScriptDocument, Section
from l4visual.storage import save_project


ROOT = Path(__file__).resolve().parents[1]
ENTRY = "director_base_addon.nut"
SQ = os.environ.get("L4V_SQUIRREL")


def event(name, *body):
    return Block("event", {"event": name, "env": "params"}, {"body": list(body)})


def call(name, *args, output=""):
    return Block("call", {"function": name, "parameters": list(args), "output": output})


class ModExportTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.folder = Path(scratch.name)
        self.output = self.folder / "export"

    def export(self, *documents):
        project = self.folder / "模组测试.l4vp"
        model = Project("Mod regression", documents=list(documents))
        self.namespace = model.runtime_namespace
        save_project(project, model)
        return subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(ROOT / "tools/export_project.py"),
             str(project), "-o", str(self.output)],
            cwd=self.folder, capture_output=True, encoding="utf-8", timeout=15,
        )

    def test_missing_transitive_include_preserves_previous_export(self):
        self.output.mkdir()
        previous = self.output / ENTRY
        previous.write_bytes(b"// last good build")
        result = self.export(
            ScriptDocument(ENTRY, includes=["extension.nut"]),
            ScriptDocument("extension.nut", includes=["required_library.nut"]),
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("required_library.nut", result.stdout)
        self.assertEqual(previous.read_bytes(), b"// last good build")
        self.assertEqual(list(self.output.iterdir()), [previous])

    def test_include_cycle_rejects_whole_bundle(self):
        result = self.export(
            ScriptDocument(ENTRY, includes=["movement.nut"]),
            ScriptDocument("movement.nut", includes=["settings.nut"]),
            ScriptDocument("settings.nut", includes=["movement.nut"]),
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("循环依赖", result.stdout)
        self.assertFalse(list(self.output.glob("*.nut")))

    def test_hurt_callback_cannot_borrow_spawn_local(self):
        player = Block("var", {"scope": "local", "name": "player", "value": "null"})
        reference = {"kind": "variable_ref", "name": "player", "symbol_id": player.id}
        handlers = Section("events", "HealthEvents", [
            event("player_spawn", player),
            event("player_hurt", call("printl", reference)),
        ])
        result = self.export(ScriptDocument(ENTRY, [handlers]))
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("跨函数、事件或分支引用", result.stdout)
        self.assertIn("player", result.stdout)
        self.assertFalse(list(self.output.glob("*.nut")))

    def test_complete_include_chain_exports_all_three_scripts(self):
        result = self.export(
            ScriptDocument(ENTRY, includes=["movement.nut"]),
            ScriptDocument("movement.nut", includes=["settings.nut"]),
            ScriptDocument("settings.nut", [Section("namespace", "Settings", [
                Block("var", {"name": "enabled", "value": True}),
            ])]),
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual({p.name for p in self.output.iterdir()},
                         {ENTRY, "movement.nut", "settings.nut"})
        for path in self.output.iterdir():
            self.assertGreater(path.stat().st_size, 0)

    def run_script(self, documents, stimulus, expected):
        result = self.export(*documents)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        runner = self.output / "scenario.nut"
        runner.write_text(GAME_BOUNDARY + '\ndofile("director_base_addon.nut");\n'
                          + stimulus.replace("$PROJECT", self.namespace) + '\nprint("DONE\\n");\n', encoding="utf-8")
        vm = subprocess.run([SQ, runner.name], cwd=self.output, capture_output=True,
                            encoding="utf-8", errors="replace", timeout=5)
        self.assertEqual(vm.returncode, 0, vm.stdout + vm.stderr)
        self.assertEqual(vm.stderr.strip(), "", vm.stderr)
        self.assertEqual(vm.stdout.splitlines(), [*expected, "DONE"])

    @unittest.skipUnless(SQ, "set L4V_SQUIRREL to the standalone Squirrel CLI")
    def test_round_callback_resolves_included_function_once_per_trigger(self):
        entry = ScriptDocument(ENTRY, [Section("events", "RoundEvents", [
            event("round_start", call("Announce")),
        ])], includes=["utility.nut"])
        library = ScriptDocument("utility.nut", [
            Section("function", "Announce", [call("printl", '"READY"')]),
        ])
        self.run_script([entry, library],
                        'printl("loaded"); fire("round_start", {});'
                        'printl("next"); fire("round_start", {});',
                        ["loaded", "READY", "next", "READY"])

    @unittest.skipUnless(SQ, "set L4V_SQUIRREL to the standalone Squirrel CLI")
    def test_hurt_ignores_missing_userid_and_disconnected_player(self):
        lookup = call("GetPlayerFromUserID", "params.userid", output="player")
        name = Block("method", {"target": "player", "method": "GetPlayerName", "output": "who"})
        with_player = Block("if", {"condition": "player != null"},
                            {"body": [name, call("printl", "who")]})
        callback = event("player_hurt", Block("if", {"condition": '"userid" in params'},
                                             {"body": [lookup, with_player]}))
        self.run_script([ScriptDocument(ENTRY, [Section("events", "HealthEvents", [callback])])],
                        'fire("player_hurt", {}); fire("player_hurt", {userid=99});'
                        'fire("player_hurt", {userid=7, attacker=99});', ["Zoey"])

    @unittest.skipUnless(SQ, "set L4V_SQUIRREL to the standalone Squirrel CLI")
    def test_think_uses_initialized_state_and_returns_interval_each_tick(self):
        count = Block("var", {"name": "ticks", "value": 0})
        tick = Section("think", "Tick", [
            Block("assign", {"target": "ticks", "assignment": "+=", "value": 1}),
            call("printl", "ticks"),
        ], {"auto_attach": True, "interval": 0.5, "entity_name": "timer"})
        self.run_script([ScriptDocument(ENTRY, [tick, Section("init", "Init", [count])])],
                        'printl(tick()); printl(tick());', ["1", "0.5", "2", "0.5"])

    @unittest.skipUnless(SQ, "set L4V_SQUIRREL to the standalone Squirrel CLI")
    def test_cola_counter_persists_per_entity_across_interleaved_events(self):
        scope = Block("var", {"name": "scope", "container_type": "ScriptScope", "value": "bottle"})
        data = Section("data", "scope", [
            Block("var", {"name": "count", "value": 0, "init_mode": "once"}),
        ], {"source_id": scope.id, "container": "Table"})
        callback = event("entity_shoved", call("EntIndexToHScript", "params.entityid", output="bottle"),
                         scope, Block("assign", {"target": "scope.count", "assignment": "+=", "value": 1}),
                         Block("if", {"condition": "scope.count == 5"},
                               {"body": [call("printl", "params.entityid")]}))
        self.run_script([ScriptDocument(ENTRY, [Section("events", "Cola", [callback]), data])],
                        'foreach (i, id in [1,1,2,1,2,1,1,1,2,2,2]) {'
                        '    printl("step" + (i + 1)); fire("entity_shoved", {entityid=id});'
                        '}',
                        ["step1", "step2", "step3", "step4", "step5", "step6", "step7", "1",
                         "step8", "step9", "step10", "step11", "2"])

    @unittest.skipUnless(SQ, "set L4V_SQUIRREL to the standalone Squirrel CLI")
    def test_second_blocked_mode_never_causes_an_early_or_duplicate_load(self):
        # A per-item negative comparison used in a one-mode sample breaks at two modes.
        stop = Block("if", {"condition": "mode == excluded"}, {"body": [Block("return")]})
        blocked = Block("foreach", {"variable": "excluded", "source": '["rocketdude", "coop"]'},
                        {"body": [stop]})
        check = Section("function", "StartMode", [blocked, call("printl", "mode")],
                        {"params": ["mode"]})
        self.run_script([ScriptDocument(ENTRY, [check])],
                        '$PROJECT.StartMode("coop"); $PROJECT.StartMode("rocketdude"); $PROJECT.StartMode("versus");',
                        ["versus"])

    @unittest.skipUnless(SQ, "set L4V_SQUIRREL to the standalone Squirrel CLI")
    def test_transition_restores_saved_state_after_live_value_changes(self):
        state = Section("namespace", "State", [Block("var", {"name": "visits", "value": 0})])
        callbacks = Section("events", "Transitions", [
            event("map_transition", call("SaveTable", '"Visits"', "State")),
            event("round_start_post_nav", call("RestoreTable", '"Visits"', "State"),
                  call("printl", "State.visits")),
        ])
        self.run_script([ScriptDocument(ENTRY, [callbacks, state])],
                        'fire("round_start_post_nav", {}); $PROJECT.State.visits = 3;'
                        'fire("map_transition", {}); $PROJECT.State.visits = 0;'
                        'fire("round_start_post_nav", {});', ["0", "3"])


# Only the game-facing boundary is substituted. The VM loads the real exported files.
GAME_BOUNDARY = """
function printl(value) { print(value + "\\n"); }
function IncludeScript(path, scope) {
    if (scope != getroottable()) throw "expected root scope";
    return dofile(path + ".nut");
}
saved <- {};
function SaveTable(key, value) { saved[key] <- clone value; }
function RestoreTable(key, value) {
    if (key in saved) foreach (field, item in saved[key]) value[field] = item;
}
handlers <- [];
function __CollectGameEventCallbacks(table) { handlers.append(table); }
function fire(name, params) {
    local key = "OnGameEvent_" + name;
    foreach (table in handlers) if (key in table) table[key](params);
}
function GetPlayerFromUserID(id) {
    return id == 7 ? { GetPlayerName = function() { return "Zoey"; } } : null;
}
function entity() {
    return {
        scope = {}, IsValid = function() { return true; },
        ValidateScriptScope = function() { return true; },
        GetScriptScope = function() { return this.scope; }
    };
}
bottles <- [null, entity(), entity()];
function EntIndexToHScript(id) { return bottles[id]; }
Entities <- { FindByName = function(previous, name) { return null; } };
function SpawnEntityFromTable(kind, props) { return entity(); }
function AddThinkToEnt(ent, name) { ::tick <- ent.GetScriptScope()[name]; }
"""
