# SPDX-License-Identifier: AGPL-3.0-only

"""The built-in model's download, on small fake files: no model in CI."""

import asyncio
import hashlib
from collections.abc import AsyncIterator, Mapping
from importlib.resources import files

import httpx2
import pytest

from feedora.core.config import load_config
from feedora.core.http import Fetcher, FetchError, Unreachable
from feedora.core.jobs import Pass, Runner
from feedora.embeddings import download
from feedora.embeddings.download import HashMismatch, RemoteFile, model_folder

TOKENIZER = b'{"tokenizer": "fake"}'
MODEL = b"fake onnx model " * 1000
# The real ones, before the fixture replaces them.
PINNED = download.FILES


def remote(path: str, name: str, body: bytes) -> RemoteFile:
    return RemoteFile(path, name, len(body), hashlib.sha256(body).hexdigest())


@pytest.fixture(autouse=True)
def fake_files(monkeypatch):
    monkeypatch.setattr(
        download,
        "FILES",
        (
            remote("tokenizer.json", "tokenizer.json", TOKENIZER),
            remote("onnx/model_quantized.onnx", "model.onnx", MODEL),
        ),
    )


def config(tmp_path, **env):
    return load_config(
        {
            "FEEDORA_PUBLIC_URL": "https://feedora.example.com",
            "FEEDORA_DATA_DIR": str(tmp_path),
            **env,
        }
    )


def serving(bodies: Mapping[str, bytes | AsyncIterator[bytes]], seen: list[str]):
    """The repository, whose files redirect to a CDN, as Hugging Face's do."""

    def handler(request):
        seen.append(str(request.url))
        if request.url.host == "huggingface.co":
            name = request.url.path.rpartition("/")[2]
            return httpx2.Response(
                302, headers={"Location": f"https://cdn.example.com/{name}"}
            )
        body = bodies.get(request.url.path.lstrip("/"))
        if body is None:
            return httpx2.Response(404)
        return httpx2.Response(200, content=body)

    return handler


def get_folder(tmp_path, handler, **env):
    async def run():
        fetcher = Fetcher(transport=httpx2.MockTransport(handler))
        try:
            return await model_folder(config(tmp_path, **env), fetcher)
        finally:
            await fetcher.aclose()

    return asyncio.run(run())


def files_in(tmp_path):
    return sorted(p.name for p in (tmp_path / "models").rglob("*") if p.is_file())


def test_downloads_the_pinned_files_once(tmp_path):
    seen = []
    bodies = {"tokenizer.json": TOKENIZER, "model_quantized.onnx": MODEL}

    folder = get_folder(tmp_path, serving(bodies, seen))

    assert folder == tmp_path / "models" / download.FOLDER
    assert (folder / "tokenizer.json").read_bytes() == TOKENIZER
    assert (folder / "model.onnx").read_bytes() == MODEL
    assert files_in(tmp_path) == ["model.onnx", "tokenizer.json"]
    revision = f"/resolve/{download.REVISION}/"
    assert (
        seen[0]
        == f"https://huggingface.co/{download.REPOSITORY}{revision}tokenizer.json"
    )
    assert seen[2].endswith(f"{revision}onnx/model_quantized.onnx")

    seen.clear()
    assert get_folder(tmp_path, serving(bodies, seen)) == folder
    assert seen == []


def test_a_file_that_isnt_the_pinned_one_is_not_kept(tmp_path):
    bodies = {"tokenizer.json": TOKENIZER, "model_quantized.onnx": b"x" * len(MODEL)}

    with pytest.raises(HashMismatch, match=r"onnx/model_quantized\.onnx"):
        get_folder(tmp_path, serving(bodies, []))

    # The verified tokenizer stays; the model left nothing, partial or whole.
    assert files_in(tmp_path) == ["tokenizer.json"]

    # The next try downloads only what is missing.
    seen = []
    bodies["model_quantized.onnx"] = MODEL
    get_folder(tmp_path, serving(bodies, seen))
    assert [u.rpartition("/")[2] for u in seen] == ["model_quantized.onnx"] * 2
    assert files_in(tmp_path) == ["model.onnx", "tokenizer.json"]


