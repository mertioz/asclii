import os

import pytest

from asclii.common import Problem
from asclii.state import Settings, Vault


def test_session_optimistic_lock(env):
    s = env.s
    env.store.save(s)
    copy = env.store.get(s.id)
    copy.name = "A"
    env.store.save(copy)
    s.name = "B"
    with pytest.raises(Problem, match="autre terminal"):
        env.store.save(s)
    assert env.store.get(s.short).name == "A"
    with pytest.raises(Problem):
        env.store.delete(s)
    env.store.delete(copy)
    with pytest.raises(Problem):
        env.store.get(s.short)


def test_role_history_fits(env):
    env.s.turns = [{"user": "question" * 1000, "assistant": "réponse" * 1000}]
    assert sum(len(m["content"]) for m in env.s.messages(4000)) <= 4000
    assert env.s.fork(0).turns == []


@pytest.mark.skipif(os.name != "nt", reason="DPAPI Windows")
def test_windows_vault_and_encrypted_history(env, monkeypatch):
    v = Vault(env.home)
    key = "fake-local-password-many-characters"
    v.save(key)
    assert key.encode() not in v.path.read_bytes()
    assert Vault(env.home).get() == key
    monkeypatch.setenv("OPENAI_API_KEY", "fake-env")
    assert Vault(env.home).get() == "fake-env"
    v.forget()
    assert v.get() == "" and not v.path.exists()
    env.s.name = "Titre confidentiel"
    env.store.save(env.s)
    with env.store.db() as db:
        data = db.execute("select data from chat").fetchone()[0]
        assert data[:1] == b"W" and b"confidentiel" not in data
    assert env.store.get(env.s.id).name == env.s.name


def test_bad_configuration_does_not_get_overwritten(env):
    path = env.home / "config.json"
    path.write_text('{"max_steps":-1}', encoding="utf-8")
    with pytest.raises(Problem):
        Settings.load(env.home)
    assert "-1" in path.read_text()


def test_legacy_step_default_and_explicit_limit(env):
    path = env.home / "config.json"
    path.write_text('{"max_steps":50}')
    cfg = Settings.load(env.home)
    assert cfg.max_steps == 0
    assert path.read_text() == '{"max_steps":50}'
    cfg.save(env.home)
    assert "max_steps" not in path.read_text()
    cfg.max_steps = 50
    cfg.save(env.home)
    assert Settings.load(env.home).max_steps == 50
    path.write_text('{"max_steps":17}')
    assert Settings.load(env.home).max_steps == 17
