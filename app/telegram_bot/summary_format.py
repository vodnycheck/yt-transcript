"""Split summary text and attach explicit YouTube timestamp links per message."""
import re

# Accept MM:SS and HH:MM:SS, without matching fragments of longer numbers/times.
TIMESTAMP = re.compile(r'(?<![\w:])(?:\d{1,3}:[0-5]\d:[0-5]\d|\d{1,3}:[0-5]\d)(?![\w:])')
URL = re.compile(r'https?://[^\s<>]+')


def timestamp_messages(text, video_id):
    if not re.fullmatch(r'[A-Za-z0-9_-]{11}', video_id):
        raise ValueError('Invalid YouTube video ID.')
    while text:
        end = min(len(text), 1800)
        # Do not cut through timestamps or existing source URLs.
        for match in re.finditer(r'https?://[^\s<>]+|' + TIMESTAMP.pattern, text):
            if match.start() < end < match.end():
                if match.start() > 0:
                    end = match.start()
                break
            if match.start() >= end:
                break
        # Keep well below Telegram's entity count limit even for dense lists.
        matches = list(TIMESTAMP.finditer(text[:end]))
        if len(matches) > 80:
            end = matches[80].start()
        chunk, text = text[:end], text[end:]
        urls = list(URL.finditer(chunk))
        entities = []
        for match in TIMESTAMP.finditer(chunk):
            if any(url.start() <= match.start() < url.end() for url in urls):
                continue
            parts = [int(value) for value in match.group().split(':')]
            seconds = parts[-1] + 60 * parts[-2]
            if len(parts) == 3:
                seconds += 3600 * parts[0]
            entities.append({
                'type': 'text_link',
                'offset': len(chunk[:match.start()].encode('utf-16-le')) // 2,
                'length': len(match.group().encode('utf-16-le')) // 2,
                'url': f'https://www.youtube.com/watch?v={video_id}&t={seconds}s',
            })
        yield chunk, entities
