import hashlib
from contextlib import nullcontext
from unittest.mock import Mock

import httpx
import pytest

from tomchess.engines import checkpoint


def response(data):
    return nullcontext(httpx.Response(200, content=data, request=httpx.Request("GET", checkpoint.URL)))


def test_first_download_and_offline_reuse(tmp_path, monkeypatch):
    path = tmp_path / "model.pt"
    data = b"verified test fixture"
    monkeypatch.setattr(checkpoint, "SHA256", hashlib.sha256(data).hexdigest())
    stream = Mock(return_value=response(data))
    monkeypatch.setattr(httpx, "stream", stream)
    checkpoint.ensure_checkpoint(path)
    checkpoint.ensure_checkpoint(path)
    assert path.read_bytes() == data
    assert stream.call_count == 1


def test_invalid_cache_and_bad_download_are_never_loaded(tmp_path, monkeypatch):
    path = tmp_path / "model.pt"
    path.write_bytes(b"invalid cache")
    monkeypatch.setattr(httpx, "stream", Mock(return_value=response(b"incomplete")))
    with pytest.raises(RuntimeError, match="SHA-256"):
        checkpoint.ensure_checkpoint(path)
    assert list(tmp_path.iterdir()) == [path]
    assert path.read_bytes() == b"invalid cache"
    monkeypatch.setattr(httpx, "stream", Mock(side_effect=httpx.ConnectTimeout("timed out")))
    with pytest.raises(RuntimeError, match="Hugging Face"):
        checkpoint.ensure_checkpoint(path)
    assert list(tmp_path.iterdir()) == [path]
