"""Grandmasters experiment knobs (career_sim p148): the pre-Derby/Oaks Stamina floor and the goddess
outings' target turn. Both off unless the preset sets them."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from career_bot.scenarios.grandmasters import GrandmastersStrategy


class _Planner:
    program = {166: {"name": "Tokyo Yushun (Japanese Derby)"}, 1122: {"name": "Kanto Oaks"}}

    def __init__(self, goals):
        self.goals = goals

    def _goals(self, chara):
        return self.goals


def _strategy(goals, preset):
    s = GrandmastersStrategy.__new__(GrandmastersStrategy)
    s.STAMINA_PUSH = False
    s.race_planner = _Planner(goals)
    s._gm_preset = preset
    return s


STA = {"command_type": 1, "params_inc_dec_info_array": [{"target_type": 2, "value": 20}, {"target_type": 4, "value": 8}]}
SPD = {"command_type": 1, "params_inc_dec_info_array": [{"target_type": 1, "value": 20}]}
DERBY = [{"kind": "race", "turn": 34, "program_id": 166}]
KNOBS = {"grandmasters_pre_derby_stamina": 350, "grandmasters_pre_derby_weight": 0.02}


def test_pre_derby_stamina_floor():
    s = _strategy(DERBY, KNOBS)
    assert abs(s._stamina_push(STA, {"turn": 20, "stamina": 300}) - 0.4) < 1e-9   # 20 points x 0.02
    assert abs(s._stamina_push(STA, {"turn": 20, "stamina": 340}) - 0.2) < 1e-9   # only the 10 below 350
    assert s._stamina_push(STA, {"turn": 20, "stamina": 360}) == 0                  # floor reached
    assert s._stamina_push(SPD, {"turn": 20, "stamina": 200}) == 0                  # no Stamina in it
    assert s._stamina_push(STA, {"turn": 35, "stamina": 200}) == 0                  # Derby done
    assert _strategy(DERBY, {})._stamina_push(STA, {"turn": 20, "stamina": 200}) == 0              # off by default
    assert _strategy([{"kind": "race", "turn": 34, "program_id": 1122}], KNOBS)._stamina_push(
        STA, {"turn": 20, "stamina": 200}) == 0                                     # Kanto Oaks is not the Oaks


if __name__ == "__main__":
    test_pre_derby_stamina_floor()
    print("p148 knobs OK")
