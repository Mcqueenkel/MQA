"""No-game start (python main.py --no-game): the carried identity file plus the game version from the
App Store, so a game update needs no game running. No network: the lookup is stubbed.

Run:
    python -m pytest tests/test_no_game_start.py
"""
import io
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import uma_api.client as C  # noqa: E402

IDENTITY = {"viewer_id": 111111111111, "udid": "3f2b6c19-8a4d-4e07-9c51-0b7a2d6e5f38", "auth_key": "ab" * 48,
            "auth_key_len": 48, "app_ver": "1.36.0", "res_ver": "10008810"}


def _store(body):
    return patch("urllib.request.urlopen", lambda url, timeout=5: io.BytesIO(json.dumps(body).encode()))


def test_store_version_is_read_only_from_the_games_listing():
    ok = {"resultCount": 1, "results": [{"bundleId": "com.cygames.umamusume", "version": "1.37.0"}]}
    with _store(ok):
        assert C.store_app_version() == "1.37.0"
    with _store({"resultCount": 1, "results": [{"bundleId": "com.other.app", "version": "9.0"}]}):
        assert C.store_app_version() == ""
    with _store({"resultCount": 1, "results": [{"bundleId": "com.cygames.umamusume", "version": "1.37 beta"}]}):
        assert C.store_app_version() == ""
    with patch("urllib.request.urlopen", side_effect=OSError("offline")):
        assert C.store_app_version() == ""


def test_version_only_moves_forward():
    assert C.newer_app_version("1.36.0", "1.37.0") == "1.37.0"
    assert C.newer_app_version("1.36.0", "1.36.0") == "1.36.0"
    assert C.newer_app_version("1.36.10", "1.36.9") == "1.36.10"   # numeric, not text order
    assert C.newer_app_version("1.36.0", "") == "1.36.0"


def test_no_game_start_takes_the_store_version():
    import main
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "auth_config.json"
        path.write_text(json.dumps(IDENTITY), encoding="utf-8")
        with patch.dict(os.environ, {"UMA_CARRY_IDENTITY": "1", "UMA_AUTH_CONFIG": str(path)}), \
                patch.object(C, "store_app_version", lambda timeout=5: "1.37.0"), \
                patch.object(main, "refresh_auth_before_serving", lambda: 1 / 0), \
                patch.object(main, "pending_game_auth_config", {}):
            assert main.startup_auth_ready() is True
            assert main.pending_game_auth_config["app_ver"] == "1.37.0"


def test_no_game_flag_turns_on_the_carried_identity():
    src = (Path(__file__).resolve().parent.parent / "main.py").read_text(encoding="utf-8")
    assert '"--no-game" in sys.argv[1:]' in src and 'os.environ["UMA_CARRY_IDENTITY"] = "1"' in src
