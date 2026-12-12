"""Bounded YouTube audio strategies, validated local cache and explicit terminal errors."""
import copy
import hashlib
import json
import logging
import os
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

import av
import requests
import yt_dlp
import db
from safe_logging import clean

log = logging.getLogger(__name__)


class AudioUnavailable(RuntimeError):
    pass


def terminal_error(error):
    text = str(error).casefold()
    return any(s in text for s in (
        '429', 'too many requests', "confirm you're not a bot", 'sign in to confirm',
        'private video', 'video unavailable', 'video has been removed', 'video is not available',
        'not available in your country', 'not available in your region', 'not made this video available', 'geo restricted',
        'drm', 'members-only', 'members only', 'join this channel', 'confirm your age',
        'age-restricted', 'login required', 'authentication required', 'ipblocked', 'requestblocked',
        'not a bot', 'copyright', 'this live event will begin', 'premieres in', 'live/upcoming broadcasts'))


def fallback_eligible(error, metadata=False):
    if terminal_error(error):
        return False
    text = str(error).casefold()
    markers = ('no video formats', 'requested format is not available', 'signature',
               'nsig', 'challenge solving', 'invalid audio file')
    return any(s in text for s in markers) or (not metadata and any(s in text for s in ('http error 403', 'http error 404', 'http error 500', 'http error 502', 'http error 503')))


def strategy_options(base, strategy):
    options = dict(base)
    args = copy.deepcopy(base.get('extractor_args') or {})
    provider = os.getenv('BGUTIL_BASE_URL', '').rstrip('/')
    if provider:
        args['youtubepot-bgutilhttp'] = {'base_url': [provider]}
    if strategy == 'mweb-po':
        if not provider:
            raise AudioUnavailable('PO-token fallback is not configured.')
        args.setdefault('youtube', {})['player_client'] = ['mweb']
    else:
        args.setdefault('youtube', {})['player_client'] = ['default']
    options['extractor_args'] = args
    # A fallback is a different extraction strategy, not an unbounded retry loop.
    options.update(retries=0, extractor_retries=0, fragment_retries=0, file_access_retries=0,
                   skip_unavailable_fragments=False)
    return options


def provider_ready():
    url = os.getenv('BGUTIL_BASE_URL', '').rstrip('/')
    if not url:
        return False
    try:
        return requests.get(url+'/ping', timeout=(3,5), allow_redirects=False).status_code == 200
    except requests.RequestException:
        return False


def validate_audio(path):
    try:
        if not Path(path).is_file() or Path(path).stat().st_size == 0:
            raise ValueError('empty')
        with av.open(str(path)) as container:
            if not container.streams.audio:
                raise ValueError('no audio stream')
            frame = next(container.decode(audio=0))
            if frame.samples <= 0:
                raise ValueError('empty frame')
    except Exception:
        raise AudioUnavailable('Invalid audio file: no decodable audio stream.') from None


@dataclass(frozen=True)
class AudioResult:
    path: Path
    strategy: str
    cached: bool = False


