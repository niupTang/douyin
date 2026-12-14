"""Keep Workbench session signatures stable across local backend restarts."""
import os
from pathlib import Path
import re
import secrets
import tempfile


def load_session_signing_key(base_dir):
    configured = os.environ.get("SAU_SECRET_KEY")
    if configured:
        return configured
    directory = Path(base_dir)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / ".sunbird-session-key"
    if not path.exists():
        # Publish an already complete, owner-only key. A simultaneous startup
        # either installs its key or loads the one already installed.
        fd, temporary = tempfile.mkstemp(prefix=".sunbird-session-key-", dir=directory)
        try:
            with os.fdopen(fd, "w", encoding="ascii") as output:
                output.write(secrets.token_hex(32) + "\n")
            try:
                os.link(temporary, path)
            except FileExistsError:
                pass
        finally:
            Path(temporary).unlink(missing_ok=True)
    with path.open(encoding="ascii") as file:
        key = file.read(128).strip()
    if not re.fullmatch(r"[0-9a-f]{64}", key):
        raise RuntimeError("工作台本地会话签名文件损坏")
    return key
