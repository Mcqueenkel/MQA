"""Skill buying, tier-driven. TWO distinct jobs:

  TIER 0 (learn_skill_tier0)  -- MUST-BUY, bought DURING the run, checked every turn, taken as soon
                                 as SP allows so the skill is active for the races still to come.
  TIER 1+ (learn_skill_list)  -- a PRIORITY ORDER for the career-end dump only; never bought mid-run.

The end dump then spends leftover SP on other buyable skills (skill_dump_leftover, default on -- set
false to buy ONLY the listed/tier skills).

Run:
    python tests/test_skill_buy.py
    python -m pytest tests/test_skill_buy.py
"""
import os
import pytest
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from career_bot.core.skills import SkillBuyer  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _sb():
    return SkillBuyer(ROOT)   # real base_dir so _load() succeeds; buy paths are mocked below


def _state(sp=1000, turn=10):
    return {"data": {"chara_info": {"skill_point": sp, "turn": turn, "skill_array": [], "skill_tips_array": []}}}


# ---- during the run: TIER 0 ONLY, every turn ---------------------------------------------------

TIER0_AND_TIER1 = {"learn_skill_tier0": ["Zero"], "learn_skill_list": [["One"]]}


def _tiered_cand():
    """Mimic what the real _candidates does: only names reachable from _priority_rows(preset)
    survive, so emptying learn_skill_list leaves TIER 0 alone. That is exactly the mechanism
    _buy_tier0_now relies on, so the mock has to honour it or the test proves nothing."""
    t0 = {"skill_id": 1, "name": "Zero", "cost": 300, "priority": 0}
    t1 = {"skill_id": 2, "name": "One", "cost": 300, "priority": 1}

    def cand(chara, preset):
        out = []
        if preset.get("learn_skill_tier0"):
            out.append(dict(t0))
        if any(row for row in (preset.get("learn_skill_list") or [])):
            out.append(dict(t1))
        return out
    return cand


def test_tier0_bought_on_any_turn_not_a_cadence():
    """The whole point: a tier-0 skill is taken the moment SP covers it, so it is ACTIVE for the
    races still to come -- not parked until turn 24/48/72 or the finish dump."""
    for turn in (1, 7, 23, 30, 55, 71):                    # deliberately not multiples of 24
        sb = _sb()
        sb._candidates = _tiered_cand()
        captured = {}
        sb._buy_batch = lambda client, state, selected, t, **_kw: (captured.update(sel=selected) or (state, len(selected)))
        _, bought = sb.buy(None, _state(sp=1000, turn=turn), TIER0_AND_TIER1, force=False)
        assert bought == 1, (turn, bought)
        assert [c["skill_id"] for c in captured["sel"]] == [1], turn   # tier 0 only, never tier 1


def test_tier1_is_never_bought_during_the_run():
    """learn_skill_list is an end-of-career PRIORITY ORDER, not an in-run shopping list."""
    sb = _sb()
    sb._candidates = _tiered_cand()
    sb._buy_batch = lambda client, state, selected, turn, **_kw: (state, len(selected))
    # Plenty of SP for both, but only tier 0 may be taken mid-run.
    _, bought = sb.buy(None, _state(sp=100000, turn=40), TIER0_AND_TIER1, force=False)
    assert bought == 1
    assert [c["skill_id"] for c in sb.last_selected] == [1]


def test_no_tier0_means_no_in_run_buying():
    sb = _sb()
    sb._candidates = _tiered_cand()
    _, bought = sb.buy(None, _state(sp=100000, turn=40), {"learn_skill_list": [["One"]]}, force=False)
    assert bought == 0 and sb.last_result.get("skip") == "no_tier0"


def test_tier0_waits_for_sp_rather_than_part_buying_beyond_it():
    sb = _sb()
    sb._candidates = lambda chara, preset: [
        {"skill_id": 1, "name": "Zero", "cost": 300, "priority": 0},
        {"skill_id": 2, "name": "Zed", "cost": 300, "priority": 0}]
    captured = {}
    sb._buy_batch = lambda client, state, selected, t, **_kw: (captured.update(sel=selected) or (state, len(selected)))
    _, bought = sb.buy(None, _state(sp=350, turn=9), {"learn_skill_tier0": ["Zero", "Zed"]}, force=False)
    assert bought == 1 and [c["skill_id"] for c in captured["sel"]] == [1]   # 2nd waits for SP


