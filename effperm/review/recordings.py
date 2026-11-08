"""Every billed answer is kept, named by the hash of its request. Tests and replays read only these files.

The hash covers the provider, model, instructions, request text, schema and parameters, so a recording
always matches exactly what would be sent. The key is never part of a recording.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import asdict
from pathlib import Path

from .keyfile import scrub, write_private
from .providers import ProviderReply

ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_DIR = ROOT / "data" / "recordings"
_HASH = re.compile(r"^[0-9a-f]{64}$")
_NAME = re.compile(r"^[a-z0-9_-]{1,32}$")


class RecordStore:
    def __init__(self, directory: Path | None = None, secrets: tuple = ()):
        self.directory = Path(directory or DEFAULT_DIR)
        self.secrets = secrets

    def _path(self, provider: str, request_hash: str) -> Path:
        if not _NAME.match(provider) or not _HASH.match(request_hash):
            raise ValueError("bad provider name or hash")
        return self.directory / provider / f"{request_hash}.json"

    def get(self, provider: str, request_hash: str) -> dict | None:
        path = self._path(provider, request_hash)
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def put(self, provider: str, request_hash: str, reply: ProviderReply, *, kind: str, prompt_version: str,
            cost_usd: float, secrets: tuple = ()) -> dict:
        record = scrub({
            "hash": request_hash, "provider": provider, "model": reply.model, "task_kind": kind,
            "prompt_version": prompt_version, "recorded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "cost_usd": cost_usd, "reply": asdict(reply),
        }, self.secrets + tuple(secrets))
        path = self._path(provider, request_hash)
        write_private(path, json.dumps(record, indent=2, ensure_ascii=False) + "\n")
        return record


def reply_from_record(record: dict) -> ProviderReply:
    fields = set(ProviderReply.__dataclass_fields__)
    return ProviderReply(**{k: v for k, v in record["reply"].items() if k in fields})
