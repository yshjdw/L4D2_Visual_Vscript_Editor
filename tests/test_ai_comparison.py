import unittest
from tools.compare_ai_context import compare, summarize


class CompareAI(unittest.TestCase):
    def test_offline_comparison_keeps_usage_and_outcomes_unknown(self):
        rows = list(compare())
        self.assertEqual(len(rows), 24)
        for i in range(0,len(rows),3):
            a,b,c = rows[i:i+3]
            self.assertEqual([a['profile'],b['profile'],c['profile']],list('ABC'))
            self.assertEqual(a['case'],c['case'])
            self.assertEqual(a['project'],c['project'])
            self.assertGreater(a['initial_bytes'],c['initial_bytes'])
            self.assertIsNone(c['total_tokens'])
            self.assertIsNone(c['static_pass'])
        self.assertIsNone(summarize(rows)['A']['tokens_per_game_pass'])

    def test_failed_trials_count_and_unreported_is_unknown(self):
        rows = [dict(profile='C', total_tokens=n, static_pass=True, game_pass=s)
                for n,s in [(100,False),(200,True)]]
        report = summarize(rows)['C']
        self.assertEqual(report['tokens_per_game_pass'],300)
        self.assertEqual(report['tokens_per_static_pass'],150)
        rows[0]['total_tokens'] = None
        self.assertIsNone(summarize(rows)['C']['tokens_per_game_pass'])
