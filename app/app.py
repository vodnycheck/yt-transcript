import io
import json
import logging
import os
import re
import secrets
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from urllib.parse import urlsplit

from flask import (
    Flask,
    Response,
    abort,
    flash,
    jsonify,
    g,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)

import db
import fetcher
from safe_logging import configure as configure_logs
from i18n import LANGUAGES, JS_KEYS, language, t, message as translate_message

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
db.init()
configure_logs(db.DATA_DIR)
fetcher.resume_pending()
DISPLAY_TIMEZONE = ZoneInfo(os.environ.get('DISPLAY_TIMEZONE', 'Europe/Warsaw'))
STAGES = {
    'audio': 'Скачивание аудио', 'whisper': 'Распознавание Whisper',
    'queued': 'В очереди', 'waiting': 'Ожидание интервала',
    'metadata': 'Получение данных ролика', 'comments': 'Загрузка комментариев',
    'processing': 'Обработка данных', 'transcript': 'Загрузка транскрипта',
    'saving': 'Сохранение', 'done': 'Готово', 'error': 'Остановлено с ошибкой',
}


@app.before_request
def select_language():
    choice = request.cookies.get('ui_language', 'en')
    g.language = choice if choice in LANGUAGES else 'en'


@app.after_request
def language_headers(response):
    response.headers['Content-Language'] = language()
    response.vary.add('Cookie')
    return response


@app.context_processor
def translations():
    return dict(t=t, language=language(), js_messages={key:t(key) for key in JS_KEYS})


app.add_template_filter(translate_message, 'message')


@app.post('/language')
def change_language():
    choice = request.form.get('language', 'en')
    if choice not in LANGUAGES:
        choice = 'en'
    target = request.form.get('next', '/')
    try:
        parsed = urlsplit(target)
    except ValueError:
        target = '/'
        parsed = urlsplit(target)
    if not target.startswith('/') or target.startswith('//') or '\\' in target or parsed.netloc or parsed.scheme or any(ord(ch)<32 for ch in target):
        target = '/'
    response = redirect(target)
    response.set_cookie('ui_language',choice,max_age=31536000,httponly=True,samesite='Lax')
    return response


@app.template_filter('date_time')
def date_time(value):
    if not value:
        return ''
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(DISPLAY_TIMEZONE).strftime('%d.%m.%Y %H:%M:%S %Z' if language() == 'ru' else '%Y-%m-%d %H:%M:%S %Z')
    except (ValueError, TypeError):
        return str(value)


@app.template_filter('stage_label')
def stage_label(value):
    return t(STAGES.get(value, 'Ожидание'))


def progress_payload(video):
    busy = video['status'] == 'pending' or video['comments_status'] == 'pending'
    kind = {'full':'Загрузка ролика', 'refresh':'Актуализация комментариев',
            'more':'Загрузка ещё 300 комментариев', 'all':'Загрузка всех комментариев'}.get(video['job_kind'], 'Последняя загрузка')
    elapsed = ''
    start = video['job_started_at'] or video['job_queued_at']
    if start:
        finish = datetime.now(timezone.utc) if busy else datetime.fromisoformat(video['job_updated_at'] or start)
        seconds = max(0,int((finish-datetime.fromisoformat(start)).total_seconds()))
        minutes, seconds = divmod(seconds,60)
        hours, minutes = divmod(minutes,60)
        elapsed = t('{hours} ч {minutes} мин {seconds} сек',hours=hours,minutes=minutes,seconds=seconds) if hours else t('{minutes} мин {seconds} сек',minutes=minutes,seconds=seconds) if minutes else t('{seconds} сек',seconds=seconds)
    return dict(busy=busy, status=video['status'], comments_status=video['comments_status'],
                kind=t(kind), stage=video['job_stage'], stage_label=stage_label(video['job_stage']),
                detail=translate_message(video['job_detail']), elapsed=elapsed,
                updated_at=video['job_updated_at'], updated_label=date_time(video['job_updated_at']),
                count=video['comment_count'], comments_updated_label=date_time(video['comments_updated_at']))


@app.template_filter("hms")
def hms(seconds):
    if seconds is None:
        return ""
    s = int(seconds)
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


@app.template_filter("ymd")
def ymd(value):
    if not value:
        return ""
    if len(value) == 8 and value.isdigit():
        return f"{value[6:8]}.{value[4:6]}.{value[0:4]}" if language()=="ru" else f"{value[0:4]}-{value[4:6]}-{value[6:8]}"
    try:
        return datetime.fromisoformat(value).strftime("%d.%m.%Y" if language()=="ru" else "%Y-%m-%d")
    except ValueError:
        return value


