"""Fetch the same verified Maia checkpoint at private build time or on first local start."""

import hashlib
import os
import tempfile
from pathlib import Path

MAIA_5M = dict(repo="UofTCSSLab/Maia3-5M", file="maia3-5m.pt", revision="b6559de2398d7140b985f28fd2c19fb5e47ddabe")
URL = "https://huggingface.co/{repo}/resolve/{revision}/{file}".format(**MAIA_5M)
SHA256 = "ba14208b2992d85502f5fb501934abf6aaaeb355e9f3fdf90e326911f562524f"


def valid(path: Path) -> bool:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest() == SHA256


def ensure_checkpoint(path: Path) -> None:
    import httpx

    if path.is_file() and valid(path):
        print("Maia-3: verified cached weights.", flush=True)
        return
    print("Maia-3: downloading pinned weights from UofTCSSLab on Hugging Face...", flush=True)
    file = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    pending = Path(file.name)
    try:
        with file, httpx.stream("GET", URL, follow_redirects=True, timeout=90) as response:
            response.raise_for_status()
            for chunk in response.iter_bytes():
                file.write(chunk)
                if file.tell() > 128 * 1024 * 1024:
                    raise RuntimeError("Maia-3: unexpected checkpoint size; download rejected.")
        if not valid(pending):
            raise RuntimeError("Maia-3: SHA-256 mismatch; download rejected. Check the network and retry.")
        pending.replace(path)
        print("Maia-3: downloaded and verified weights.", flush=True)
    except httpx.HTTPError as exc:
        reason = f"HTTP {exc.response.status_code}" if isinstance(exc, httpx.HTTPStatusError) else type(exc).__name__
        raise RuntimeError(f"Maia-3 download failed ({reason}). Check access to Hugging Face and retry.") from None
    finally:
        pending.unlink(missing_ok=True)


if __name__ == "__main__":
    ensure_checkpoint(Path(os.environ["MAIA_CHECKPOINT"]))
