"""Headless host (carried identity): a password + Guard login saves Steam's refresh token next to the
identity file, and a later login with no password uses it. A normal Windows run never saves one."""
import json
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from uma_api import client  # noqa: E402


def _fake_node(monkeypatch, out):
    seen = []

    def run(cmd, **kw):
        seen.append(kw["env"])
        return types.SimpleNamespace(stdout=json.dumps(out) + "\n", stderr="", returncode=0)

    monkeypatch.setattr(client, "check_deps", lambda: None)
    monkeypatch.setattr(client.subprocess, "run", run)
    return seen


def test_password_login_saves_the_token_and_the_next_login_uses_it(monkeypatch, tmp_path):
    monkeypatch.setenv("UMA_CARRY_IDENTITY", "1")
    monkeypatch.setenv("UMA_AUTH_CONFIG", str(tmp_path / "auth_config.json"))
    seen = _fake_node(monkeypatch, {"steam_id": "1", "session_ticket": "AB", "refresh_token": "eyJ.tok"})

    assert client.get_ticket("user", "pass", "12345") == ("1", "AB")
    assert (tmp_path / "steam_refresh_token").read_text() == "eyJ.tok"
    assert seen[0]["MQA_STEAM_REFRESH_TOKEN"] == ""                 # a typed password wins
    assert "eyJ.tok" not in json.dumps(client.LAST_TICKET_GEN_RESULT)

    client.get_ticket("", "")
    assert seen[1]["MQA_STEAM_REFRESH_TOKEN"] == "eyJ.tok"
    assert seen[1]["MQA_STEAM_PASSWORD"] == ""


def test_a_normal_windows_run_saves_nothing(monkeypatch, tmp_path):
    monkeypatch.delenv("UMA_CARRY_IDENTITY", raising=False)
    monkeypatch.setenv("UMA_AUTH_CONFIG", str(tmp_path / "auth_config.json"))
    _fake_node(monkeypatch, {"steam_id": "1", "session_ticket": "AB", "refresh_token": "eyJ.tok"})
    client.get_ticket("user", "pass")
    assert not (tmp_path / "steam_refresh_token").exists()
    assert client.saved_steam_token() == ""
