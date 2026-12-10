"""Graded-race count goals ("top 3 in 3 G3-or-better races"), master single_mode_route_race
condition_type 2. They used to be read as one race (Twin Turbo turn 57 -> "Classic Maiden Race"),
so MQA trained through the window and the career ended (live 2026-12-08, twice).

Run:
    python -m pytest tests/test_count_goals.py
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from career_bot.runner import CareerRunner  # noqa: E402
from career_bot.scenarios.ura import UraStrategy  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TWIN_TURBO = 106601     # T57: top 3 in 3 G3-or-better races after her T42 goal
OSAKA_HAI, VICTORIA_MILE, TAKAMATSUNOMIYA, RADIO_NIKKEI = 3, 5, 2, 190   # G1 2000, G1 1600, G1 1200, G3


def _turn(offered, turn=50, history=None, raced=()):
    runner = CareerRunner(ROOT)
    strategy = UraStrategy(race_planner=runner.race_planner)
    strategy._raced_turns = set(raced)
    chara = {"card_id": TWIN_TURBO, "turn": turn, "motivation": 4, "vital": 70, "scenario_id": 1,
             "proper_ground_turf": 7, "proper_ground_dirt": 2, "proper_distance_short": 1,
             "proper_distance_mile": 7, "proper_distance_middle": 7, "proper_distance_long": 3,
             "speed": 600, "stamina": 300, "power": 500, "guts": 300, "wiz": 500, "fans": 60000,
             "max_speed": 1200, "max_stamina": 1200, "max_power": 1200, "max_guts": 1200, "max_wiz": 1200}
    commands = [{"command_type": 4, "command_id": 401, "is_enable": 1}] + [
        {"command_type": 1, "command_id": c, "is_enable": 1, "failure_rate": 5,
         "params_inc_dec_info_array": [{"target_type": 1, "value": 10}], "training_partner_array": []}
        for c in (101, 105, 102, 103, 106)]
    data = {"chara_info": chara, "race_condition_array": [{"program_id": p} for p in offered],
            "home_info": {"command_info_array": commands}}
    if history is not None:
        data["race_history"] = history
    state = {"data": data}
    return strategy, runner.race_planner, state, strategy.next_decision(state, {})


def test_the_goal_file_reads_count_goals_as_counts():
    goals = json.load(open(os.path.join(ROOT, "data", "career_goals.json"), encoding="utf-8"))
    tt = [g for g in goals["1066"]["goals"] if g["turn"] == 57]
    assert tt == [{"turn": 57, "kind": "grade_count", "grade": 300, "place": 3, "count": 3, "from_turn": 42,
                   "race": "3 G3-or-better races", "require": "Top 3 in 3"}]
    oguri = [g for g in goals["1006"]["goals"] if g["turn"] == 60][0]
    assert (oguri["kind"], oguri["grade"], oguri["count"], oguri["from_turn"]) == ("grade_count", 100, 2, 48)


def test_only_finishes_in_the_window_and_grade_count():
    hist = [{"turn": 40, "program_id": RADIO_NIKKEI, "result_rank": 1},     # before the window (T42 goal)
            {"turn": 44, "program_id": RADIO_NIKKEI, "result_rank": 4},     # placed too low
            {"turn": 46, "program_id": 685, "result_rank": 1},              # Make Debut: no grade
            {"turn": 48, "program_id": OSAKA_HAI, "result_rank": 2}]        # counts
    _, planner, state, _ = _turn([], history=hist)
    goal, need = planner.count_goal(state)
    assert goal["turn"] == 57 and need == 2


def test_races_the_best_suited_qualifying_race_until_met():
    _, _, _, d = _turn([TAKAMATSUNOMIYA, VICTORIA_MILE, OSAKA_HAI])
    assert d.action == "race" and d.payload["program_id"] in (VICTORIA_MILE, OSAKA_HAI)   # not the 1200 m
    assert "Top 3 in 3" in d.reason
    done = [{"turn": t, "program_id": OSAKA_HAI, "result_rank": 1} for t in (44, 46, 48)]
    _, planner, state, d = _turn([OSAKA_HAI], history=done)                 # met: no more chasing
    assert planner.count_goal(state) == (None, 0) and "goal:" not in (d.reason or "")


def test_no_third_race_in_a_row_unless_time_is_short():
    assert "goal:" not in (_turn([OSAKA_HAI], turn=50, raced=(48, 49))[3].reason or "")
    d = _turn([OSAKA_HAI], turn=54, raced=(52, 53))[3]                      # 3 to go, 3 turns left
    assert d.action == "race" and "goal:" in d.reason


def test_after_the_deadline_turn_it_is_not_chased():
    _, planner, state, _ = _turn([OSAKA_HAI], turn=57)
    assert planner.count_goal(state) == (None, 0)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("ok")
