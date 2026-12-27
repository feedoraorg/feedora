# SPDX-License-Identifier: AGPL-3.0-only

"""The embedder on a stub ONNX session and a tiny tokenizer: no model in CI."""

import dataclasses
import math
import sys
from types import SimpleNamespace

import numpy as np
import pytest
from tokenizers import (
    Padding,
    Tokenizer,
    Truncation,
    models,
    pre_tokenizers,
    processors,
)

from feedora.core.config import ConfigError, load_config
from feedora.embeddings import embedder as embedder_module
from feedora.embeddings.embedder import Embedder
from feedora.embeddings.model import (
    ModelError,
    ModelSpec,
    Thresholds,
    check_folder,
    default_spec,
    parse_spec,
    read_spec,
)

DIM = 4
WORDS = [f"w{n}" for n in range(40)]
VOCAB = {"[UNK]": 0, "[CLS]": 1, "[SEP]": 2} | {w: n + 3 for n, w in enumerate(WORDS)}
# 8 tokens a chunk: 6 of text between [CLS] and [SEP]; 3 chunks at most.
SPEC = ModelSpec(
    name="Stub",
    dimension=DIM,
    output="last_hidden_state",
    pooling="cls",
    normalize=True,
    max_tokens=24,
    chunk_tokens=8,
    article_prefix="",
    search_prefix="",
    thresholds=Thresholds(0.9, 0.8, 0.7, 0.3, 0.6, 0.4, 0.5),
)


def tiny_tokenizer() -> Tokenizer:
    tokenizer = Tokenizer(models.WordLevel(VOCAB, unk_token="[UNK]"))
    tokenizer.pre_tokenizer = pre_tokenizers.Whitespace()
    tokenizer.post_processor = processors.TemplateProcessing(
        single=[{"ids": [1]}, {"seq": "A"}, {"ids": [2]}]
    )
    return tokenizer


def token_vector(token: int) -> np.ndarray:
    return np.array([1.0, token, token % 3, -token / 7], dtype=np.float32)


def declared(name, kind="tensor(int64)", shape=("batch", "n")):
    return SimpleNamespace(name=name, type=kind, shape=list(shape))


class StubSession:
    """One row per token; the first row, [CLS]'s, sums the chunk's tokens. The
    "sentence" output is that row alone."""

    def __init__(
        self,
        inputs=("input_ids", "attention_mask", "token_type_ids"),
        dim=DIM,
        declared="d",
        fails=False,
    ):
        self.fails = fails
        self.inputs = inputs
        self.dim = dim
        # The output size the model declares; exports often leave it symbolic.
        self.declared = declared
        self.feeds: list[dict[str, np.ndarray]] = []

    def get_inputs(self):
        return [i if hasattr(i, "name") else declared(i) for i in self.inputs]

    def get_outputs(self):
        return [
            declared("last_hidden_state", "tensor(float)", (1, "n", self.declared)),
            declared("sentence", "tensor(float)", (1, self.declared)),
            declared("present.0.key", "tensor(float)", (1, 2, "n", 3)),
        ]

    def run(self, output_names, input_feed):
        if self.fails:
            raise RuntimeError("no such op")
        self.feeds.append(input_feed)
        ids = input_feed["input_ids"][0]
        rows = np.stack([token_vector(int(t))[: self.dim] for t in ids])
        rows[0] = rows.sum(axis=0)
        [output] = output_names
        return [rows[None, :, :] if output == "last_hidden_state" else rows[:1]]

    @property
    def chunks(self) -> list[list[int]]:
        return [feed["input_ids"][0].tolist() for feed in self.feeds]


def make(spec=SPEC, session=None, tokenizer=None):
    session = session or StubSession()
    return Embedder(spec, tokenizer or tiny_tokenizer(), session), session


def ids(*words: str) -> list[int]:
    return [VOCAB[w] for w in words]


def summed(tokens) -> np.ndarray:
    return np.stack([token_vector(t) for t in tokens]).sum(axis=0)


def normalized(v):
    return v / np.linalg.norm(v)