def test_a_refused_tier0_skill_is_not_retried_every_turn():
    """REGRESSION (live 2026-07-29): tier-0 buying every turn re-attempted a skill the server keeps
    answering 205 to, because failed_this_turn is wiped by _set_turn on each new turn AND by
    reset_scoped_failures on the post-error reload. That is one doomed gain_skills per turn, which
    tripped the circuit breaker ("6 server errors within 90s") and auto-backed-off mid-career."""
    sb = _sb()
    sb._candidates = lambda chara, preset: [{"skill_id": 1, "name": "Zero", "cost": 100, "priority": 0}]
    calls = []

    def refuse(client, state, selected, turn, retry_205=3):
        calls.append(turn)
        return state, 0                                    # server says no, every time
    sb._buy_batch = refuse

    preset = {"learn_skill_tier0": ["Zero"]}
    for turn in range(1, 40):
        sb.reset_scoped_failures()                         # the reload the runner does after a failure
        sb.buy(None, _state(sp=1000, turn=turn), preset, force=False)
    assert len(calls) == 1, f"retried the refused skill {len(calls)}x (must latch after the first)"
    assert sb.last_result.get("skip") == "tier0_none_available"
    assert sb.failed_this_career == {1}                    # latch survived all 39 reloads


def test_mid_run_buy_does_not_replay_a_205():
    """A mid-run 205 means 'not sellable right now' -- replaying it 3x just burns circuit-breaker
    budget. The career-end dump keeps its retries (that 205 is usually a stale SID)."""
    sb = _sb()
    sb._candidates = lambda chara, preset: [{"skill_id": 1, "name": "Zero", "cost": 100, "priority": 0}]
    seen = {}
    sb._buy_batch = lambda client, state, selected, turn, retry_205=3: (seen.update(r=retry_205), (state, 1))[1]
    sb.buy(None, _state(sp=1000, turn=9), {"learn_skill_tier0": ["Zero"]}, force=False)
    assert seen["r"] == 0, seen


def test_tier0_listed_but_none_available_buys_nothing():
    sb = _sb()
    sb._candidates = lambda chara, preset: []              # all already owned / unhinted
    _, bought = sb.buy(None, _state(turn=24), {"learn_skill_tier0": ["Zero"]}, force=False)
    assert bought == 0 and sb.last_result.get("skip") == "tier0_none_available"


# ---- career-end dump: listed/tier first, then spend leftover SP ---------------------------------

def _listed_plus_extra_cand():
    listed = [{"skill_id": 1, "name": "A", "cost": 100, "priority": 0}]
    extra = [{"skill_id": 9, "name": "Leftover", "cost": 100, "priority": 999}]

    def cand(chara, preset):
        return [dict(c) for c in listed] if preset.get("learn_skill_only_user_provided") \
            else [dict(c) for c in (listed + extra)]
    return cand


def test_end_dump_spends_leftover_by_default():
    sb = _sb()
    sb._candidates = _listed_plus_extra_cand()
    sb._buy_batch = lambda client, state, selected, turn, **_kw: (state, len(selected))
    sb.buy(None, _state(sp=99999, turn=78), {}, force=True)
    ids = [c["skill_id"] for c in sb.last_candidates]
    assert ids[0] == 1 and 9 in ids                       # listed first, leftover appended


def test_end_dump_only_listed_when_opted_out():
    sb = _sb()
    sb._candidates = _listed_plus_extra_cand()
    sb._buy_batch = lambda client, state, selected, turn, **_kw: (state, len(selected))
    sb.buy(None, _state(sp=99999, turn=78), {"skill_dump_leftover": False}, force=True)
    assert [c["skill_id"] for c in sb.last_candidates] == [1]   # only the listed/tier skill


def test_end_dump_empty_list_still_spends_leftover():
    sb = _sb()
    extra = [{"skill_id": 9, "name": "Leftover", "cost": 100, "priority": 999}]
    sb._candidates = lambda chara, preset: (
        [] if preset.get("learn_skill_only_user_provided") else [dict(c) for c in extra])
    sb._buy_batch = lambda client, state, selected, turn, **_kw: (state, len(selected))
    _, bought = sb.buy(None, _state(sp=1000, turn=78), {}, force=True)
    assert bought == 1 and [c["skill_id"] for c in sb.last_candidates] == [9]


# ---- after the listed skills: the most grade for the SP left (2026-12-02; golds-first before) ----

TOP_RUNNER, LEADERS_PRIDE = 201271, 201272        # real Front Runner gold and its white


