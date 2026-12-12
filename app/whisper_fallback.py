"""Local CPU transcription. Called only after a definitive missing/empty caption result."""
import os
import tempfile
from pathlib import Path

import db


def transcribe(video_id, info, download_options):
    import yt_dlp
    from faster_whisper import WhisperModel

    if info.get('is_live') or info.get('live_status') in {'is_live', 'is_upcoming'}:
        raise RuntimeError('Whisper fallback is unavailable for live/upcoming broadcasts.')
    model_name = os.getenv('WHISPER_MODEL', 'medium')
    db.set_progress(video_id, 'whisper', 'Загрузка локальной модели Whisper (при первом запуске)')
    # Keep model files in the persisted data volume; release inference RAM after each job.
    model = WhisperModel(model_name, device='cpu', compute_type='int8',
                         cpu_threads=int(os.getenv('WHISPER_CPU_THREADS', '4')),
                         num_workers=1, download_root=os.path.join(db.DATA_DIR, 'models'))
    with tempfile.TemporaryDirectory(prefix='yt-audio-') as directory:
        db.set_progress(video_id, 'audio', 'Скачивание аудио для локального распознавания')
        options = dict(download_options)
        options.update({'skip_download': False, 'getcomments': False, 'format': 'bestaudio',
                        'outtmpl': os.path.join(directory, 'audio.%(ext)s'),
                        'continuedl': False, 'overwrites': True})
        # Reuse the metadata already retrieved by this job rather than extracting it again.
        with yt_dlp.YoutubeDL(options) as ydl:
            downloaded = ydl.process_ie_result(dict(info), download=True)
            audio = Path(ydl.prepare_filename(downloaded))
        if not audio.is_file():
            raise RuntimeError('Audio download did not produce a file.')
        db.set_progress(video_id, 'whisper', 'Локальное распознавание аудио; язык определяется автоматически')
        segments, detected = model.transcribe(str(audio), language=None, task='transcribe',
                                              vad_filter=True, beam_size=5,
                                              condition_on_previous_text=False)
        result = []
        last_reported = -30
        for segment in segments:
            if segment.text.strip():
                result.append({'start': segment.start, 'duration': max(0, segment.end-segment.start),
                               'text': segment.text.strip()})
            if segment.end - last_reported >= 30:
                db.set_progress(video_id, 'whisper', f'Распознано аудио: {int(segment.end)} с')
                last_reported = segment.end
        return result, detected.language, f'faster-whisper:{model_name}'
