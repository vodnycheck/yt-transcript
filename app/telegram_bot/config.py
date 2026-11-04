import os
from dataclasses import dataclass, field
from typing import Mapping


class ConfigurationError(ValueError):
    pass


@dataclass(frozen=True)
class BotConfig:
    enabled: bool = False
    token: str = field(default='', repr=False)
    allowed_user_ids: frozenset[int] = field(default_factory=frozenset)

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None):
        environ = os.environ if environ is None else environ
        flag = environ.get('TELEGRAM_BOT_ENABLED', 'false').strip().lower()
        if flag not in {'true', 'false', '1', '0'}:
            raise ConfigurationError('TELEGRAM_BOT_ENABLED must be true or false.')
        token = environ.get('TELEGRAM_BOT_TOKEN', '').strip()
        entries = [entry.strip() for entry in environ.get('TELEGRAM_ALLOWED_USER_IDS', '').split(',') if entry.strip()]
        try:
            users = frozenset(int(entry) for entry in entries)
        except ValueError:
            raise ConfigurationError('TELEGRAM_ALLOWED_USER_IDS must contain numeric user IDs separated by commas.') from None
        if any(user <= 0 for user in users):
            raise ConfigurationError('TELEGRAM_ALLOWED_USER_IDS must contain positive user IDs.')
        enabled = flag in {'true','1'}
        if enabled and not token:
            raise ConfigurationError('TELEGRAM_BOT_TOKEN is required when the bot is enabled.')
        if enabled and not users:
            raise ConfigurationError('TELEGRAM_ALLOWED_USER_IDS is required when the bot is enabled.')
        return cls(enabled=enabled, token=token, allowed_user_ids=users)
