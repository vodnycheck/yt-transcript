"""Local CPU transcription. Called only after a definitive missing/empty caption result."""
import os
import logging
import tempfile

import db

log = logging.getLogger(__name__)


def transcribe(video_id, info, download_options):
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
        from audio_downloader import download_audio
        result = download_audio(video_id, directory, download_options,
                                report=lambda detail: db.set_progress(video_id, 'audio', detail))
        audio = result.path
        log.info('Whisper started video=%s model=%s bytes=%s', video_id, model_name, audio.stat().st_size)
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
        log.info('Whisper completed video=%s language=%s segments=%s', video_id, detected.language, len(result))
        return result, detected.language, f'faster-whisper:{model_name}'
