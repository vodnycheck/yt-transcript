import hashlib
import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone

DATA_DIR = os.environ.get('DATA_DIR', './data')
DB_PATH = os.path.join(DATA_DIR, 'library.db')
_lock = threading.Lock()
SCHEMA = '''
CREATE TABLE IF NOT EXISTS videos (
    id TEXT PRIMARY KEY, url TEXT NOT NULL, title TEXT, channel TEXT,
    duration INTEGER, upload_date TEXT, thumbnail TEXT,
    status TEXT NOT NULL DEFAULT 'pending', error TEXT,
    transcript_lang TEXT, transcript_source TEXT, transcript TEXT,
    comments TEXT, comment_count INTEGER DEFAULT 0,
    created_at TEXT NOT NULL, fetched_at TEXT
);
CREATE TABLE IF NOT EXISTS video_comments (
    video_id TEXT NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    id TEXT NOT NULL, parent TEXT, payload TEXT NOT NULL, position INTEGER NOT NULL,
    PRIMARY KEY (video_id, id)
);
CREATE INDEX IF NOT EXISTS comments_parent ON video_comments(video_id, parent, position);
CREATE INDEX IF NOT EXISTS comments_position ON video_comments(video_id, position);
CREATE TABLE IF NOT EXISTS fetch_state (key TEXT PRIMARY KEY, value REAL NOT NULL);
'''
COMMENT_FIELDS = {
    'comments_status': "TEXT NOT NULL DEFAULT 'idle'",
    'comments_error': 'TEXT',
    'comments_message': 'TEXT',
    'comments_updated_at': 'TEXT',
    'comments_scan_limit': 'INTEGER NOT NULL DEFAULT 0',
    'comments_complete': 'INTEGER NOT NULL DEFAULT 0',
    'last_request_at': 'REAL NOT NULL DEFAULT 0',
    'transcript_attempt_at': 'REAL NOT NULL DEFAULT 0',
    'comments_attempt_at': 'REAL NOT NULL DEFAULT 0',
    'job_kind': "TEXT NOT NULL DEFAULT ''",
    'job_stage': "TEXT NOT NULL DEFAULT ''",
    'job_detail': "TEXT NOT NULL DEFAULT ''",
    'job_queued_at': 'TEXT',
    'job_started_at': 'TEXT',
    'job_updated_at': 'TEXT',
}


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


@contextmanager
def connect():
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys=ON')
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def _merge_comments(c, video_id, comments):
    position = c.execute('SELECT COALESCE(MAX(position), -1)+1 FROM video_comments WHERE video_id=?', (video_id,)).fetchone()[0]
    before = c.execute('SELECT COUNT(*) FROM video_comments WHERE video_id=?', (video_id,)).fetchone()[0]
    for comment in comments:
        payload = json.dumps(comment, ensure_ascii=False)
        comment_id = comment.get('id') or hashlib.sha256(payload.encode()).hexdigest()
        comment = {**comment, 'id': comment_id}
        parent = comment.get('parent')
        if parent == 'root':
            parent = None
        c.execute('''INSERT INTO video_comments(video_id,id,parent,payload,position)
                     VALUES (?,?,?,?,?) ON CONFLICT(video_id,id)
                     DO UPDATE SET parent=excluded.parent,payload=excluded.payload''',
                  (video_id, comment_id, parent, json.dumps(comment, ensure_ascii=False), position))
        position += 1
    after = c.execute('SELECT COUNT(*) FROM video_comments WHERE video_id=?', (video_id,)).fetchone()[0]
    c.execute('UPDATE videos SET comment_count=? WHERE id=?', (after, video_id))
    return after - before


