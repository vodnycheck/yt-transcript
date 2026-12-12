"""Fetch YouTube metadata, captions and comments without downloading video."""
import logging
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs, urlparse

import yt_dlp
from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api._errors import TranscriptsDisabled

import db
from safe_logging import clean

log = logging.getLogger("fetcher")
_language_setting = os.environ.get("TRANSCRIPT_LANGS", "auto").strip()
LANGS = [] if _language_setting.lower() in {"", "auto"} else [
    lang.strip() for lang in _language_setting.split(",") if lang.strip()
]
MAX_COMMENTS = os.environ.get("MAX_COMMENTS", "300")
COOKIES_FILE = os.environ.get("COOKIES_FILE")
VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")

_executor = ThreadPoolExecutor(max_workers=1)
_active: set[str] = set()
_active_lock = threading.Lock()


def extract_video_id(url: str) -> str | None:
    """Accept an 11-character ID or a supported YouTube URL."""
    value = (url or "").strip()
    if VIDEO_ID_RE.fullmatch(value):
        return value
    try:
        parsed = urlparse(value if "://" in value else "https://" + value)
    except ValueError:
        return None
    host = (parsed.hostname or "").lower().rstrip(".")
    youtube_host = host == "youtube.com" or host.endswith(".youtube.com")
    if host != "youtu.be" and not youtube_host:
        return None

    video_id = None
    if host == "youtu.be":
        video_id = parsed.path.strip("/").split("/")[0]
    elif parsed.path == "/watch":
        video_id = parse_qs(parsed.query).get("v", [None])[0]
    else:
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) == 2 and parts[0] in {"shorts", "live", "embed", "v"}:
            video_id = parts[1]
    return video_id if video_id and VIDEO_ID_RE.fullmatch(video_id) else None


def _ydl_opts(with_comments: bool, comments_limit=MAX_COMMENTS) -> dict:
    opts = {
        "skip_download": True,
        "quiet": True,
        "no_warnings": False,
        "ignoreerrors": False,
        "retries": 0,
        "extractor_retries": 0,
        "fragment_retries": 0,
        "file_access_retries": 0,
        "socket_timeout": 30,
        "noplaylist": True,
        "getcomments": with_comments,
        "extractor_args": {
            "youtube": {
                "max_comments": [str(comments_limit), "all", "all", "all"],
                "comment_sort": ["top"],
            }
        },
    }
    opts['sleep_interval_requests'] = 1
    if COOKIES_FILE and os.path.isfile(COOKIES_FILE):
        opts["cookiefile"] = COOKIES_FILE
    return opts


class FetchProgress:
    """Use real extractor events; never expose raw URLs/cookies in the UI."""
    def __init__(self, video_id):
        self.video_id = video_id

    def debug(self, message):
        page = re.search(r'Downloading comment(?: replies)? API JSON page (\d+)', message)
        extracted = re.search(r'Extracted (\d+) comments', message)
        if page:
            label = 'ответов' if 'replies' in message else 'комментариев'
            db.set_progress(self.video_id, 'comments', f'Получение {label}: страница {page.group(1)}')
        elif extracted:
            db.set_progress(self.video_id, 'processing', f'Получено комментариев: {extracted.group(1)}')
        elif 'Downloading comment section' in message:
            db.set_progress(self.video_id, 'comments', 'Открытие списка комментариев')

    def warning(self, message):
        log.warning('%s', clean(message))

    def error(self, message):
        log.error('%s', clean(message))


def fetch_info(video_id: str, with_comments: bool = True, comments_limit=MAX_COMMENTS) -> dict:
    opts = _ydl_opts(with_comments, comments_limit)
    opts['logger'] = FetchProgress(video_id)
    from audio_downloader import strategy_options, fallback_eligible, provider_ready
    try:
        with yt_dlp.YoutubeDL(strategy_options(opts, 'default-ejs')) as ydl:
            return ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
    except Exception as exc:
        if not fallback_eligible(exc, metadata=True) or not provider_ready():
            raise
        log.warning('Metadata fallback video=%s reason=%s', video_id, clean(exc))
        time.sleep(3)
        with yt_dlp.YoutubeDL(strategy_options(opts, 'mweb-po')) as ydl:
            return ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)


