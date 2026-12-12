"""Single-process Telegram runtime sharing the web application's guarded queue."""
import logging
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
import db
import fetcher
from local_summary import LocalSummaries
from .config import BotConfig
from .handlers import authorized_message
from .transport import TelegramClient, TelegramError
from .ai import AI, AIError

log = logging.getLogger(__name__)


class Runtime:
    def __init__(self, config, client=None, ai=None):
        self.config = config
        self.client = client or TelegramClient(config)
        self.ai = ai or AI()
        self.stop = threading.Event()
        self.executor = ThreadPoolExecutor(max_workers=1)
        self.lock = threading.Lock()
        self.jobs = set()
        self.last_ai = {}
        with db.connect() as conn:
            conn.executescript('''
                CREATE TABLE IF NOT EXISTS telegram_cursor (id INTEGER PRIMARY KEY CHECK(id=1), offset INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS telegram_ai_limits (user INTEGER PRIMARY KEY, at REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS telegram_users (id INTEGER PRIMARY KEY, video TEXT);
                CREATE TABLE IF NOT EXISTS telegram_watches (user INTEGER, video TEXT, stage TEXT, PRIMARY KEY(user,video));
            ''')

        self.summaries = LocalSummaries()

    def send(self, user, text):
        # 1800 Unicode code points fit Telegram's 4096 UTF-16 unit limit.
        for offset in range(0, len(text), 1800):
            self.client.send_text(user, text[offset:offset+1800])

    def send_transcript(self, user, video_id):
        video = db.get_video(video_id, include_comments=False)
        segments = video.get('transcript') if video else None
        if not segments:
            self.send(user, 'No saved transcript is available for this video.')
            return
        source = video.get('transcript_source') or 'Unknown'
        method = ('YouTube captions via youtube-transcript-api (no Whisper/audio transcription)'
                  if source == 'youtube-transcript-api' else source)
        words = sum(len(str(segment.get('text', '')).split()) for segment in segments)
        self.send(user, f"Transcript ready\nMethod: {method}\nLanguage: {video.get('transcript_lang') or 'Unknown'}"
                  f"\nSegments: {len(segments)} · Words: {words}\nSaved (UTC): {video.get('fetched_at') or 'Unknown'}")
        lines = [video.get('title') or video_id,
                 f'https://www.youtube.com/watch?v={video_id}', '']
        for segment in segments:
            seconds = max(0, int(segment.get('start', 0)))
            hours, remainder = divmod(seconds, 3600)
            minutes, seconds = divmod(remainder, 60)
            lines.append(f'[{hours:02}:{minutes:02}:{seconds:02}] {segment.get("text", "")}')
        self.client.send_document(user, f'{video_id}-transcript-timestamps.txt',
                                  ('\n'.join(lines) + '\n').encode('utf-8'))
        plain_text = ' '.join(str(segment.get('text', '')).strip() for segment in segments)
        self.client.send_document(user, f'{video_id}-transcript.txt',
                                  (plain_text + '\n').encode('utf-8'))

    def selected(self, user):
        with db.connect() as conn:
            row = conn.execute('SELECT video FROM telegram_users WHERE id=?', (user,)).fetchone()
        return row['video'] if row else None

    def status(self, video, user=None):
        text = f"{video.get('title') or video['id']}\nStatus: {video['status']} / {video.get('job_stage') or '-'}\n{video.get('error') or ''}\nComments: {video.get('comments_status', '-')} ({video.get('comment_count', 0)})"
        return text + ('\n\n' + self.summaries.status(user, video['id']) if user is not None else '')

    def enqueue_ai(self, user, kind, value):
        if not self.ai.enabled:
            self.send(user, 'AI is not configured. Set OPENROUTER_API_KEY and OPENROUTER_MODEL.')
            return
        key = (user, kind, value)
        with self.lock:
            if key in self.jobs or len(self.jobs) >= 5 or time.monotonic() - self.last_ai.get(user, -100) < 30:
                self.send(user, 'AI is busy or cooling down. Wait 30 seconds before another request.')
                return
            self.jobs.add(key)
            with db.connect() as conn:
                previous = conn.execute('SELECT at FROM telegram_ai_limits WHERE user=?', (user,)).fetchone()
                if previous and time.time() - previous['at'] < 30:
                    self.jobs.discard(key)
                    self.send(user, 'Wait 30 seconds before another AI request.')
                    return
                conn.execute('INSERT OR REPLACE INTO telegram_ai_limits VALUES (?,?)', (user, time.time()))
            self.last_ai[user] = time.monotonic()
        self.send(user, 'AI request queued.')
        self.executor.submit(self.run_ai, key)

    def run_ai(self, key):
        user, kind, value = key
        try:
            if kind == 'summary':
                answer = self.ai.summary(value)
            else:
                question, video = value
                answer = self.ai.ask(question, video)
            self.send(user, answer)
        except AIError as exc:
            self.send(user, str(exc))
        except Exception:
            log.error('Telegram AI task failed; no retry attempted.')
        finally:
            with self.lock:
                self.jobs.discard(key)

    def handle(self, update):
        message = authorized_message(update, self.config)
        if not message:
            return
        user, text = message.user_id, message.text
        command, _, argument = text.partition(' ')
        command = command.split('@')[0].lower()
        want_summary = any(token.lower() in {'-s', '-summary'} for token in text.split())
        force_whisper = any(token.lower() in {'-w', '-whisper'} for token in text.split())
        link_text = ' '.join(token for token in text.split() if token.lower() not in {'-w', '-whisper', '-s', '-summary'})
        video_id = fetcher.extract_video_id(link_text)
        if not video_id:
            match = re.search(r'https?://(?:www\.)?(?:youtube\.com|youtu\.be)/[^\s]+', text)
            video_id = fetcher.extract_video_id(match.group().rstrip(').,')) if match else None
        if video_id and not text.startswith('/'):
            video = db.get_video(video_id, include_comments=False, include_transcript=False)
            if not video:
                db.create_video(video_id, f'https://www.youtube.com/watch?v={video_id}')
            if not video or force_whisper:
                accepted, reason = (fetcher.start_background(video_id, force_whisper=True)
                                    if force_whisper else fetcher.start_background(video_id))
                if not accepted:
                    self.send(user, reason)
                    return
            if want_summary:
                self.summaries.request(user, video_id)
            with db.connect() as conn:
                conn.execute('INSERT OR REPLACE INTO telegram_users VALUES (?,?)', (user, video_id))
                conn.execute('INSERT OR REPLACE INTO telegram_watches VALUES (?,?,?)', (user, video_id, ''))
            current = db.get_video(video_id, include_comments=False, include_transcript=False)
            if current['status'] in {'done', 'error'}:
                self.notify()
            else:
                self.send(user, self.status(current, user))
            return
        if command in {'/start', '/help'}:
            self.send(user, 'Send a YouTube link. Saved videos are reused. Add -w or -whisper to force Whisper (minimum interval: 60 seconds). Add -s or -summary for an asynchronous local Ollama summary after transcript delivery; flags can be combined.\n/transcript [ID] — transcript file\n/status [ID] — status\n/videos — recent videos\n/use ID — select saved video\n/summary [ID] — local Ollama summary\n/ask question — selected video\n/askall question — saved archive\nQuestions currently require OpenRouter. Local summaries do not require keys.')
        elif command == '/videos':
            self.send(user, '\n'.join(f"{v['id']} — {v.get('title') or v['status']}" for v in db.list_videos()[:20]) or 'Archive is empty.')
        elif command in {'/use', '/status', '/summary', '/transcript'}:
            vid = fetcher.extract_video_id(argument) if argument else self.selected(user)
            video = db.get_video(vid, include_comments=False, include_transcript=False) if vid else None
            if not video:
                self.send(user, 'Select a saved video first: /use VIDEO_ID')
            elif command == '/transcript':
                self.send_transcript(user, vid)
            elif command == '/summary':
                self.summaries.request(user, vid)
                if video['status'] == 'pending':
                    with db.connect() as conn:
                        conn.execute('INSERT OR IGNORE INTO telegram_watches VALUES (?,?,?)', (user,vid,''))
                    self.send(user, 'Local summary requested; waiting for the transcript. Use /status for progress.')
                else:
                    self.send_transcript(user, vid)
                    self.summaries.enqueue(user, vid)
                    self.send(user, self.summaries.status(user, vid))
            else:
                if command == '/use':
                    with db.connect() as conn:
                        conn.execute('INSERT OR REPLACE INTO telegram_users VALUES (?,?)', (user, vid))
                self.send(user, self.status(video, user))
        else:
            question = argument if command in {'/ask', '/askall'} else text
            vid = None if command == '/askall' else self.selected(user)
            if not question or (command != '/askall' and not vid):
                self.send(user, 'Send a video link first, then ask a question.')
            else:
                self.enqueue_ai(user, 'ask', (question, vid))

    def notify(self):
        with db.connect() as conn:
            watches = conn.execute('SELECT * FROM telegram_watches').fetchall()
        for watch in watches:
            if watch['user'] not in self.config.allowed_user_ids:
                continue
            video = db.get_video(watch['video'], include_comments=False, include_transcript=False)
            if not video:
                with db.connect() as conn:
                    conn.execute('DELETE FROM telegram_watches WHERE user=? AND video=?', (watch['user'], watch['video']))
                continue
            stage = video['status'] + ':' + str(video.get('job_stage'))
            terminal = video['status'] in {'done', 'error'}
            if stage == watch['stage']:
                continue
            # Claim before send: never replay notifications after a crash.
            with db.connect() as conn:
                if terminal:
                    conn.execute('DELETE FROM telegram_watches WHERE user=? AND video=?', (watch['user'], watch['video']))
                else:
                    conn.execute('UPDATE telegram_watches SET stage=? WHERE user=? AND video=?', (stage, watch['user'], watch['video']))
            self.send(watch['user'], self.status(video, watch['user']))
            if terminal:
                try:
                    self.send_transcript(watch['user'], video['id'])
                except Exception:
                    self.summaries.fail_waiting(watch['user'], video['id'], 'Transcript delivery failed. Send /summary to retry.')
                    raise
                if self.summaries.waiting(watch['user'], video['id']):
                    if video['status'] == 'done':
                        self.summaries.enqueue(watch['user'], video['id'])
                        self.send(watch['user'], self.summaries.status(watch['user'], video['id']))
                    else:
                        self.summaries.fail_waiting(watch['user'], video['id'], 'Video processing failed. Retry the video before requesting a summary.')
        # Poll only the local database; inference runs on its own single worker.
        for delivery in self.summaries.deliveries():
            user = delivery['user']
            if user not in self.config.allowed_user_ids or not self.summaries.claim_delivery(user, delivery['video']):
                continue
            error = delivery['request_error'] or delivery['error']
            if error:
                self.send(user, 'Local summary failed: '+error)
            else:
                self.send(user, f"Summary ready · Ollama {delivery['model']}\nhttps://www.youtube.com/watch?v={delivery['video']}\n\n{delivery['answer']}")
                self.client.send_document(user, f"{delivery['video']}-summary.txt", delivery['answer'].encode('utf-8'))

    def run(self):
        delay = 2
        recovering = False
        try:
            while not self.stop.is_set():
                try:
                    with db.connect() as conn:
                        row = conn.execute('SELECT offset FROM telegram_cursor WHERE id=1').fetchone()
                    updates = self.client.get_updates(offset=row['offset'] if row else None, timeout=10)
                    for update in updates:
                        update_id = update.get('update_id')
                        if type(update_id) is not int or (row and update_id < row['offset']):
                            continue
                        # Claim before side effects. A failed response must never replay
                        # a YouTube download, an AI request or a document upload.
                        with db.connect() as conn:
                            conn.execute('INSERT OR REPLACE INTO telegram_cursor VALUES (1,?)', (update_id+1,))
                        self.handle(update)
                        row = {'offset': update_id+1}
                    self.notify()
                    if recovering:
                        log.info('Telegram polling recovered.')
                    recovering = False
                    delay = 2
                except Exception as exc:
                    wait = delay
                    status = None
                    if isinstance(exc, TelegramError):
                        status = exc.status
                        wait = max(wait, exc.retry_after)
                        # Invalid credentials / competing receiver require operator action.
                        # Check infrequently rather than silently terminating the thread.
                        if status in {400, 401, 403, 404, 409}:
                            wait = max(wait, 300)
                    # Never log exception text or URLs: they could include credentials.
                    log.warning('Telegram cycle failed (%s, HTTP %s); polling resumes in %s seconds. '
                                'Outgoing messages and completed actions are not replayed.',
                                type(exc).__name__, status or '-', wait)
                    recovering = True
                    if self.stop.wait(wait):
                        break
                    delay = min(delay * 2, 60)
        finally:
            self.client.close()


def start():
    try:
        config = BotConfig.from_env()
        if not config.enabled:
            return None
        runtime = Runtime(config)
        threading.Thread(target=runtime.run, name='telegram-bot', daemon=True).start()
        return runtime
    except Exception:
        log.error('Telegram configuration invalid; bot disabled. Web archive remains available.')
        return None
