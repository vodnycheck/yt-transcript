import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import audio_downloader as audio
from safe_logging import clean

REAL_VALIDATE = audio.validate_audio


class AudioDownloadTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.data = patch.object(audio.db,'DATA_DIR',str(self.root/'data')); self.data.start()
        self.env = patch.dict(os.environ, {'BGUTIL_BASE_URL':'http://provider:4416'}); self.env.start()
        self.validate = patch.object(audio,'validate_audio'); self.validate.start()
        self.sleep = patch.object(audio.time,'sleep'); self.sleep.start()
        self.events = []
        self.failures = []
        owner = self
        class FakeYDL:
            def __init__(self,options): self.options=options; owner.last_options=options
            def __enter__(self): return self
            def __exit__(self,*args): return False
            def extract_info(self,url,download):
                owner.events.append(self.options['extractor_args']['youtube']['player_client'][0])
                error = owner.failures.pop(0) if owner.failures else None
                if error: raise RuntimeError(error)
                self.path=Path(self.options['outtmpl'].replace('%(ext)s','webm'))
                self.path.write_bytes(b'audio payload')
                return {'format_id':'251','ext':'webm'}
            def prepare_filename(self,info): return str(self.path)
        self.ydl = patch.object(audio.yt_dlp,'YoutubeDL',FakeYDL); self.ydl.start()
        self.ready = patch.object(audio,'provider_ready',return_value=True).start()

    def tearDown(self):
        patch.stopall(); self.temp.cleanup()

    def download(self,**kwargs):
        return audio.download_audio('xurHeoN3V5E',str(self.root),{},**kwargs)

    def test_real_decoder_rejects_empty_and_html(self):
        for content in (b'', b'<html>Access denied</html>'):
            path=self.root/'invalid.webm'; path.write_bytes(content)
            with self.assertRaises(audio.AudioUnavailable): REAL_VALIDATE(path)

    def test_real_decoder_accepts_wav(self):
        import wave
        path=self.root/'valid.wav'
        with wave.open(str(path),'wb') as stream:
            stream.setnchannels(1); stream.setsampwidth(2); stream.setframerate(16000)
            stream.writeframes(b'\x00\x00'*16000)
        REAL_VALIDATE(path)
        from faster_whisper.audio import decode_audio
        decoded=decode_audio(str(path))
        self.assertEqual(len(decoded),16000)

    def test_invalid_audio_triggers_one_fallback(self):
        audio.validate_audio.side_effect=[audio.AudioUnavailable('Invalid audio file'),None]
        self.assertEqual(self.download(use_cache=False).strategy,'mweb-po')
        self.assertEqual(len(self.events),2)

    def test_live_filter_stops_live_and_upcoming(self):
        self.download(use_cache=False)
        check=self.last_options['match_filter']
        self.assertTrue(check({'is_live':True})); self.assertTrue(check({'live_status':'is_upcoming'}))
        self.assertIsNone(check({'duration':14400}))

    def test_access_denial_does_not_pause_other_videos_but_network_blocks_do(self):
        import fetcher
        with patch.object(fetcher.db,'pause_requests') as pause:
            fetcher.pause_if_blocked(RuntimeError('Private video HTTP Error 403'))
            pause.assert_not_called()
            fetcher.pause_if_blocked(RuntimeError('HTTP Error 403: Forbidden'))
            self.assertEqual(pause.call_count,1)
            fetcher.pause_if_blocked(RuntimeError('HTTP Error 429: Too Many Requests'))
            self.assertEqual(pause.call_count,2)

    def test_primary_success_no_fallback(self):
        result=self.download(use_cache=False)
        self.assertEqual(self.events,['default']); self.assertEqual(result.strategy,'default-ejs')

    def test_signed_url_403_uses_one_other_strategy(self):
        self.failures=['HTTP Error 403: Forbidden']
        self.assertEqual(self.download(use_cache=False).strategy,'mweb-po')
        self.assertEqual(self.events,['default','mweb'])

    def test_two_failures_stop_and_preserve_403(self):
        self.failures=['HTTP Error 403: Forbidden','No video formats found']
        with self.assertRaisesRegex(audio.AudioUnavailable,'403'): self.download(use_cache=False)
        self.assertEqual(len(self.events),2)

    def test_restrictions_and_block_signals_do_not_fallback(self):
        for message in ['Private video','This video is not available in your country','DRM protected',
                        'HTTP Error 429: Too Many Requests',"Sign in to confirm you’re not a bot",'age-restricted']:
            with self.subTest(message=message):
                self.events.clear(); self.failures=[message]
                with self.assertRaises(audio.AudioUnavailable): self.download(use_cache=False)
                self.assertEqual(len(self.events),1)

    def test_missing_provider_preserves_error_without_another_youtube_call(self):
        self.ready.return_value=False; self.failures=['HTTP Error 403: Forbidden']
        with self.assertRaisesRegex(audio.AudioUnavailable,'403'): self.download(use_cache=False)
        self.assertEqual(len(self.events),1)

    def test_cache_hit_skips_youtube(self):
        first=self.download(); second=self.download()
        self.assertEqual(first.path,second.path); self.assertTrue(second.cached)
        self.assertEqual(len(self.events),1)

    def test_corrupt_cache_is_not_used(self):
        first=self.download(); first.path.write_bytes(b'bad')
        self.assertFalse(self.download().cached); self.assertEqual(len(self.events),2)

    def test_same_size_corruption_is_detected_by_hash(self):
        first=self.download(); first.path.write_bytes(b'x'*first.path.stat().st_size)
        self.assertFalse(self.download().cached); self.assertEqual(len(self.events),2)

    def test_expired_cache_is_not_used(self):
        self.download(); manifest=self.root/'data/audio-cache/xurHeoN3V5E.json'
        data=json.loads(manifest.read_text()); data['created']=0; manifest.write_text(json.dumps(data))
        self.assertFalse(self.download().cached); self.assertEqual(len(self.events),2)

    def test_strategy_options_do_not_mutate_input_and_disable_fragment_skips(self):
        base={'extractor_args':{'youtube':{'max_comments':['300']}}}
        opts=audio.strategy_options(base,'mweb-po')
        self.assertNotIn('player_client',base['extractor_args']['youtube'])
        self.assertEqual(opts['retries'],0); self.assertFalse(opts['skip_unavailable_fragments'])

    def test_metadata_comments_403_is_not_blindly_retried(self):
        self.assertFalse(audio.fallback_eligible('Unable to download comment API page: HTTP Error 403',metadata=True))
        self.assertTrue(audio.fallback_eligible('No video formats found',metadata=True))

    def test_redact_signed_urls_and_bearer_tokens(self):
        result=clean('GET https://example.com/audio?token=SECRET Authorization: Bearer abcsecret')
        self.assertNotIn('SECRET',result); self.assertNotIn('abcsecret',result)

    def test_invalid_video_id_rejected_without_network(self):
        with self.assertRaises(ValueError): audio.download_audio('../escape',str(self.root),{})
        self.assertEqual(self.events,[])
