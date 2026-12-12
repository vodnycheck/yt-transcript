"""Bot API adapter. Every request must be explicitly called; no polling loop or retry."""
import requests
from .config import BotConfig


class TelegramError(RuntimeError):
    def __init__(self, message, *, status=None, retry_after=0):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after



class TelegramClient:
    def __init__(self, config: BotConfig):
        if not config.enabled or not config.token or not config.allowed_user_ids:
            raise TelegramError('Telegram integration is disabled or not configured.')
        self._config = config
        self._session = requests.Session()

    def close(self):
        self._session.close()

    def _call(self, method, payload, timeout=20, files=None):
        try:
            body = {'data': payload, 'files': files} if files else {'json': payload}
            response = self._session.post(
                f'https://api.telegram.org/bot{self._config.token}/{method}',
                **body, timeout=timeout, allow_redirects=False,
            )
            if response.status_code != 200:
                # Do not propagate request exceptions/URLs: Bot API URLs contain the token.
                retry_after = 0
                if response.status_code == 429:
                    try:
                        value = response.json().get('parameters', {}).get('retry_after', 0)
                        if type(value) in (int, float):
                            retry_after = min(86400, max(0, value))
                    except (ValueError, AttributeError, TypeError):
                        pass
                raise TelegramError(f'Telegram request failed (HTTP {response.status_code}).',
                                    status=response.status_code, retry_after=retry_after)
            data = response.json()
        except (requests.RequestException, ValueError):
            raise TelegramError('Telegram request failed. No automatic retry was attempted.') from None
        if not isinstance(data,dict) or data.get('ok') is not True or 'result' not in data:
            raise TelegramError('Telegram returned an unsuccessful response.')
        return data['result']

    def get_me(self):
        return self._call('getMe', {})

    def get_updates(self, offset=None, timeout=25):
        if not 0 <= timeout <= 50:
            raise ValueError('Polling timeout must be between 0 and 50 seconds.')
        payload = {'timeout':timeout, 'allowed_updates':['message', 'callback_query']}
        if offset is not None:
            payload['offset'] = offset
        return self._call('getUpdates', payload, timeout=timeout+10)

    def send_text(self, user_id, text, reply_markup=None, entities=None):
        if user_id not in self._config.allowed_user_ids:
            raise PermissionError('Telegram recipient is not in the allowlist.')
        if not text or len(text) > 4096:
            raise ValueError('Telegram text must contain between 1 and 4096 characters.')
        payload = {'chat_id':user_id,'text':text}
        if entities is not None:
            payload['entities'] = entities
            payload['link_preview_options'] = {'is_disabled': True}
        if reply_markup is not None:
            payload['reply_markup'] = reply_markup
        return self._call('sendMessage', payload)

    def answer_callback(self, callback_id):
        return self._call('answerCallbackQuery', {'callback_query_id':callback_id})

    def send_document(self, user_id, filename, content):
        if user_id not in self._config.allowed_user_ids:
            raise PermissionError('Telegram recipient is not in the allowlist.')
        if not content or len(content) > 49 * 1024 * 1024:
            raise TelegramError('Transcript file is empty or exceeds the 49 MB upload budget.')
        return self._call('sendDocument', {'chat_id': user_id}, timeout=60,
                          files={'document': (filename, content, 'text/plain; charset=utf-8')})
