import unittest
from l4visual.ai_session import Conversation, request_messages, Usage, changed_nodes
from l4visual.models import default_project
from copy import deepcopy


class ConversationTests(unittest.TestCase):
    def test_local_history_reopen_clear_and_isolation(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from l4visual.ai_history import History
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"history.sqlite"
            chat = Conversation(History(path))
            chat.select(("project","doc","*"))
            chat.record("first sk-12345678901234567890", "answer")
            chat.record("second", "more")
            chat.select(("project","doc","part"))
            chat.record("selection", "private")
            fresh = Conversation(History(path))
            self.assertEqual(fresh.messages(), [])
            rows = fresh.history()
            self.assertEqual(len(rows), 2)
            self.assertIn("answer", str(rows))
            self.assertNotIn("sk-123", str(rows))
            fresh.clear_history()
            self.assertEqual(chat.history(), [])

    def test_resume_keeps_thread_and_bounds_context(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from l4visual.ai_history import History
        with TemporaryDirectory() as tmp:
            store = History(Path(tmp)/"chats.db")
            old = Conversation(store)
            old.select(("demo","doc","*"))
            for n in range(12):
                old.record("question "+str(n),"answer "+str(n))
            item = store.sessions()[0]
            fresh = Conversation(store)
            fresh.select(old.scope)
            fresh.resume(item)
            self.assertEqual(fresh.chat_id,old.chat_id)
            self.assertEqual(len(fresh.recent),3)
            self.assertEqual(len(fresh.summary),6)
            self.assertEqual(len(store.read()[0][1]),12)
            fresh.record("next","more")
            self.assertEqual(len(store.read()),1)
            self.assertEqual(len(store.read()[0][1]),13)
            fresh.select(("another","doc2","*"))
            self.assertFalse(fresh.messages())
            fresh.resume(item)
            self.assertNotEqual(fresh.chat_id,old.chat_id)
            self.assertEqual(fresh.scope,("another","doc2","*"))
            fresh.record("new scope", "continued")
            self.assertEqual(len(store.sessions()[0].turns),13)
            self.assertEqual(len(store.sessions()[1].turns),13)

    def test_fresh_scope_never_rehydrates_previous_messages(self):
        chat = Conversation()
        chat.select(('all',))
        chat.record('secret goal', 'secret result')
        chat.select(('part', 'x'))
        self.assertEqual(chat.messages(), [])
        chat.select(('all',))
        self.assertEqual(chat.messages(), [])
        self.assertIn('secret result', str(chat.archive))

    def test_history_budget_and_current_state(self):
        chat = Conversation()
        chat.select(('all',))
        for i in range(16):
            chat.record(f'goal {i}', 'verbose ' * 4096)
        messages = request_messages('logic', 'why?', {'state':'new'}, chat, 'be brief')
        self.assertLess(len(str(messages)), 17000)
        self.assertIn('goal 13', str(messages))
        self.assertIn('be brief', str(messages))
        self.assertIn('new', messages[-1]['content'])
        self.assertIn('why?', messages[-1]['content'])
        self.assertIn('3.0.4', messages[0]['content'])

    def test_missing_usage_does_not_count_as_zero_and_cache_is_subset(self):
        usage = Usage()
        usage.add({'input_tokens':50,'output_tokens':20,'cached_tokens':10})
        self.assertEqual(usage.total, 70)
        usage.add({})
        self.assertIsNone(usage.total)
        self.assertIsNone(usage.inputs)
        self.assertIsNone(usage.outputs)
        self.assertIsNone(usage.cached)

    def test_locate_specific_nested_change(self):
        a = default_project()
        b = deepcopy(a)
        doc = b.documents[0]
        section = doc.sections[2]
        block = section.blocks[0].branches['body'][0]
        block.args['parameters'] = ['true']
        self.assertEqual(changed_nodes(a,b), {doc.id:[(section.id,block.id)]})
