"""Explicit live download checks. Never run by unittest discovery.
Uses the shared archive network interval, no account cookies, and temporary audio.
The injected-403 case proves fallback mechanics, not a real restriction bypass.
"""
import argparse
import json
import logging
import os
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

import audio_downloader as audio
import db
import fetcher
from safe_logging import SafeFormatter, configure, clean

CASES = [
    ('previously-403', 'xurHeoN3V5E', False),
    ('short-public', 'jNQXAC9IVRw', False),
    ('public-cc-forced-fallback', 'YE7VzlLtp-4', True),
    ('reported-api-403-issue-18226', 'db8aNIirRI4', False),
    ('private-fixture', 'yZIXLfi8CZQ', False),
    ('geo-fixture', 'sJL6WA-aGkQ', False),
    ('drm-fixture', 's7_qI6_mIXc', False),
]


def reserve():
    while True:
        with db.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            pause = c.execute("SELECT value FROM fetch_state WHERE key='blocked_until'").fetchone()
            if pause and pause['value'] > time.time():
                raise RuntimeError('Live checks deferred by the shared YouTube pause.')
            if c.execute("SELECT count(*) FROM videos WHERE status='pending' OR comments_status='pending'").fetchone()[0]:
                raise RuntimeError('Live checks deferred: a user download is active.')
            row=c.execute("SELECT value FROM fetch_state WHERE key='last_start'").fetchone()
            delay=max(0,(row['value']+30-time.time())) if row else 0
            if delay<=0:
                c.execute("INSERT INTO fetch_state VALUES ('last_start',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(time.time(),))
                return
        time.sleep(min(delay,10))


def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--report',required=True); parser.add_argument('--case',action='append'); parser.add_argument('--append',action='store_true')
    args=parser.parse_args()
    handler=logging.StreamHandler(); handler.setFormatter(SafeFormatter('%(asctime)s %(name)s %(levelname)s %(message)s'))
    logging.basicConfig(level=logging.INFO,handlers=[handler]); configure(db.DATA_DIR)
    results=json.loads(Path(args.report).read_text()) if args.append and Path(args.report).exists() else []
    original=audio.yt_dlp.YoutubeDL
    class DeniedPrimary:
        def __enter__(self): return self
        def __exit__(self,*args): return False
        def extract_info(self,*args,**kwargs): raise RuntimeError('HTTP Error 403: simulated signed-URL denial for fallback verification')
    def factory(options):
        if options['extractor_args']['youtube']['player_client']==['default']: return DeniedPrimary()
        return original(options)
    for label,video,injected in CASES:
        if args.case and label not in args.case: continue
        row={'case':label,'video':video,'injected_primary_403':injected,'started':db.now()}
        try: reserve()
        except RuntimeError as exc:
            row.update(status='deferred',error=clean(exc)); results.append(row); break
        started=time.monotonic(); stages=[]
        try:
            with tempfile.TemporaryDirectory(prefix='audio-live-check-') as folder:
                if injected:
                    with patch.object(audio.yt_dlp,'YoutubeDL',side_effect=factory):
                        result=audio.download_audio(video,folder,fetcher._ydl_opts(False),report=stages.append,use_cache=False)
                else:
                    result=audio.download_audio(video,folder,fetcher._ydl_opts(False),report=stages.append,use_cache=False)
                row.update(status='downloaded',strategy=result.strategy,bytes=result.path.stat().st_size,audio_validated=True)
        except Exception as exc:
            error=clean(exc)
            row.update(status='restricted' if audio.terminal_error(exc) else 'failed',error=error)
            if not audio.terminal_error(exc) or any(x in error.casefold() for x in ('429','not a bot')):
                fetcher.pause_if_blocked(exc)
        row.update(seconds=round(time.monotonic()-started,2),stages=stages,finished=db.now())
        results.append(row)
        Path(args.report).write_text(json.dumps(results,ensure_ascii=False,indent=2))
        print(json.dumps(row,ensure_ascii=False),flush=True)
    Path(args.report).write_text(json.dumps(results,ensure_ascii=False,indent=2))

if __name__=='__main__': main()
