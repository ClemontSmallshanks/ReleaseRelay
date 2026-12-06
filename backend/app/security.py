import hashlib
import hmac
import logging
import re
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken

WEBHOOK_PATH = re.compile(r"/api/(?:v\d+/)?webhooks/(\d{17,20})/([A-Za-z0-9_-]{20,200})")


def quiet_external_logging():
    # These libraries normally log complete URLs at INFO/DEBUG.
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)


def webhook_url(value: str) -> str:
    try:
        url = urlsplit(value.strip())
    except ValueError:
        raise ValueError("Enter a valid Discord HTTPS webhook URL.") from None
    match = WEBHOOK_PATH.fullmatch(url.path)
    if url.scheme != "https" or url.netloc.lower() not in {"discord.com", "discordapp.com"} or (
        not match or url.query or url.fragment
    ):
        raise ValueError("Enter a Discord HTTPS webhook URL from Server Settings → Integrations.")
    return f"https://discord.com/api/v10/webhooks/{match[1]}/{match[2]}"


class Vault:
    def __init__(self, key):
        try:
            self.fernet = Fernet(key.encode())
        except (ValueError, TypeError):
            raise RuntimeError("Configure RELEASERELAY_SECRET_KEY with a valid Fernet key.") from None
        self.key = key.encode()

    def encrypt(self, value):
        return self.fernet.encrypt(value.encode()).decode()

    def decrypt(self, value):
        try:
            return webhook_url(self.fernet.decrypt(value.encode()).decode())
        except (InvalidToken, ValueError, AttributeError):
            raise ValueError("Saved webhook cannot be read. Check the encryption key or replace the webhook.") from None

    def decrypt_bot_token(self, value):
        try:
            return telegram_token(self.fernet.decrypt(value.encode()).decode())
        except (InvalidToken, ValueError, AttributeError):
            raise ValueError("Saved bot token cannot be read. Check the encryption key or replace the token.") from None

    def telegram_key(self, token, chat=None):
        bot_id = token.split(":", 1)[0]
        identity = f"telegram:{bot_id}" if chat is None else f"telegram:{bot_id}:{chat}"
        return hmac.new(self.key, identity.encode(), hashlib.sha256).hexdigest()

    def fingerprint(self, value):
        # A webhook ID identifies a destination even if its token changes.
        return hmac.new(self.key, value.split("/")[-2].encode(), hashlib.sha256).hexdigest()


def telegram_token(value):
    token = value.strip()
    if not re.fullmatch(r"[1-9][0-9]{4,15}:[A-Za-z0-9_-]{20,128}", token):
        raise ValueError("Enter the bot token provided by BotFather.")
    return token


def telegram_chat(value):
    chat = value.strip()
    if re.fullmatch(r"-?[1-9][0-9]{0,15}", chat) and abs(int(chat)) < 2 ** 52:
        return chat
    if re.fullmatch(r"@[A-Za-z][A-Za-z0-9_]{3,31}", chat):
        return chat.lower()
    raise ValueError("Enter a numeric Telegram chat ID or an @username.")