def file_hash(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as source:
        for chunk in iter(lambda: source.read(1024*1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _cached(root, video_id):
    manifest = root/(video_id+'.json')
    try:
        data = json.loads(manifest.read_text())
        name = data['file']
        if Path(name).name != name or not name.startswith(video_id+'.'):
            return None
        path = root/name
        if time.time()-data['created'] > int(os.getenv('AUDIO_CACHE_TTL_HOURS','48'))*3600:
            return None
        if path.stat().st_size != data['size']:
            return None
        if file_hash(path) != data['sha256']:
            return None
        validate_audio(path)
        os.utime(path, None)
        return AudioResult(path, data['strategy'], True)
    except (OSError, ValueError, KeyError, TypeError, AudioUnavailable):
        return None


def _save_cache(root, video_id, path, strategy):
    limit = int(os.getenv('AUDIO_CACHE_MAX_MB','2048'))*1024*1024
    size = path.stat().st_size
    if size > limit:
        return path
    files = sorted((p for p in root.iterdir() if p.suffix != '.json' and p.is_file()), key=lambda p:p.stat().st_mtime)
    used = sum(p.stat().st_size for p in files)
    for old in files:
        if used+size <= limit:
            break
        used -= old.stat().st_size
        old.unlink(missing_ok=True)
        (root/(old.stem+'.json')).unlink(missing_ok=True)
    destination = root/(video_id+path.suffix)
    shutil.copyfile(path, destination)
    manifest = root/(video_id+'.json')
    temporary = root/(video_id+'.json.tmp')
    temporary.write_text(json.dumps({'file':destination.name,'created':time.time(),
                                    'size':size,'strategy':strategy,'sha256':file_hash(destination)}))
    temporary.replace(manifest)
    return destination


def download_audio(video_id, directory, base_options, *, report=None, use_cache=True):
    # IDs come from extract_video_id; also guard this reusable entry point.
    import re
    if not re.fullmatch(r'[A-Za-z0-9_-]{11}', video_id):
        raise ValueError('Invalid video ID.')
    root = Path(db.DATA_DIR)/'audio-cache'
    if use_cache:
        root.mkdir(parents=True,exist_ok=True)
        cached = _cached(root, video_id)
        if cached:
            log.info('Audio cache hit video=%s bytes=%s strategy=%s', video_id,cached.path.stat().st_size,cached.strategy)
            if report: report('Используется сохранённое аудио')
            return cached
    last_report = [0.0]

    def progress(event):
        if event.get('status') == 'finished':
            log.info('Audio downloaded video=%s bytes=%s', video_id,event.get('downloaded_bytes'))
        elif event.get('status') == 'downloading' and time.monotonic()-last_report[0] >= 30:
            last_report[0] = time.monotonic()
            log.info('Audio download video=%s bytes=%s total=%s', video_id,event.get('downloaded_bytes'),event.get('total_bytes') or event.get('total_bytes_estimate'))

    class Logger:
        def debug(self, message):
            if '[jsc:' in message:
                log.info('Audio video=%s %s',video_id,clean(message))
        def warning(self, message): log.warning('Audio video=%s %s',video_id,clean(message))
        def error(self, message): log.error('Audio video=%s %s',video_id,clean(message))

    errors = []
    def reject_live(info, *, incomplete=False):
        if info.get('is_live') or info.get('live_status') in {'is_live', 'is_upcoming'}:
            return 'Live/upcoming broadcasts cannot be downloaded for offline transcription.'
        return None

    for index,strategy in enumerate(('default-ejs','mweb-po')):
        if index:
            if not provider_ready():
                raise AudioUnavailable('Audio download failed; PO-token service unavailable. No further attempts. '+ '; '.join(errors))
            time.sleep(3)
        if report: report('Скачивание аудио: '+strategy)
        log.info('Audio extraction video=%s strategy=%s attempt=%s/2',video_id,strategy,index+1)
        options = strategy_options(base_options,strategy)
        options.update(skip_download=False,getcomments=False,
                       format='bestaudio' if not index else 'bestaudio/best[height<=360][acodec!=none]',
                       outtmpl=os.path.join(directory,f'audio-{index}.%(ext)s'),noprogress=True,
                       continuedl=False,overwrites=True,logger=Logger(),progress_hooks=[progress],
                       match_filter=reject_live,break_on_reject=True)
        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                info = ydl.extract_info(f'https://www.youtube.com/watch?v={video_id}',download=True)
                path = Path(ydl.prepare_filename(info))
            validate_audio(path)
            if use_cache:
                try:
                    path = _save_cache(root,video_id,path,strategy)
                except OSError:
                    log.warning('Audio cache write failed video=%s; using temporary audio',video_id)
            log.info('Audio ready video=%s strategy=%s bytes=%s format=%s',video_id,strategy,path.stat().st_size,info.get('format_id'))
            return AudioResult(path,strategy)
        except Exception as exc:
            errors.append(clean(exc))
            log.warning('Audio strategy failed video=%s strategy=%s reason=%s',video_id,strategy,clean(exc))
            if index or not fallback_eligible(exc):
                raise AudioUnavailable('; '.join(errors)) from None
    raise AudioUnavailable('Audio download failed.')
