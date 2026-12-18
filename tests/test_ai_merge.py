from copy import deepcopy
import unittest
from l4visual.models import Block, Section, default_project
from l4visual.ai_merge import merge_draft, DraftConflict


class DraftMergeTests(unittest.TestCase):
    def setUp(self):
        self.base = default_project()
        self.base.documents[0].sections[1].blocks = [Block('return'), Block('return')]
        self.live, self.draft = deepcopy(self.base), deepcopy(self.base)
        self.live_fn = self.live.documents[0].sections[1]
        self.ai_fn = self.draft.documents[0].sections[1]

    def merge(self):
        return merge_draft(self.base, self.live, self.draft).documents[0].sections[1]

    def test_move_into_new_parent_and_delete(self):
        self.live_fn.x += 70
        self.live_fn.blocks[0].comment = "manual"
        self.ai_fn.blocks[:] = [Block("if",dict(condition=True),{"body":[self.ai_fn.blocks[0]]})]
        merged = self.merge()
        self.assertEqual(merged.x,self.live_fn.x)
        self.assertEqual(merged.blocks[0].branches["body"][0].comment,"manual")
        self.live_fn.blocks[1].comment = "keep"
        with self.assertRaises(DraftConflict):
            self.merge()

    def test_reorder_in_draft(self):
        self.ai_fn.blocks.reverse()
        self.live_fn.blocks[0].comment = "manual"
        self.assertEqual(self.merge().blocks[1].comment,"manual")

    def test_section_deletion_preserves_manual_work(self):
        self.draft.documents[0].sections.pop(1)
        self.live_fn.x += 200
        self.live.documents[0].sections[0].comment = 'manual'
        result = merge_draft(self.base,self.live,self.draft)
        self.assertNotIn(self.live_fn.id,[s.id for s in result.documents[0].sections])
        self.assertEqual(result.documents[0].sections[0].comment,'manual')
        self.live_fn.blocks[0].comment = 'keep'
        with self.assertRaises(DraftConflict):
            merge_draft(self.base,self.live,self.draft)

    def test_manual_layout_reorder_and_ai_insert(self):
        self.live_fn.x += 90
        self.live_fn.blocks.reverse()
        self.live_fn.blocks.append(Block('return', comment='manual'))
        self.ai_fn.blocks[0].comment = 'changed'
        self.ai_fn.blocks.append(Block('return', comment='AI'))
        result = self.merge()
        self.assertEqual(result.x,self.live_fn.x)
        self.assertEqual([b.comment for b in result.blocks],['','changed','manual','AI'])
        self.assertEqual(self.live_fn.blocks[1].comment,'')

    def test_deleted_target_and_different_edits_to_same_field(self):
        self.ai_fn.blocks[0].comment = 'AI'
        self.live_fn.blocks[0].comment = 'user'
        with self.assertRaises(DraftConflict):
            self.merge()
        self.live_fn.blocks.pop(0)
        with self.assertRaises(DraftConflict):
            self.merge()
        self.assertEqual(self.ai_fn.blocks[0].comment,'AI')

    def test_moved_block_and_independent_edits(self):
        moved = self.live_fn.blocks.pop()
        self.live.documents[0].sections.append(Section("function","Other",[moved]))
        moved.args['value'] = 5
        self.ai_fn.blocks[-1].comment = 'AI'
        result = merge_draft(self.base,self.live,self.draft)
        b = result.documents[0].sections[-1].blocks[0]
        self.assertEqual((b.args['value'],b.comment),(5,'AI'))

    def test_parallel_insertions_and_nested_edits(self):
        for fn in [self.base.documents[0].sections[1],self.live_fn,self.ai_fn]:
            fn.blocks[0].kind = 'if'
            fn.blocks[0].branches['body'] = []
        self.live_fn.blocks[0].branches['body'].append(Block('return',comment='manual'))
        self.ai_fn.blocks[0].branches['body'].append(Block('return',comment='AI'))
        self.assertEqual([b.comment for b in self.merge().blocks[0].branches['body']],['manual','AI'])
