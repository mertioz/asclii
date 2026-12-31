"""Exports avec des clés de test exclusivement, sans réseau ni coffre utilisateur."""

import io
import json
import shutil
import subprocess

import pytest
import pyzipper
from rich.console import Console

from asclii.application import App
from asclii.common import Problem
from asclii.key_export import MEMBER, create_archive, hierarchy
from asclii.models import PROVIDERS
from asclii.provider import usage_id
from asclii.state import Vault
from asclii.ui import UI
from asclii.workspace import sensitive

PASSWORD = "Mot de passe fictif et unique 42 !"


def sample(provider, n):
    return f"FAKE-{provider}-only-for-tests-{n}"


@pytest.fixture
def local(env, monkeypatch):
    records = {}

    def secret(self, op, value=""):
        if op == "store":
            records[self.provider] = value
        if op == "clear":
            records.pop(self.provider, None)
        return records.get(self.provider, "")

    monkeypatch.setattr(Vault, "_secret", secret)
    monkeypatch.setattr(Vault, "can_save", True)
    for vault in env.store.vaults.values():
        vault.keyring = True
    out = io.StringIO()
    ui = UI(env.store.config, interactive=False, console=Console(file=out, width=180, color_system=None))
    app = App(env.store, ui, env.s)
    app.transport = env.client.transport
    app.client.transport = env.client.transport
    app.buf = out
    app.records = records
    yield app
    app.close()


def prompts(monkeypatch, app, *values):
    replies = iter(values)

    def ask(label, *, secret):
        assert secret
        return next(replies)

    monkeypatch.setattr(app.ui, "ask", ask)


def decoded(blob):
    with pyzipper.AESZipFile(io.BytesIO(blob)) as archive:
        assert archive.namelist() == [MEMBER]
        info = archive.getinfo(MEMBER)
        assert info.flag_bits & 1 and info.wz_aes_strength == 3
        with pytest.raises(RuntimeError):
            archive.read(MEMBER)
        with pytest.raises(RuntimeError):
            archive.read(MEMBER, pwd=b"erreur-volontaire")
        return json.loads(archive.read(MEMBER, pwd=PASSWORD.encode()))


def test_all_priorities_and_credentials_round_trip(local, env, monkeypatch):
    expected = {}
    for provider, vault in env.store.vaults.items():
        stored = [sample(provider, i) for i in range(40)]
        vault.save(stored[0])
        vault.edit(stored)
        monkeypatch.setenv(vault.env, sample(provider, 40))
        vault.save(sample(provider, 41), temporary=True)
        order = vault.keys()
        order.insert(0, order.pop(7))
        vault.edit(order)
        expected[provider] = order
        assert len(order) == 42 and sample(provider, 0) in order
        assert sample(provider, 40) not in local.records[provider]
        assert sample(provider, 41) not in local.records[provider]
    prompts(monkeypatch, local, PASSWORD, PASSWORD)
    local.execute("/keys list")
    local.execute("/keys export")
    (path,) = list((env.home / "exports").glob("asclii-keys-*.zip"))
    blob = path.read_bytes()
    doc = decoded(blob)
    assert doc["format"] == "asclii-keys" and doc["version"] == 1
    assert doc["providers"].keys() == PROVIDERS.keys()
    for name, values in expected.items():
        assert doc["providers"][name] == [
            {"priority": i, "api_key": k, "id": usage_id(name, k)} for i, k in enumerate(values, 1)
        ]
        for token in values:
            assert token.encode() not in blob
            assert token not in local.buf.getvalue()
            assert usage_id(name, token) in local.buf.getvalue()
    assert hierarchy(env.store) == expected
    assert PASSWORD not in local.buf.getvalue()
    assert not list(env.home.rglob(MEMBER))
    assert not env.requests and not env.s.revision


def test_connect_never_loses_the_primary_or_temporaries(local, env, monkeypatch):
    first, second, third, fourth = [sample("openai", i) for i in range(4)]
    prompts(monkeypatch, local, first, second, third, fourth, second)
    env.replies.extend([{"data": [{"id": env.s.model}]}] * 5)
    for suffix in ("", " session", " session", "", ""):
        local.execute("/connect openai" + suffix)
    expected = [second, fourth, third, first]
    assert local.vault.keys() == expected
    assert [c.key for c in local.client.chain] == expected
    local.execute("/keys openai list")
    assert all(usage_id("openai", k) in local.buf.getvalue() for k in expected)
    restored = Vault(env.home, "openai")
    restored.keyring = True
    assert restored.keys() == [second, fourth, first]
    assert third not in local.records["openai"]


