"""Career-log fields the UmaPS career simulator calibrates against: the board's bonus gains, the
applied training result, per-event payouts, skill purchases, the final skill list, compact JSON."""
import json
import os
import sys
import tempfile
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from career_bot.core import report as rp
from career_bot.runner import CareerRunner


def _runner():
    r = CareerRunner.__new__(CareerRunner)
    r.lock = threading.Lock()
    r.report = {"turns": []}
    r.status = {"skills_bought": 0, "scenario_id": 5, "turn": 0}
    return r


def _turn(r, n):
    return next(t for t in r.report["turns"] if t["turn"] == n)


def test_board_bonus_gains_and_training_result():
    r = _runner()
    data = {"home_info": {"command_info_array": [{"command_type": 1, "command_id": 101, "params_inc_dec_info_array": [
                {"target_type": 1, "value": 20}, {"target_type": 30, "value": 5}]}]},
            "venus_data_set": {"command_info_array": [{"command_id": 101, "params_inc_dec_info_array": [
                {"target_type": 1, "value": 4}]}]}}
    row = r._debug_command_board(data)[0]
    assert row["gains"] == {"speed": 20, "skill_point": 5} and row["bonus_gains"] == {"speed": 4}

    chara = {"vital": 50, "speed": 100, "skill_point": 10}
    before = {"data": {"chara_info": chara}}
    ok = {"data": {"chara_info": {**chara, "speed": 124, "skill_point": 15, "vital": 30},
                   "command_result": {"result_state": 2}}}
    r._debug_training_result(before, ok, {"current_turn": 7, "command_id": 101})
    tr = _turn(r, 7)["training_result"]
    assert tr == {"command_id": 101, "expected": {}, "result_state": 2, "failed": False,
                  "gains_applied": {"speed": 24, "skill_point": 5, "energy": -20}}
    r._debug_training_result({"data": {**data, "chara_info": chara}}, ok, {"current_turn": 9, "command_id": 101})
    assert _turn(r, 9)["training_result"]["expected"] == {"gains": {"speed": 20, "skill_point": 5}, "bonus_gains": {"speed": 4}}
    r._debug_training_result(before, {"data": {"chara_info": chara, "command_result": {"result_state": 1}}},
                             {"current_turn": 8, "command_id": 101})
    assert _turn(r, 8)["training_result"]["failed"] is True


def test_event_payout_row():
    r = _runner()
    b = {"chara_info": {"turn": 20, "speed": 100, "vital": 60, "skill_point": 50,
                        "skill_tips_array": [{"group_id": 1, "rarity": 1, "level": 1}],
                        "evaluation_info_array": [{"target_id": 6, "evaluation": 40}],
                        "chara_effect_id_array": [5], "skill_array": [{"skill_id": 100}]},
         "unchecked_event_array": [{"event_id": 21073, "story_id": 830137002, "chara_id": 0,
                                    "event_contents_info": {"support_card_id": 30137, "choice_array": [{}, {}]}}]}
    a = {"turn": 20, "speed": 110, "vital": 50, "skill_point": 50,
         "skill_tips_array": [{"group_id": 1, "rarity": 1, "level": 3}, {"group_id": 2, "rarity": 2, "level": 1}],
         "evaluation_info_array": [{"target_id": 6, "evaluation": 47}],
         "chara_effect_id_array": [102], "skill_array": [{"skill_id": 100}, {"skill_id": 200}]}
    r._log_event_payout(b, 21073, 1, 20, {"data": {"chara_info": a}})
    ev = _turn(r, 20)["events"][0]
    assert ev["support_card_id"] == 30137 and ev["story_id"] == 830137002 and ev["n_choices"] == 2
    assert ev["delta"] == {"speed": 10, "vital": -10}
    assert ev["hints"] == [[1, 1, 2], [2, 2, 1]] and ev["bond"] == {6: 7}
    assert ev["effects_added"] == [102] and ev["effects_removed"] == [5] and ev["skills_added"] == [200]
    r._log_event_payout(None, 1, 1, 20, {})  # never raises, logs nothing
    assert len(_turn(r, 20)["events"]) == 1


def test_skill_purchases_and_final_skills():
    r = _runner()
    r._debug = lambda *a, **k: None
    r.skill_buyer = type("B", (), {"attempt_events": [
        {"turn": 40, "sp_before": 300, "sp_after": 140, "result": {"result": "bisected"},
         "attempt": [{"skill_id": 1, "cost": 999}]},
        {"turn": 40, "sp_before": 300, "sp_after": 140, "result": {"result": "ok"},
         "attempt": [{"skill_id": 200501, "cost": 160, "hint_level": 2, "bundled_skill_ids": []}]},
        {"turn": 40, "result": {"result": "failed"}, "attempt": [{"skill_id": 9}]}]})()
    r._log_skill_events({}, "turn_start")
    assert r.report["skill_purchases"] == [{"turn": 40, "skill_id": 200501, "bundled_skill_ids": [],
                                            "cost_sp": 160, "hint_level": 2, "phase": "turn_start",
                                            "sp_before": 300, "sp_after": 140}]
    CareerRunner._capture_sparks(r, {"data": {"single_mode_finish_common": {
        "trained_chara_id": 7, "chara_info": {"skill_point": 14},
        "trained_chara": [{"trained_chara_id": 7, "rank": 19, "rank_score": 19891,
                           "skill_array": [{"skill_id": 100671, "level": 4}]}]}}})
    assert r._final_skill_point == 14 and r._notify_rank_score == 19891
    assert r._final_skills == {"from": "finish", "skill_array": [{"skill_id": 100671, "level": 4}]}


def test_report_is_compact_json():
    with tempfile.TemporaryDirectory() as d:
        report = rp.new_report()
        report.setdefault("turns", []).append({"turn": 1, "stats": {"speed": 1}})
        rp.write_report(report, d)
        logs = [f for f in os.listdir(d) if f.startswith("career_log_")]
        text = open(os.path.join(d, logs[0]), encoding="utf-8").read()
        assert "\n" not in text and json.loads(text)["turns"][0]["stats"] == {"speed": 1}


if __name__ == "__main__":
    test_board_bonus_gains_and_training_result()
    test_event_payout_row()
    test_skill_purchases_and_final_skills()
    test_report_is_compact_json()
    print("career logging OK")
