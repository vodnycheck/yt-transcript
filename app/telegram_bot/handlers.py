"""Authorization boundary and interface for future archive commands."""
from dataclasses import dataclass
from typing import Protocol
from .config import BotConfig


@dataclass(frozen=True)
class IncomingMessage:
    update_id: int
    user_id: int
    text: str


@dataclass(frozen=True)
class IncomingCallback:
    user_id: int
    callback_id: str
    data: str


def authorized_callback(update: dict, config: BotConfig) -> IncomingCallback | None:
    if not config.enabled or not isinstance(update, dict) or type(update.get('update_id')) is not int:
        return None
    query = update.get('callback_query')
    if not isinstance(query, dict):
        return None
    sender, message = query.get('from'), query.get('message')
    if not isinstance(sender, dict) or not isinstance(message, dict):
        return None
    user_id, chat = sender.get('id'), message.get('chat')
    if type(user_id) is not int or user_id not in config.allowed_user_ids or sender.get('is_bot'):
        return None
    if not isinstance(chat, dict) or chat.get('type') != 'private' or chat.get('id') != user_id:
        return None
    data, callback_id = query.get('data'), query.get('id')
    if not isinstance(data, str) or not 1 <= len(data.encode()) <= 64:
        return None
    if not isinstance(callback_id, str) or not 1 <= len(callback_id) <= 256:
        return None
    return IncomingCallback(user_id, callback_id, data)


def authorized_message(update: dict, config: BotConfig) -> IncomingMessage | None:
    """Accept private text messages only from explicitly permitted Telegram users."""
    if not config.enabled or not isinstance(update,dict):
        return None
    message = update.get('message')
    if not isinstance(message,dict):
        return None
    sender, chat = message.get('from'), message.get('chat')
    if not isinstance(sender,dict) or not isinstance(chat,dict):
        return None
    user_id = sender.get('id')
    if type(user_id) is not int or user_id not in config.allowed_user_ids or sender.get('is_bot'):
        return None
    if chat.get('type') != 'private' or chat.get('id') != user_id:
        return None
    text, update_id = message.get('text'), update.get('update_id')
    if not isinstance(text,str) or not text.strip() or type(update_id) is not int:
        return None
    return IncomingMessage(update_id=update_id,user_id=user_id,text=text.strip())


class ArchiveGateway(Protocol):
    """Implement against the existing shared queue, cache and request guards."""
    def submit_video(self, url: str) -> tuple[bool, str]: ...
    def get_status(self, video_id: str) -> dict | None: ...
    def get_transcript(self, video_id: str) -> str | None: ...
