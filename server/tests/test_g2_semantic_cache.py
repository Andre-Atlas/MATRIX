"""G2 (ciclo 11, AND-138): the semantic cache of the gateway.

A paraphrase hits (`x-matrix-cache: SEMANTIC`, the similarity in `x_matrix` and in the span), a near-copy with
another number, code or negation does not, nothing crosses projects, models, system messages or parameters, and an
embedding that fails or is slow never holds or breaks the answer. A fake embedder keeps it hermetic; the real one
(Ollama, Metal) is measured by `scripts/semantic_threshold.py`."""

from __future__ import annotations

import asyncio
import time

import pytest
from fastapi.testclient import TestClient
from rbac_helpers import add_membership, make_user, session_token

from matrix_server.app import create_app
from matrix_server.auth import Role, create_project
from matrix_server.config import Settings
from matrix_server.gateway import semantic_cache as sc
from matrix_server.gateway.semantic_cache import SemanticCache, guard_signature, guards_agree

CHAT = "/api/v1/gateway/chat/completions"
KEYS = "/api/v1/gateway/keys"

# Words of one meaning share a dimension, so a paraphrase is close and a different topic is far.
_CONCEPTS = {
    "reset": 0, "restart": 0, "recover": 0, "password": 1, "passcode": 1, "forgot": 2, "lost": 2,
    "how": -1, "can": -1, "do": -1, "i": -1, "my": -1, "the": -1, "a": -1, "to": -1,  # stop words: no weight
    "refund": 4, "money": 4, "back": 5, "return": 4, "order": 6, "buy": 6, "purchase": 6,
    "invoice": 7, "bill": 7, "send": 8, "email": 9, "mail": 9, "account": 10,
    "delete": 11, "remove": 11, "close": 11, "not": 12, "never": 12, "no": 12, "cancel": 13,
}


def fake_embed(text: str, project_id: str | None = None) -> list[float]:
    vec = [0.0] * 16
    for word in text.lower().replace("?", " ").replace(".", " ").replace(",", " ").split():
        idx = _CONCEPTS.get(word)
        if idx == -1:
            continue
        vec[idx if idx is not None else 14 + (sum(map(ord, word)) % 2)] += 1.0
    return vec


@pytest.fixture(autouse=True)
def _hermetic_env(monkeypatch):
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "MATRIX_LOCAL_MODEL_ENDPOINTS", "MATRIX_LOCAL_LLM_URL"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def env(tmp_path):
    app = create_app(
        Settings(database_url=f"sqlite:///{tmp_path}/g2.db", span_store="memory", gateway_semantic_enabled=True)
    )
    factory = app.state.session_factory
    with factory() as db:
        project, _ = create_project(db, "G2", with_key=False)
        other, _ = create_project(db, "G2 other", with_key=False)
        db.commit()
        pid, oid = project.id, other.id
    uid = make_user(factory)
    add_membership(factory, uid, pid, Role.ADMIN)
    add_membership(factory, uid, oid, Role.ADMIN)
    token = session_token(factory, uid)
    heads = {"Authorization": f"Bearer {token}", "X-Matrix-Project": pid}
    other_heads = {"Authorization": f"Bearer {token}", "X-Matrix-Project": oid}
    gw = app.state.gateway_router
    gw.providers["mock"].simulated_latency_ms = 0
    gw.semantic_cache = SemanticCache(embedder=fake_embed, threshold=0.85)
    client = TestClient(app)
    yield app, client, heads, other_heads
    app.state.db_engine.dispose()


def _key(client, heads, mode="semantic", **body):
    resp = client.post(KEYS, headers=heads, json={"name": "app", "cache_mode": mode, **body})
    assert resp.status_code == 201, resp.text
    return {"Authorization": f"Bearer {resp.json()['secret']}"}


def _chat(client, headers, content, *, system=None, model="gpt-4o", temperature=0.0, **extra):
    messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": content}]
    body = {"model": model, "provider": "mock", "messages": messages, "temperature": temperature, **extra}
    resp = client.post(CHAT, headers=headers, json=body)
    assert resp.status_code == 200, resp.text
    return resp


def _cache(resp):
    return resp.headers["x-matrix-cache"]


# --- what hits and what does not ----------------------------------------------------------------------


def test_a_paraphrase_hits_and_says_how_close(env):
    _, client, heads, _ = env
    key = _key(client, heads)
    first = _chat(client, key, "How do I reset my password?")
    assert _cache(first) == "MISS"
    again = _chat(client, key, "how can i recover my passcode")
    assert _cache(again) == "SEMANTIC"
    x = again.json()["x_matrix"]
    assert x["cache"] == "SEMANTIC" and x["provider"] == "cache" and 0.85 <= x["cache_similarity"] <= 1.0
    assert again.json()["choices"] == first.json()["choices"]  # the stored answer, not a new call


