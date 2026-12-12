"""Offline summary regression tests: every transport and inference is mocked."""
import json
import os
import tempfile
import types
import unittest
from unittest.mock import Mock, patch

import db
import local_summary
from telegram_bot.config import BotConfig
from telegram_bot.runtime import Runtime


class SummaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.paths = patch.multiple(db, DATA_DIR=self.temp.name, DB_PATH=os.path.join(self.temp.name, 'library.db'))
        self.paths.start()
        self.addCleanup(self.paths.stop)
        db.init()
        with db.connect() as c:
            c.execute('CREATE TABLE telegram_watches (user INTEGER,video TEXT,stage TEXT,PRIMARY KEY(user,video))')
        self.submit = patch('local_summary.ThreadPoolExecutor')
        self.executor = self.submit.start().return_value
        self.addCleanup(self.submit.stop)
        self.s = local_summary.LocalSummaries()
        self.network = patch('local_summary.requests.post', side_effect=AssertionError('Unexpected network request'))
        self.post = self.network.start()
        self.addCleanup(self.network.stop)

    def seed(self, vid='test0000001', text='Начало и конец', start=0):
        db.create_video(vid, 'https://www.youtube.com/watch?v='+vid)
        db.save_result(vid, {'title':'Русское видео'}, [{'start':start,'text':text,'duration':1}], 'ru', 'api', [])
        return vid

    def enqueue(self, vid, user=123):
        self.s.request(user, vid)
        self.s.enqueue(user, vid)
        with db.connect() as c:
            return c.execute('SELECT job FROM local_summary_requests WHERE user=? AND video=?', (user,vid)).fetchone()['job']

    def row(self, key):
        with db.connect() as c:
            return dict(c.execute('SELECT * FROM local_summary_jobs WHERE id=?',(key,)).fetchone())

    def test_utf8_split_preserves_all_characters_and_byte_budget(self):
        text = ('Русский текст 😀漢字\n'*5000)+'ХВОСТ'
        chunks = local_summary.split_bytes(text, 101)
        self.assertEqual(''.join(chunks), text)
        self.assertTrue(all(0 < len(c.encode()) <= 101 for c in chunks))
        self.assertEqual(local_summary.split_bytes(''), [])

    def test_four_hour_more_than_32_parts_hierarchical_reduction_has_tail(self):
        # 48 large captions span four hours. Track evidence ancestry rather than
        # pretending a mocked language model can validate semantic accuracy.
        transcript = [{'start':i*300,'text':f'МЕТКА{i:03d} '+('речь '*2200),'duration':300} for i in range(48)]
        vid = self.seed()
        video = db.get_video(vid)
        video['transcript'] = transcript
        key = self.enqueue(vid)
        leaves, ancestry, reductions = [], {}, []
        def generate(task, evidence, final=False):
            if isinstance(evidence, str):
                leaves.append(evidence)
                tags = {f'part{len(leaves)}'}
            else:
                tags = set().union(*(ancestry[p] for p in evidence))
                reductions.append((final, len(evidence), tags))
            result = f'конспект-{len(ancestry)} '+('ы'*3600 if not final else 'готово')
            ancestry[result] = tags
            return result
        with patch.object(self.s, 'generate', side_effect=generate):
            self.s.run(key, video)
        original = '\n'.join(f"[{int(s['start'])//3600:02}:{int(s['start'])%3600//60:02}:{int(s['start'])%60:02}] {s['text']}" for s in transcript)
        self.assertEqual(''.join(leaves), original)
        self.assertGreater(len(leaves), 32)
        self.assertTrue(all(len(c.encode()) <= local_summary.BUDGET for c in leaves))
        self.assertIn('МЕТКА047', ''.join(leaves))
        self.assertGreater(sum(not final for final, _, _ in reductions), 2)
        self.assertEqual(reductions[-1][2], {f'part{i+1}' for i in range(len(leaves))})
        self.assertTrue(reductions[-1][0])
        self.assertEqual(self.row(key)['status'], 'done')
        self.assertNotIn(key, self.s.active)

    def test_source_timecodes_are_normalized_without_changing_text(self):
        vid = self.seed()
        video = db.get_video(vid)
        starts = [-9, 0, 59.9, 60, 3599, 3600, 15328, 360000]
        video['transcript'] = [{'start':start,'text':f'строка{i}'} for i,start in enumerate(starts)]
        key = self.enqueue(vid)
        evidence = []
        def generate(task, content, final=False):
            if not final:
                evidence.append(content)
            return 'готово'
        with patch.object(self.s,'generate',side_effect=generate):
            self.s.run(key,video)
        self.assertEqual(''.join(evidence),
            '[00:00:00] строка0\n[00:00:00] строка1\n[00:00:59] строка2\n'
            '[00:01:00] строка3\n[00:59:59] строка4\n[01:00:00] строка5\n'
            '[04:15:28] строка6\n[100:00:00] строка7')
        self.assertEqual(self.row(key)['status'],'done')

    def test_generation_cache_and_incomplete_responses_are_explicit_errors(self):
        self.post.side_effect = None
        self.post.return_value = Mock(status_code=200, json=lambda:{'done':True,'done_reason':'stop','message':{'content':'Саммари'}})
        self.assertEqual(self.s.generate('task', 'evidence'), 'Саммари')
        self.assertEqual(self.s.generate('task', 'evidence'), 'Саммари')
        self.assertEqual(self.post.call_count, 1)
        for data in [{'done':True,'done_reason':'length','message':{'content':'truncated'}}, {'done':False,'message':{'content':'partial'}}, {'done':True,'message':{'content':''}}]:
            self.post.return_value.json = lambda data=data: data
            with self.assertRaisesRegex(RuntimeError, 'incomplete'):
                self.s.generate('task', json.dumps(data))
        with self.assertRaisesRegex(RuntimeError, 'no text was truncated'):
            self.s.generate('task', 'я'*14000)
        with db.connect() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM local_summary_cache').fetchone()[0], 1)

    def test_verified_context_boundaries_include_framing_margin_and_output(self):
        tokenizer = Mock()
        self.s.tokenizer = tokenizer
        for required, expected in [(8192,8192),(8193,16384),(16384,16384),
                                   (16385,32768),(32768,32768)]:
            tokenizer.encode.return_value = types.SimpleNamespace(ids=range(required-128-3200))
            self.assertEqual(self.s.context_size('система','данные',3200),expected)
            self.assertLessEqual(required,expected)
        tokenizer.encode.return_value = types.SimpleNamespace(ids=range(32769-128-3200))
        with self.assertRaisesRegex(RuntimeError,'no text was truncated'):
            self.s.context_size('system','prompt',3200)
        frame = tokenizer.encode.call_args.args[0]
        self.assertIn('<|im_start|>system\n',frame)
        self.assertIn('<|im_start|>user\n',frame)
        self.assertIn('<|im_start|>assistant\n',frame)
        self.assertFalse(tokenizer.encode.call_args.kwargs['add_special_tokens'])
        # Same actual input fits8k with partial output but expands for final.
        tokenizer.encode.return_value = types.SimpleNamespace(ids=range(6000))
        self.assertEqual(self.s.context_size('s','p',1400),8192)
        self.assertEqual(self.s.context_size('s','p',3200),16384)

    def test_tokenizer_missing_invalid_untrusted_and_unknown_model_fallback(self):
        self.s.model = 'qwen3:4b-instruct-2507-q4_K_M'
        parser = Mock()
        module = types.SimpleNamespace(Tokenizer=parser)
        with patch.dict('sys.modules',{'tokenizers':module}):
            with patch.dict(os.environ,{'OLLAMA_SUMMARY_TOKENIZER':os.path.join(self.temp.name,'missing')}):
                self.assertIsNone(self.s.load_tokenizer())
            invalid = os.path.join(self.temp.name,'invalid.json')
            with open(invalid,'w') as f:
                f.write('{"untrusted":"not the pinned tokenizer"}')
            with patch.dict(os.environ,{'OLLAMA_SUMMARY_TOKENIZER':invalid}):
                self.assertIsNone(self.s.load_tokenizer())
                parser.from_str.assert_not_called()
                self.s.model = 'other-model:latest'
                with patch('builtins.open',side_effect=AssertionError('Unknown model must not read tokenizer')):
                    self.assertIsNone(self.s.load_tokenizer())
        self.s.tokenizer = None
        self.assertEqual(self.s.context_size('я','данные',3200),32768)
        # Conservative UTF8 byte accounting includes final output and256margin.
        self.assertEqual(self.s.context_size('','x'*(32768-256-3200),3200),32768)
        with self.assertRaisesRegex(RuntimeError,'no text was truncated'):
            self.s.context_size('','x'*(32768-256-3200+1),3200)
        with self.assertRaisesRegex(RuntimeError,'no text was truncated'):
            self.s.context_size('','я'*15000,3200)

    def test_verified_tokenizer_pairings_and_model_specific_chat_framing(self):
        parser = Mock()
        tokenizer = Mock()
        parser.from_str.return_value = tokenizer
        raw = '{"trusted-fixture":"test loader branch"}'
        fixture = os.path.join(self.temp.name,'verified-branch.json')
        with open(fixture,'w') as f:
            f.write(raw)
        verified_hash = Mock(hexdigest=lambda:'aeb13307a71acd8fe81861d94ad54ab689df773318809eed3cbe794b4492dae4')
        # Untrusted real digest rejection is checked separately. Isolate the
        # verified loader branch without vendoring the11MB official tokenizer.
        with patch.dict('sys.modules',{'tokenizers':types.SimpleNamespace(Tokenizer=parser)}), \
             patch.dict(os.environ,{'OLLAMA_SUMMARY_TOKENIZER':fixture}), \
             patch('local_summary.hashlib.sha256',return_value=verified_hash) as digest:
            for model in ['qwen3:8b','qwen3:4b-instruct-2507-q4_K_M']:
                self.s.model = model
                self.assertIs(self.s.load_tokenizer(),tokenizer)
                self.assertEqual(digest.call_args.args[0],raw.encode())
                self.assertEqual(parser.from_str.call_args.args[0],raw)
        self.s.tokenizer = tokenizer
        tokenizer.encode.return_value = types.SimpleNamespace(ids=range(100))
        for model in ['qwen3:8b','qwen3:4b-instruct-2507-q4_K_M']:
            self.s.model = model
            self.assertEqual(self.s.context_size('SYSTEM','PROMPT',3200),8192)
            frame = tokenizer.encode.call_args.args[0]
            self.assertEqual(frame.count('<|im_start|>'),3)
            if model == 'qwen3:8b':
                self.assertIn('PROMPT /no_think<|im_end|>',frame)
                self.assertTrue(frame.endswith('<|im_start|>assistant\n<think>\n\n</think>\n\n'))
                self.assertIn('<|im_start|>system\n\nSYSTEM',frame)
            else:
                self.assertNotIn('/no_think',frame)
                self.assertNotIn('<think>',frame)
                self.assertTrue(frame.endswith('<|im_start|>assistant\n'))

    def test_tokenizer_encoding_failure_keeps_conservative_fallback(self):
        self.s.tokenizer = Mock()
        self.s.tokenizer.encode.side_effect = RuntimeError('invalid tokenizer internals')
        self.assertEqual(self.s.context_size('s','p',3200),32768)
        with self.assertRaisesRegex(RuntimeError,'no text was truncated'):
            self.s.context_size('','x'*32768,3200)

    def test_actual_generation_uses_selected_context_and_final_output_budget(self):
        self.s.tokenizer = Mock()
        self.s.tokenizer.encode.return_value = types.SimpleNamespace(ids=range(6000))
        self.post.side_effect = None
        self.post.return_value = Mock(status_code=200,json=lambda:{'done':True,'done_reason':'stop','message':{'content':'Готово'}})
        self.s.generate('partial','evidence')
        self.assertEqual(self.post.call_args.kwargs['json']['options']['num_predict'],1400)
        self.assertEqual(self.post.call_args.kwargs['json']['options']['num_ctx'],8192)
        self.s.generate('final','evidence',final=True)
        self.assertEqual(self.post.call_args.kwargs['json']['options']['num_predict'],3200)
        self.assertEqual(self.post.call_args.kwargs['json']['options']['num_ctx'],16384)
        for final in [False,True]:
            self.post.return_value.json = lambda:{'done':True,'done_reason':'length','message':{'content':'Незакончено'}}
            with self.assertRaisesRegex(RuntimeError,'incomplete'):
                self.s.generate('length',str(final),final=final)
        self.s.tokenizer.encode.return_value = types.SimpleNamespace(ids=range(32768))
        calls = self.post.call_count
        with self.assertRaisesRegex(RuntimeError,'no text was truncated'):
            self.s.generate('overflow','evidence',final=True)
        self.assertEqual(self.post.call_count,calls)

    def test_queue_bound_dedup_and_changed_transcript_invalidates_job(self):
        vid = self.seed()
        key = self.enqueue(vid)
        self.assertEqual(self.enqueue(vid, 456), key)
        self.assertEqual(self.executor.submit.call_count, 1)
        for i in range(4):
            self.enqueue(self.seed(f'test000000{i+2}', text=f'Различный текст {i}'))
        extra = self.seed('test0000009', text='Еще один текст')
        self.assertIsNone(self.enqueue(extra))
        self.assertIn('queue is full', self.s.status(123,extra))
        with db.connect() as c:
            c.execute("UPDATE local_summary_jobs SET status='done',answer='cached' WHERE id=?",(key,))
        self.s.active.discard(key)
        self.assertEqual(self.enqueue(vid), key)
        self.assertEqual(self.executor.submit.call_count, 5)
        db.save_result(vid, {'title':'Русское видео'}, [{'start':0,'text':'Новый источник текста','duration':1}], 'ru','api',[])
        self.assertNotEqual(self.enqueue(vid), key)
        self.assertEqual(self.executor.submit.call_count, 6)

    def test_restart_marks_queued_and_orphan_waiting_and_delivers_once(self):
        vid = self.seed()
        key = self.enqueue(vid)
        self.s.request(456,vid)
        local_summary.init()
        self.assertEqual(self.row(key)['status'], 'error')
        self.assertIn('Interrupted', self.s.status(123,vid))
        self.assertIn('Interrupted', self.s.status(456,vid))
        self.assertEqual(len(self.s.deliveries()), 2)
        self.assertTrue(self.s.claim_delivery(123,vid))
        self.assertFalse(self.s.claim_delivery(123,vid))
        self.assertEqual(len(self.s.deliveries()), 1)

    def test_runtime_transcript_documents_precede_async_summary_and_status(self):
        vid = self.seed()
        client = Mock()
        events = []
        client.send_text.side_effect = lambda *a: events.append(('text',a[1]))
        client.send_document.side_effect = lambda *a: events.append(('document',a[1]))
        config = BotConfig.from_env({'TELEGRAM_BOT_ENABLED':'true','TELEGRAM_BOT_TOKEN':'offline-token','TELEGRAM_ALLOWED_USER_IDS':'123'})
        with patch('telegram_bot.runtime.LocalSummaries', return_value=self.s):
            runtime = Runtime(config,client=client,ai=Mock())
        self.addCleanup(runtime.executor.shutdown, wait=True)
        real_enqueue = self.s.enqueue
        def enqueue(*args):
            events.append(('enqueue',args[1]))
            return real_enqueue(*args)
        update = lambda text: {'update_id':1,'message':{'from':{'id':123,'is_bot':False},'chat':{'id':123,'type':'private'},'text':text}}
        with patch.object(self.s,'enqueue',side_effect=enqueue):
            runtime.handle(update(f'https://youtu.be/{vid} -s'))
        documents = [i for i,e in enumerate(events) if e[0]=='document']
        queued = next(i for i,e in enumerate(events) if e[0]=='enqueue')
        self.assertEqual(len(documents),2)
        self.assertLess(max(documents),queued)
        runtime.handle(update('/status'))
        self.assertIn('Summary: queued', events[-1][1])
        key = self.enqueue(vid)
        with db.connect() as c:
            c.execute("UPDATE local_summary_jobs SET status='done',answer='Итог' WHERE id=?",(key,))
        runtime.notify()
        self.assertEqual(events[-1],('document',f'{vid}-summary.txt'))
        count = len(events)
        runtime.notify()
        self.assertEqual(len(events),count)
        self.post.assert_not_called()


if __name__ == '__main__':
    unittest.main()
