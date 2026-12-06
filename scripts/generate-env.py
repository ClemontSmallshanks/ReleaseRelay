"""Create a local environment file without printing its Fernet key."""
from base64 import urlsafe_b64encode
from pathlib import Path
from secrets import token_bytes
import os

path = Path(__file__).resolve().parents[1] / ".env"
try:
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
except FileExistsError:
    raise SystemExit(".env already exists. Preserve its key when it is used by an existing database.") from None
with os.fdopen(fd, "w") as file:
    file.write("RELEASERELAY_SECRET_KEY=" + urlsafe_b64encode(token_bytes(32)).decode() + "\n")
print("Created .env")