def test_the_span_carries_the_similarity(env):
    app, client, heads, _ = env
    key = _key(client, heads)
    _chat(client, key, "How do I reset my password?")
    again = _chat(client, key, "how can i recover my passcode")
    tracer = app.state.gateway_router.tracer
    assert tracer.drain(5.0)
    trace_id = again.json()["x_matrix"]["trace"]["trace_id"]
    pid = heads["X-Matrix-Project"]
    _, spans = app.state.span_store.get_trace(pid, trace_id)
    attrs = spans[0].attributes
    assert attrs["matrix.gateway.cache"] == "SEMANTIC" and attrs["matrix.gateway.cache_similarity"] >= 0.85


@pytest.mark.parametrize(
    "first, second",
    [
        ("How do I refund order 1234?", "how can i return the purchase 9876"),  # another number
        ("Cancel my account", "Do not cancel my account"),  # another negation
        ("Send the invoice to ana@example.com", "email the bill to bob@example.com"),  # another e-mail
        ("Reset my password for ERR404", "recover my passcode for ERR500"),  # another code
        ("Refund by 2026-12-01", "return money by 2026-12-31"),  # another date
        ("How do I reset my password?", "how do i cancel my order"),  # another topic: not close
    ],
)
def test_a_near_copy_with_another_meaning_is_not_a_hit(env, first, second):
    _, client, heads, _ = env
    key = _key(client, heads)
    assert _cache(_chat(client, key, first)) == "MISS"
    assert _cache(_chat(client, key, second)) == "MISS"


def test_exact_and_normalized_still_hit_in_semantic_mode(env):
    _, client, heads, _ = env
    key = _key(client, heads)
    _chat(client, key, "How do I reset my password?")
    assert _cache(_chat(client, key, "How do I reset my password?")) == "HIT"
    assert _cache(_chat(client, key, "How do I  reset my   password?")) == "HIT"


@pytest.mark.parametrize("mode", ["exact", "off"])
def test_other_modes_never_answer_semantically(env, mode):
    _, client, heads, _ = env
    key = _key(client, heads, mode=mode)
    _chat(client, key, "How do I reset my password?")
    second = _chat(client, key, "how can i recover my passcode")
    assert _cache(second) == "MISS"
    if mode == "off":  # off neither reads nor writes
        assert _cache(_chat(client, key, "How do I reset my password?")) == "MISS"


# --- nothing crosses ----------------------------------------------------------------------------------


def test_nothing_crosses_projects_models_system_messages_or_parameters(env):
    _, client, heads, other_heads = env
    key = _key(client, heads)
    other = _key(client, other_heads)
    _chat(client, key, "How do I reset my password?", system="Be brief.")
    para = "how can i recover my passcode"
    assert _cache(_chat(client, other, para, system="Be brief.")) == "MISS"  # another project
    assert _cache(_chat(client, key, para, system="Be formal.")) == "MISS"  # another system message
    assert _cache(_chat(client, key, para, system="Be brief.", model="gpt-4o-mini")) == "MISS"  # another model
    assert _cache(_chat(client, key, para, system="Be brief.", max_tokens=50)) == "MISS"  # another parameter
    assert _cache(_chat(client, key, para, system="Be brief.", temperature=0.7)) == "MISS"  # not low temperature
    assert _cache(_chat(client, key, para, system="Be brief.")) == "SEMANTIC"  # the same context does hit


def test_tools_and_a_conversation_history_are_not_eligible(env):
    _, client, heads, _ = env
    key = _key(client, heads)
    tool = [{"type": "function", "function": {"name": "f", "parameters": {"type": "object", "properties": {}}}}]
    _chat(client, key, "How do I reset my password?", tools=tool)
    assert _cache(_chat(client, key, "how can i recover my passcode", tools=tool)) == "MISS"
    sem = env[0].state.gateway_router.semantic_cache
    assert sem.snapshot()["indexed_entries"] == 0


# --- the embedding never holds or breaks the answer ------------------------------------------------------


def test_a_failing_embedder_is_a_counted_error_and_the_call_goes_through(env):
    app, client, heads, _ = env
    sem = app.state.gateway_router.semantic_cache

    def down(text, project_id=None):
        raise ConnectionError("ollama is down")

    sem.embedder = down
    key = _key(client, heads)
    for i in range(sc.FAILURES_BEFORE_PAUSE + 2):
        assert _cache(_chat(client, key, f"How do I reset my password {i}?")) == "MISS"
    snap = sem.snapshot()
    assert snap["errors"] == sc.FAILURES_BEFORE_PAUSE and snap["paused"] is True and snap["skipped"] >= 2
    sem.embedder, sem._paused_until = fake_embed, 0.0  # Ollama is back: it recovers
    _chat(client, key, "How do I reset my password?")
    assert _cache(_chat(client, key, "how can i recover my passcode")) == "SEMANTIC"


