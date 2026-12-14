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
from .handlers import authorized_message, authorized_callback
from .transport import TelegramClient, TelegramError
from .ai import AI, AIError
from .summary_format import timestamp_messages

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
                CREATE TABLE IF NOT EXISTS telegram_library (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, user INTEGER NOT NULL,
                    video TEXT NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
                    added TEXT NOT NULL, UNIQUE(user,video));
                CREATE INDEX IF NOT EXISTS telegram_library_user ON telegram_library(user,id);
            ''')

        with db.connect() as conn:
            columns = {row['name'] for row in conn.execute('PRAGMA table_info(telegram_watches)')}
            if 'auto_local' not in columns:
                conn.execute('ALTER TABLE telegram_watches ADD COLUMN auto_local INTEGER NOT NULL DEFAULT 0')

        self.summaries = LocalSummaries()
        # Reconstruct known bookmarks from persisted selections and requests.
        with db.connect() as conn:
            conn.execute('''INSERT OR IGNORE INTO telegram_library(user,video,added)
                SELECT u.id,u.video,? FROM telegram_users u JOIN videos v ON v.id=u.video''', (db.now(),))
            conn.execute('''INSERT OR IGNORE INTO telegram_library(user,video,added)
                SELECT r.user,r.video,? FROM local_summary_requests r JOIN videos v ON v.id=r.video''', (db.now(),))
            conn.execute('''INSERT OR IGNORE INTO telegram_library(user,video,added)
                SELECT w.user,w.video,? FROM telegram_watches w JOIN videos v ON v.id=w.video''', (db.now(),))

    def send(self, user, text, reply_markup=None):
        # 1800 Unicode code points fit Telegram's 4096 UTF-16 unit limit.
        for offset in range(0, len(text), 1800):
            chunk = text[offset:offset+1800]
            if reply_markup is not None and offset+1800 >= len(text):
                self.client.send_text(user, chunk, reply_markup=reply_markup)
            else:
                self.client.send_text(user, chunk)

    def remember_video(self, user, video):
        with db.connect() as conn:
            previous = conn.execute('SELECT id FROM telegram_library WHERE user=? AND video=?', (user,video)).fetchone()
            if previous:
                return previous['id']
            conn.execute('INSERT OR IGNORE INTO telegram_library(user,video,added) VALUES (?,?,?)', (user,video,db.now()))
            return conn.execute('SELECT id FROM telegram_library WHERE user=? AND video=?', (user,video)).fetchone()['id']

    def library_video(self, user, number):
        if not str(number).isdigit() or len(str(number)) > 18:
            return None
        with db.connect() as conn:
            row = conn.execute('SELECT video FROM telegram_library WHERE user=? AND id=?', (user,int(number))).fetchone()
        return row['video'] if row else None

    def resolve_video(self, user, argument):
        argument = argument.strip().lstrip('#')
        if argument.isdigit():
            found = self.library_video(user, argument)
            return found or (fetcher.extract_video_id(argument) if len(argument) == 11 else None)
        return fetcher.extract_video_id(argument)

    def show_menu(self, user):
        self.send(user, 'Короткие видео получают локальное саммари автоматически; для длинных его можно запросить позже.\n\n'
                  '📚 Мои видео — список с постоянными короткими ID и кнопками.\n'
                  '📝 Саммари — выбрать видео для OpenRouter.\n'
                  'Облако сразу: ссылка -c · позже: /summary 12 -c.\n'
                  '-c / -cloud — саммари через OpenRouter. Облачные запросы платные.\n'
                  'Короткий транскрипт: саммари локально после файлов. Длинный: саммари по запросу /summary ID.',
                  {'keyboard': [[{'text':'📚 Мои видео'},{'text':'📝 Саммари'}],
                                [{'text':'📊 Статус'},{'text':'📄 Транскрипт'}],
                                [{'text':'❔ Помощь'}]], 'resize_keyboard':True, 'is_persistent':True})

    def show_help(self, user):
        self.send(user,
            'Как пользоваться ботом\n\n'
            'Пришли ссылку на YouTube. Сначала придут два TXT-файла транскрипта: с таймкодами и без. '
            'Если текст небольшой, саммари сделается локально и придёт позже. Для большого текста запроси его отдельно.\n\n'
            'Команды\n'
            '/menu — открыть меню\n'
            '/videos — мои видео, новые сверху\n'
            '/videos 2 — вторая страница\n'
            '/use 12 — выбрать видео #12\n'
            '/transcript 12 — получить сохранённый транскрипт\n'
            '/status 12 — статус загрузки и саммари\n'
            '/summary 12 — получить готовое саммари или запустить обработку\n'
            '/summary 12 -c — саммари через OpenRouter\n'
            '/summary 12 -l — саммари только локально\n'
            '/ask вопрос — вопрос по выбранному видео\n'
            '/askall вопрос — вопрос по всему архиву\n'
            '/help — эта справка\n\n'
            'Флаги рядом со ссылкой\n'
            '-c / -cloud — принудительно OpenRouter\n'
            '-l / -local — только локальная модель\n'
            '-s / -summary — запросить саммари с автоматическим выбором режима\n'
            '-w / -whisper — распознать аудио через Whisper\n\n'
            'Примеры: ссылка -c · ссылка -w -c · /summary 12 -c\n'
            'Не сочетай -c и -l.\n\n'
            'ID приходит вместе с транскриптом; его также видно в /videos. '
            'Вместо номера можно передать YouTube ID или ссылку. '
            '/status, /transcript и /summary без ID используют выбранное видео.\n\n'
            'OpenRouter и ответы на вопросы могут расходовать средства API. '
            'Автоматическое локальное саммари при ошибке не переключается в облако.',
            {'inline_keyboard': [[{'text':'📚 Мои видео','callback_data':'list:1'},
                                  {'text':'Меню','callback_data':'menu'}]]})

    def summary_action(self, user, number, video_id):
        """Use persisted state for every summary entry point, including old buttons."""
        state, _ = self.summaries.view(user,video_id)
        if state in {'active','waiting'}:
            return 'Саммари уже запрошено. Посмотреть ход обработки:', {'text':'📊 Статус саммари','callback_data':f'status:{number}'}
        if state == 'downloading':
            return 'Транскрипт ещё загружается. Посмотреть состояние:', {'text':'📊 Статус загрузки','callback_data':f'status:{number}'}
        if state == 'missing':
            return 'Нет сохранённого транскрипта для саммари. Посмотреть состояние:', {'text':'📊 Статус видео','callback_data':f'status:{number}'}
        if state == 'ready':
            return 'Саммари готово. Можно получить сохранённый результат:', {'text':'📄 Получить саммари','callback_data':f'result:{number}'}
        return 'Саммари через OpenRouter (платно):', {'text':'☁️ Саммари · OpenRouter','callback_data':f'summary:{number}:cloud'}

    def send_video_actions(self, user, video_id):
        number = self.remember_video(user,video_id)
        hint, action = self.summary_action(user,number,video_id)
        self.send(user, f'Видео #{number}. {hint}', {'inline_keyboard':[
            [action], [{'text':'Карточка видео','callback_data':f'video:{number}'}]]})

    def show_videos(self, user, page=1):
        # With one allowed user this is a personal archive, including web uploads.
        # With several users, only their remembered links/selections are listed.
        with db.connect() as conn:
            if len(self.config.allowed_user_ids) == 1:
                conn.execute('''INSERT OR IGNORE INTO telegram_library(user,video,added)
                    SELECT ?,v.id,v.created_at FROM videos v WHERE NOT EXISTS
                    (SELECT 1 FROM telegram_library l WHERE l.user=? AND l.video=v.id)
                    ORDER BY v.created_at,v.id''', (user,user))
            total = conn.execute('SELECT COUNT(*) FROM telegram_library WHERE user=?', (user,)).fetchone()[0]
            pages = max(1,(total+7)//8)
            page = max(1,min(page,pages))
            rows = conn.execute('''SELECT l.id,l.video,v.title,v.status FROM telegram_library l JOIN videos v ON v.id=l.video
                WHERE l.user=? ORDER BY v.created_at DESC,v.id DESC LIMIT 8 OFFSET ?''', (user,(page-1)*8)).fetchall()
        if not rows:
            self.send(user, 'Список пуст. Пришли ссылку на YouTube — видео получит ID после сохранения.')
            return
        lines = [f'Мои видео · {page}/{pages} · всего {total} · новые сверху', 'Нажми название для действий. Кнопка рядом учитывает состояние саммари.\n']
        buttons = []
        for row in rows:
            title = ' '.join((row['title'] or 'Видео загружается').split())
            lines.append(f"#{row['id']} · {title[:100]} · {row['status']}")
            _, action = self.summary_action(user,row['id'],row['video'])
            buttons.append([{'text':f"#{row['id']} · {title[:38]}", 'callback_data':f"video:{row['id']}"}, action])
        navigation = []
        if page > 1: navigation.append({'text':'← Назад','callback_data':f'list:{page-1}'})
        if page < pages: navigation.append({'text':'Дальше →','callback_data':f'list:{page+1}'})
        if navigation: buttons.append(navigation)
        buttons.append([{'text':'Меню','callback_data':'menu'}])
        lines.append('\nКоманда: /summary ID · следующая страница: /videos НОМЕР')
        self.send(user, '\n'.join(lines), {'inline_keyboard':buttons})

    def show_video(self, user, number):
        video_id = self.library_video(user, number)
        video = db.get_video(video_id,include_comments=False,include_transcript=False) if video_id else None
        if not video:
            self.send(user, 'Видео с таким ID не найдено в твоём списке. Открой /videos.')
            return
        with db.connect() as conn:
            conn.execute('INSERT OR REPLACE INTO telegram_users VALUES (?,?)', (user,video_id))
        hint, action = self.summary_action(user,number,video_id)
        details = [{'text':'📄 Транскрипт','callback_data':f'transcript:{number}'}]
        if action['callback_data'] != f'status:{number}':
            details.append({'text':'📊 Статус','callback_data':f'status:{number}'})
        self.send(user, f"#{number} · {video.get('title') or video_id}\nhttps://www.youtube.com/watch?v={video_id}\n\n"
                  + self.status(video,user) + '\n\n' + hint, {'inline_keyboard':[
                      [action],
                      details,
                      [{'text':'📚 Мои видео','callback_data':'list:1'}]]})

    def summary_information(self, delivery, number):
        backend = 'OpenRouter' if delivery['backend'] == 'openrouter' else 'Ollama · локально'
        lines = [f'Обработка саммари · видео #{number}', f"Модель: {delivery['model']}", f'Сервис: {backend}']
        if delivery['reused']:
            lines.append('Повторная выдача готового саммари: новых расходов $0. Ниже данные исходной обработки.')
        elapsed = delivery['elapsed_seconds']
        if elapsed is not None:
            seconds = max(0,round(elapsed))
            minutes,seconds = divmod(seconds,60)
            hours,minutes = divmod(minutes,60)
            duration = (f'{hours} ч ' if hours else '') + f'{minutes} мин {seconds} с'
            lines.append('Время обработки: '+duration+' (без ожидания в очереди)')
        else:
            lines.append('Время обработки: не записано для старого результата')
        cost = delivery['cost_usd']
        if delivery['backend'] == 'ollama':
            lines.append('Расход OpenRouter: $0 — локальная обработка')
        elif not delivery['cost_complete']:
            if cost is not None and cost > 0:
                lines.append(f'Известная стоимость по API: ${cost:.6f}; полная сумма не подтверждена')
            else:
                lines.append('Стоимость: API не вернул полные данные')
        elif cost is not None:
            lines.append(f'Стоимость по данным API: ${cost:.6f}')
        else:
            lines.append('Стоимость: не записана')
        if delivery['input_tokens'] is not None and delivery['output_tokens'] is not None:
            lines.append(f"Токены по ответам сервиса: вход {delivery['input_tokens']}, выход {delivery['output_tokens']}")
        if delivery['cached']:
            lines.append('Итог взят из кеша')
        lines.append('Маршрут: '+str(delivery['route_reason'] or '-'))
        lines.append('Создано (UTC): '+str(delivery['updated']))
        return '\n'.join(lines)

    def handle_callback(self, update):
        query = authorized_callback(update,self.config)
        if not query:
            return
        match = re.fullmatch(r'(menu|(?:list|video|transcript|status|result):[1-9][0-9]{0,17}|summary:[1-9][0-9]{0,17}:(?:auto|local|cloud|quality))',query.data)
        if not match:
            return
        self.client.answer_callback(query.callback_id)
        if query.data == 'menu':
            return self.show_menu(query.user_id)
        action,number,*modes = query.data.split(':')
        if action == 'list':
            return self.show_videos(query.user_id,int(number))
        if action == 'video':
            return self.show_video(query.user_id,number)
        if not self.library_video(query.user_id,number):
            self.send(query.user_id,'Видео не найдено в твоём списке. Открой /videos.')
            return
        if action == 'result':
            video_id = self.library_video(query.user_id,number)
            state, ready = self.summaries.view(query.user_id,video_id)
            if state != 'ready':
                return self.show_video(query.user_id,number)
            with db.connect() as conn:
                conn.execute("""UPDATE local_summary_requests SET state='attached',reused=1 WHERE user=? AND video=?
                    AND job=? AND state!='waiting' AND error IS NULL""", (query.user_id,video_id,ready['id']))
            self.notify()
            return
        if action == 'summary':
            video_id = self.library_video(query.user_id,number)
            _, current = self.summary_action(query.user_id,number,video_id)
            if not current['callback_data'].startswith('summary:'):
                # A previously sent keyboard may be stale. Never start work from it.
                return self.show_video(query.user_id,number)
        # Old Sonnet buttons now follow the same primary-first cloud policy.
        mode = 'cloud' if modes and modes[0] == 'quality' else (modes[0] if modes else 'auto')
        suffix = ' -'+mode if mode != 'auto' else ''
        return self.handle_text(query.user_id,'/'+action+' '+number+suffix)

    def send_transcript(self, user, video_id, show_actions=True):
        video = db.get_video(video_id, include_comments=False)
        segments = video.get('transcript') if video else None
        if not segments:
            self.send(user, 'No saved transcript is available for this video.')
            return
        number = self.remember_video(user,video_id)
        source = video.get('transcript_source') or 'Unknown'
        method = ('YouTube captions via youtube-transcript-api (no Whisper/audio transcription)'
                  if source == 'youtube-transcript-api' else source)
        words = sum(len(str(segment.get('text', '')).split()) for segment in segments)
        self.send(user, f"Transcript ready · ID #{number}\nMethod: {method}\nLanguage: {video.get('transcript_lang') or 'Unknown'}"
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
        if show_actions:
            self.send_video_actions(user,video_id)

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
        if isinstance(update,dict) and 'callback_query' in update:
            return self.handle_callback(update)
        message = authorized_message(update, self.config)
        if not message:
            return
        return self.handle_text(message.user_id,message.text)

    def handle_text(self, user, text):
        text = {'📚 Мои видео':'/videos','📝 Саммари':'/videos','📊 Статус':'/status',
                '📄 Транскрипт':'/transcript','❔ Помощь':'/help','help':'/help','помощь':'/help'}.get(text,text)
        parts = text.strip().split(maxsplit=1)
        command = parts[0] if parts else ''
        argument = parts[1] if len(parts) > 1 else ''
        command = command.split('@')[0].lower()
        want_summary = any(token.lower() in {'-s', '-summary'} for token in text.split())
        if {token.lower() for token in text.split()} & {'-quality', '-ai', '-openrouter'}:
            self.send(user, 'Для саммари через OpenRouter используй флаг -c / -cloud. Например: /summary 12 -c')
            return
        aliases = {'-c': '-cloud', '-l': '-local'}
        mode_flags = {aliases.get(token.lower(), token.lower()) for token in text.split()} & {'-local', '-cloud'}
        summary_mode = next(iter(mode_flags))[1:] if len(mode_flags) == 1 else 'auto'
        if len(mode_flags) > 1:
            self.send(user, 'Choose only one summary mode: -l / -local or -c / -cloud.')
            return
        want_summary = want_summary or bool(mode_flags)
        force_whisper = any(token.lower() in {'-w', '-whisper'} for token in text.split())
        link_text = ' '.join(token for token in text.split() if token.lower() not in {'-w', '-whisper', '-s', '-summary', '-local', '-cloud', '-c', '-l'})
        video_id = fetcher.extract_video_id(link_text)
        if not video_id:
            match = re.search(r'https?://(?:www\.)?(?:youtube\.com|youtu\.be)/[^\s]+', text)
            video_id = fetcher.extract_video_id(match.group().rstrip(').,')) if match else None
        if video_id and not text.startswith('/'):
            video = db.get_video(video_id, include_comments=False, include_transcript=False)
            if not video:
                db.create_video(video_id, f'https://www.youtube.com/watch?v={video_id}')
            self.remember_video(user,video_id)
            if not video or video['status'] == 'new' or force_whisper:
                accepted, reason = (fetcher.start_background(video_id, force_whisper=True)
                                    if force_whisper else fetcher.start_background(video_id))
                if not accepted:
                    self.send(user, reason)
                    return
            if want_summary:
                self.summaries.request(user, video_id, summary_mode)
            with db.connect() as conn:
                conn.execute('INSERT OR REPLACE INTO telegram_users VALUES (?,?)', (user, video_id))
                conn.execute('''INSERT INTO telegram_watches (user,video,stage,auto_local) VALUES (?,?,?,?)
                    ON CONFLICT(user,video) DO UPDATE SET stage=excluded.stage,auto_local=excluded.auto_local''',
                    (user, video_id, '', int(not want_summary)))
            current = db.get_video(video_id, include_comments=False, include_transcript=False)
            if current['status'] in {'done', 'error'}:
                self.notify()
            else:
                self.send(user, self.status(current, user))
            return
        if command in {'/start', '/menu'}:
            self.show_menu(user)
        elif command == '/help':
            self.show_help(user)
        elif command == '/videos':
            page = int(argument) if argument.isdigit() and len(argument) < 10 else 1
            self.show_videos(user,page)
        elif command in {'/use', '/status', '/summary', '/transcript'}:
            if command == '/summary':
                argument = ' '.join(t for t in argument.split() if t.lower() not in {'-local', '-cloud', '-c', '-l'})
            vid = self.resolve_video(user,argument) if argument else self.selected(user)
            video = db.get_video(vid, include_comments=False, include_transcript=False) if vid else None
            if not video:
                self.send(user, 'Select a saved video first: /use VIDEO_ID')
            elif command == '/transcript':
                self.send_transcript(user, vid)
            elif command == '/summary':
                self.remember_video(user,vid)
                with db.connect() as conn:
                    conn.execute('INSERT OR REPLACE INTO telegram_users VALUES (?,?)', (user,vid))
                if not self.summaries.request(user, vid, summary_mode):
                    self.send(user, self.summaries.status(user,vid))
                    return
                if video['status'] == 'pending':
                    with db.connect() as conn:
                        conn.execute('INSERT OR IGNORE INTO telegram_watches (user,video,stage) VALUES (?,?,?)', (user,vid,''))
                    self.send(user, 'Summary requested; waiting for the transcript. Use /status for progress.')
                else:
                    self.summaries.enqueue(user, vid)
                    self.send(user, self.summaries.status(user, vid))
            else:
                if command == '/use':
                    self.remember_video(user,vid)
                    with db.connect() as conn:
                        conn.execute('INSERT OR REPLACE INTO telegram_users VALUES (?,?)', (user, vid))
                self.send(user, self.status(video, user))
        elif command.startswith('/') and command not in {'/ask', '/askall'}:
            self.send(user, 'Неизвестная команда. Список команд: /help')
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
                    self.send_transcript(watch['user'], video['id'], show_actions=False)
                except Exception:
                    self.summaries.fail_waiting(watch['user'], video['id'], 'Transcript delivery failed. Send /summary to retry.')
                    raise
                if video['status'] == 'done' and watch['auto_local'] and not self.summaries.waiting(watch['user'], video['id']):
                    # Only plain-link watches opt in. Never auto-select a paid route.
                    source = db.get_video(video['id'], include_comments=False)
                    if self.summaries.request_automatic_local(watch['user'], source):
                        self.send(watch['user'], 'Транскрипт подходит для локальной модели. Саммари готовится; статус: /status')
                if self.summaries.waiting(watch['user'], video['id']):
                    if video['status'] == 'done':
                        self.summaries.enqueue(watch['user'], video['id'])
                        self.send(watch['user'], self.summaries.status(watch['user'], video['id']))
                    else:
                        self.summaries.fail_waiting(watch['user'], video['id'], 'Video processing failed. Retry the video before requesting a summary.')
                self.send_video_actions(watch['user'],video['id'])
        # Poll only the local database; inference runs on its own single worker.
        for delivery in self.summaries.deliveries():
            user = delivery['user']
            if user not in self.config.allowed_user_ids or not self.summaries.claim_delivery(user, delivery['video']):
                continue
            error = delivery['request_error'] or delivery['error']
            if error:
                self.send(user, 'Summary failed: '+error)
            else:
                number = self.remember_video(user,delivery['video'])
                summary_text = f"Саммари · видео #{number}\nhttps://www.youtube.com/watch?v={delivery['video']}\n\n{delivery['answer']}"
                for chunk, entities in timestamp_messages(summary_text, delivery['video']):
                    self.client.send_text(user, chunk, entities=entities)
                self.client.send_document(user, f"{delivery['video']}-summary.txt", delivery['answer'].encode('utf-8'))
                self.send(user,self.summary_information(delivery,number), {'inline_keyboard':[
                    [{'text':'📊 Статус','callback_data':f'status:{number}'},
                     {'text':'Карточка видео','callback_data':f'video:{number}'}],
                    [{'text':'📚 Мои видео','callback_data':'list:1'}]]})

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
