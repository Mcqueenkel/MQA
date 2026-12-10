"""Alternative career goals (master single_mode_route_race rows sharing a sort_id): the game picks one
per career and lists only its row id in chara_info.route_race_id_array. MQA ran Spring Stakes on
Matikanefukukitaru's turn 30 when her route held Mainichi Hai and the career failed (2026-12-09).

Run:
    python -m pytest tests/test_route_alternatives.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from career_bot.runner import CareerRunner  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FUKUKITARU = 105601
SPRING_STAKES, MAINICHI_HAI, YAYOI_SHO = 171, 188, 169
# turn-30 route as the server sent it in that career: 293 = Mainichi Hai
ROUTE_MAINICHI = [89, 293, 91, 92, 93, 94, 96, 990000]
ROUTE_SPRING = [89, 292, 91, 92, 93, 94, 96, 990000]


def _goal(turn, offered, route):
    planner = CareerRunner(ROOT).race_planner
    chara = {"card_id": FUKUKITARU, "turn": turn, "proper_ground_turf": 7, "proper_ground_dirt": 1,
             "proper_distance_short": 1, "proper_distance_mile": 7, "proper_distance_middle": 7,
             "proper_distance_long": 7}
    if route is not None:
        chara["route_race_id_array"] = route
    state = {"data": {"chara_info": chara, "race_condition_array": [{"program_id": p} for p in offered]}}
    return planner.goal_program(state)


def test_runs_the_alternative_the_game_picked():
    assert _goal(30, [SPRING_STAKES, MAINICHI_HAI], ROUTE_MAINICHI) == MAINICHI_HAI
    assert _goal(30, [SPRING_STAKES, MAINICHI_HAI], ROUTE_SPRING) == SPRING_STAKES


def test_an_alternative_not_picked_is_no_goal():
    assert _goal(29, [YAYOI_SHO], ROUTE_MAINICHI) == 0


def test_without_a_route_every_row_still_counts():
    assert _goal(30, [SPRING_STAKES, MAINICHI_HAI], None) == SPRING_STAKES


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("ok")