def _gold_order_sb(extra):
    sb = _sb()
    listed = [{"skill_id": 1, "name": "Listed", "cost": 100, "priority": 0}]
    sb._candidates = lambda chara, preset: [dict(c) for c in listed] if preset.get(
        "learn_skill_only_user_provided") else [dict(c) for c in listed + extra]
    sb._buy_batch = lambda client, state, selected, turn, **_kw: (state, len(selected))
    return sb


def test_leftover_sp_buys_the_most_grade_not_golds_first():
    # 2026-12-02: golds-first replaced by a group knapsack. With 330 SP after the listed skill, three
    # 108-SP whites (217 grade each) beat one 323-SP gold (508): 651 grade against 508.
    whites = [{"skill_id": 10 + i, "group_id": 10 + i, "name": f"W{i}", "cost": 108, "priority": 999,
               "grade_value": 217} for i in range(3)]
    gold = {"skill_id": TOP_RUNNER, "group_id": 20127, "name": "Top Runner", "cost": 323,
            "priority": 999, "grade_value": 508}
    sb = _gold_order_sb([gold] + whites)
    sb.buy(None, _state(sp=100 + 330, turn=78), {}, force=True)
    assert sorted(c["skill_id"] for c in sb.last_selected) == [1, 10, 11, 12]


def test_a_gold_is_still_bought_when_it_is_the_better_buy():
    gold = {"skill_id": TOP_RUNNER, "group_id": 20127, "name": "Top Runner", "cost": 300,
            "priority": 999, "grade_value": 600}
    white = {"skill_id": 8, "group_id": 8, "name": "White", "cost": 250, "priority": 999, "grade_value": 300}
    sb = _gold_order_sb([white, gold])
    sb.buy(None, _state(sp=100 + 300, turn=78), {}, force=True)
    assert [c["skill_id"] for c in sb.last_selected] == [1, TOP_RUNNER]


def test_one_option_per_skill_group():
    # A gold carries its white; both are offered in group 20127, only one can count.
    gold = {"skill_id": TOP_RUNNER, "group_id": 20127, "name": "Top Runner", "cost": 342,
            "priority": 999, "grade_value": 508, "bundled_skill_ids": [LEADERS_PRIDE]}
    white = {"skill_id": LEADERS_PRIDE, "group_id": 20127, "name": "Leader's Pride", "cost": 180,
             "priority": 999, "grade_value": 217}
    sb = _gold_order_sb([white, gold])
    chosen = sb._best_for_sp([white, gold], set(), set(), 400)
    assert [c["skill_id"] for c in chosen] == [TOP_RUNNER]


def test_a_gold_whose_white_is_already_in_the_batch_costs_only_the_gold():
    # Top Runner's estimate bundles Leader's Pride; buying the listed Leader's Pride first must not
    # charge it a second time (342 -> 162), and the white is not sent twice.
    sb = _sb()
    white = sb._estimate_cost({"skill_id": LEADERS_PRIDE, "hint_level": 0})
    listed = [{"skill_id": LEADERS_PRIDE, "name": "Leader's Pride", "cost": white, "priority": 0}]
    gold = {"skill_id": TOP_RUNNER, "name": "Top Runner", "cost": 162 + white, "priority": 999,
            "bundled_skill_ids": [LEADERS_PRIDE]}
    sb._candidates = lambda chara, preset: [dict(c) for c in listed] + ([] if preset.get(
        "learn_skill_only_user_provided") else [dict(gold)])
    sb._buy_batch = lambda client, state, selected, turn, **_kw: (state, len(selected))
    sb.buy(None, _state(sp=white + 162, turn=78), {}, force=True)
    got = {c["skill_id"]: c for c in sb.last_selected}
    assert set(got) == {LEADERS_PRIDE, TOP_RUNNER}, got
    assert got[TOP_RUNNER]["cost"] == 162 and got[TOP_RUNNER]["bundled_skill_ids"] == []


def test_a_white_already_bundled_with_a_gold_is_not_bought_again():
    sb = _gold_order_sb([
        {"skill_id": 200331, "name": "Professor of Curvature", "cost": 342, "priority": 999,
         "bundled_skill_ids": [200332]},
        {"skill_id": 200332, "name": "Corner Adept ○", "cost": 162, "priority": 500}])
    sb.buy(None, _state(sp=99999, turn=78), {}, force=True)
    assert [c["skill_id"] for c in sb.last_selected] == [1, 200331]


# ---- TIER 0 still outranks every numbered tier in the end-of-career ordering -------------------

