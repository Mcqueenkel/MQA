"""Learned value model (core/value_model.py) and its Grandmasters training hook.

Run:
    python tests/test_value_model.py
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from career_bot.core import value_model as vm
from career_bot.core.training_brain import BaseTrainingStrategy
from career_bot.scenarios.grandmasters import GrandmastersStrategy

CAPS = [1200] * 5
# Every stat still grows ~300 by the end: Speed at 900 lands near the cap, Wit at 400 is far below it.
MODEL = {"rem": {"33": {s: [300] * vm.QS for s in vm.STATS}, "49": {s: [300] * vm.QS for s in vm.STATS}}}
STATS = [900, 600, 600, 600, 400]


def _opt(cid, fail, gains, frag=0, tgt=0):
    return [cid, fail, list(gains) + [0] * (7 - len(gains)), frag, tgt]


def test_pick_swaps_only_past_the_margin_and_never_to_a_riskier_option():
    spd = _opt(101, 0, [5, 0, 0, 0, 0])                 # Speed lands past the cap: worth little
    wit = _opt(106, 0, [0, 0, 0, 0, 40])                # Wit far below the cap: worth a lot
    cid, delta = vm.pick(MODEL, 49, STATS, CAPS, [spd, wit], 101, 0)
    assert cid == 106 and delta > 0
    assert vm.pick(MODEL, 49, STATS, CAPS, [spd, wit], 101, 1e6) == (101, 0.0)
    risky = _opt(106, 30, [0, 0, 0, 0, 40])             # over max(10, base fail): never a swap target
    assert vm.pick(MODEL, 49, STATS, CAPS, [spd, risky], 101, 0) == (101, 0.0)
    assert vm.pick(MODEL, 30, STATS, CAPS, [spd, wit], 101, 0) == (101, 0.0)   # no row before turn 49


def test_target_fragment_is_priced_above_a_plain_one():
    a = vm.option_value(MODEL, 49, STATS, CAPS, [0] * 7, 0, 1, 0)
    b = vm.option_value(MODEL, 49, STATS, CAPS, [0] * 7, 0, 1, 1)
    assert b - a == vm.TGT_FRAG_VALUE


def test_finish_career_plays_once_it_has_enough_careers_and_never_raises():
    with tempfile.TemporaryDirectory() as d:
        rows = [{"t": t, "s": STATS, "c": CAPS, "base": 101, "pick": 101,
                 "o": [_opt(101, 0, [5]), _opt(106, 0, [0, 0, 0, 0, 40])]} for t in range(49, 77)]
        for i in range(vm.MIN_CAREERS):
            m = vm.finish_career(d, "5:1:x", rows, [1100, 700, 700, 700, 700 + i], CAPS, 49, 100.0, 6)
            assert m is not None and m["n"] == i + 1
            assert (vm.load(d, "5:1:x") is not None) == (m["n"] >= vm.MIN_CAREERS)   # self-check no gate
            assert not m["enabled"] or m["n"] >= vm.MIN_CAREERS
        assert vm.finish_career(None, "k", None, None, None, 49, 100.0, 6) is None


class _Picked:
    def __init__(self, best):
        self.best = best

    def __enter__(self):
        self.saved = BaseTrainingStrategy._pick_scored_training
        BaseTrainingStrategy._pick_scored_training = lambda s, *a: (7.0, self.best)

    def __exit__(self, *exc):
        BaseTrainingStrategy._pick_scored_training = self.saved


def _cmd(cid, fail, gains):
    arr = [{"target_type": t, "value": v} for t, v in zip((1, 2, 3, 4, 5), gains) if v]
    return {"command_type": 1, "command_id": cid, "failure_rate": fail, "params_inc_dec_info_array": arr}


def test_hook_swaps_logs_and_respects_the_swap_cap_and_kill_switch():
    s = GrandmastersStrategy.__new__(GrandmastersStrategy)
    s._allowed_trainings = lambda training, chara, preset, turn: training
    s._vm_model, s._vm_key = MODEL, "5:1:x"
    spd, wit = _cmd(101, 0, [5]), _cmd(106, 0, [0, 0, 0, 0, 40])
    chara = dict(zip(("speed", "stamina", "power", "guts", "wiz"), STATS), turn=49,
                 **dict(zip(vm.CAP_KEYS, CAPS)))
    with _Picked(spd):
        assert s._pick_scored_training([spd, wit], {}, chara, {}, 49) == (7.0, wit)
        assert s._vm_swaps[49]["to"] == 106 and s._vm_rows[49]["pick"] == 106
        assert "value-model: Wit over Speed" in s._command_reason(wit, chara)
        assert s._pick_scored_training([spd, wit], {}, chara, {"value_model": False}, 50)[1] is spd
        assert s._pick_scored_training([spd, wit], {}, chara, {}, 32)[1] is spd      # before the window
        s._vm_swaps.update({t: {} for t in range(60, 60 + s.VM_MAX_SWAPS)})
        assert s._pick_scored_training([spd, wit], {}, chara, {}, 51)[1] is spd      # cap reached
        assert 51 in s._vm_rows                                                       # still recorded
        os.environ["SWEEPY_AI_VALUE_MODEL"] = "0"
        try:
            s._vm_swaps.clear()
            assert s._pick_scored_training([spd, wit], {}, chara, {}, 52)[1] is spd
        finally:
            del os.environ["SWEEPY_AI_VALUE_MODEL"]


def test_before_senior_a_swap_never_trains_fewer_unbonded_partners():
    s = GrandmastersStrategy.__new__(GrandmastersStrategy)
    s._allowed_trainings = lambda training, chara, preset, turn: training
    s._vm_model, s._vm_key = MODEL, "5:1:x"
    spd = {**_cmd(101, 0, [5]), "training_partner_array": [1, 2]}
    wit = {**_cmd(106, 0, [0, 0, 0, 0, 40]), "training_partner_array": [3]}
    chara = dict(zip(("speed", "stamina", "power", "guts", "wiz"), STATS), turn=40,
                 evaluation_info_array=[{"target_id": i, "evaluation": 40} for i in (1, 2, 3)],
                 **dict(zip(vm.CAP_KEYS, CAPS)))
    with _Picked(spd):
        assert s._pick_scored_training([spd, wit], {}, chara, {}, 40)[1] is spd   # 2 bonds -> 1: kept
        assert 40 not in (s._vm_swaps or {})
        chara["evaluation_info_array"] = [{"target_id": i, "evaluation": 100} for i in (1, 2, 3)]
        assert s._pick_scored_training([spd, wit], {}, chara, {}, 41)[1] is wit   # all bonded: swaps
        chara["evaluation_info_array"] = [{"target_id": i, "evaluation": 40} for i in (1, 2, 3)]
        assert s._pick_scored_training([spd, wit], {}, chara, {}, 49)[1] is wit   # Senior: no guard


def test_a_pick_that_never_trains_leaves_no_row_or_swap():
    from career_bot.core.base import Decision
    s = GrandmastersStrategy.__new__(GrandmastersStrategy)
    s._vm_rows = {55: {"pick": 106}, 56: {"pick": 101}}
    s._vm_swaps = {55: {"to": 106}}
    s._vm_settle(Decision("command", {"command_type": 7, "command_id": 701, "current_turn": 55}, "rest"))
    s._vm_settle(Decision("command", {"command_type": 1, "command_id": 101, "current_turn": 56}, "train"))
    assert s._vm_rows == {56: {"pick": 101}} and s._vm_swaps == {}


def test_remaining_growth_excludes_the_turn_s_own_training_and_replay_uses_the_played_pick():
    row = {"t": 49, "s": STATS, "c": CAPS, "base": 101, "pick": 106,
           "o": [_opt(101, 0, [5]), _opt(106, 0, [0, 0, 0, 0, 40])]}
    final = [1000, 700, 700, 700, 600]
    rem = vm.fit_rem([{"final": final, "rows": [row]}])["49"]
    assert rem["wit"][0] == 600 - 400 - 40 and rem["speed"][0] == 100
    # a held-out model that agrees with what was played is worth exactly 0
    agree = {"rem": {"49": {s: [300] * vm.QS for s in vm.STATS}}}
    assert vm._replay(agree, {"final": final, "caps": CAPS, "rows": [row]}, 49, 0, 6) == (0.0, 1)


def test_replay_applies_the_same_bond_guard_before_senior():
    opts = [_opt(101, 0, [5]) + [2], _opt(106, 0, [0, 0, 0, 0, 40]) + [1]]
    career = {"final": [1000, 700, 700, 700, 600], "caps": CAPS,
              "rows": [{"t": 40, "s": STATS, "c": CAPS, "base": 101, "pick": 101, "o": opts}]}
    assert vm._replay(MODEL, career, 33, 0, 6) == (0.0, 0)       # the guard keeps Speed
    career["rows"][0]["t"] = 49
    assert vm._replay(MODEL, career, 33, 0, 6)[1] == 1           # Senior: the swap counts


def test_preset_keeps_the_value_model_switch():
    from career_bot.core import presets
    assert "value_model" in presets.TUNABLE_KEYS


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("ok")