def test_long_texts_are_cut_at_max_tokens_and_run_in_chunks():
    embedder, session = make()
    embedder.embed("w0 w1", " ".join(WORDS[2:30]))
    body = ids(*WORDS[:18])
    assert session.chunks == [[1, *body[i : i + 6], 2] for i in (0, 6, 12)]
    assert all(set(feed) == set(session.inputs) for feed in session.feeds)
    feed = session.feeds[0]
    assert feed["input_ids"].dtype == np.int64
    assert feed["attention_mask"].tolist() == [[1] * 8]
    assert feed["token_type_ids"].tolist() == [[0] * 8]


def test_a_tokenizer_file_that_truncates_or_pads_still_gives_every_token():
    tokenizer = tiny_tokenizer()
    tokenizer.truncation = Truncation(max_length=4)
    tokenizer.padding = Padding(length=40)
    embedder, _ = make(tokenizer=tokenizer)
    assert embedder.tokens("", "w0 w1 w2 w3 w4 w5 w6") == ids(*WORDS[:7])


def test_the_last_chunk_holds_what_is_left():
    embedder, session = make()
    embedder.embed("w0", "w1 w2 w3 w4 w5 w6 w7")
    assert session.chunks == [[1, *ids(*WORDS[:6]), 2], [1, *ids("w6", "w7"), 2]]


def test_six_text_tokens_fill_one_chunk_and_seven_take_two():
    embedder, session = make()
    embedder.embed("w0", "w1 w2 w3 w4 w5")
    assert len(session.chunks) == 1
    embedder.embed("w0", "w1 w2 w3 w4 w5 w6")
    assert len(session.chunks) == 3


def test_very_long_pages_are_cut_before_tokenizing(monkeypatch):
    embedder, _ = make()
    seen = []
    encode = embedder.tokenizer.encode
    monkeypatch.setattr(
        embedder,
        "tokenizer",
        SimpleNamespace(encode=lambda t, **k: seen.append(t) or encode(t, **k)),
    )
    embedder.tokens("", "w1 " * 10_000)
    assert len(seen[0]) == SPEC.max_tokens * embedder_module.MAX_CHARS_PER_TOKEN


def test_a_short_text_is_one_chunk():
    embedder, session = make()
    vector = embedder.embed("w0", "w1 w2")
    assert session.chunks == [[1, *ids("w0", "w1", "w2"), 2]]
    expected = normalized(summed([1, *ids("w0", "w1", "w2"), 2]))
    np.testing.assert_allclose(vector, expected, rtol=1e-6)


def test_the_vector_is_the_normalized_mean_of_normalized_chunk_vectors():
    embedder, session = make()
    vector = embedder.embed("w0", "w1 w2 w3 w4 w5 w6 w7 w8 w9")
    chunk_vectors = [normalized(summed(c)) for c in session.chunks]
    assert len(chunk_vectors) == 2
    np.testing.assert_allclose(
        vector, normalized(np.mean(chunk_vectors, axis=0)), rtol=1e-6
    )
    assert vector.dtype == np.float32
    assert np.linalg.norm(vector) == pytest.approx(1)


def test_without_normalize_chunk_vectors_are_averaged_as_they_come():
    embedder, session = make(dataclasses.replace(SPEC, normalize=False))
    vector = embedder.embed("w0", "w1 w2 w3 w4 w5 w6 w7 w8 w9")
    raw = [summed(c) for c in session.chunks]
    np.testing.assert_allclose(vector, normalized(np.mean(raw, axis=0)), rtol=1e-6)


def test_mean_pooling_averages_the_token_rows():
    embedder, session = make(dataclasses.replace(SPEC, pooling="mean"))
    vector = embedder.embed("w0 w1", None)
    [chunk] = session.chunks
    rows = np.stack([token_vector(t) for t in chunk])
    rows[0] = rows.sum(axis=0)
    np.testing.assert_allclose(vector, normalized(np.mean(rows, axis=0)), rtol=1e-6)


@pytest.mark.parametrize("text", [None, ""])
def test_a_title_only_item_embeds_its_title(text):
    embedder, session = make()
    embedder.embed("w3 w4", text)
    assert session.chunks == [[1, *ids("w3", "w4"), 2]]


def test_articles_and_searches_each_come_after_their_prefix():
    spec = dataclasses.replace(SPEC, article_prefix="w9 ", search_prefix="w8 ")
    embedder, session = make(spec)
    embedder.embed("w1", "w2")
    vector = embedder.embed_query("w1 w2")
    assert session.chunks == [
        [1, *ids("w9", "w1", "w2"), 2],
        [1, *ids("w8", "w1", "w2"), 2],
    ]
    expected = normalized(summed(session.chunks[1]))
    np.testing.assert_allclose(vector, expected, rtol=1e-6)