def init():
    with _lock, connect() as c:
        c.executescript(SCHEMA)
        columns = {row['name'] for row in c.execute('PRAGMA table_info(videos)')}
        for name, definition in COMMENT_FIELDS.items():
            if name not in columns:
                c.execute(f'ALTER TABLE videos ADD COLUMN {name} {definition}')
        # Move the old JSON archive into indexed rows, preserving every saved comment.
        for row in c.execute("SELECT id,comments FROM videos WHERE comments IS NOT NULL AND comments!=''").fetchall():
            _merge_comments(c, row['id'], json.loads(row['comments']))
            c.execute('UPDATE videos SET comments=NULL WHERE id=?', (row['id'],))
        c.execute('''UPDATE videos SET transcript_attempt_at=COALESCE(unixepoch(fetched_at),0),
                     last_request_at=MAX(last_request_at,COALESCE(unixepoch(fetched_at),0)),
                     comments_attempt_at=MAX(comments_attempt_at,COALESCE(unixepoch(fetched_at),0))
                     WHERE transcript_attempt_at=0 AND fetched_at IS NOT NULL''')
        c.execute('UPDATE videos SET comments_updated_at=fetched_at WHERE comments_updated_at IS NULL AND fetched_at IS NOT NULL')
        c.execute("""UPDATE videos SET job_stage=CASE WHEN status='error' OR comments_status='error' THEN 'error' ELSE 'done' END,
                     job_kind='full',job_updated_at=COALESCE(comments_updated_at,fetched_at)
                     WHERE job_stage='' AND (fetched_at IS NOT NULL OR status='error' OR comments_status='error')""")


def upsert_pending(video_id, url):
    with _lock, connect() as c:
        c.execute('''INSERT INTO videos(id,url,status,created_at) VALUES (?,?,'pending',?)
                     ON CONFLICT(id) DO UPDATE SET status='pending',error=NULL,url=excluded.url''',
                  (video_id, url, now()))


def create_video(video_id, url):
    with _lock, connect() as c:
        c.execute("INSERT OR IGNORE INTO videos(id,url,status,created_at) VALUES (?,?,'new',?)", (video_id,url,now()))


def reserve_job(video_id, kind, force_whisper=False):
    """Persist cooldowns before queuing; duplicate clicks never trigger network work."""
    timestamp = time.time()
    with _lock, connect() as c:
        paused = c.execute("SELECT value FROM fetch_state WHERE key='blocked_until'").fetchone()
        if paused and timestamp < paused['value']:
            return False, f'Запросы остановлены после ограничения YouTube. Повторите вручную не раньше чем через {int(paused["value"]-timestamp)+1} сек.'
        row = c.execute('SELECT * FROM videos WHERE id=?', (video_id,)).fetchone()
        if not row:
            return False, 'Ролик не найден.'
        if row['status'] == 'pending' or row['comments_status'] == 'pending':
            return False, 'Для этого ролика уже выполняется загрузка.'
        until = row['last_request_at'] + 60
        if kind == 'full' and not force_whisper:
            until = max(until, row['transcript_attempt_at'] + 3600)
        elif kind == 'refresh':
            until = max(until, row['comments_attempt_at'] + 300)
        if timestamp < until:
            return False, f'Повторный запрос пока не запущен. Подождите ещё {int(until-timestamp)+1} сек.'
        if kind == 'full':
            c.execute("UPDATE videos SET status='pending',error=NULL,last_request_at=?,transcript_attempt_at=? WHERE id=?", (timestamp,timestamp,video_id))
        else:
            c.execute("UPDATE videos SET comments_status='pending',comments_error=NULL,comments_message=NULL,last_request_at=?,comments_attempt_at=? WHERE id=?", (timestamp,timestamp,video_id))
        c.execute("""UPDATE videos SET job_kind=?,job_stage='queued',job_detail='Ожидание своей очереди',
                     job_queued_at=?,job_started_at=NULL,job_updated_at=? WHERE id=?""", (kind,now(),now(),video_id))
        return True, None


