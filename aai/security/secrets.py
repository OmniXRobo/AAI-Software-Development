"""Secret storage (endpoint API keys, TFS PATs, SMTP passwords, database credentials).

Secrets never go into ``aai.json``. Preferred backend is the OS credential store via ``keyring``
(Windows Credential Manager on the target PCs; the same approach SkyGuard QA uses). If keyring
is unavailable, an application-local file under ``<AAI_HOME>/secrets`` is used, readable only by
the current user on POSIX; on Windows it inherits the per-user profile ACL. This fallback is
weaker than the credential store and is reported as such by ``backend()``.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

SERVICE = "AAI_Software_Factory"


class SecretStore:
    def __init__(self, home: Path) -> None:
        self.file = Path(home) / "secrets" / "secrets.json"
        try:
            import keyring  # type: ignore
            from keyring.backends import fail  # type: ignore

            self._keyring = None if isinstance(keyring.get_keyring(), fail.Keyring) else keyring
        except Exception:
            self._keyring = None

    def backend(self) -> str:
        return "os_credential_store" if self._keyring else "local_file"

    def _load(self) -> dict[str, str]:
        if not self.file.exists():
            return {}
        return json.loads(self.file.read_text(encoding="utf-8"))

    def _save(self, data: dict[str, str]) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        if os.name == "posix":
            os.chmod(tmp, 0o600)
        tmp.replace(self.file)

    def get(self, name: str) -> str | None:
        if self._keyring:
            try:
                return self._keyring.get_password(SERVICE, name)
            except Exception:
                return None
        return self._load().get(name)

    def set(self, name: str, value: str) -> None:
        if self._keyring:
            self._keyring.set_password(SERVICE, name, value)
            return
        data = self._load()
        data[name] = value
        self._save(data)

    def delete(self, name: str) -> None:
        if self._keyring:
            try:
                self._keyring.delete_password(SERVICE, name)
            except Exception:
                pass
            return
        data = self._load()
        data.pop(name, None)
        self._save(data)

    def names(self) -> list[str]:
        return [] if self._keyring else sorted(self._load())