def test_last_pooling_takes_the_last_token_row():
    embedder, _ = make(dataclasses.replace(SPEC, pooling="last"))
    np.testing.assert_allclose(
        embedder.embed("w0 w1", None), normalized(token_vector(2)), rtol=1e-6
    )


def test_without_pooling_the_output_is_the_vector():
    spec = dataclasses.replace(SPEC, pooling="none", output="sentence")
    embedder, session = make(spec)
    vector = embedder.embed("w0 w1", None)
    np.testing.assert_allclose(vector, normalized(summed(session.chunks[0])), rtol=1e-6)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            {"output": "embedding"},
            "no embedding output, only last_hidden_state, sentence$",
        ),
        (
            {"output": "sentence"},
            'per text, which doesn\'t fit pooling "cls"',
        ),
        (
            {"pooling": "none"},
            'per token, which doesn\'t fit pooling "none"',
        ),
    ],
)
def test_an_output_that_does_not_fit_is_refused(change, message):
    with pytest.raises(ModelError, match=message):
        make(dataclasses.replace(SPEC, **change))


def test_an_empty_input_is_one_chunk_of_special_tokens():
    embedder, session = make()
    embedder.embed("", None)
    assert session.chunks == [[1, 2]]


def test_a_batch_is_one_row_per_article_then_memory_is_released(monkeypatch):
    trims = []
    monkeypatch.setattr(embedder_module, "_malloc_trim", trims.append)
    embedder, _ = make()
    vectors = embedder.embed_batch([("w0", "w1"), ("w2", None)])
    assert vectors.shape == (2, DIM)
    assert vectors.dtype == np.float32
    np.testing.assert_allclose(vectors[1], embedder.embed("w2", None))
    assert trims == [0]
    assert embedder.embed_batch([]).shape == (0, DIM)


def test_only_the_inputs_the_model_has_are_fed():
    session = StubSession(inputs=("input_ids", "attention_mask"))
    embedder, _ = make(session=session)
    embedder.embed("w0", None)
    assert set(session.feeds[0]) == {"input_ids", "attention_mask"}


def test_positions_and_an_empty_cache_are_filled_as_declared():
    session = StubSession(
        inputs=(
            declared("input_ids", "tensor(int32)"),
            "position_ids",
            declared("past_key_values.0.key", "tensor(float16)", ("b", 2, "past", 3)),
        )
    )
    embedder, _ = make(session=session)
    embedder.embed("w0", None)
    [feed] = session.feeds
    assert feed["input_ids"].dtype == np.int32
    assert feed["position_ids"].tolist() == [[0, 1, 2]]
    cache = feed["past_key_values.0.key"]
    assert (cache.shape, cache.dtype) == ((1, 2, 0, 3), np.float16)


@pytest.mark.parametrize(
    "odd", ["task_id", declared("attention_mask", "tensor(string)")]
)
def test_unsupported_model_inputs_are_refused(odd):
    name = getattr(odd, "name", odd)
    with pytest.raises(ModelError, match=f"unsupported model inputs: {name}"):
        make(session=StubSession(inputs=("input_ids", odd)))


def test_a_model_of_another_size_is_refused():
    embedder, _ = make(session=StubSession(dim=3))
    with pytest.raises(ModelError, match="gives 3 dimensions, its parameters say 4"):
        embedder.embed("w0", None)


def test_a_declared_output_size_is_checked_at_load():
    session = StubSession(declared=3)
    with pytest.raises(ModelError, match="gives 3 dimensions, its parameters say 4"):
        make(session=session)


def test_cls_pooling_needs_a_first_special_token():
    tokenizer = tiny_tokenizer()
    tokenizer.post_processor = processors.TemplateProcessing(
        single=[{"seq": "A"}, {"ids": [2]}]
    )
    with pytest.raises(ModelError, match="cls pooling"):
        Embedder(SPEC, tokenizer, StubSession())
    assert Embedder(dataclasses.replace(SPEC, pooling="mean"), tokenizer, StubSession())