def test_a_short_file_or_a_partial_one_from_a_crash_is_downloaded_again(tmp_path):
    folder = tmp_path / "models" / download.FOLDER
    folder.mkdir(parents=True)
    (folder / "tokenizer.json").write_bytes(TOKENIZER[:3])
    (folder / "model.onnx.part").write_bytes(b"left by a crash")
    bodies = {"tokenizer.json": TOKENIZER, "model_quantized.onnx": MODEL}

    get_folder(tmp_path, serving(bodies, []))

    assert (folder / "tokenizer.json").read_bytes() == TOKENIZER
    assert files_in(tmp_path) == ["model.onnx", "tokenizer.json"]


def test_a_cancelled_download_leaves_nothing_behind(tmp_path):
    async def stalled():
        yield TOKENIZER[:5]
        await asyncio.sleep(60)

    async def run():
        fetcher = Fetcher(
            transport=httpx2.MockTransport(serving({"tokenizer.json": stalled()}, []))
        )
        task = asyncio.create_task(model_folder(config(tmp_path), fetcher))
        folder = tmp_path / "models" / download.FOLDER
        while not (folder / "tokenizer.json.part").exists():
            await asyncio.sleep(0.001)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await fetcher.aclose()

    asyncio.run(run())
    assert files_in(tmp_path) == []


def test_a_larger_file_is_cut_off_and_not_kept(tmp_path):
    async def endless():
        while True:
            yield TOKENIZER

    with pytest.raises(FetchError, match="Body over"):
        get_folder(tmp_path, serving({"tokenizer.json": endless()}, []))

    assert files_in(tmp_path) == []


def test_an_interrupted_download_leaves_nothing_behind(tmp_path):
    async def cut():
        yield TOKENIZER[:5]
        raise httpx2.ReadError("Connection reset by peer")

    with pytest.raises(Unreachable, match="Connection reset"):
        get_folder(tmp_path, serving({"tokenizer.json": cut()}, []))

    assert files_in(tmp_path) == []


def test_a_missing_file_leaves_nothing_behind(tmp_path):
    with pytest.raises(FetchError, match="HTTP 404"):
        get_folder(tmp_path, serving({}, []))

    assert files_in(tmp_path) == []


def test_a_failed_download_is_the_loop_s_error_and_is_tried_again_later(tmp_path):
    bodies = {"tokenizer.json": b"not it"}

    async def run():
        fetcher = Fetcher(transport=httpx2.MockTransport(serving(bodies, [])))

        async def embed_pass():
            await model_folder(config(tmp_path), fetcher)
            return Pass()

        job = Runner().add("embed", embed_pass, 60, max_retry_after_error=3600)
        try:
            assert await job._one_pass() == 60
            assert job.last_error is not None
            assert job.last_error.error == "HashMismatch"
            assert await job._one_pass() == 120
        finally:
            await fetcher.aclose()

    asyncio.run(run())


def test_a_folder_set_in_the_environment_is_used_without_a_download(tmp_path):
    custom = tmp_path / "custom"
    custom.mkdir()
    (custom / "model.onnx").write_bytes(b"")
    (custom / "tokenizer.json").write_bytes(b"")
    (custom / "feedora-model.toml").write_text(
        files("feedora.embeddings").joinpath("default-model.toml").read_text()
    )
    seen = []

    folder = get_folder(
        tmp_path, serving({}, seen), FEEDORA_EMBEDDING_MODEL=str(custom)
    )

    assert folder == custom
    assert seen == []
    assert not (tmp_path / "models").exists()


def test_the_pinned_files_are_the_two_the_embedder_loads():
    assert [f.name for f in PINNED] == ["tokenizer.json", "model.onnx"]
    assert all(len(f.sha256) == 64 and int(f.sha256, 16) for f in PINNED)
    assert len(download.REVISION) == 40


def test_the_license_notice_ships_with_the_package():
    assert "Apache License, Version 2.0" in download.license_notice()
