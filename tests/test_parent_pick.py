import os, sys
from types import SimpleNamespace
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from career_bot.core import parent_pick as pp

NEEDS = ({"speed": 1.0, "power": 0.8, "stamina": 0.6, "wit": 0.4, "guts": 0.2}, {"dirt"})


def rec(tcid, card, factors=(), gp=(), **kw):
    return {"trained_chara_id": tcid, "card_id": card, "use_type": 0, "is_saved": 1,
            "factor_info_array": [{"factor_id": f} for f in factors],
            "succession_chara_array": [{"position_id": p, "factor_info_array": [{"factor_id": f} for f in fs]}
                                       for p, fs in gp], **kw}


def test_sparks_count_needed_pink_and_half_grandparents():
    r = rec(1, 100201, factors=(103, 1202, 3203), gp=((10, (103,)), (11, (103,))))
    # speed 3* (3) + dirt 2* needed (4) + mile pink not needed (0) + grandparent speed 3* at half (1.5);
    # position 11 is a great-grandparent: no sparks for the trainee
    assert pp.spark_value(r, *NEEDS) == 3 + 4 + 1.5


def test_pick_skips_ineligible_and_same_character():
    roster = [rec(1, 101002, factors=(303,)),                           # trainee's own character
              rec(2, 100201, factors=(103,)), rec(3, 100202, factors=(103,)),   # same character twice
              rec(4, 100301, factors=(103,), use_type=1, owner_viewer_id=9),     # guest copy
              rec(5, 100401, factors=(103,), is_saved=0),
              rec(6, 100501, factors=(101,))]
    best = pp.pick(101001, roster, lambda a, b: 0, needs=NEEDS)
    assert set(best[:2]) in ({2, 6}, {3, 6})


def test_known_pair_wins_ties_and_sends_its_order():
    roster = [rec(1, 100201, factors=(103,)), rec(2, 100301, factors=(103,)), rec(3, 100401, factors=(103,))]
    best = pp.pick(101001, roster, lambda a, b: 100, known=lambda a, b: (a, b) == (3, 1), needs=NEEDS)
    assert best[:2] == (3, 1) and best[2] == 100 + 5 * 6 + pp.KNOWN_POINT_BONUS
    assert pp.pick(101001, roster[:1], lambda a, b: 0, needs=NEEDS) is None


def test_main_auto_pick_sets_parents_and_drops_guest(monkeypatch):
    import main
    roster = [rec(10, 100201, factors=(103,)), rec(11, 100301, factors=(102,))]
    req = SimpleNamespace(card_id=101001, parent_id_1=1, parent_id_2=2, rental_viewer_id=5, rental_trained_chara_id=6)
    # a pair-only saved value (learned for some other trainee) must not count as known
    monkeypatch.setattr(main, "_succession_saved_values", lambda: {"1:11:10": 150})
    monkeypatch.setattr(main, "_succession_saved_key",
                        lambda pair, trainee=0: f"1:{pair[0]}:{pair[1]}" + (f":{trainee}" if trainee else ""))
    assert main.auto_pick_parents(req, roster)
    assert (req.parent_id_1, req.parent_id_2, req.rental_viewer_id, req.rental_trained_chara_id) == (10, 11, 0, 0)
    assert set(main.active_parent_rank_points) == {10, 11}
