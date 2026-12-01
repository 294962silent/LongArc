"""MemoryStore 审计元数据：Fact 字段 round-trip、verify/correct/deprecate、证据去重。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from my_agent_core.memory import MemoryStore
from my_agent_core.memory_index import (
    Fact,
    fact_to_markdown,
    markdown_to_fact,
    sanitized_fact,
)


def _store(mem_dir: Path) -> MemoryStore:
    store = MemoryStore(mem_dir)
    store.load_from_disk()
    return store


def _evidence(entry_id: str, *, session_id: str = "s1", role: str = "user", quote: str | None = None) -> dict:
    return {
        "session_id": session_id,
        "entry_id": entry_id,
        "role": role,
        "quote": quote if quote is not None else f"evidence {entry_id}",
    }


def test_fact_metadata_round_trips_through_markdown() -> None:
    fact = Fact(
        subject="user",
        key="editor",
        value="neovim",
        valid_from="2024-01-01",
        verified_at="2024-02-01",
        confidence=0.8,
        status="verified",
        evidence=[_evidence("e1")],
        reason="confirmed in transcript",
    )

    parsed = markdown_to_fact(fact_to_markdown(fact))

    assert parsed is not None
    assert parsed.verified_at == "2024-02-01"
    assert parsed.confidence == 0.8
    assert parsed.status == "verified"
    assert parsed.evidence == [_evidence("e1")]
    assert parsed.reason == "confirmed in transcript"
    assert parsed.active


def test_fact_as_dict_round_trips_new_fields() -> None:
    fact = Fact(
        subject="user",
        key="editor",
        value="neovim",
        verified_at="2024-02-01",
        confidence=0.8,
        status="verified",
        evidence=[_evidence("e1")],
        reason="confirmed",
    )

    restored = Fact.from_dict(fact.as_dict())

    assert restored.as_dict() == fact.as_dict()


def test_legacy_markdown_without_audit_fields_uses_defaults(tmp_path: Path) -> None:
    legacy = (
        "---\n"
        'key: "wifi_name"\n'
        'subject: "user"\n'
        'value: "9876"\n'
        'valid_from: "2023-06-01"\n'
        "valid_to: null\n"
        "importance: 0.8\n"
        "source: null\n"
        "---\n"
        "\n"
        "# wifi_name\n"
        "\n"
        "9876\n"
    )
    path = tmp_path / "facts" / "user" / "wifi_name.md"
    path.parent.mkdir(parents=True)
    path.write_text(legacy, encoding="utf-8")

    parsed = markdown_to_fact(legacy)
    assert parsed is not None
    assert parsed.verified_at is None
    assert parsed.confidence is None
    assert parsed.status == "active"
    assert parsed.evidence == []
    assert parsed.reason is None
    assert parsed.active

    loaded = _store(tmp_path)
    full = json.loads(loaded.read_full("wifi_name"))
    assert full["value"] == "9876"
    assert full["status"] == "active"
    assert full["confidence"] is None
    assert full["evidence"] == []


def test_invalid_metadata_is_normalized() -> None:
    high = Fact.from_dict({"subject": "user", "key": "k", "value": "v", "status": "weird", "confidence": 5})
    low = Fact.from_dict({"subject": "user", "key": "k", "value": "v", "confidence": -2})
    bad = Fact.from_dict({"subject": "user", "key": "k", "value": "v", "confidence": "not-a-number"})

    assert high.status == "active"
    assert high.confidence == 1.0
    assert low.confidence == 0.0
    assert bad.confidence is None


def test_remember_accepts_audit_metadata_and_keeps_old_calls(tmp_path: Path) -> None:
    store = _store(tmp_path)
    assert "Remembered" in store.remember("port", "8080", "user", "2024-01-01", 0.7, "manual")

    result = store.remember(
        "editor",
        "neovim",
        confidence=9,
        status="weird",
        evidence=[_evidence("e1")],
        reason="imported",
    )
    assert "Remembered" in result
    fact = next(f for f in store._facts if f.active and f.key == "editor")
    assert fact.status == "active"
    assert fact.confidence == 1.0
    assert fact.evidence == [_evidence("e1")]
    assert fact.reason == "imported"
    assert fact.source is None
    assert next(f for f in store._facts if f.active and f.key == "port").source == "manual"


def test_verify_updates_active_fact_and_persists(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.remember("editor", "neovim", valid_from="2024-01-01")

    result = store.verify(
        "editor",
        confidence=0.9,
        evidence=[_evidence("e1")],
        verified_at="2024-02-01",
        reason="confirmed in transcript",
    )

    assert "Verified" in result
    active = [f for f in store._facts if f.active]
    assert len(active) == 1
    assert active[0].status == "verified"
    assert active[0].verified_at == "2024-02-01"
    assert active[0].confidence == 0.9
    assert active[0].evidence == [_evidence("e1")]
    assert active[0].reason == "confirmed in transcript"
    assert active[0].history == []

    reloaded = _store(tmp_path)
    full = json.loads(reloaded.read_full("editor"))
    assert full["status"] == "verified"
    assert full["verified_at"] == "2024-02-01"
    assert full["confidence"] == 0.9
    assert full["evidence"][0]["entry_id"] == "e1"
    assert full["reason"] == "confirmed in transcript"


def test_verify_missing_fact_does_not_create_one(tmp_path: Path) -> None:
    store = _store(tmp_path)
    assert "not found" in store.verify("missing").lower()
    assert store._facts == []


def test_verify_clamps_confidence(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.remember("editor", "neovim")
    store.verify("editor", confidence=7.5)
    assert next(f for f in store._facts if f.active).confidence == 1.0


def test_correct_supersedes_old_value_and_marks_verified(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.remember("editor", "emacs", valid_from="2024-01-01")

    result = store.correct(
        "editor",
        "neovim",
        confidence=0.95,
        evidence=[_evidence("e2")],
        reason="user switched editors",
        valid_from="2024-03-01",
    )

    assert "Corrected" in result
    assert "superseded" in result
    active = [f for f in store._facts if f.active]
    assert [(f.value, f.status) for f in active] == [("neovim", "verified")]
    assert active[0].confidence == 0.95
    assert active[0].verified_at
    assert active[0].evidence == [_evidence("e2")]
    assert active[0].reason == "user switched editors"
    assert active[0].source == "dream"
    assert active[0].history[0]["value"] == "emacs"
    assert active[0].history[0]["valid_to"] == "2024-03-01"
    assert "emacs" not in (store.retrieve("which editor do I use") or "")

    reloaded = _store(tmp_path)
    full = json.loads(reloaded.read_full("editor"))
    assert full["value"] == "neovim"
    assert full["status"] == "verified"
    assert full["verified_at"]
    assert full["history"][0]["value"] == "emacs"
    assert full["evidence"][0]["entry_id"] == "e2"


def test_correct_same_value_degrades_to_verify(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.remember("editor", "neovim", valid_from="2024-01-01")
    before = len(store._facts)

    result = store.correct("editor", "neovim", confidence=0.7, evidence=[_evidence("e3")], reason="still true")

    assert "Verified" in result
    assert len(store._facts) == before
    active = [f for f in store._facts if f.active]
    assert len(active) == 1
    assert active[0].status == "verified"
    assert active[0].confidence == 0.7
    assert active[0].evidence == [_evidence("e3")]
    assert active[0].history == []


def test_correct_missing_fact_does_not_create_one(tmp_path: Path) -> None:
    store = _store(tmp_path)
    assert "not found" in store.correct("missing", "value").lower()
    assert store._facts == []


def test_deprecate_keeps_file_but_hides_from_retrieval(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.remember("editor", "neovim", valid_from="2024-01-01")
    path = tmp_path / "facts" / "user" / "editor.md"
    assert path.exists()

    result = store.deprecate(
        "editor",
        reason="user says this is stale",
        evidence=[_evidence("e4")],
        valid_to="2024-04-01",
    )

    assert "Deprecated" in result
    assert path.exists()
    assert store.retrieve("which editor do I use") is None
    fact = next(f for f in store._facts if f.key == "editor")
    assert fact.valid_to == "2024-04-01"
    assert fact.status == "deprecated"
    assert not fact.active
    assert fact.reason == "user says this is stale"
    assert fact.evidence == [_evidence("e4")]

    reloaded = _store(tmp_path)
    assert reloaded.retrieve("which editor do I use") is None
    reloaded_fact = next(f for f in reloaded._facts if f.key == "editor")
    assert reloaded_fact.status == "deprecated"
    assert not reloaded_fact.active
    raw = path.read_text(encoding="utf-8")
    assert 'status: "deprecated"' in raw
    assert 'valid_to: "2024-04-01"' in raw


def test_deprecate_missing_fact_is_a_noop(tmp_path: Path) -> None:
    store = _store(tmp_path)
    assert "not found" in store.deprecate("missing").lower()
    assert store._facts == []


def test_evidence_is_deduped_by_session_entry_quote(tmp_path: Path) -> None:
    store = _store(tmp_path)
    duplicate = _evidence("e1")
    store.remember("editor", "neovim", evidence=[duplicate, duplicate], valid_from="2024-01-01")

    fact = next(f for f in store._facts if f.active)
    assert fact.evidence == [duplicate]

    store.verify("editor", evidence=[duplicate, _evidence("e1", quote="different quote"), _evidence("e2")])
    fact = next(f for f in store._facts if f.active)
    assert [(item["entry_id"], item["quote"]) for item in fact.evidence] == [
        ("e1", "evidence e1"),
        ("e1", "different quote"),
        ("e2", "evidence e2"),
    ]


def test_evidence_is_capped_at_five_per_fact(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.remember("editor", "neovim", evidence=[_evidence("e1")], valid_from="2024-01-01")

    for index in range(2, 9):
        store.verify("editor", evidence=[_evidence(f"e{index}")])

    fact = next(f for f in store._facts if f.active)
    assert [item["entry_id"] for item in fact.evidence] == ["e4", "e5", "e6", "e7", "e8"]

    reloaded = _store(tmp_path)
    assert [item["entry_id"] for item in reloaded._facts[0].evidence] == ["e4", "e5", "e6", "e7", "e8"]


def test_sanitized_fact_redacts_reason_and_evidence_quote() -> None:
    fact = Fact(
        subject="user",
        key="notes",
        value="plain",
        reason="api_key=supersecretvalue",
        evidence=[{"session_id": "s1", "entry_id": "e1", "role": "user", "quote": "password=hunter2"}],
    )

    clean = sanitized_fact(fact)

    assert "[REDACTED]" in clean.reason
    assert "supersecretvalue" not in clean.reason
    assert "[REDACTED]" in clean.evidence[0]["quote"]
    assert "hunter2" not in clean.evidence[0]["quote"]


def test_failed_verify_save_keeps_previous_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import my_agent_core.memory as memory_module

    store = _store(tmp_path)
    store.remember("editor", "neovim", valid_from="2024-01-01")
    before = json.loads(store.read_full("editor"))

    def fail(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(memory_module, "save_fact", fail)
    with pytest.raises(OSError):
        store.verify("editor", confidence=0.5, reason="should not stick")

    assert json.loads(store.read_full("editor")) == before
    assert "should not stick" not in (tmp_path / "facts" / "user" / "editor.md").read_text(encoding="utf-8")


def test_fact_text_output_is_unchanged() -> None:
    fact = Fact(subject="user", key="editor", value="neovim")
    assert fact.text() == 'subject="user" key="editor" value=neovim'


def test_render_labels_deprecated_facts() -> None:
    deprecated = Fact(
        subject="user",
        key="editor",
        value="neovim",
        valid_to="2024-04-01",
        status="deprecated",
    )
    superseded = Fact(subject="user", key="editor", value="emacs", valid_to="2024-03-01")

    assert deprecated.render().endswith("(deprecated)")
    assert superseded.render().endswith("(superseded)")
