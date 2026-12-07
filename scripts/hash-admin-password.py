#!/usr/bin/env python3
"""Prompt for a password and print the environment setting for its verifier."""
from getpass import GetPassWarning, getpass
from pathlib import Path
import sys
import warnings

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.passwords import hash_password

try:
    with warnings.catch_warnings():
        warnings.simplefilter("error", GetPassWarning)
        password = getpass("Administrator password: ")
        confirmation = getpass("Confirm password: ")
    if password != confirmation:
        raise ValueError("Passwords did not match.")
    verifier = hash_password(password)
except (GetPassWarning, KeyboardInterrupt, EOFError):
    raise SystemExit("Run this command in an interactive terminal with hidden input.") from None
except ValueError as error:
    raise SystemExit(str(error)) from None

print(f"RELEASERELAY_ADMIN_PASSWORD_HASH={verifier}")
