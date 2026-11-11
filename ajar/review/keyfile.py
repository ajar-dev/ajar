"""Reads the API keys (Claude, OpenAI, OpenRouter) from ~/.config/genhacks/env, and keeps them out of everything else.

A key never goes into an environment variable, a log, an error message, a recording or the ledger.
ANTHROPIC_API_KEY, OPENAI_API_KEY and the like are never read: keys come only from this file.
"""
from __future__ import annotations

import os
import re
import stat
from pathlib import Path

KEY_NAME = "GENHACKS_ANTHROPIC_KEY"
OPENAI_KEY_NAME = "GENHACKS_OPENAI_KEY"          # GPT, called directly at OpenAI
OPENROUTER_KEY_NAME = "GENHACKS_OPENROUTER_KEY"  # Gemini, called through OpenRouter
CONFIG_DIR = Path.home() / ".config" / "genhacks"
DEFAULT_ENV_FILE = CONFIG_DIR / "env"
# Anthropic (sk-ant-...), OpenAI (sk-proj-..., sk-...) and OpenRouter (sk-or-v1-...) key shapes.
_KEY_LIKE = re.compile(r"(?<![A-Za-z0-9])sk-(?:ant-[A-Za-z0-9_\-]{8,}|[A-Za-z0-9_\-]{20,})")


class KeyFileError(Exception):
    """Raised with a message that never contains the key."""


class Secret:
    """Holds the key. str() and repr() never show it; only `reveal()` does, for the client constructor."""
    __slots__ = ("_value",)

    def __init__(self, value: str):
        self._value = value

    def reveal(self) -> str:
        return self._value

    def __repr__(self) -> str:
        return "Secret(****)"

    __str__ = __repr__

    def __reduce__(self):
        raise TypeError("a Secret cannot be pickled")


def load_key(path: Path | None = None) -> Secret:
    return load_value(KEY_NAME, path)


def load_value(key_name: str, path: Path | None = None) -> Secret:
    """`key_name` from the env file (chmod 600). Errors never contain the value."""
    path = Path(path or DEFAULT_ENV_FILE)
    try:
        info = path.stat()
    except FileNotFoundError:
        raise KeyFileError(f"Key file not found: {path}. Put {key_name}=... in it (chmod 600).") from None
    if info.st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise KeyFileError(f"Key file {path} can be read by other users. Run: chmod 600 {path}")
    value = None
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("export "):
            line = line[len("export "):].strip()
        name, sep, rest = line.partition("=")
        if sep and name.strip() == key_name:
            value = rest.strip().strip("'\"")
    if not value:
        raise KeyFileError(f"{key_name} is not set in {path}.")
    return Secret(value)


def scrub(value, secrets: tuple = ()):
    """Copy of `value` (text, list or dict) with the key and anything shaped like an Anthropic key removed."""
    if isinstance(value, str):
        for secret in secrets:
            raw = secret.reveal() if isinstance(secret, Secret) else secret
            if raw:
                value = value.replace(raw, "[redacted]")
        return _KEY_LIKE.sub("[redacted]", value)
    if isinstance(value, dict):
        return {scrub(k, secrets): scrub(v, secrets) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [scrub(v, secrets) for v in value]
    return value


def write_private(path: Path, text: str) -> None:
    """Write a file readable only by the user, atomically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.replace(tmp, path)