def test_tier0_ranks_above_listed_tiers():
    sb = _sb()
    preset = {"learn_skill_tier0": ["Zero"], "learn_skill_list": [["One"], ["Two"]]}
    pri = sb._priority(sb._priority_rows(preset))
    assert pri["zero"] == 0 and pri["one"] == 1 and pri["two"] == 2


def test_end_dump_still_buys_both_tiers_tier0_first():
    sb = _sb()
    sb._candidates = _tiered_cand()
    sb._buy_batch = lambda client, state, selected, turn, **_kw: (state, len(selected))
    _, bought = sb.buy(None, _state(sp=100000, turn=78), TIER0_AND_TIER1, force=True)
    assert bought == 2                                     # tier 1 finally lands here...
    assert [c["skill_id"] for c in sb.last_selected] == [1, 2]   # ...behind tier 0


# --- a skill bought this career is NEVER re-sent -------------------------------------------------

def test_bought_skills_are_not_re_sent_in_a_later_pass():
    """REGRESSION (live career_log_20260730_232514, t78): the end dump bought 14 skills (rc=1), then
    _spend_remaining_sp ran another pass and re-sent THE SAME 14 -- the server 205s them because they
    are already owned. _owns_equal_or_better cannot catch this: gain_skills returns no refreshed
    skill_array, so the just-bought skills still read as unowned."""
    sb = _sb()
    tips = [{"group_id": 2001, "rarity": 1, "level": 1}]
    chara = {"skill_point": 9999, "turn": 78, "skill_array": [], "skill_tips_array": tips}
    state = {"data": {"chara_info": chara}}
    cands = [{"skill_id": 200101, "name": "A", "cost": 100, "priority": 0},
             {"skill_id": 200201, "name": "B", "cost": 100, "priority": 0}]
    sb._candidates = lambda c, preset: [dict(x) for x in cands]   # server state never refreshes
    sb.group_to_skill_ids = {2001: [200101, 200201]}
    chara["skill_tips_array"] = [{"group_id": 2001, "rarity": 1, "level": 1}]
    sent = []
    sb._merge_state = lambda st, res: st

    def fake_gain(payload, turn, retry_205=3):
        sent.append([p["skill_id"] for p in payload])
        return {"data": {}}
    client = type("C", (), {"gain_skills": staticmethod(fake_gain)})()

    # Make both candidates pass preflight: they must be in the tips-derived valid set.
    sb.buy(client, state, {}, force=True)
    first = list(sent)
    sb.buy(client, state, {}, force=True)          # the _spend_remaining_sp second pass
    assert len(first) == 1 and first[0], first
    assert len(sent) == 1, f"re-sent an already-bought batch: {sent}"
    assert sb.last_result.get("skip") == "preflight_failed", sb.last_result
    for sid in first[0]:
        assert sid in sb.bought_this_career


def test_bought_latch_survives_a_recovery_reload():
    sb = _sb()
    sb.bought_this_career.add(200101)
    sb.reset_scoped_failures()          # the post-error reload
    assert 200101 in sb.bought_this_career, "reload must not un-latch a landed purchase"


# ---- a listed skill for another running style never fires: treat it as unlisted (2026-10-27) ---

