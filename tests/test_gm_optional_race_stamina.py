"""A scheduled 3000 m+ race is skipped on low Stamina in Grandmasters; a goal race never is."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from career_bot.core.races import RacePlanner
from career_bot.scenarios.grandmasters import GrandmastersStrategy

APT = {"proper_distance_long": 7, "proper_distance_middle": 7, "proper_distance_mile": 7, "proper_ground_turf": 7,
       "proper_running_style_senko": 7, "race_running_style": 2}
OGURI, BOURBON, TENNO_SHO_SPRING, OSAKA_HAI = 100601, 102602, 4, 3


def test_long_scheduled_race_needs_stamina():
    s = GrandmastersStrategy(race_planner=RacePlanner("."))
    veto = lambda card, turn, pid, sta: s._optional_race_veto(
        {}, {"card_id": card, "turn": turn, "stamina": sta, "motivation": 5, **APT}, {}, pid)
    assert "needs 400 Stamina" in veto(OGURI, 56, TENNO_SHO_SPRING, 284)
    assert veto(OGURI, 56, TENNO_SHO_SPRING, 400) == ""
    assert veto(OGURI, 54, OSAKA_HAI, 150) == ""                   # 2000 m: no Stamina rule
    assert veto(BOURBON, 56, TENNO_SHO_SPRING, 200) == ""          # her career goal


if __name__ == "__main__":
    test_long_scheduled_race_needs_stamina()
    print("ok")
