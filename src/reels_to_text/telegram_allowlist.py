"""Local allowlist of numeric Telegram user IDs, stored in an ignored JSON file."""

import json
import os
import re
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

DEFAULT_ALLOWLIST_PATH = Path(".tools") / "telegram-allowed-users.json"
_MAX_USER_ID = 2**63 - 1
_DECIMAL_ID = re.compile(r"[0-9]{1,19}")
_KEYS = ("users", "admins", "denied")


class AllowlistError(RuntimeError):
    """The allowlist file is missing, unreadable, empty, or invalid."""


@dataclass(frozen=True)
class Allowlist:
    users: tuple[int, ...] = ()
    admins: tuple[int, ...] = ()
    denied: tuple[int, ...] = ()


def parse_user_id(value: str) -> int:
    text = value.strip()
    if not _DECIMAL_ID.fullmatch(text) or not 0 < int(text) <= _MAX_USER_ID:
        raise ValueError(f"Expected a positive decimal Telegram user ID, got {value!r}.")
    return int(text)


def _valid_ids(value: object) -> bool:
    return isinstance(value, list) and all(
        type(item) is int and 0 < item <= _MAX_USER_ID for item in value
    )


def read_allowlist(path: Path) -> Allowlist:
    """Read and validate the file; an empty user list is still valid here."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise AllowlistError(f"Allowlist file {path} does not exist.") from None
    except (OSError, UnicodeError) as error:
        raise AllowlistError(f"Could not read allowlist file {path}: {error}") from None
    except json.JSONDecodeError:
        raise AllowlistError(f"Allowlist file {path} is not valid JSON.") from None
    if isinstance(payload, list):
        payload = {"users": payload}  # Earlier plain-list format.
    if (
        not isinstance(payload, dict)
        or not set(payload) <= set(_KEYS)
        or not all(_valid_ids(payload.get(key, [])) for key in _KEYS)
    ):
        raise AllowlistError(
            f"Allowlist file {path} must be a JSON object with users, admins, and denied "
            "lists of positive Telegram user IDs."
        )
    allowlist = Allowlist(*(tuple(dict.fromkeys(payload.get(key, []))) for key in _KEYS))
    if not set(allowlist.admins) <= set(allowlist.users):
        raise AllowlistError(f"Allowlist file {path} has admins that are not users.")
    if set(allowlist.denied) & set(allowlist.users):
        raise AllowlistError(f"Allowlist file {path} has IDs that are both users and denied.")
    return allowlist


def load_allowlist(path: Path = DEFAULT_ALLOWLIST_PATH) -> Allowlist:
    """Return the allowlist; fail closed on any problem, including no approved users."""
    allowlist = read_allowlist(path)
    if not allowlist.users:
        raise AllowlistError(f"Allowlist file {path} contains no user IDs.")
    return allowlist


def _write_atomic(path: Path, allowlist: Allowlist) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False
    ) as stream:
        json.dump({key: list(getattr(allowlist, key)) for key in _KEYS}, stream, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    temporary = Path(stream.name)
    try:
        # Windows refuses to replace a file while the bot briefly has it open for reading.
        for attempt in range(10):
            try:
                temporary.replace(path)
                return
            except PermissionError:
                if attempt == 9:
                    raise
                time.sleep(0.05)
    finally:
        temporary.unlink(missing_ok=True)


def _existing(path: Path) -> Allowlist:
    return read_allowlist(path) if path.exists() else Allowlist()


def add_user(
    path: Path, user_id: int, *, admin: bool = False
) -> Literal["added", "updated", "unchanged"]:
    """Approve an ID, optionally as admin, and clear any denial."""
    current = _existing(path)
    is_user = user_id in current.users
    if is_user and (not admin or user_id in current.admins):
        return "unchanged"
    _write_atomic(
        path,
        Allowlist(
            users=current.users if is_user else (*current.users, user_id),
            admins=(*current.admins, user_id) if admin else current.admins,
            denied=tuple(item for item in current.denied if item != user_id),
        ),
    )
    return "updated" if is_user else "added"


def remove_user(path: Path, user_id: int) -> bool:
    """Revoke an ID and its admin status; return False if it was not approved."""
    current = _existing(path)
    if user_id not in current.users:
        return False
    _write_atomic(
        path,
        Allowlist(
            users=tuple(item for item in current.users if item != user_id),
            admins=tuple(item for item in current.admins if item != user_id),
            denied=current.denied,
        ),
    )
    return True


def deny_user(path: Path, user_id: int) -> bool:
    """Record a denial; return False if the ID is already approved or denied."""
    current = _existing(path)
    if user_id in current.users or user_id in current.denied:
        return False
    _write_atomic(
        path,
        Allowlist(users=current.users, admins=current.admins, denied=(*current.denied, user_id)),
    )
    return True
