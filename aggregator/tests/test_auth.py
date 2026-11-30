import hmac

import pytest

from aggregator import auth
from aggregator.auth import TokenStore
from aggregator.tokens_cli import main


def test_add_then_verify(tmp_path):
    store = TokenStore(tmp_path / "t.json")
    token = store.add("pc")
    fresh = TokenStore(tmp_path / "t.json")
    fresh.load()
    assert fresh.verify(token) == "pc"


def test_verify_wrong_token_returns_none(tmp_path):
    store = TokenStore(tmp_path / "t.json")
    store.add("pc")
    store.load()
    assert store.verify("other") is None
    assert store.verify("") is None


def test_revoke_invalidates_only_that_client(tmp_path):
    store = TokenStore(tmp_path / "t.json")
    pc = store.add("pc")
    tablet = store.add("tablet")
    assert store.revoke("pc") is True
    assert store.verify(pc) is None
    assert store.verify(tablet) == "tablet"
    assert store.revoke("nobody") is False


def test_add_duplicate_name_raises(tmp_path):
    store = TokenStore(tmp_path / "t.json")
    store.add("pc")
    with pytest.raises(ValueError):
        store.add("pc")


def test_missing_file_refuses_to_start(tmp_path):
    with pytest.raises(RuntimeError):
        TokenStore(tmp_path / "no.json").load()


def test_empty_file_refuses_to_start(tmp_path):
    p = tmp_path / "t.json"
    p.write_text("", encoding="utf-8")
    with pytest.raises(RuntimeError):
        TokenStore(p).load()
    p.write_text('{"clients": {}}', encoding="utf-8")
    with pytest.raises(RuntimeError):
        TokenStore(p).load()


def test_corrupt_file_refuses_to_start(tmp_path):
    p = tmp_path / "t.json"
    p.write_text("{no json", encoding="utf-8")
    with pytest.raises(RuntimeError):
        TokenStore(p).load()


def test_token_not_stored_in_clear(tmp_path):
    p = tmp_path / "t.json"
    token = TokenStore(p).add("pc")
    assert token not in p.read_text(encoding="utf-8")


def test_verify_uses_constant_time_compare(tmp_path, monkeypatch):
    store = TokenStore(tmp_path / "t.json")
    token = store.add("pc")
    store.load()
    calls = []
    real = hmac.compare_digest

    def spy(a, b):
        calls.append(1)
        return real(a, b)

    monkeypatch.setattr(auth.hmac, "compare_digest", spy)
    assert store.verify(token) == "pc"
    assert calls


def test_cli_add_prints_token_once_and_list_hides_it(tmp_path, capsys):
    f = str(tmp_path / "t.json")
    assert main(["--file", f, "add", "pc"]) == 0
    token = capsys.readouterr().out.strip().splitlines()[-1]
    assert len(token) >= 32
    assert main(["--file", f, "list"]) == 0
    out = capsys.readouterr().out
    assert "pc" in out and token not in out
    assert main(["--file", f, "revoke", "pc"]) == 0
    assert main(["--file", f, "revoke", "pc"]) == 1


# ---- final review: finding 4 (revocation must take effect without restart) ----

def test_revocation_by_another_process_takes_effect_without_restart(tmp_path):
    p = tmp_path / "t.json"
    service = TokenStore(p)
    pc = service.add("pc")
    service.add("tablet")
    service.load()
    assert service.verify(pc) == "pc"
    TokenStore(p).revoke("pc")  # what the CLI does in another process
    assert service.verify(pc) is None
    assert service.has_client("pc") is False and service.has_client("tablet") is True


def test_token_added_by_cli_works_without_restart(tmp_path):
    p = tmp_path / "t.json"
    service = TokenStore(p)
    service.add("pc")
    service.load()
    new = TokenStore(p).add("yasb")
    assert service.verify(new) == "yasb"


def test_corrupt_file_after_load_keeps_last_known_good_clients(tmp_path):
    p = tmp_path / "t.json"
    service = TokenStore(p)
    pc = service.add("pc")
    service.load()
    p.write_text("{broken", encoding="utf-8")
    assert service.verify(pc) == "pc"


# ---- audit: the tokens file must never be group/world readable ----

import os  # noqa: E402
import sys  # noqa: E402


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
def test_tokens_file_is_private(tmp_path):
    p = tmp_path / "t.json"
    TokenStore(p).add("pc")
    assert os.stat(p).st_mode & 0o077 == 0
