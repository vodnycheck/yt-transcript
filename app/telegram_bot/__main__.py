"""Offline configuration check; does not start a bot or make API requests."""
from .config import BotConfig, ConfigurationError


def main():
    try:
        config = BotConfig.from_env()
    except ConfigurationError as exc:
        print(f'Configuration error: {exc}')
        return 1
    print(f'Telegram configuration valid. Enabled flag: {config.enabled}. Allowed users: {len(config.allowed_user_ids)}.')
    print('Scaffold only: no polling loop or Telegram requests have been started.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
