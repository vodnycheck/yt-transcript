import importlib
import json
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import db
import fetcher


def comment(number, parent='root', text=None):
    return dict(id=str(number), parent=parent, author='Автор', text=text or f'Комментарий {number}', likes=0)


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        db.DATA_DIR = self.temp.name
        db.DB_PATH = os.path.join(self.temp.name, 'library.db')
        db.init()
        self.web = importlib.import_module('app')
        self.web.app.secret_key = 'test-key'
        self.client = self.web.app.test_client()
        self.client.set_cookie("ui_language", "ru")
        fetcher._active.clear()
        self.vid = 'test0000001'
        db.create_video(self.vid, 'https://www.youtube.com/watch?v=' + self.vid)

    def seed(self, comments, limit=300):
        db.save_result(self.vid, {'title': 'Тест'}, [{'start':0,'text':'TRANSCRIPT_ONLY','duration':1}], 'ru', 'api', comments, comments_limit=limit)

    def test_legacy_json_migration_is_lossless_and_idempotent(self):
        legacy = [comment('r'), comment('a', parent='r')]
        with db.connect() as c:
            c.execute('UPDATE videos SET comments=? WHERE id=?', (json.dumps(legacy),self.vid))
        db.init()
        db.init()
        saved = db.get_video(self.vid)
        self.assertEqual(saved['comments'], legacy)
        self.assertEqual(saved['comment_count'], 2)
        self.assertEqual(db.comment_page(self.vid)['replies']['r'][0]['id'], 'a')
        with db.connect() as c:
            self.assertIsNone(c.execute('SELECT comments FROM videos WHERE id=?',(self.vid,)).fetchone()[0])

    def test_merge_updates_existing_caps_new_and_preserves_transcript(self):
        self.seed([comment(n) for n in range(300)])
        raw = [comment(n) for n in range(1000)]
        raw[0]['likes'] = 42
        db.save_comments(self.vid, raw, 1200, max_new=300)
        saved = db.get_video(self.vid)
        self.assertEqual(saved['comment_count'], 600)
        self.assertEqual(saved['comments'][0]['likes'], 42)
        self.assertFalse(saved['comments_complete'])
        self.assertEqual(saved['transcript'][0]['text'], 'TRANSCRIPT_ONLY')
        db.save_comments(self.vid, raw, None)
        self.assertEqual(db.get_video(self.vid)['comment_count'], 1000)
        self.assertTrue(db.get_video(self.vid)['comments_complete'])

    def test_large_archive_and_large_thread_have_bounded_html(self):
        self.seed([comment(n) for n in range(2500)] + [comment(f'r{n}', parent='0') for n in range(501)], limit=None)
        with patch.object(fetcher, 'fetch_info') as network:
            response = self.client.get(f'/v/{self.vid}?tab=comments')
            html = response.get_data(as_text=True)
            self.assertEqual(response.status_code, 200)
            self.assertNotIn('TRANSCRIPT_ONLY', html)
            self.assertEqual(html.count('<li class="comment'), 23)
            self.assertLess(len(response.data), 40000)
            self.assertIn('Все ответы (501)', html)
            thread = self.client.get(f'/v/{self.vid}?tab=comments&thread=0&page=2').get_data(as_text=True)
            self.assertEqual(thread.count('<li class="comment'), 101)
            self.assertNotIn('Комментарий r0<', thread)
            self.assertEqual(self.client.get(f'/v/{self.vid}?tab=comments&page=99999').status_code,200)
            payload = self.client.get(f'/v/{self.vid}/comments.json').get_json()
            self.assertEqual(len(payload),3001)
            network.assert_not_called()

    def test_duplicates_existing_add_and_cooldowns(self):
        self.seed([comment(0)])
        with patch.object(fetcher, 'start_background') as start:
            self.assertEqual(self.client.post('/add',data={'url':self.vid}).status_code,302)
            start.assert_not_called()
        with patch('db.time.time', return_value=1000000), patch.object(fetcher._executor, 'submit') as submit:
            self.assertTrue(fetcher.start_background(self.vid)[0])
            self.assertFalse(fetcher.start_background(self.vid)[0])
            self.assertFalse(fetcher.start_comments(self.vid,'refresh')[0])
            self.assertEqual(submit.call_count,1)
        fetcher._active.clear()
        db.mark_error(self.vid,'429')
        db.init()  # cooldown survives process/database reinitialization
        with patch('db.time.time', return_value=1000100):
            self.assertFalse(db.reserve_job(self.vid,'full')[0])
        with patch('db.time.time', return_value=1003601):
            self.assertTrue(db.reserve_job(self.vid,'full')[0])

    def test_comment_cooldowns_and_global_interval_persist(self):
        with patch('db.time.time', return_value=1000000):
            self.assertTrue(db.reserve_job(self.vid,'refresh')[0])
            self.assertEqual(db.network_slot(self.vid,'refresh'),0)
        db.comments_error(self.vid,'blocked')
        db.init()
        with patch('db.time.time', return_value=1000020):
            self.assertFalse(db.reserve_job(self.vid,'more')[0])
            self.assertEqual(db.network_slot(self.vid,'more'),10)
        with patch('db.time.time', return_value=1000070):
            self.assertFalse(db.reserve_job(self.vid,'refresh')[0])
            self.assertTrue(db.reserve_job(self.vid,'more')[0])

    def test_comments_only_more_all_never_refetch_transcript(self):
        self.seed([comment(n) for n in range(300)])
        with patch.object(fetcher,'fetch_info', return_value={'comments':[comment(n) for n in range(600)]}) as network, patch.object(fetcher,'transcript_via_api') as transcript:
            fetcher.fetch_comments(self.vid,'more')
            network.assert_called_once_with(self.vid,with_comments=True,comments_limit=600)
            transcript.assert_not_called()
        self.assertEqual(db.get_video(self.vid)['comment_count'],600)
        with patch.object(fetcher,'fetch_info',return_value={'comments':[comment(n) for n in range(701)]}) as network:
            fetcher.fetch_comments(self.vid,'all')
            network.assert_called_once_with(self.vid,with_comments=True,comments_limit='all')
        self.assertTrue(db.get_video(self.vid)['comments_complete'])
        with patch.object(fetcher._executor,'submit') as submit:
            self.assertFalse(fetcher.start_comments(self.vid,'all')[0])
            submit.assert_not_called()

    def test_block_cancels_queued_network_and_survives_restart(self):
        self.seed([comment(1)])
        with patch('db.time.time', return_value=1000000):
            db.pause_requests()
        db.init()
        with patch('db.time.time', return_value=1000001), patch.object(fetcher,'fetch_info') as network:
            self.assertFalse(db.reserve_job(self.vid,'all')[0])
            fetcher._run_job(self.vid,'all')
            network.assert_not_called()
        self.assertEqual(db.get_video(self.vid)['comments_status'],'error')

    def test_copy_button_only_for_saved_transcript(self):
        self.seed([comment(1)])
        with patch.object(fetcher,'fetch_info') as network:
            html = self.client.get(f'/v/{self.vid}').get_data(as_text=True)
            self.assertIn('id="copy-transcript"',html)
            self.assertIn('static/copy.js',html)
            self.assertNotIn('<dialog',html)
            self.assertNotIn('Поделиться транскриптом',html)
            network.assert_not_called()

    def test_progress_lifecycle_and_read_only_status_api(self):
        self.assertTrue(db.reserve_job(self.vid,'full')[0])
        queued = self.client.get(f'/v/{self.vid}/status').get_json()
        self.assertTrue(queued['busy'])
        self.assertEqual(queued['stage'],'queued')
        self.assertEqual(queued['stage_label'],'В очереди')
        self.assertIsNotNone(queued['updated_at'])
        db.network_slot(self.vid,'full')

        def info(*args,**kwargs):
            self.assertEqual(db.get_video(self.vid)['job_stage'],'metadata')
            fetcher.FetchProgress(self.vid).debug('[youtube] Downloading comment API JSON page 7 (120/~300)')
            video = db.get_video(self.vid)
            self.assertEqual(video['job_stage'],'comments')
            self.assertIn('страница 7',video['job_detail'])
            return {'title':'Тест','comments':[comment(1)]}

        def transcript(*args,**kwargs):
            self.assertEqual(db.get_video(self.vid)['job_stage'],'transcript')
            return [{'start':0,'duration':1,'text':'Транскрипт'}], 'ru'

        with patch.object(fetcher,'fetch_info',side_effect=info), patch.object(fetcher,'transcript_via_api',side_effect=transcript), patch.object(db,'set_progress',wraps=db.set_progress) as events:
            fetcher.fetch_everything(self.vid)
            self.assertEqual([call.args[1] for call in events.call_args_list],['metadata','comments','processing','transcript','saving'])
        with patch.object(fetcher,'fetch_info') as network:
            status = self.client.get(f'/v/{self.vid}/status')
            done = status.get_json()
            self.assertFalse(done['busy'])
            self.assertEqual(done['stage'],'done')
            self.assertEqual(done['count'],1)
            self.assertNotIn('transcript',done)
            self.assertEqual(status.headers['Cache-Control'],'no-store')
            self.assertEqual(self.client.get('/').status_code,200)
            network.assert_not_called()
        self.assertIsNotNone(db.get_video(self.vid)['job_started_at'])

    def test_time_is_displayed_in_warsaw_and_last_success_survives_error(self):
        self.seed([comment(1)])
        value = '2026-11-03T01:02:03+00:00'
        with db.connect() as c:
            c.execute('UPDATE videos SET comments_updated_at=? WHERE id=?',(value,self.vid))
        db.comments_error(self.vid,'Test failure')
        html = self.client.get(f'/v/{self.vid}?tab=comments').get_data(as_text=True)
        self.assertIn('03.11.2026 02:02:03 CET',html)
        self.assertEqual(db.get_video(self.vid)['comments_updated_at'],value)
        with self.web.app.test_request_context('/'):
            self.web.g.language = 'ru'
            self.assertEqual(self.web.date_time('2026-07-03T01:02:03+00:00'),'03.07.2026 03:02:03 CEST')
        self.assertEqual(self.web.date_time(None),'')
        self.assertEqual(self.web.date_time('invalid'),'invalid')
        self.assertEqual(self.client.get(f'/v/{self.vid}/status').get_json()['stage'],'error')

    def test_extractor_progress_never_exposes_raw_urls(self):
        with patch.object(db,'set_progress') as progress:
            fetcher.FetchProgress(self.vid).debug('https://example.test/private?token=secret')
            progress.assert_not_called()
            fetcher.FetchProgress(self.vid).debug('[youtube] Downloading comment replies API JSON page 2 (4/~20)')
            self.assertEqual(progress.call_args.args,(self.vid,'comments','Получение ответов: страница 2'))

    def test_english_default_and_persisted_russian_switch(self):
        self.seed([comment(1)])
        self.client.delete_cookie('ui_language')
        with patch.object(fetcher,'fetch_info') as network:
            page = self.client.get(f'/v/{self.vid}')
            html = page.get_data(as_text=True)
            self.assertIn('<html lang="en">', html)
            self.assertIn('Copy text', html)
            self.assertEqual(page.headers['Content-Language'], 'en')
            self.assertIn('Cookie', page.headers['Vary'])
            switched = self.client.post('/language', data={'language':'ru','next':f'/v/{self.vid}?tab=comments'})
            self.assertEqual(switched.location, f'/v/{self.vid}?tab=comments')
            self.assertIn('HttpOnly',switched.headers['Set-Cookie'])
            html = self.client.get(switched.location).get_data(as_text=True)
            self.assertIn('<html lang="ru">',html)
            self.assertIn('Актуализировать комментарии',html)
            self.assertIn('Добавлено новых:',html)
            self.assertEqual(self.client.get(f'/v/{self.vid}/status').get_json()['stage_label'],'Готово')
            self.client.post('/language',data={'language':'en','next':'/'})
            html = self.client.get(f'/v/{self.vid}?tab=comments').get_data(as_text=True)
            self.assertIn('Refresh comments',html)
            self.assertIn('New entries added:',html)
            self.assertEqual(self.client.get(f'/v/{self.vid}/status').get_json()['stage_label'],'Done')
            self.assertEqual(self.client.get(f'/v/{self.vid}/transcript.txt').get_data(as_text=True),'TRANSCRIPT_ONLY')
            network.assert_not_called()

    def test_invalid_language_and_redirect_are_safe(self):
        for target in ('https://example.test/','//example.test/','/\\evil','http://['):
            response = self.client.post('/language',data={'language':'de','next':target})
            self.assertEqual(response.location,'/')
            self.assertIn('ui_language=en',response.headers['Set-Cookie'])
        self.client.set_cookie('ui_language','unknown')
        self.assertIn('<html lang="en">',self.client.get('/').get_data(as_text=True))
        self.assertIn('Page not found', self.client.get('/missing').get_data(as_text=True))

    def test_translates_stored_status_errors_and_cooldowns(self):
        from i18n import message
        self.seed([comment(1)])
        with self.web.app.test_request_context('/'):
            self.web.g.language='en'
            self.assertEqual(message('Получение ответов: страница 7'),'Fetching replies: page 7')
            self.assertIn('Wait another 42 seconds',message('Повторный запрос пока не запущен. Подождите ещё 42 сек.'))
            self.assertEqual(message('Получение субтитров: HTTP 429'),'Fetching captions: HTTP 429')
            self.assertEqual(message('HTTP 429'),'HTTP 429')
        self.client.set_cookie('ui_language','en')
        db.set_progress(self.vid,'comments','Получение комментариев: страница 3')
        self.assertEqual(self.client.get(f'/v/{self.vid}/status').get_json()['detail'],'Fetching comments: page 3')
        with patch.object(fetcher,'start_comments',return_value=(False,'Ролик не найден.')):
            response=self.client.post(f'/v/{self.vid}/comments/refresh',follow_redirects=True)
            self.assertIn('Video not found.',response.get_data(as_text=True))

    def test_failure_no_retry_preserves_archive_and_displays_error(self):
        self.seed([comment(1)])
        with patch.object(fetcher,'fetch_info',side_effect=RuntimeError('429 <blocked>')) as network, patch.object(fetcher,'transcript_via_api') as transcript:
            fetcher.fetch_comments(self.vid,'all')
            self.assertEqual(network.call_count,1)
            transcript.assert_not_called()
        saved = db.get_video(self.vid)
        self.assertEqual(saved['comments_status'],'error')
        self.assertEqual(saved['comment_count'],1)
        html = self.client.get(f'/v/{self.vid}?tab=comments').get_data(as_text=True)
        self.assertIn('429 &lt;blocked&gt;',html)
        self.assertIn('Автоматических повторов нет',html)
        self.assertNotIn('setTimeout(pollComments',html)
        db.comments_pending(self.vid)
        with patch.object(fetcher,'start_comments') as start:
            fetcher.resume_pending()
            start.assert_not_called()
        self.assertEqual(db.get_video(self.vid)['comments_status'],'error')
        self.assertTrue(all(fetcher._ydl_opts(True)[k]==0 for k in ('retries','extractor_retries','fragment_retries')))
        self.assertEqual(fetcher._ydl_opts(True,'all')['extractor_args']['youtube']['max_comments'],['all']*4)


if __name__ == '__main__':
    unittest.main()