def test_a_listed_skill_for_another_running_style_is_treated_as_unlisted():
    # A Front Runner preset on a Pace Chaser bought 3-5 Front Runner skills per career that never activate.
    sb = _sb()
    fr = 201252                                           # Front Runner Corners ○, tagged Front Runner
    tip = {"group_id": sb.skill_to_group_id.get(fr, fr // 10), "rarity": 1, "level": 0}
    chara = {"skill_array": [], "skill_tips_array": [tip]}
    preset = {"learn_skill_list": [["Front Runner Corners ○"]]}
    as_front = sb._candidates(chara, {**preset, "running_style": 1})
    as_pace = sb._candidates(chara, {**preset, "running_style": 2})
    assert [(c["skill_id"], c["priority"]) for c in as_front] == [(fr, 0)]
    assert [(c["skill_id"], c["priority"], c["fits"]) for c in as_pace] == [(fr, 999, False)]


# ---- Mejiro Ramonu: +Training Effectiveness per owned speed skill, up to 5 ------------------------

RAMONU = {"support_card_id": 30134}


@pytest.fixture
def ramonu_on(monkeypatch):
    import career_bot.core.skills as skills
    monkeypatch.setattr(skills, "RAMONU_SPEED_SKILLS", True)   # off by default since 2026-12-10


def test_ramonu_speed_buying_is_off_by_default():
    sb, sent = _speed_sb()
    _, bought = sb.buy(None, _deck_state([RAMONU]), {}, force=False)
    assert sb.speed_skill_need(_deck_state([RAMONU])) == (0, 0) and sent == []


def _speed_sb(n=7):
    """A buyer whose skills 1..n are speed skills (own groups), cost 100 + 10 * id; 99 is not."""
    sb = _sb()
    sb.speed_skill_ids = set(range(1, n + 1))
    sb.skill_to_group_id = {i: 1000 + i for i in range(1, 100)}
    pool = [{"skill_id": i, "group_id": 1000 + i, "cost": 100 + 10 * i, "fits": True}
            for i in [*range(n, 0, -1), 99]]
    sb._candidates = lambda chara, preset: [dict(c) for c in pool]
    sent = []
    sb._buy_batch = lambda client, state, sel, t, **_kw: (sent.append([c["skill_id"] for c in sel]) or (state, len(sel)))
    return sb, sent


def _deck_state(cards, owned=(), sp=1000, turn=30):
    st = _state(sp=sp, turn=turn)
    st["data"]["chara_info"].update(support_card_array=list(cards),
                                    skill_array=[{"skill_id": s} for s in owned])
    return st


def test_ramonu_deck_buys_the_cheapest_speed_skills_until_five(ramonu_on):
    sb, sent = _speed_sb()
    _, bought = sb.buy(None, _deck_state([RAMONU, {"support_card_id": 30028}], owned=[3]), {}, force=False)
    assert bought == 4 and sent == [[1, 2, 4, 5]]          # owns 1 of 5: the 4 cheapest others, never 99
    assert sb.speed_skill_need(_deck_state([RAMONU], owned=[3]))[1] == 0   # bought ones count as owned


def test_ramonu_buy_waits_for_sp_and_stops_at_five(ramonu_on):
    sb, sent = _speed_sb()
    _, bought = sb.buy(None, _deck_state([RAMONU], sp=250), {}, force=False)
    assert sent == [[1, 2]] and bought == 2                # 110 + 120 fit in 250, 130 does not
    sb2, sent2 = _speed_sb()
    _, bought = sb2.buy(None, _deck_state([RAMONU], owned=[1, 2, 3, 4, 5]), {}, force=False)
    assert bought == 0 and sent2 == []


def test_no_ramonu_no_speed_buying():
    sb, sent = _speed_sb()
    _, bought = sb.buy(None, _deck_state([{"support_card_id": 30028}]), {}, force=False)
    assert bought == 0 and sent == []


def test_speed_skills_are_marked_from_master_data():
    from career_bot.core.master_data import _raises_speed
    assert _raises_speed({"icon_id": 20011, "ability_type_1_1": 27, "float_ability_value_1_1": 1500})
    assert not _raises_speed({"icon_id": 20011, "ability_type_1_1": 22, "float_ability_value_1_1": 1500})
    assert not _raises_speed({"icon_id": 30011, "ability_type_1_2": 27, "float_ability_value_1_2": 1500})
    assert not _raises_speed({"icon_id": 20011, "ability_type_1_1": 27, "float_ability_value_1_1": -500})



def _hint_brain(owned=()):
    """A training brain whose speed buyer knows skills 1-5 as speed skills; Ramonu (slot 3) hints
    skills 1,2,3,9 (3/4 speed), Fine Motion (slot 4) hints only non-speed skill 9."""
    from career_bot.core.training_brain import BaseTrainingStrategy
    sb, _ = _speed_sb(5)
    sb.data_store = type("DS", (), {"support_list": lambda self: {
        "30134": {"hint_skills": [1, 2, 3, 9]}, "30010": {"hint_skills": [9]}}})()
    brain = BaseTrainingStrategy.__new__(BaseTrainingStrategy)
    brain._speed_buyer = sb
    chara = {"support_card_array": [{"position": 3, "support_card_id": 30134},
                                    {"position": 4, "support_card_id": 30010}],
             "skill_array": [{"skill_id": s} for s in owned]}
    return brain, chara


def test_speed_hints_score_extra_through_turn_42_while_short_of_five(ramonu_on):
    brain, chara = _hint_brain()
    v = brain.SPEED_HINT_VALUE
    assert abs(brain._speed_hint_bonus({3}, chara, 10) - v * 0.75) < 1e-9
    assert brain._speed_hint_bonus({4}, chara, 10) == 0.0          # Fine Motion teaches no speed skill
    assert abs(brain._speed_hint_bonus({3, 4}, chara, 42) - v * 0.75) < 1e-9
    assert brain._speed_hint_bonus({3}, chara, 43) == 0.0          # after turn 42: normal hint value only
    full, chara5 = _hint_brain(owned=[1, 2, 3, 4, 5])
    assert full._speed_hint_bonus({3}, chara5, 10) == 0.0          # 5 owned: nothing left to chase



def _evo_sb():
    """Condition 77 belongs to gold 500's evolution; 600 is some other gold, 7 a white."""
    sb = _sb()
    sb.evolved_by_condition = {77: 500, 88: 999}
    sb.speed_skill_ids = set()
    pool = [{"skill_id": 7, "group_id": 7, "cost": 90, "priority": 999, "fits": True},
            {"skill_id": 600, "group_id": 6, "cost": 150, "priority": 999, "fits": True},
            {"skill_id": 500, "group_id": 5, "cost": 170, "priority": 999, "fits": False}]
    sb._candidates = lambda chara, preset: [dict(c) for c in pool] if not preset.get("learn_skill_only_user_provided") else []
    sent = []
    sb._buy_batch = lambda client, state, sel, t, **_kw: (sent.append([c["skill_id"] for c in sel]) or (state, len(sel)))
    return sb, sent


def _evo_state(sp=1000, conds=(77,)):
    st = _state(sp=sp, turn=20)
    st["data"]["chara_info"]["skill_upgrade_info_array"] = [{"condition_id": c} for c in conds]
    return st


def test_the_trainees_evolvable_gold_is_bought_mid_run_even_off_style():
    sb, sent = _evo_sb()
    _, bought = sb.buy(None, _evo_state(), {}, force=False)
    assert bought == 1 and sent == [[500]]           # only the gold that evolves, style mismatch or not
    sb2, sent2 = _evo_sb()
    assert sb2.buy(None, _evo_state(sp=100), {}, force=False)[1] == 0 and sent2 == []   # waits for SP
    sb3, sent3 = _evo_sb()
    assert sb3.buy(None, _evo_state(conds=()), {}, force=False)[1] == 0 and sent3 == []  # none reported


def test_the_end_dump_buys_the_evolvable_gold_first():
    sb, sent = _evo_sb()
    sb.buy(None, _evo_state(sp=200), {"skill_dump_leftover": False}, force=True)
    assert sent == [[500]]


def test_no_awakening_golds_switch_skips_the_trainees_own_golds(monkeypatch):
    import career_bot.core.skills as skills
    sb, sent = _evo_sb()
    sb.evolved_awakening = {500: {100602: 3}}
    st = _evo_state()
    st["data"]["chara_info"]["card_id"] = 100602
    monkeypatch.setattr(skills, "NO_AWAKENING_GOLDS", True)
    assert sb._banned_golds(st["data"]["chara_info"]) == {500}
    assert sb.buy(None, st, {}, force=False)[1] == 0 and sent == []
    monkeypatch.setattr(skills, "NO_AWAKENING_GOLDS", False)
    assert sb.buy(None, st, {}, force=False)[1] == 1 and sent == [[500]]


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("PASS ", name)
    print("skill buy OK")


def test_an_unhinted_awakening_gold_that_evolves_is_offered_at_full_price(monkeypatch):
    """Taiki's Changing Gears (201051) is her awakening-3 gold and the base of an evolution, but no
    hint ever lists it, so it never reached the menu. It is offered at full price, white bundled."""
    import career_bot.core.skills as skills
    monkeypatch.setattr(skills, "NO_AWAKENING_GOLDS", False)   # off by default since 2026-12-10
    sb = _sb()
    sb.evolved_by_condition = {77: 201051}
    sb.evolved_awakening = {201051: {101001: 3}}
    sb.speed_skill_ids = set()
    sb._candidates = lambda chara, preset: []
    sent = []
    sb._buy_batch = lambda client, state, sel, t, **_kw: (sent.append(sel) or (state, len(sel)))
    st = _evo_state()
    ci = st["data"]["chara_info"]
    ci.update(card_id=101001, talent_level=5)
    _, bought = sb.buy(None, st, {}, force=False)
    assert bought == 1 and [c["skill_id"] for c in sent[0]] == [201051] and sent[0][0]["awakening"]
    assert sent[0][0]["cost"] >= sb.skill_costs[201051]
    ci["talent_level"] = 2                                   # awakening 3 not reached: nothing
    sent.clear()
    assert SkillBuyer_buy(sb, st) == 0 and sent == []
    ci.update(talent_level=5, card_id=100101)                # another trainee's gold: nothing
    assert SkillBuyer_buy(sb, st) == 0 and sent == []


def SkillBuyer_buy(sb, st):
    sb.failed_this_career.clear()
    return sb.buy(None, st, {}, force=False)[1]


def test_buy_batch_lets_an_awakening_gold_past_the_hint_check(monkeypatch):
    import career_bot.core.skills as sk
    monkeypatch.setattr(sk, "server_sleep", lambda *a, **k: None)
    sb = _sb()
    sent = []
    client = type("C", (), {"gain_skills": lambda self, payload, turn, retry_205=0: sent.append(payload) or {}})()
    st = _state(sp=1000, turn=20)
    hinted = {"skill_id": 201051, "cost": 160}
    assert sb._buy_batch(client, st, [dict(hinted)], 20)[1] == 0 and sent == []     # no hint, no flag
    assert sb._buy_batch(client, st, [dict(hinted, awakening=True, bundled_skill_ids=[201052])], 20)[1] == 1
    assert sent == [[{"skill_id": 201051, "level": 1}, {"skill_id": 201052, "level": 1}]]


def test_awakening_gold_respects_blacklist_hints_and_latches_a_refusal(monkeypatch):
    import career_bot.core.skills as sk
    monkeypatch.setattr(sk, "server_sleep", lambda *a, **k: None)
    sb = _sb()
    sb.evolved_awakening = {201051: {101001: 3}}
    ci = {"card_id": 101001, "talent_level": 5, "skill_array": [], "skill_tips_array": [], "turn": 20, "skill_point": 1000}
    assert [c["skill_id"] for c in sb._awakening_candidates(ci, {201051}, {})] == [201051]
    assert sb._awakening_candidates(ci, {201051}, {"learn_skill_blacklist": ["Changing Gears"]}) == []
    hinted = dict(ci, skill_tips_array=[{"group_id": 20105, "rarity": 2, "level": 1}])
    assert sb._awakening_candidates(hinted, {201051}, {}) == []          # the hint path decides
    white_hint = dict(ci, skill_tips_array=[{"group_id": 20105, "rarity": 1, "level": 1}])
    assert [c["skill_id"] for c in sb._awakening_candidates(white_hint, {201051}, {})] == [201051]
    def refuse(self, payload, turn, retry_205=0):
        raise RuntimeError("API error 205 on single_mode/gain_skills")
    client = type("C", (), {"gain_skills": refuse})()
    cand = sb._awakening_candidates(ci, {201051}, {})
    sb._buy_batch(client, {"data": {"chara_info": ci}}, cand, 20)
    assert 201051 not in sb.failed_this_career                     # one 205 may be a desync
    sb._buy_batch(client, {"data": {"chara_info": ci}}, sb._awakening_candidates(ci, {201051}, {}), 20)
    assert 201051 in sb.failed_this_career and sb._awakening_candidates(ci, {201051}, {}) == []


def test_ready_evolutions_needs_the_gold_and_every_condition():
    """Taiki 3290 (2026-12-04) met every condition and owned both golds, yet kept the plain golds:
    an evolution is taken at the close-out, not automatic."""
    sb = _sb()
    sb.evolved_base = {101001111: 201051, 101001211: 200681}
    sb.evolved_slots = {101001111: {1: [10100101], 2: [10100102]},
                        101001211: {1: [10100103, 10100104], 2: [10100105]}}
    def row(cid, done):
        return {"condition_id": cid, "total_count": 2, "current_count": 2 if done else 1}
    ci = {"skill_array": [{"skill_id": 201051}, {"skill_id": 200681}],
          "skill_upgrade_info_array": [row(10100101, True), row(10100102, False), row(10100103, False),
                                       row(10100104, True), row(10100105, True)]}
    assert sb.ready_evolutions(ci) == [101001211]          # one option of slot 1 is enough
    ci["skill_upgrade_info_array"][1] = row(10100102, True)
    assert sb.ready_evolutions(ci) == [101001111, 101001211]
    assert sb.ready_evolutions(dict(ci, skill_array=[{"skill_id": 201051}])) == [101001111]   # gold needed
    assert sb.ready_evolutions({}) == []


def test_close_career_sends_evolutions_in_factor_select_and_falls_back_on_refusal():
    """The game's own close-out: factor_select {current_turn, skill_id_array: [evolved ids]} (capture
    2026-12-04). A refused evolution retries the plain confirm so the slot still releases."""
    from uma_api.client import UmaClient
    for refuse in (False, True):
        c = UmaClient.__new__(UmaClient)
        c.current_scenario_id, c.viewer_id = 5, 1
        sent = []
        def factor_select(current_turn=None, skill_id_array=None):
            sent.append(skill_id_array)
            if refuse and skill_id_array:
                raise RuntimeError("API error 525 on single_mode_venus/factor_select")
            return {"data": {"single_mode_factor_select_common": {"factor_select_info_array": [{"lottery_id": 7}]}}}
        lottery = []
        c.load_career = lambda: {}
        c.factor_select = factor_select
        c.finish_career = lambda **kw: lottery.append(kw["factor_lottery_id"]) or {}
        c.change_nickname = lambda tcid: None
        c.close_career(78, trained_chara_id=5, evolve_skill_ids=[101001211])
        assert sent == ([[101001211], None] if refuse else [[101001211]]) and lottery == [7]


def test_end_dump_buys_the_skills_an_evolution_still_lacks():
    """Rudolf, career 2 on 2026-12-04: Dominator owned, 150,000 fans done (slot 1's second option),
    but 1/2 medium race skills and 1/2 acceleration skills, so Eyes of an Emperor was never taken."""
    sb = _sb()
    sb.evolved_base = {101701111: 201151}
    sb.evolved_slots = {101701111: {1: [10170101, 10170102], 2: [10170103], 3: [10170104]}}
    sb.condition_text = {10170101: "Earn Director Akikawa's approval", 10170102: "Earn at least 150,000 fans",
                         10170103: "Obtain at least 2 medium race skills",
                         10170104: "Obtain at least 2 skills that increase acceleration"}
    def row(cid, cur, tot):
        return {"condition_id": cid, "current_count": cur, "total_count": tot}
    ci = {"skill_array": [{"skill_id": 201151}],
          "skill_upgrade_info_array": [row(10170101, 0, 1), row(10170102, 150000, 150000),
                                       row(10170103, 1, 2), row(10170104, 1, 2)]}
    assert sb.ready_evolutions(ci) == []
    assert sb.evolution_skill_needs(ci) == [(101701111, 201151, [(("tag", 203), 1), (("ability", 31), 1)])]
    MED, BOTH, ACC = 90010, 90020, 90030                  # three different groups (id // 10)
    sb.skill_tags.update({MED: [203], BOTH: [203], ACC: [101]})
    sb.skill_abilities.update({MED: {27}, BOTH: {31}, ACC: {31}})
    pool = [{"skill_id": MED, "cost": 100}, {"skill_id": ACC, "cost": 90}, {"skill_id": BOTH, "cost": 150}]
    # BOTH is medium AND acceleration: one buy finishes both conditions
    assert [c["skill_id"] for c in sb._evolution_condition_picks(ci, pool, 1000)] == [BOTH]
    assert sb._evolution_condition_picks(ci, pool, 120) == []          # can't afford the set: buy nothing
    pool = [{"skill_id": MED, "cost": 100}, {"skill_id": ACC, "cost": 90}]
    assert sorted(c["skill_id"] for c in sb._evolution_condition_picks(ci, pool, 1000)) == [MED, ACC]
    # the evolvable golds are paid first, at their bundled price: 900 of 1000 SP leaves too little
    gold = [{"skill_id": 8001, "cost": 900}]
    assert sb._evolution_condition_picks(ci, pool, 1000, gold) == []
    # an upgrade of an owned group (a gold over its owned white) adds no skill to the count
    sb.skill_to_group_id[MED] = sb.skill_to_group_id[201151] = 20115
    assert sb._evolution_condition_picks(ci, pool, 1000) == []
    del sb.skill_to_group_id[MED]
    # an unowned base gold that will not be bought this time: nothing is bought for its evolution
    unowned = dict(ci, skill_array=[])
    assert sb._evolution_condition_picks(unowned, pool, 1000) == []
    assert len(sb._evolution_condition_picks(unowned, pool, 1000, [{"skill_id": 201151, "cost": 200}])) == 2
    # once both land, slot 1 counts as met through the fans option
    ci["skill_upgrade_info_array"][2:] = [row(10170103, 2, 2), row(10170104, 2, 2)]
    assert sb.ready_evolutions(ci) == [101701111] and sb.evolution_skill_needs(ci) == []
    # an unmet slot with no skill option (Akikawa only) makes the evolution impossible: nothing bought
    sb.evolved_slots = {101701111: {1: [10170101], 2: [10170103]}}
    ci["skill_upgrade_info_array"][2] = row(10170103, 1, 2)
    assert sb.evolution_skill_needs(ci) == []
