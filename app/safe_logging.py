"""Bounded persistent operational logs without signed URLs or credentials."""
import logging
import os
import re
from logging.handlers import RotatingFileHandler


def clean(text):
    text = re.sub(r'https?://[^\s\x1b]+', '[URL removed]', str(text))
    text = re.sub(r'bot\d+:[A-Za-z0-9_-]+', 'bot[REDACTED]', text)
    text = re.sub(r'(?i)(authorization\s*[:=]\s*(?:bearer\s+)?)[^\s,]+', r'\1[REDACTED]', text)
    return text


class SafeFormatter(logging.Formatter):
    def format(self, record):
        return clean(super().format(record))


def configure(data_dir):
    root = logging.getLogger()
    if any(getattr(handler, '_archive_log', False) for handler in root.handlers):
        return
    for existing in root.handlers:
        existing.setFormatter(SafeFormatter('%(asctime)s %(name)s %(levelname)s %(message)s'))
    folder = os.path.join(data_dir, 'logs')
    os.makedirs(folder, exist_ok=True)
    handler = RotatingFileHandler(os.path.join(folder, 'archive.log'), maxBytes=2*1024*1024,
                                  backupCount=4, encoding='utf-8')
    handler._archive_log = True
    handler.setFormatter(SafeFormatter('%(asctime)s %(name)s %(levelname)s %(message)s'))
    root.addHandler(handler)