def test_legacy_and_env_duplicate_listed_only_once(local, env, monkeypatch):
    vault = env.store.vaults["vercel"]
    key = sample("vercel", 1)
    local.records["vercel"] = key
    vault.marker.write_bytes(b"secret-service\n")
    monkeypatch.setenv(vault.env, key)
    local.execute("/keys list")
    assert local.buf.getvalue().count(usage_id("vercel", key)) == 1
    assert key not in local.buf.getvalue()
    assert hierarchy(env.store, "vercel") == {"vercel": [key]}


def test_only_selected_provider_case_and_no_overwrite(local, env, monkeypatch):
    for name, vault in env.store.vaults.items():
        vault.save(sample(name, 0))
    prompts(monkeypatch, local, PASSWORD, PASSWORD)
    command = '/keys VeRcEl export "Dossier privé/Mes Clés.ZIP"'
    local.execute(command)
    path = env.root / "Dossier privé/Mes Clés.ZIP"
    original = path.read_bytes()
    assert list(decoded(original)["providers"]) == ["vercel"]
    with pytest.raises(Problem, match="existe"):
        local.execute(command)
    assert path.read_bytes() == original
    assert sensitive(MEMBER)
    assert sensitive("asclii-keys-2026-01.zip")


@pytest.mark.parametrize(
    "replies",
    [
        ("", ""),
        ("court", "court"),
        (PASSWORD, ""),
        (PASSWORD, "autre mot de passe secret"),
        (sample("openai", 1), sample("openai", 1)),
    ],
)
def test_invalid_or_cancelled_password_leaves_no_file(local, env, monkeypatch, replies):
    local.vault.save(sample("openai", 1))
    local.execute("/permission status")
    prompts(monkeypatch, local, *replies)
    if "" in replies:
        local.execute("/keys export")
    else:
        with pytest.raises(Problem):
            local.execute("/keys export")
    assert not (env.home / "exports").exists()
    assert not list(env.root.iterdir())


def test_empty_or_broken_vault_aborts_instead_of_partial_backup(local, env):
    with pytest.raises(Problem, match="Aucune clé"):
        local.execute("/keys export")
    local.vault.save(sample("openai", 1))
    vault = env.store.vaults["deepseek"]
    vault.marker.touch()
    vault.override = ""
    with pytest.raises(Problem, match="inaccessible"):
        local.execute("/keys export")
    assert not (env.home / "exports").exists()


@pytest.mark.skipif(not shutil.which("7z"), reason="7-Zip non installé")
def test_7zip_reads_export_without_asclii(tmp_path):
    groups = {"vercel": [sample("vercel", i) for i in range(3)]}
    password = "synthetic test password 0123"
    path = tmp_path / "archive.zip"
    path.write_bytes(create_archive(groups, password))
    assert path.read_bytes() != create_archive(groups, password)
    result = subprocess.run(
        ["7z", "x", "-so", str(path), MEMBER],
        input=(password + "\n").encode(),
        capture_output=True,
        timeout=10,
        check=True,
    )
    parsed = json.loads(result.stdout[result.stdout.index(b"{") :])
    assert [e["api_key"] for e in parsed["providers"]["vercel"]] == groups["vercel"]


def test_preconfigured_client_is_in_hierarchy(env):
    app = App(env.store, UI(env.store.config, interactive=False), env.s, client=env.client)
    try:
        assert hierarchy(app.store)["openai"] == [env.client.key]
        assert not env.store.vault.path.exists() and not env.store.vault.marker.exists()
    finally:
        app.close()


def test_import_documented_example(tmp_path, monkeypatch):
    import getpass
    from pathlib import Path

    docs = (Path(__file__).parents[1] / "docs/export-cles.md").read_text(encoding="utf-8")
    code = docs.split("```python\n")[1].split("```")[0]
    namespace = {}
    exec(compile(code, "docs/export-cles.md", "exec"), namespace)
    values = {name: [sample(name, n) for n in range(5)] for name in PROVIDERS}
    archive = tmp_path / "test-import.zip"
    archive.write_bytes(create_archive(values, PASSWORD))
    monkeypatch.setattr(getpass, "getpass", lambda prompt: PASSWORD)
    assert namespace["lire_cles"](archive) == values