def test_a_slow_embedder_does_not_hold_the_answer(env):
    app, client, heads, _ = env
    sem = app.state.gateway_router.semantic_cache
    sem.timeout_seconds = 0.2

    def slow(text, project_id=None):
        time.sleep(1.5)
        return fake_embed(text)

    sem.embedder = slow
    key = _key(client, heads)
    started = time.monotonic()
    assert _cache(_chat(client, key, "How do I reset my password?")) == "MISS"
    assert time.monotonic() - started < 1.2
    assert sem.snapshot()["errors"] == 1


def test_a_non_finite_embedding_is_an_error_not_an_index_entry():
    sem = SemanticCache(embedder=lambda t, p=None: [float("nan")] * 4)
    assert asyncio.run(sem.embed("hello there")) is None
    assert sem.snapshot()["errors"] == 1 and sem.snapshot()["indexed_entries"] == 0


# --- guards, eligibility, key management ------------------------------------------------------------------


def test_guard_signature_reads_numbers_codes_and_negations():
    a = guard_signature("Refund order 1234 by 2026-12-01, do not ship to ana@example.com")
    assert a[0] == ("1234", "2026-12-01") and "ana@example.com" in a[1] and dict(a[2]) == {"not": 1}
    assert guard_signature("Não cancele")[2] == (("não", 1),)
    assert guard_signature("don't") == guard_signature("dont")
    assert guard_signature("Reset ERR404")[1] == frozenset({"err404"})
    assert guard_signature("hello")[:4] == ((), frozenset(), (), ())


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Quanto é 10 - 3?", "Quanto é 3 - 10?"),  # same numbers, another order
        ("Convert 5 to 10 scale", "Convert 10 to 5 scale"),
        ("Quanto é 2 + 3?", "Quanto é 2 * 3?"),
        ("Quanto é 2 + 3?", "Quanto é 2 - 3?"),
        ("Is -5 a valid value?", "Is 5 a valid value?"),
        ("Rows where total < 10", "Rows where total > 10"),
        ("Give me 10% off", "Give me 10 off"),
        ("Convert €50 to reais", "Convert $50 to reais"),
        ("What does 👍 mean?", "What does 👎 mean?"),
        ("Summarize https://x.io/p?file=a", "Summarize https://x.io/p?file=b"),
        ("Open https://x.io/Ab", "Open https://x.io/ab"),
        ("What is C++ used for?", "What is C# used for?"),
        ("Fale do avô dela", "Fale do avó dela"),  # one word to a model that drops accents
        ("Ele pôde sair", "Ele pode sair"),
        ("Fale do avô dela", "Conte do avó dela"),
        ("How do I convert Celsius to Fahrenheit?", "How do I convert Fahrenheit to Celsius?"),
        ("You must answer now", "You mustn't answer now"),
    ],
)
def test_guards_refuse_what_the_embedding_does_not_see(a, b):
    """The local model lowercases, drops accents and reads most symbols as one unknown token, so these pairs
    come out (nearly) identical: only the guards tell them apart."""
    assert not guards_agree(guard_signature(a), guard_signature(b))
    assert not guards_agree(guard_signature(b), guard_signature(a))
    sem = SemanticCache(embedder=lambda t, p=None: [1.0, 0.0])
    vector = asyncio.run(sem.embed(a))
    sem.add("p", "ctx", vector, a, "k1")
    assert sem.find("p", "ctx", vector, b) is None and sem.stats.guard_blocks == 1
    assert sem.find("p", "ctx", vector, a).key == "k1"


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("How do I reset my password?", "How can I recover my password"),
        ("Qual é o prazo de entrega do pedido?", "Em quanto tempo meu pedido chega?"),
        ("How do I reset my password?", "HOW DO I RESET MY `password`"),
        ("Dê três dicas para dormir melhor.", "Dê três conselhos para dormir melhor"),
        ("Qual é o plano e o preço?", "Qual o plano, e o preço dele?"),
    ],
)
def test_guards_let_a_paraphrase_through(a, b):
    assert guards_agree(guard_signature(a), guard_signature(b))


