"""Bearer tokens per client (pc, tablet, ...): only the sha256 is stored; the plain token is shown once."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import logging
import secrets
from pathlib import Path


log = logging.getLogger("aggregator.auth")


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class TokenStore:
    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._clients: dict[str, str] = {}
        self._sig: tuple[int, int] | None = None

    def _read(self) -> dict[str, str]:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            clients = data["clients"]
            if not isinstance(clients, dict):
                raise TypeError("clients is not an object")
            return {str(k): str(v) for k, v in clients.items()}
        except FileNotFoundError:
            return {}
        except (ValueError, KeyError, TypeError) as exc:
            raise RuntimeError(f"tokens file unreadable: {self._path}") from exc

    def _signature(self) -> tuple[int, int]:
        st = self._path.stat()
        return (st.st_mtime_ns, st.st_size)

    def _refresh(self) -> None:
        """Re-reads the file if another process (the CLI) changed it: revoking or adding takes effect without a restart."""
        try:
            sig = self._signature()
        except OSError:
            return
        if sig == self._sig:
            return
        self._sig = sig
        try:
            self._clients = self._read()
        except RuntimeError:
            log.error("tokens file unreadable; keeping the last valid clients")

    def _write(self) -> None:
        tmp = self._path.with_suffix(self._path.suffix + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)  # private from the first byte
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps({"clients": self._clients}, indent=2))
        os.replace(tmp, self._path)
        self._sig = self._signature()

    def load(self) -> None:
        """Loads the file; if it is missing, empty or has no clients, the service must NOT start open."""
        if not self._path.exists():
            raise RuntimeError(f"tokens file does not exist: {self._path} (create it with aggregator.tokens_cli add)")
        self._clients = self._read()
        self._sig = self._signature()
        if not self._clients:
            raise RuntimeError(f"tokens file has no clients: {self._path}")

    def names(self) -> list[str]:
        return sorted(self._read())

    def has_client(self, name: str) -> bool:
        self._refresh()
        return name in self._clients

    def verify(self, token: str) -> str | None:
        self._refresh()
        digest = _digest(token)
        found: str | None = None
        for name, stored in self._clients.items():
            if hmac.compare_digest(digest, stored):
                found = name
        return found

    def add(self, name: str) -> str:
        self._clients = self._read()
        if name in self._clients:
            raise ValueError(f"client {name!r} already exists")
        token = secrets.token_urlsafe(32)
        self._clients[name] = _digest(token)
        self._write()
        return token

    def revoke(self, name: str) -> bool:
        self._clients = self._read()
        if name not in self._clients:
            return False
        del self._clients[name]
        self._write()
        return True