def normalize_comments(info: dict) -> list[dict]:
    comments = []
    for c in info.get("comments") or []:
        comments.append({
            "id": c.get("id"),
            "parent": c.get("parent") or "root",
            "author": c.get("author"),
            "text": c.get("text", ""),
            "likes": c.get("like_count") or 0,
            "time": c.get("timestamp"),
            "time_text": c.get("_time_text"),
            "is_uploader": bool(c.get("author_is_uploader")),
        })
    return comments


def preferred_languages(info: dict) -> list[str]:
    """Use explicit preferences, then the original audio language from metadata."""
    original = info.get("language")
    if not original:
        originals = {
            code.removesuffix("-orig")
            for code in (info.get("automatic_captions") or {})
            if code.endswith("-orig")
        }
        if len(originals) == 1:
            original = originals.pop()
    return list(dict.fromkeys([*LANGS, *([original] if original else [])]))


def matching_language(available, preferred):
    for language in preferred:
        if language in available:
            return language
        base = language.split("-")[0]
        match = next((code for code in available if code.split("-")[0] == base), None)
        if match:
            return match
    return None


def transcript_via_api(video_id: str, info: dict):
    api = YouTubeTranscriptApi()
    available = list(api.list(video_id))
    if not available:
        return [], None
    transcript = None
    # A manual translation must not outrank captions in the original audio language.
    language = matching_language(
        [item.language_code for item in available], preferred_languages(info)
    )
    if language:
        matches = [item for item in available if item.language_code == language]
        transcript = next((item for item in matches if not item.is_generated), matches[0])
    if transcript is None:
        # Auto mode prefers a human-created track, then the first available track.
        transcript = next((item for item in available if not item.is_generated), available[0])
    fetched = transcript.fetch()
    segments = [
        {"start": s.start, "duration": s.duration, "text": s.text}
        for s in fetched
        if s.text and s.text.strip()
    ]
    return segments, fetched.language_code


def fetch_everything(video_id: str, force_whisper=False):
    stage = "Получение сведений и комментариев"
    try:
        db.set_progress(video_id, 'metadata', 'Получение сведений о ролике')
        info = fetch_info(video_id, with_comments=True)

        meta = {
            "title": info.get("title"),
            "channel": info.get("channel") or info.get("uploader"),
            "duration": info.get("duration"),
            "upload_date": info.get("upload_date"),
            "thumbnail": info.get("thumbnail"),
        }
        db.set_progress(video_id, 'processing', 'Подготовка комментариев')
        comments = normalize_comments(info)
        transcript, lang, source = [], None, None
        stage = "Получение субтитров"
        db.set_progress(video_id, 'transcript', 'Выбор языка и получение субтитров')
        if not force_whisper:
            try:
                transcript, lang = transcript_via_api(video_id, info)
                source = "youtube-transcript-api"
            except TranscriptsDisabled:
                # No captions is definitive only when metadata agrees.
                if info.get("subtitles") or info.get("automatic_captions"):
                    raise
        if force_whisper or (not transcript and os.getenv('WHISPER_ENABLED', 'true').lower() in {'true', '1'}):
            stage = "Локальное распознавание Whisper"
            from whisper_fallback import transcribe
            transcript, lang, source = transcribe(video_id, info, _ydl_opts(False))
        stage = "Сохранение данных"
        db.set_progress(video_id, 'saving', 'Сохранение транскрипта и комментариев в архив')
        db.save_result(video_id, meta, transcript or [], lang, source, comments,
                       comments_limit=None if MAX_COMMENTS == "all" else int(MAX_COMMENTS))
    except Exception as exc:
        log.exception("Fetching failed for %s", video_id)
        pause_if_blocked(exc)
        db.mark_error(video_id, f"{stage}: {clean(exc)}")


