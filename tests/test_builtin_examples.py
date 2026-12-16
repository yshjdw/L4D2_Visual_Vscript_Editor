import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from l4visual.catalog import Catalog
from l4visual.examples import builtin_examples
from l4visual.storage import load_project, save_project
from l4visual.validation import Validator
from test_mod_scenarios import ENTRY, GAME_BOUNDARY, ROOT, SQ


class BuiltinExamples(unittest.TestCase):
    def test_four_localized_editable_projects_validate_and_reopen(self):
        catalog = Catalog()
        self.addCleanup(catalog.close)
        validator = Validator(catalog)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'my-copy.l4vp'
            english, chinese = builtin_examples(), builtin_examples('zh')
            self.assertEqual(len(english), 4)
            self.assertEqual(len(chinese), 4)
            for en, zh in zip(english, chinese):
                self.assertNotEqual(en.project.name, zh.project.name)
                self.assertNotEqual(en.trigger, zh.trigger)
                for sample in (en, zh):
                    project = sample.project
                    self.assertEqual(project.documents[0].name, ENTRY)
                    self.assertTrue(sample.purpose and sample.blocks and sample.expected)
                    self.assertIn(sample.trigger, project.documents[0].sections[0].comment)
                    self.assertIn(sample.expected, project.documents[0].sections[0].comment)
                    for doc in project.documents:
                        self.assertEqual(validator.check(project, doc), [], project.name)
                    project.documents[0].sections[0].comment = 'My change'
                    save_project(path, project)
                    self.assertEqual(load_project(path).documents[0].sections[0].comment, 'My change')
            for sample in builtin_examples():
                self.assertNotIn('My change', sample.project.documents[0].sections[0].comment)

    def test_picker_opens_selected_copy_and_cancel_returns_none(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication, QDialogButtonBox, QListWidget
        from l4visual.display_profile import current_profile
        from l4visual.ui.examples import choose_example
        app = QApplication.instance() or QApplication([])

        def choose(row):
            dialog = app.activeModalWidget()
            listing = dialog.findChild(QListWidget, 'builtinExampleList')
            listing.setCurrentRow(row)
            buttons = dialog.findChild(QDialogButtonBox)
            buttons.button(QDialogButtonBox.Open if row >= 0 else QDialogButtonBox.Cancel).click()

        for row, sample in enumerate(builtin_examples(current_profile().language)):
            QTimer.singleShot(0, lambda i=row: choose(i))
            project = choose_example(None)
            self.assertEqual(project.name, sample.project.name)
            self.assertIsNot(project, sample.project)
        QTimer.singleShot(0, lambda: choose(-1))
        self.assertIsNone(choose_example(None))

    @unittest.skipUnless(SQ, 'set L4V_SQUIRREL to the standalone Squirrel CLI')
    def test_exported_examples_run_under_squirrel(self):
        triggers = [
            ('fire("round_start", {}); fire("round_start", {});', ['ROUND START', 'ROUND START']),
            ('fire("player_hurt", {}); fire("player_hurt", {userid=99}); '
             'fire("player_hurt", {userid=7, attacker=99});', ['Zoey']),
            ('printl(tick()); printl(tick());', ['1', '0.5', '2', '0.5']),
            ('fire("round_start", {}); fire("round_start", {});', ['READY', 'READY']),
        ]
        for sample, (stimulus, expected) in zip(builtin_examples('zh'), triggers, strict=True):
            with self.subTest(sample=sample.project.name), tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / 'demo.l4vp'
                save_project(path, sample.project)
                out = Path(folder) / 'export'
                export = subprocess.run([sys.executable, '-B', '-X', 'utf8',
                                         str(ROOT / 'tools/export_project.py'), str(path), '-o', str(out)],
                                        capture_output=True, encoding='utf-8', timeout=15)
                self.assertEqual(export.returncode, 0, export.stdout + export.stderr)
                scripts = {p.name for p in out.glob('*.nut')}
                self.assertEqual(scripts, {ENTRY, 'utility.nut'} if expected[0] == 'READY' else {ENTRY})
                runner = out / 'scenario.nut'
                runner.write_text(GAME_BOUNDARY + '\ndofile("director_base_addon.nut");\n'
                                  'printl("loaded");\n' + stimulus + '\nprintl("done");\n', encoding='utf-8')
                result = subprocess.run([SQ, runner.name], cwd=out, capture_output=True,
                                        encoding='utf-8', errors='replace', timeout=5)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(result.stderr, '')
                self.assertEqual(result.stdout.splitlines(), ['loaded', *expected, 'done'])