def test_eligibility_rules():
    ok = [{"role": "user", "content": "hello there"}]
    assert sc.eligible_text(ok, 0.0, {"max_tokens": 10}) == "hello there"
    assert sc.eligible_text(ok, 0.7, None) is None
    assert sc.eligible_text(ok, 0.0, {"tools": [{}]}) is None
    assert sc.eligible_text(ok, 0.0, {"n": 2}) is None
    assert sc.eligible_text([{"role": "assistant", "content": "hi"}], 0.0, None) is None
    assert sc.eligible_text([{"role": "user", "content": "x" * 251}], 0.0, None) is None  # past the model window
    assert sc.eligible_text([{"role": "user", "content": "x" * 250}], 0.0, None) is not None
    assert sc.eligible_text([{"role": "user", "content": "ok"}], 0.0, None) is None  # too short


def test_cache_mode_is_part_of_the_key_api_and_audited(env):
    _, client, heads, _ = env
    created = client.post(KEYS, headers=heads, json={"name": "k"}).json()["key"]
    assert created["cache_mode"] == "exact"  # opt-in: nothing changes for an existing or new key
    patched = client.patch(f"{KEYS}/{created['id']}", headers=heads, json={"cache_mode": "semantic"})
    assert patched.status_code == 200 and patched.json()["key"]["cache_mode"] == "semantic"
    assert patched.json()["key"]["trace_mode"] == "full"
    assert client.patch(f"{KEYS}/{created['id']}", headers=heads, json={}).status_code == 422
    assert client.patch(f"{KEYS}/{created['id']}", headers=heads, json={"cache_mode": "magic"}).status_code == 422
    assert client.post(KEYS, headers=heads, json={"name": "k", "cache_mode": "magic"}).status_code == 422
    both = client.patch(f"{KEYS}/{created['id']}", headers=heads, json={"cache_mode": "off", "trace_mode": "off"})
    assert both.json()["key"]["cache_mode"] == "off" and both.json()["key"]["trace_mode"] == "off"


def test_semantic_mode_is_refused_while_the_operator_has_not_turned_it_on(tmp_path):
    """The measured threshold is not safe for Portuguese (docs/semantic-cache.md): off unless the operator says so."""
    app = create_app(Settings(database_url=f"sqlite:///{tmp_path}/g2off.db", span_store="memory"))
    try:
        assert app.state.settings.gateway_semantic_enabled is False
        assert app.state.gateway_router.semantic_cache is None  # off means off
        factory = app.state.session_factory
        with factory() as db:
            project, _ = create_project(db, "G2 off", with_key=False)
            db.commit()
            pid = project.id
        uid = make_user(factory)
        add_membership(factory, uid, pid, Role.ADMIN)
        heads = {"Authorization": f"Bearer {session_token(factory, uid)}", "X-Matrix-Project": pid}
        client = TestClient(app)
        refused = client.post(KEYS, headers=heads, json={"name": "k", "cache_mode": "semantic"})
        assert refused.status_code == 422 and "MATRIX_GATEWAY_SEMANTIC_ENABLED" in refused.json()["detail"]
        created = client.post(KEYS, headers=heads, json={"name": "k"}).json()["key"]
        patched = client.patch(f"{KEYS}/{created['id']}", headers=heads, json={"cache_mode": "semantic"})
        assert patched.status_code == 422
        assert client.patch(f"{KEYS}/{created['id']}", headers=heads, json={"cache_mode": "off"}).status_code == 200
    finally:
        app.state.db_engine.dispose()


def test_a_paraphrase_is_not_shared_between_two_keys_of_one_project(env):
    _, client, heads, _ = env
    one, two = _key(client, heads), _key(client, heads)
    _chat(client, one, "How do I reset my password?")
    assert _cache(_chat(client, two, "how can i recover my passcode")) == "MISS"
    assert _cache(_chat(client, one, "how to restart the passcode")) == "SEMANTIC"


def test_the_index_is_bounded_per_project_and_in_total():
    sem = SemanticCache(embedder=fake_embed)
    vec = sc._unit([1.0, 0.0, 0.0])
    for i in range(sc.MAX_CONTEXTS_PER_PROJECT + 30):
        sem.add("a", f"ctx{i}", vec, "hello", f"k{i}")
    sem.add("b", "ctx", vec, "hello", "kb")
    snap = sem.snapshot()
    assert snap["indexed_entries"] == sc.MAX_CONTEXTS_PER_PROJECT + 1  # project a trimmed, project b untouched
    for i in range(sc.MAX_ITEMS_PER_CONTEXT + 10):
        sem.add("c", "same", vec, "hello", f"x{i}")
    assert len(sem._contexts[("c", "same")]) == sc.MAX_ITEMS_PER_CONTEXT
