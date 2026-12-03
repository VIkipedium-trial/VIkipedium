import base64
import json

import pytest
from nacl.public import SealedBox

from kb.cli import main
from kb.seal import (SealError, generate_keypair, item_project, load_public_key, looks_sealed,
                     private_key_from_env, seal, unseal)


@pytest.fixture
def keys():
    private_b64, public_b64 = generate_keypair()
    return base64.b64decode(private_b64), base64.b64decode(public_b64)


def test_round_trip(keys):
    private, public = keys
    payload = {"project": "owner/repo", "commit": "abc1234"}
    assert unseal(seal(payload, public), private) == payload


def test_two_seals_of_the_same_payload_differ(keys):
    _, public = keys
    assert seal({"project": "owner/repo"}, public) != seal({"project": "owner/repo"}, public)


def test_unseal_with_another_key_raises(keys):
    _, public = keys
    token = seal({"project": "owner/repo"}, public)
    other = base64.b64decode(generate_keypair()[0])
    with pytest.raises(SealError):
        unseal(token, other)


def _raw(public: bytes, data: bytes) -> str:
    return base64.b64encode(SealedBox(_pub(public)).encrypt(data)).decode()


def _pub(public: bytes):
    from nacl.public import PublicKey
    return PublicKey(public)


@pytest.mark.parametrize("token", ["not base64 !!", "", base64.b64encode(b"short").decode()])
def test_unseal_garbage_raises(keys, token):
    with pytest.raises(SealError):
        unseal(token, keys[0])


@pytest.mark.parametrize("data", [b"not json", json.dumps({"commit": "x"}).encode(),
                                  json.dumps({"project": "not an id"}).encode(),
                                  json.dumps(["owner/repo"]).encode()])
def test_unseal_rejects_bad_payloads(keys, data):
    private, public = keys
    with pytest.raises(SealError):
        unseal(_raw(public, data), private)


def test_unseal_normalizes_the_project(keys):
    private, public = keys
    assert unseal(_raw(public, json.dumps({"project": "Owner/Repo"}).encode()), private) == \
        {"project": "owner/repo"}


def test_looks_sealed_shapes(keys):
    token = seal({"project": "owner/repo"}, keys[1])
    assert looks_sealed(token)
    assert not looks_sealed("owner/repo")
    assert not looks_sealed(base64.b64encode(b"x" * 48).decode())  # too short to hold a payload
    assert not looks_sealed(base64.b64encode(b"x" * 513).decode())  # too long
    assert not looks_sealed("abc$")


def test_item_project_shown_and_sealed(keys):
    private, public = keys
    token = seal({"project": "owner/hidden", "account": "alice"}, public)
    assert item_project("Owner/Shown", None, None, "alice") == "owner/shown"
    assert item_project("", token, private, "Alice") == "owner/hidden"
    assert item_project("", token, None, "alice") is None
    assert item_project("not an id", None, private, "alice") is None


def test_private_key_from_env(monkeypatch, keys):
    monkeypatch.delenv("KB_SEAL_KEY", raising=False)
    assert private_key_from_env() is None
    monkeypatch.setenv("KB_SEAL_KEY", base64.b64encode(keys[0]).decode())
    assert private_key_from_env() == keys[0]


def test_load_public_key(tmp_path, keys):
    with pytest.raises(SealError):
        load_public_key(tmp_path)
    (tmp_path / "seal-key.pub").write_text(base64.b64encode(keys[1]).decode() + "\n", encoding="utf-8")
    assert load_public_key(tmp_path) == keys[1]


def test_cli_seal_normalizes_and_rejects(tmp_path, keys, capsys):
    private, public = keys
    (tmp_path / "seal-key.pub").write_text(base64.b64encode(public).decode(), encoding="utf-8")
    assert main(["seal", "--project", "https://github.com/Owner/Repo", "--commit", "abc1234",
                 "--account", "Alice"], root=tmp_path) == 0
    token = capsys.readouterr().out.strip()
    assert unseal(token, private) == {"project": "owner/repo", "commit": "abc1234", "account": "alice"}
    assert main(["seal", "--project", "nonsense", "--account", "alice"], root=tmp_path) == 2
    with pytest.raises(SystemExit):
        main(["seal", "--project", "owner/repo"], root=tmp_path)


def test_keygen_writes_public_key_and_refuses_overwrite(tmp_path, capsys):
    assert main(["keygen"], root=tmp_path) == 0
    private = base64.b64decode(capsys.readouterr().out.strip())
    public = load_public_key(tmp_path)
    assert unseal(seal({"project": "owner/repo"}, public), private) == {"project": "owner/repo"}
    assert main(["keygen"], root=tmp_path) == 2
    assert load_public_key(tmp_path) == public
    assert main(["keygen", "--force"], root=tmp_path) == 0


def test_sealed_value_of_another_account_is_rejected(keys):
    private, public = keys
    bob = seal({"project": "owner/hidden", "account": "bob"}, public)
    with pytest.raises(SealError):
        item_project("", bob, private, "alice")
    no_account = seal({"project": "owner/hidden"}, public)
    with pytest.raises(SealError):
        item_project("", no_account, private, "alice")


def test_wrong_length_env_key_is_rejected(monkeypatch):
    monkeypatch.setenv("KB_SEAL_KEY", base64.b64encode(b"x" * 16).decode())
    with pytest.raises(SealError):
        private_key_from_env()