def fetch_comments(video_id, action):
    try:
        video = db.get_video(video_id, include_comments=False, include_transcript=False)
        if not video:
            return
        scanned = video['comments_scan_limit']
        if action == 'all' or (action == 'refresh' and scanned == -1):
            limit = None
        elif action == 'more':
            limit = max(scanned, video['comment_count'], 300) + 300
        else:
            limit = max(scanned, video['comment_count'], 300)
        db.set_progress(video_id, 'metadata', 'Получение сведений для загрузки комментариев')
        info = fetch_info(video_id, with_comments=True, comments_limit='all' if limit is None else limit)
        db.set_progress(video_id, 'processing', 'Подготовка комментариев, поиск повторов')
        comments = normalize_comments(info)
        db.set_progress(video_id, 'saving', 'Обновление архива комментариев')
        db.save_comments(video_id, comments, limit, max_new=300 if action == 'more' else None)
    except Exception as exc:
        log.exception('Comment loading failed for %s', video_id)
        pause_if_blocked(exc)
        db.comments_error(video_id, str(exc))


def pause_if_blocked(exc):
    from audio_downloader import terminal_error
    description = (type(exc).__name__ + ' ' + str(exc)).lower()
    blocked = any(marker in description for marker in ('429', 'requestblocked', 'ipblocked', 'too many requests', 'not a bot', 'unusual traffic', 'automated queries'))
    if blocked or ('403' in description and not terminal_error(exc)):
        db.pause_requests()


def _run_job(video_id, kind, force_whisper=False):
    try:
        while True:
            delay = db.network_slot(video_id, kind)
            if delay is None:
                return
            if delay <= 0:
                break
            db.set_progress(video_id, 'waiting', 'Ожидание разрешённого интервала между запросами')
            time.sleep(delay)
        if kind == 'full':
            fetch_everything(video_id, force_whisper=True) if force_whisper else fetch_everything(video_id)
        else:
            fetch_comments(video_id, kind)
    except Exception as exc:
        log.exception('Background job failed for %s', video_id)
        if kind == 'full':
            db.mark_error(video_id, str(exc))
        else:
            db.comments_error(video_id, str(exc))
    finally:
        with _active_lock:
            _active.discard(video_id)


def _submit_job(video_id, kind, force_whisper=False):
    with _active_lock:
        if video_id in _active:
            return False, 'Для этого ролика загрузка уже запущена или находится в очереди.'
        if len(_active) >= 20:
            return False, 'Очередь заполнена. Дождитесь завершения текущих загрузок.'
        accepted, message = (db.reserve_job(video_id, kind, force_whisper=True)
                             if force_whisper else db.reserve_job(video_id, kind))
        if not accepted:
            return False, message
        _active.add(video_id)
    _executor.submit(_run_job, video_id, kind, force_whisper)
    return True, None


def start_background(video_id, force_whisper=False):
    return _submit_job(video_id, 'full', force_whisper)


def start_comments(video_id, action):
    if action not in {'refresh', 'more', 'all'}:
        return False, 'Неизвестное действие.'
    video = db.get_video(video_id, include_comments=False, include_transcript=False)
    if not video:
        return False, 'Ролик не найден.'
    if action in {'all', 'more'} and video['comments_complete']:
        return False, 'Все доступные комментарии уже сохранены. Для проверки новых нажмите «Актуализировать комментарии».'
    return _submit_job(video_id, action)


def resume_pending():
    """Interrupted work is never retried automatically after restart."""
    for video in db.list_pending():
        db.mark_error(video['id'], 'Загрузка прервана перезапуском приложения.')
    db.interrupt_comment_jobs()