def test_load_runs_two_threads_without_the_memory_arena(tmp_path, monkeypatch):
    import onnxruntime

    tiny_tokenizer().save(str(tmp_path / "tokenizer.json"))
    sessions = []

    def fake_session(path, options, providers):
        sessions.append((path, options, providers))
        return StubSession()

    trims = []
    monkeypatch.setattr(onnxruntime, "InferenceSession", fake_session)
    monkeypatch.setattr(embedder_module, "_malloc_trim", trims.append)
    embedder = Embedder.load(tmp_path, SPEC)
    [(path, options, providers)] = sessions
    assert path == str(tmp_path / "model.onnx")
    assert options.intra_op_num_threads == 2
    assert options.enable_cpu_mem_arena is False
    assert providers == ["CPUExecutionProvider"]
    assert trims == [0]
    assert embedder.tokens("", "w1") == ids("w1")


def test_load_turns_off_onnxruntime_telemetry_before_its_import(tmp_path, monkeypatch):
    # The library reads the variable as it starts, so a stand-in records it then.
    (tmp_path / "onnxruntime.py").write_text(
        "import os\n"
        "telemetry_disabled = os.environ.get('ORT_DISABLE_TELEMETRY')\n"
        "class SessionOptions: pass\n"
        "def InferenceSession(*args, **kwargs): pass\n"
    )
    tiny_tokenizer().save(str(tmp_path / "tokenizer.json"))
    monkeypatch.setenv("ORT_DISABLE_TELEMETRY", "0")
    # setitem, then delitem: the real module is back after the test.
    monkeypatch.setitem(sys.modules, "onnxruntime", None)
    monkeypatch.delitem(sys.modules, "onnxruntime")
    monkeypatch.syspath_prepend(tmp_path)
    monkeypatch.setattr(Embedder, "__init__", lambda self, *args: None)
    monkeypatch.setattr(Embedder, "embed", lambda self, *args: None)
    Embedder.load(tmp_path, SPEC)
    assert sys.modules["onnxruntime"].telemetry_disabled == "1"


def test_load_says_which_file_is_unusable(tmp_path):
    (tmp_path / "tokenizer.json").write_text("{}")
    with pytest.raises(ModelError, match=r"^tokenizer\.json can't be read: "):
        Embedder.load(tmp_path, SPEC)
    tiny_tokenizer().save(str(tmp_path / "tokenizer.json"))
    (tmp_path / "model.onnx").write_bytes(b"not a model")
    with pytest.raises(ModelError, match=r"^model\.onnx can't be loaded: "):
        Embedder.load(tmp_path, SPEC)


@pytest.mark.parametrize(
    ("session", "message"),
    [
        (StubSession(dim=3), "^the model gives 3 dimensions, its parameters say 4$"),
        (StubSession(fails=True), "^the model can't embed a word: no such op$"),
    ],
)
def test_what_only_a_run_shows_is_found_at_load(
    tmp_path, monkeypatch, session, message
):
    import onnxruntime

    tiny_tokenizer().save(str(tmp_path / "tokenizer.json"))
    monkeypatch.setattr(onnxruntime, "InferenceSession", lambda *a, **k: session)
    with pytest.raises(ModelError, match=message):
        Embedder.load(tmp_path, SPEC)


def test_chunks_need_room_beside_the_special_tokens():
    with pytest.raises(ModelError, match="chunk_tokens"):
        make(dataclasses.replace(SPEC, chunk_tokens=2, max_tokens=24))


def test_malloc_trim_is_skipped_off_glibc(monkeypatch):
    monkeypatch.setattr(embedder_module.platform, "libc_ver", lambda: ("", ""))
    assert embedder_module._find_malloc_trim() is None
    monkeypatch.setattr(embedder_module, "_malloc_trim", None)
    embedder_module.release_memory()


def test_malloc_trim_is_found_on_glibc(monkeypatch):
    monkeypatch.setattr(embedder_module.platform, "libc_ver", lambda: ("glibc", "2.41"))
    libc = SimpleNamespace(malloc_trim=lambda pad: 1)
    monkeypatch.setattr(embedder_module.ctypes, "CDLL", lambda name: libc)
    assert embedder_module._find_malloc_trim() is libc.malloc_trim


# Model parameters


GRANITE_LIKE = dataclasses.replace(
    SPEC, dimension=384, max_tokens=2048, chunk_tokens=512
)
VALID = dataclasses.asdict(GRANITE_LIKE)


