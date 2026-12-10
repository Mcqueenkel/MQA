"""Headless host: an endless run is saved and started again after the startup auto-login; a run that
ends while MQA keeps running (Stop, or the loop gave up) is forgotten, one cut short by MQA exiting
(crash, reboot, systemctl restart) is kept."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import main  # noqa: E402


def _carry(monkeypatch, tmp_path):
    monkeypatch.setenv("UMA_CARRY_IDENTITY", "1")
    monkeypatch.setenv("UMA_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(main, "manage_career_loop", lambda *a: None)
    main.remember_autostart(main.RunCareerRequest(preset_name="fan", run_count=0, card_id=1))
    return tmp_path / "autostart_run.json"


def test_stop_forgets_the_run(monkeypatch, tmp_path):
    path = _carry(monkeypatch, tmp_path)
    monkeypatch.setattr(main, "_exiting", False)
    main._loop_then_forget(None, None, None)
    assert not path.exists()


def test_exit_keeps_the_run_and_auto_login_replays_it(monkeypatch, tmp_path):
    path = _carry(monkeypatch, tmp_path)
    monkeypatch.setattr(main, "_exiting", True)
    main._loop_then_forget(None, None, None)
    assert path.exists()

    started = []

    async def login(_req):
        return {"success": True}

    async def run_career(req):
        started.append(req)
        return {"success": True}

    monkeypatch.setattr(main, "login", login)
    monkeypatch.setattr(main, "run_career", run_career)
    main.auto_login()
    assert [(r.preset_name, r.run_count, r.card_id) for r in started] == [("fan", 0, 1)]


def test_no_cd_and_the_minutes_survive_a_restart(monkeypatch, tmp_path):
    import asyncio
    import career_bot.core.delay as d
    for k in ("GLOBAL_DELAYS_DISABLED", "CAREER_MINUTES_MIN", "CAREER_MINUTES_MAX",
              "CAREER_MINUTES_RESTORE_MIN", "CAREER_MINUTES_RESTORE_MAX"):
        monkeypatch.setattr(d, k, getattr(d, k))           # restored after the test
    monkeypatch.setenv("UMA_CARRY_IDENTITY", "1")
    monkeypatch.setenv("UMA_RUNTIME_DIR", str(tmp_path))
    asyncio.run(main.set_turn_delay_settings(main.ApiDelayRequest(min=12, max=13)))
    asyncio.run(main.set_turn_delay_settings(main.ApiDelayRequest(min=12, max=13, disabled=True)))
    main.set_turn_delay(15, 16)                             # a restart starts from the defaults
    main.load_turn_delay()
    got = main.get_turn_delay()
    assert (got["disabled"], got["min"], got["restore_min"], got["restore_max"]) == (True, 0.0, 12.0, 13.0)


def test_a_normal_windows_run_saves_nothing(monkeypatch, tmp_path):
    monkeypatch.delenv("UMA_CARRY_IDENTITY", raising=False)
    monkeypatch.setenv("UMA_RUNTIME_DIR", str(tmp_path))
    main.remember_autostart(main.RunCareerRequest(preset_name="fan", run_count=0))
    assert not (tmp_path / "autostart_run.json").exists()