@app.template_filter("unix")
def unix(ts):
    if not ts:
        return ""
    return datetime.fromtimestamp(ts, DISPLAY_TIMEZONE).strftime("%d.%m.%Y" if language()=="ru" else "%Y-%m-%d")


@app.get("/")
def index():
    q = request.args.get("q", "").strip()
    videos = db.list_videos(q or None)
    return render_template("index.html", videos=videos, q=q)


@app.post("/add")
def add():
    url = request.form.get("url", "").strip()
    vid = fetcher.extract_video_id(url)
    if not vid:
        flash(t("Не удалось распознать ссылку на YouTube"))
        return redirect(url_for("index"))
    if db.get_video(vid, include_comments=False, include_transcript=False):
        flash(t('Этот ролик уже в архиве. Повторная загрузка не запускалась.'))
        return redirect(url_for('video', video_id=vid))
    db.create_video(vid, f'https://www.youtube.com/watch?v={vid}')
    accepted, message = fetcher.start_background(vid)
    if not accepted:
        flash(translate_message(message))
    return redirect(url_for("video", video_id=vid))


@app.get('/v/<video_id>')
def video(video_id):
    tab = 'comments' if request.args.get('tab') == 'comments' else 'transcript'
    v = db.get_video(video_id, include_comments=False, include_transcript=tab == 'transcript')
    if not v:
        abort(404)
    comments = None
    if tab == 'comments':
        comments = db.comment_page(video_id, page=request.args.get('page', 1, type=int), thread=request.args.get('thread'))
        if comments is None:
            abort(404)
    return render_template('video.html', v=v, tab=tab, cp=comments, job=progress_payload(v))


@app.post('/v/<video_id>/comments/<action>')
def comments_action(video_id, action):
    if action not in {'refresh', 'more', 'all'}:
        abort(404)
    if not db.get_video(video_id, include_comments=False, include_transcript=False):
        abort(404)
    accepted, message = fetcher.start_comments(video_id, action)
    if not accepted:
        flash(translate_message(message))
    return redirect(url_for('video', video_id=video_id, tab='comments'))


@app.get('/v/<video_id>/comments/status')
@app.get('/v/<video_id>/status')
def comments_status(video_id):
    video = db.get_video(video_id, include_comments=False, include_transcript=False)
    if not video:
        abort(404)
    response = jsonify(progress_payload(video))
    response.headers['Cache-Control'] = 'no-store'
    return response


@app.post("/v/<video_id>/refetch")
def refetch(video_id):
    v = db.get_video(video_id, include_comments=False, include_transcript=False)
    if not v:
        abort(404)
    accepted, message = fetcher.start_background(video_id)
    if not accepted:
        flash(translate_message(message))
    return redirect(url_for("video", video_id=video_id))


@app.post("/v/<video_id>/delete")
def delete(video_id):
    db.delete_video(video_id)
    return redirect(url_for("index"))


@app.get("/v/<video_id>/transcript.txt")
def transcript_txt(video_id):
    v = db.get_video(video_id, include_comments=False)
    if not v:
        abort(404)
    with_ts = request.args.get("ts") == "1"
    lines = [
        f"[{hms(s['start'])}] {s['text']}" if with_ts else s["text"]
        for s in v["transcript"]
    ]
    body = ("\n" if with_ts else " ").join(lines)
    filename = re.sub(r"[\r\n\x00-\x1f/\\]+", "_", v["title"] or video_id).strip(" .")
    return send_file(
        io.BytesIO(body.encode("utf-8")),
        mimetype="text/plain; charset=utf-8",
        as_attachment=True,
        download_name=f"{filename or video_id}.txt",
    )


@app.get("/v/<video_id>/comments.json")
def comments_json(video_id):
    v = db.get_video(video_id, include_transcript=False)
    if not v:
        abort(404)
    payload = json.dumps(v["comments"], ensure_ascii=False, indent=2).encode("utf-8")
    return send_file(
        io.BytesIO(payload),
        mimetype="application/json; charset=utf-8",
        as_attachment=True,
        download_name=f"{video_id}-comments.json",
    )


@app.errorhandler(404)
def not_found(error):
    return render_template('error.html', title=t('Страница не найдена'), description=''), 404


@app.errorhandler(500)
def server_error(error):
    return render_template('error.html', title=t('Ошибка приложения'), description=t('Не удалось выполнить запрос. Попробуйте открыть страницу позже.')), 500


@app.get("/healthz")
def healthz():
    return "ok"


from telegram_bot.runtime import start as start_telegram
telegram_runtime = start_telegram()


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080, debug=False)