def test_the_default_model_parameters():
    assert default_spec() == ModelSpec(
        name="Granite Embedding 97M Multilingual R2 (int8)",
        dimension=384,
        output="last_hidden_state",
        pooling="cls",
        normalize=True,
        max_tokens=2048,
        chunk_tokens=512,
        article_prefix="",
        search_prefix="",
        thresholds=Thresholds(
            same_story=0.93,
            story_floor=0.91,
            similar=0.80,
            topic=0.25,
            close_topic=0.5,
            search=0.35,
            theme=0.40,
        ),
    )


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"dimension": None}, "missing dimension"),
        ({"dim": 384}, "unknown dim"),
        ({"name": 3}, "name must be a string"),
        ({"search_prefix": False}, "search_prefix must be a string"),
        ({"normalize": "yes"}, "normalize must be true or false"),
        ({"dimension": 0}, "dimension must be a positive whole number"),
        ({"max_tokens": 2048.0}, "max_tokens must be a positive whole number"),
        ({"chunk_tokens": True}, "chunk_tokens must be a positive whole number"),
        ({"pooling": "max"}, "pooling must be one of cls, last, mean, none"),
        ({"thresholds": 0.9}, r"\[thresholds\]: must be a table"),
        ({"thresholds": {}}, r"\[thresholds\]: missing close_topic, same_story"),
        (
            {"thresholds": VALID["thresholds"] | {"topic": True}},
            r"\[thresholds\]: topic must be a number from -1 to 1",
        ),
        (
            {"thresholds": VALID["thresholds"] | {"theme": math.nan}},
            r"\[thresholds\]: theme must be a number from -1 to 1",
        ),
        ({"max_tokens": 2000}, "max_tokens must be a multiple of chunk_tokens"),
    ],
)
def test_wrong_model_parameters_are_refused(change, message):
    values = {k: v for k, v in (VALID | change).items() if v is not None}
    with pytest.raises(ModelError, match=f"^feedora-model.toml:? {message}"):
        parse_spec(values, "feedora-model.toml")


def test_a_file_that_is_not_toml_is_refused(tmp_path):
    (tmp_path / "feedora-model.toml").write_text("name = ")
    with pytest.raises(ModelError, match="not valid TOML"):
        read_spec(tmp_path / "feedora-model.toml")


def model_folder(tmp_path, toml=None):
    (tmp_path / "model.onnx").write_bytes(b"onnx")
    (tmp_path / "tokenizer.json").write_text("{}")
    lines = [
        f"{k} = {v!r}".replace("True", "true")
        for k, v in VALID.items()
        if k != "thresholds"
    ]
    lines += ["[thresholds]", *(f"{k} = {v}" for k, v in VALID["thresholds"].items())]
    (tmp_path / "feedora-model.toml").write_text(toml or "\n".join(lines))
    return tmp_path


def test_a_model_folder_is_read_the_same_way(tmp_path):
    assert check_folder(model_folder(tmp_path)) == GRANITE_LIKE


@pytest.mark.parametrize(
    "missing", ["model.onnx", "tokenizer.json", "feedora-model.toml"]
)
def test_a_model_folder_needs_its_three_files(tmp_path, missing):
    (model_folder(tmp_path) / missing).unlink()
    with pytest.raises(ModelError, match=missing):
        check_folder(tmp_path)


PUBLIC_URL = {"FEEDORA_PUBLIC_URL": "https://feedora.example.com"}


def test_the_built_in_model_by_default():
    assert load_config(PUBLIC_URL).embedding_model is None


def test_another_model_folder_is_checked_at_startup(tmp_path):
    env = PUBLIC_URL | {"FEEDORA_EMBEDDING_MODEL": str(model_folder(tmp_path))}
    assert load_config(env).embedding_model == tmp_path
    (tmp_path / "feedora-model.toml").write_text('name = "Stub"')
    with pytest.raises(
        ConfigError,
        match=r"FEEDORA_EMBEDDING_MODEL.*missing article_prefix, chunk_tokens",
    ):
        load_config(env)
    with pytest.raises(ConfigError, match="is not a folder"):
        load_config(PUBLIC_URL | {"FEEDORA_EMBEDDING_MODEL": str(tmp_path / "none")})