def network_slot(video_id, kind):
    """At most one job starts per 30 seconds, including after container restarts."""
    timestamp = time.time()
    with _lock, connect() as c:
        paused = c.execute("SELECT value FROM fetch_state WHERE key='blocked_until'").fetchone()
        if paused and timestamp < paused['value']:
            raise RuntimeError('Задание отменено: запросы остановлены после ограничения YouTube. Автоматического повтора не будет.')
        row = c.execute("SELECT value FROM fetch_state WHERE key='last_start'").fetchone()
        delay = (row['value'] + 30 - timestamp) if row else 0
        if delay > 0:
            return delay
        if not c.execute('SELECT 1 FROM videos WHERE id=?', (video_id,)).fetchone():
            return None
        c.execute("INSERT INTO fetch_state(key,value) VALUES ('last_start',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (timestamp,))
        column = 'transcript_attempt_at' if kind == 'full' else 'comments_attempt_at'
        c.execute(f'UPDATE videos SET last_request_at=?,{column}=? WHERE id=?', (timestamp,timestamp,video_id))
        c.execute('UPDATE videos SET job_started_at=? WHERE id=?', (now(),video_id))
        return 0


def set_progress(video_id, stage, detail=''):
    with _lock, connect() as c:
        c.execute('UPDATE videos SET job_stage=?,job_detail=?,job_updated_at=? WHERE id=?', (stage,detail[:500],now(),video_id))


def pause_requests():
    with _lock, connect() as c:
        c.execute("INSERT INTO fetch_state(key,value) VALUES ('blocked_until',?) ON CONFLICT(key) DO UPDATE SET value=MAX(value,excluded.value)", (time.time()+900,))


def mark_error(video_id, message):
    with _lock, connect() as c:
        c.execute("UPDATE videos SET status='error',error=?,job_stage='error',job_updated_at=? WHERE id=?", (message[:2000],now(),video_id))


def _comments_saved(c, video_id, comments, limit, max_new=None):
    fetched_count = len(comments)
    truncated = False
    if max_new is not None:
        known = {r['id'] for r in c.execute('SELECT id FROM video_comments WHERE video_id=?', (video_id,))}
        filtered, new_count = [], 0
        for comment in comments:
            key = comment.get('id')
            if key and key in known:
                filtered.append(comment)
            elif new_count < max_new:
                filtered.append(comment)
                if key:
                    known.add(key)
                new_count += 1
            else:
                truncated = True
        comments = filtered
    added = _merge_comments(c, video_id, comments)
    complete = not truncated and (limit is None or fetched_count < limit)
    message = f'Добавлено новых: {added}. Проверено в этой загрузке: {len(comments)}.'
    if complete:
        message += ' Все доступные комментарии получены.'
    c.execute('''UPDATE videos SET comments_status='done',comments_error=NULL,
                 comments_message=?,comments_updated_at=?,comments_scan_limit=?,comments_complete=?,
                 job_stage='done',job_detail=?,job_updated_at=? WHERE id=?''',
              (message, now(), -1 if limit is None else limit, int(complete),message,now(), video_id))


def save_result(video_id, meta, transcript, lang, source, comments, comments_limit=300):
    with _lock, connect() as c:
        if not c.execute('SELECT 1 FROM videos WHERE id=?', (video_id,)).fetchone():
            return
        c.execute('''UPDATE videos SET title=?,channel=?,duration=?,upload_date=?,thumbnail=?,
                     transcript=?,transcript_lang=?,transcript_source=?,status='done',error=NULL,fetched_at=? WHERE id=?''',
                  (meta.get('title'),meta.get('channel'),meta.get('duration'),meta.get('upload_date'),
                   meta.get('thumbnail'),json.dumps(transcript, ensure_ascii=False),lang,source,now(),video_id))
        _comments_saved(c, video_id, comments, comments_limit)


def comments_pending(video_id):
    with _lock, connect() as c:
        c.execute("UPDATE videos SET comments_status='pending',comments_error=NULL,comments_message=NULL WHERE id=?", (video_id,))


def save_comments(video_id, comments, limit, max_new=None):
    with _lock, connect() as c:
        if c.execute('SELECT 1 FROM videos WHERE id=?', (video_id,)).fetchone():
            _comments_saved(c, video_id, comments, limit, max_new=max_new)


def comments_error(video_id, message):
    with _lock, connect() as c:
        c.execute("UPDATE videos SET comments_status='error',comments_error=?,comments_message=NULL,job_stage='error',job_updated_at=? WHERE id=?", (message[:2000],now(),video_id))


def list_videos(query=None):
    with connect() as c:
        sql = '''SELECT id,title,channel,duration,upload_date,thumbnail,status,error,comment_count,created_at,comments_status,job_stage,job_detail FROM videos'''
        params = ()
        if query:
            sql += ' WHERE title LIKE ? OR channel LIKE ? OR id=?'
            params = (f'%{query}%', f'%{query}%', query)
        return [dict(row) for row in c.execute(sql+' ORDER BY created_at DESC', params)]


def list_pending():
    with connect() as c:
        return [dict(row) for row in c.execute("SELECT id FROM videos WHERE status='pending'")]


def interrupt_comment_jobs():
    with _lock, connect() as c:
        c.execute("UPDATE videos SET comments_status='error',comments_error='Загрузка комментариев прервана перезапуском приложения.',job_stage='error',job_updated_at=? WHERE comments_status='pending'", (now(),))


def get_video(video_id, include_comments=True, include_transcript=True):
    # Do not read the large transcript/comments payload when showing comments or polling.
    fields = 'id,url,title,channel,duration,upload_date,thumbnail,status,error,transcript_lang,transcript_source,comment_count,created_at,fetched_at,' + ','.join(COMMENT_FIELDS)
    if include_transcript:
        fields += ',transcript'
    with connect() as c:
        row = c.execute(f'SELECT {fields} FROM videos WHERE id=?', (video_id,)).fetchone()
        if not row:
            return None
        video = dict(row)
        video['transcript'] = json.loads(video.get('transcript') or '[]')
        video['comments'] = [json.loads(r['payload']) for r in c.execute('SELECT payload FROM video_comments WHERE video_id=? ORDER BY position', (video_id,))] if include_comments else []
        return video


ROOT_CONDITION = '''(x.parent IS NULL OR NOT EXISTS
 (SELECT 1 FROM video_comments p WHERE p.video_id=x.video_id AND p.id=x.parent))'''


def comment_page(video_id, page=1, thread=None):
    """Bound rendering to 20 roots + 3 previews each, or 100 replies in one thread."""
    with connect() as c:
        if thread:
            row = c.execute('SELECT payload FROM video_comments WHERE video_id=? AND id=?', (video_id,thread)).fetchone()
            if not row:
                return None
            total = c.execute('SELECT COUNT(*) FROM video_comments WHERE video_id=? AND parent=?', (video_id,thread)).fetchone()[0]
            pages = max(1, (total+99)//100)
            page = min(max(1,page),pages)
            replies = [json.loads(r['payload']) for r in c.execute('SELECT payload FROM video_comments WHERE video_id=? AND parent=? ORDER BY position LIMIT 100 OFFSET ?', (video_id,thread,(page-1)*100))]
            root = json.loads(row['payload'])
            return dict(roots=[root], replies={root['id']:replies}, reply_counts={root['id']:total}, page=page,pages=pages,total=total,thread=thread)
        total = c.execute(f'SELECT COUNT(*) FROM video_comments x WHERE x.video_id=? AND {ROOT_CONDITION}', (video_id,)).fetchone()[0]
        pages = max(1,(total+19)//20)
        page = min(max(1,page),pages)
        roots = [json.loads(r['payload']) for r in c.execute(f'SELECT x.payload FROM video_comments x WHERE x.video_id=? AND {ROOT_CONDITION} ORDER BY x.position LIMIT 20 OFFSET ?', (video_id,(page-1)*20))]
        replies, counts = {}, {}
        for root in roots:
            key = root['id']
            counts[key] = c.execute('SELECT COUNT(*) FROM video_comments WHERE video_id=? AND parent=?', (video_id,key)).fetchone()[0]
            replies[key] = [json.loads(r['payload']) for r in c.execute('SELECT payload FROM video_comments WHERE video_id=? AND parent=? ORDER BY position LIMIT 3', (video_id,key))]
        return dict(roots=roots,replies=replies,reply_counts=counts,page=page,pages=pages,total=total,thread=None)


def delete_video(video_id):
    with _lock, connect() as c:
        c.execute('DELETE FROM videos WHERE id=?', (video_id,))
