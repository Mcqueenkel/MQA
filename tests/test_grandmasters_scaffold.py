from types import SimpleNamespace
"""Grandmasters (scenario 5): routing, the scenario-race call order, and using a ready Wisdom.

Endpoint and field names come from the client's request classes (Steam build of 30 Nov 2026), not a
capture, so these pin names, routing and order -- not request values the server has confirmed.

Run:
    python tests/test_grandmasters_scaffold.py
"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from career_bot.core.base import Decision
from career_bot.core.training_brain import BaseTrainingStrategy
from career_bot.runner import CareerRunner, STRATEGIES, resolve_scenario_id
import career_bot.scenarios.grandmasters as gm
from career_bot.scenarios.grandmasters import (GrandmastersStrategy, venus_wisdom_ready, wisdom_goddess, venus_board,
                                               target_goddess, DARLEY, GODOLPHIN, BYERLEY)
from uma_api.client import UmaClient

NS = "single_mode_venus"
RACE_ORDER = ["venus_race_entry", "venus_race_start", "venus_race_end", "venus_race_out"]


def _state(turn, ps=1, spirits=(), entered=False, history=()):
    vds = {"spirit_info_array": [{"spirit_num": n, "spirit_id": s, "effect_group_id": 0}
                                 for n, s in enumerate(spirits, 1)],
           "venus_spirit_active_effect_info_array": [],
           "venus_chara_command_info_array": [],
           "venus_race_history_array": [{"race_num": n, "turn": t, "result_rank": r}
                                        for n, (t, r) in enumerate(history, 1)]}
    if entered:
        vds["race_start_info"] = {"program_id": 2601}
    return {"data": {"chara_info": {"turn": turn, "scenario_id": 5, "playing_state": ps},
                     "unchecked_event_array": [], "home_info": {"command_info_array": []},
                     "race_condition_array": [{"program_id": 77}], "venus_data_set": vds}}


class _Client:
    """Records each call under the endpoint the server would see."""
    current_scenario_id = 5

    def __init__(self, fail=None, reply=None):
        self.calls, self.fail, self.reply = [], fail or {}, reply

    def call(self, ep, args=None, **kwargs):
        leaf = ep.split("/", 1)[1]
        self.calls.append((UmaClient._route_ep(ep, 5), dict(args or {})))
        if leaf in self.fail:
            raise Exception(f"API error {self.fail[leaf]} on {NS}/{leaf}: {{}}")
        return self.reply or _state(24, history=[(24, 1)])

    @property
    def leaves(self):
        return [ep.split("/", 1)[1] for ep, _ in self.calls]


def _runner():
    r = CareerRunner.__new__(CareerRunner)          # no data files, no threads
    r.status = {"scenario_id": 5}
    r.report = {}
    r._log = lambda *a, **k: None
    r._drain_events = lambda client, strategy, state, **k: state
    r._fresh_career_state = lambda client, strategy=None: _state(25)
    return r


def _strategy():
    return GrandmastersStrategy.__new__(GrandmastersStrategy)   # method-only; skip __init__


class _Base:
    """Stands in for the shared brain so next_decision can be driven without game data."""
    def __init__(self, decision):
        self.decision = decision

    def __enter__(self):
        self.saved = BaseTrainingStrategy.next_decision
        BaseTrainingStrategy.next_decision = lambda s, state, preset: self.decision
        return self

    def __exit__(self, *exc):
        BaseTrainingStrategy.next_decision = self.saved


TRAIN = Decision("command", {"command_type": 1, "command_id": 101, "current_turn": 30}, "train")


# ---------------- registration and routing ----------------

def test_registered_and_resumable():
    assert STRATEGIES.get(5) is GrandmastersStrategy and GrandmastersStrategy.scenario_id == 5
    assert getattr(GrandmastersStrategy, "API_READY", True) is True
    assert UmaClient.CAREER_LOAD_EP[5] == NS + "/load"
    assert 5 in UmaClient.SCENARIO_COMPLETION_NICKNAME

    class _Pinned:
        current_scenario_id = 5
    assert resolve_scenario_id(_Pinned(), {"scenario_id": 4}) == 5     # the live career wins


def test_scenario_5_routes_to_single_mode_venus():
    for leaf in ("start", "load", "exec_command", "check_event", "gain_skills", "race_entry", "race_out",
                 "continue", "factor_select", "finish", "spirit_use", "spirit_history", *RACE_ORDER):
        assert UmaClient._route_ep(f"single_mode_free/{leaf}", 5) == f"{NS}/{leaf}", leaf
    assert UmaClient._route_ep("single_mode_free/exec_command", 4) == "single_mode_free/exec_command"
    assert UmaClient._route_ep("single_mode_free/exec_command", 3) == "single_mode_live/exec_command"
    assert UmaClient._route_ep("card/skill_upgrade", 5) == "card/skill_upgrade"


def test_skill_upgrade_is_sent_once_with_the_four_fields():
    sent = []
    c = UmaClient.__new__(UmaClient)
    c.call_once = lambda ep, args=None, **k: sent.append((ep, args)) or {"data": {}}
    c.skill_upgrade("100101", 100101111, 1, 2)
    assert sent == [("card/skill_upgrade",
                     {"card_id": 100101, "skill_id": 100101111, "skill_level": 1, "new_skill_level": 2})]


# ---------------- the scenario's own races ----------------

def test_venus_race_runs_entry_start_end_out():
    client, runner, strategy = _Client(), _runner(), _strategy()
    decision = Decision("venus_race", {"current_turn": 24, "entered": False}, "Growth Race")
    out = runner._venus_call(client, strategy, decision, prev_state=_state(24))
    assert client.leaves == RACE_ORDER and all(ep.startswith(NS + "/") for ep, _ in client.calls)
    assert all(args["current_turn"] == 24 and "program_id" not in args for _, args in client.calls)
    assert client.calls[1][1] == {"is_short": 1, "current_turn": 24}
    assert out["data"]["chara_info"]["turn"] == 25                      # reloaded for the next board
    assert runner.report["races"][0]["final_rank"] == 1
    assert 24 in strategy._race_tried()


def test_a_race_already_entered_resumes_from_start_and_tolerates_done_steps():
    client = _Client(fail={"venus_race_start": 102, "venus_race_entry": 205})
    decision = Decision("venus_race", {"current_turn": 48, "entered": True}, "WBC")
    _runner()._venus_call(client, _strategy(), decision, prev_state=_state(48, entered=True))
    # start 102 -> the entry is tried once, refused -> the start was done, carry on
    assert client.leaves == ["venus_race_start", "venus_race_entry", "venus_race_end", "venus_race_out"]


def test_a_race_whose_every_step_was_already_done_is_not_logged_as_run():
    client, runner = _Client(fail={leaf: 102 for leaf in RACE_ORDER}), _runner()
    runner._venus_call(client, _strategy(), Decision("venus_race", {"current_turn": 48, "entered": True}, ""))
    assert "races" not in runner.report


def test_race_start_info_before_entry_sends_the_entry_then_starts():
    """Live turn 24: race_start_info at ps 12, venus_race_start 102 until venus_race_entry is sent."""
    class Gate(_Client):
        entered = False

        def call(self, ep, args=None, **kwargs):
            leaf = ep.split("/", 1)[1]
            self.entered = self.entered or leaf == "venus_race_entry"
            self.fail = {} if self.entered else {"venus_race_start": 102}
            return super().call(ep, args, **kwargs)

    client, runner = Gate(), _runner()
    runner._venus_call(client, _strategy(), Decision("venus_race", {"current_turn": 24, "entered": True}, ""),
                       prev_state=_state(24, ps=12, entered=True))
    assert client.leaves == ["venus_race_start"] + RACE_ORDER
    assert runner.report["races"][0]["final_rank"] == 1


def test_event_with_its_own_option_numbers_sends_the_chosen_options_number():
    """Live turn 77: story 400005105 numbers its options 5, 2, 4; choice_number 1 205ed forever."""
    def ev(gains):
        return {"event_contents_info": {"choice_array": [
            {"select_index": 1, "receive_item_id": i + 1, "gain_select_id_index": g} for i, g in enumerate(gains)]}}
    assert CareerRunner._wire_choice(ev([5, 2, 4]), 1) == 2
    assert CareerRunner._wire_choice(ev([5, 2, 4]), 0) == 5
    assert CareerRunner._wire_choice(ev([5, 2, 4]), 9) == 5            # out of range -> first offered
    # Ordinary events: position p is option p+1 (the real client sends 1..N; raw 1 hit option 1).
    assert [CareerRunner._wire_choice(ev([1, 2, 3]), p) for p in (0, 1, 2)] == [1, 2, 3]
    two = {"event_contents_info": {"choice_array": [{"select_index": 1}, {"select_index": 1}]}}
    assert CareerRunner._wire_choice(two, 1) == 2                     # no gain index -> position + 1
    assert CareerRunner._wire_choice({"event_contents_info": {}}, 0) == 0
    assert CareerRunner._choice_position(ev([5, 2, 4])["event_contents_info"]["choice_array"], 4) == 2

    sent = []

    class C:
        current_scenario_id = 5

        def check_event(self, **kw):
            sent.append(kw["choice_number"])
            return {"data": {}}

    class S:
        def choose_from_event(self, event, turn, chara=None):
            return 1
    runner = _runner()
    runner._event(C(), S(), {"event_id": 205023, "_event": dict(ev([5, 2, 4]), chara_id=0), "_current_turn": 77})
    assert sent == [2]


def test_a_start_refused_again_after_the_fallback_entry_raises():
    client, runner = _Client(fail={"venus_race_start": 102}), _runner()
    try:
        runner._venus_call(client, _strategy(), Decision("venus_race", {"current_turn": 24, "entered": True}, ""))
        assert False, "a start refused right after an accepted entry is a real refusal"
    except Exception as exc:
        assert "API error 102" in str(exc)
    assert client.leaves == ["venus_race_start", "venus_race_entry", "venus_race_start"]


def test_a_refused_entry_stops_the_sequence():
    client = _Client(fail={"venus_race_entry": 102})
    try:
        _runner()._venus_call(client, _strategy(), Decision("venus_race", {"current_turn": 24}, ""))
        assert False, "the refusal must reach the run loop"
    except Exception as exc:
        assert "API error 102" in str(exc)
    assert client.leaves == ["venus_race_entry"]


def test_a_refused_start_on_a_fresh_entry_is_not_taken_for_already_done():
    client, runner = _Client(fail={"venus_race_start": 102}), _runner()
    try:
        runner._venus_call(client, _strategy(), Decision("venus_race", {"current_turn": 24}, ""))
        assert False, "a refused start right after entry is a failure, not a finished step"
    except Exception as exc:
        assert "API error 102" in str(exc)
    assert client.leaves == RACE_ORDER[:2] and "races" not in runner.report


def test_scenario_race_screen_is_not_a_blocked_state():
    runner = _runner()
    assert runner._blocked_playing_state({"playing_state": 7}) is False
    assert runner._blocked_playing_state({"playing_state": 6}) is True    # minigame keeps its recovery
    # ...but once a command was refused there the run must be able to stop, not reset and retry
    assert runner._blocked_playing_state({"playing_state": 7}, strict=True) is True
    runner.status = {"scenario_id": 4}
    assert runner._blocked_playing_state({"playing_state": 7}) is True


def test_strategy_sends_the_race_when_parked_on_it():
    s = _strategy()
    with _Base(TRAIN):
        d = s.next_decision(_state(24, ps=8), {})
        assert (d.action, d.payload) == ("venus_race", {"current_turn": 24, "entered": False})
        d = s.next_decision(_state(24, ps=1, entered=True), {})
        assert d.payload["entered"] is True
        s.mark_decision_handled(Decision("venus_race", {"current_turn": 24}, ""))
        assert s.next_decision(_state(24, ps=8), {}).action == "command"   # once per turn
    with _Base(Decision("idle", {}, "")):
        assert _strategy().next_decision(_state(48), {}).action == "venus_race"
        assert _strategy().next_decision(_state(47), {}).action == "idle"
        assert _strategy().next_decision(_state(75), {}).action == "venus_race"   # the closing race
        s = _strategy()                                                    # ...once per turn
        d = s.next_decision(_state(48), {})
        s.mark_decision_handled(d)
        assert s.next_decision(_state(48), {}).action == "idle"


# ---------------- Wisdom ----------------

def test_wisdom_ready_rules():
    assert venus_wisdom_ready({}, 30) is False
    assert venus_wisdom_ready(_state(30, spirits=[1, 2, 3])["data"]["venus_data_set"], 30) is False
    assert venus_wisdom_ready(_state(30, spirits=[1] * 8)["data"]["venus_data_set"], 30) is True
    # eight ROWS is not eight fragments: slots past 8 hold merged ones
    merged = {"spirit_info_array": [{"spirit_num": n, "spirit_id": 1} for n in (1, 2, 3, 4, 5, 9, 10, 11)]}
    assert venus_wisdom_ready(merged, 30) is False
    vds = _state(30, spirits=[9041])["data"]["venus_data_set"]
    assert venus_wisdom_ready(vds, 30) is True
    vds["venus_spirit_active_effect_info_array"] = [{"chara_id": 9040, "begin_turn": 30, "end_turn": 30}]
    assert venus_wisdom_ready(vds, 30) is False and venus_wisdom_ready(vds, 31) is True


def test_wisdom_is_used_once_on_a_training_turn():
    s, ready = _strategy(), _state(30, spirits=[9040])
    with _Base(TRAIN):
        d = s.next_decision(ready, {})
        assert (d.action, d.payload) == ("venus_spirit_use", {"current_turn": 30})
        s.mark_decision_handled(d, accepted=True)
        assert s.next_decision(ready, {}).action == "command"
        assert _strategy().next_decision(_state(30, spirits=[1]), {}).action == "command"
    with _Base(Decision("race", {"program_id": 1, "current_turn": 30}, "")):
        assert _strategy().next_decision(ready, {}).action == "venus_spirit_use"   # before a race too


def test_any_wisdom_is_spent_before_a_race_and_a_refusal_there_only_stops_race_turns():
    goal_race = Decision("race", {"program_id": 1, "current_turn": 72}, "")

    def at(turn, goddess):
        st = _state(turn)
        st["data"]["venus_data_set"]["spirit_info_array"] = [{"spirit_num": 15, "spirit_id": goddess}]
        return st
    with _Base(goal_race):
        for goddess in (DARLEY, GODOLPHIN, BYERLEY):
            assert _strategy().next_decision(at(72, goddess), {}).action == "venus_spirit_use"
        s = _strategy()
        d = s.next_decision(at(70, DARLEY), {})
        s.mark_decision_handled(d)                                          # refused before the race
        assert s.next_decision(at(71, DARLEY), {}).action == "race"        # no more race-turn uses
    with _Base(TRAIN):
        assert s.next_decision(at(71, DARLEY), {}).action == "venus_spirit_use"    # training turns still


def test_oguri_runs_osaka_hai_and_victoria_mile_before_summer():
    from career_bot.core.races import RacePlanner
    s = _strategy()
    s.race_planner, s._raced_turns = RacePlanner(Path(__file__).resolve().parent.parent), set()

    def at(turn, card, offered):
        st = _state(turn)
        st["data"]["chara_info"]["card_id"] = card
        st["data"]["race_condition_array"] = [{"program_id": p} for p in offered]
        return st
    OGURI = 100601
    with _Base(TRAIN):
        d = s.next_decision(at(54, OGURI, [3, 2]), {})
        assert d.action == "race" and d.payload["program_id"] == 3                      # Osaka Hai
        assert s.next_decision(at(57, OGURI, [5]), {}).payload["program_id"] == 5       # Victoria Mile
        assert s.next_decision(at(55, OGURI, [3]), {}).action == "command"              # not a must-run turn
        assert s.next_decision(at(54, OGURI, [2]), {}).action == "command"              # not on offer
        assert s.next_decision(at(54, 101801, [3]), {}).action == "command"             # another trainee
        s.race_planner.reject(54, 3)                                                    # entry refused once
        assert s.next_decision(at(54, OGURI, [3]), {}).action == "command"
    for turn, pid in GrandmastersStrategy.MUST_RACES[1006]:                             # both are G1s, before camp
        assert 49 <= turn < 61 and s.race_planner._grade_rank(pid) == 0


def test_a_failed_wisdom_use_is_not_tried_again_this_career():
    s = _strategy()
    with _Base(TRAIN):
        d = s.next_decision(_state(30, spirits=[9040]), {})
        s.mark_decision_handled(d)                                         # refused / failed
        assert s.next_decision(_state(31, spirits=[9040]), {}).action == "command"


# ---------------- the run loop's handling of a failed scenario call ----------------

class _ScriptedStrategy:
    """Offers one decision until the run loop marks it, then idles (which ends the loop)."""
    def __init__(self, decision):
        self.decision, self.marked, self.asked = decision, [], 0

    def next_decision(self, state, preset):
        self.asked += 1
        if self.asked > 12:
            return Decision("idle", {}, "test gave up")
        return Decision("idle", {}, "done") if self.marked else self.decision

    def mark_decision_handled(self, decision, accepted=False):
        self.marked.append(accepted)


def _loop(error):
    r = CareerRunner(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    r.base_dir = Path(tempfile.mkdtemp(prefix="mqa_gm_test_"))    # a crash trace never lands in uma_runtime
    r.status.update(running=True, scenario_id=5)
    r._log_goal_progress = lambda state, turn: None
    r._track_turn_scores = lambda state: None
    r._debug_turn = lambda state, preset: None
    r._buy_skills = lambda client, state, preset, force, retry=True: state
    r._fresh_career_state = lambda client, strategy=None: _state(30)
    sent = []

    class _Failing:
        def call(self, ep, args=None, **kw):
            sent.append(ep.split("/", 1)[1])
            raise Exception(error)
    return r, _Failing(), sent


def test_run_loop_marks_a_refused_scenario_call_and_moves_on():
    for action, leaf in (("venus_spirit_use", "spirit_use"), ("venus_race", "venus_race_entry")):
        for code in (102, 205):
            r, client, sent = _loop(f"API error {code} on {NS}/{leaf}: {{}}")
            strategy = _ScriptedStrategy(Decision(action, {"current_turn": 30}, ""))
            r._run(client, {}, _state(30), strategy, 10)
            assert sent == [leaf], (action, code, sent)                # one request, never repeated
            assert strategy.marked == [False]


def test_run_loop_never_repeats_a_wisdom_use_that_failed_on_the_network():
    r, client, sent = _loop("Network error on single_mode_venus/spirit_use: timeout")
    strategy = _ScriptedStrategy(Decision("venus_spirit_use", {"current_turn": 30}, ""))
    r._run(client, {}, _state(30), strategy, 10)
    assert sent == ["spirit_use"] and strategy.marked == [False]


def test_run_loop_retries_a_race_after_a_network_failure_but_not_forever():
    r, client, sent = _loop("Network error on single_mode_venus/venus_race_entry: timeout")
    strategy = _ScriptedStrategy(Decision("venus_race", {"current_turn": 30}, ""))
    r._run(client, {}, _state(30), strategy, 20)
    assert strategy.marked == [] and 1 < len(sent) <= 4, sent           # bounded by the race guard


# ---------------- client rules for the new calls ----------------

def test_grandmasters_client_rules():
    from uma_api.client import is_deterministic_205
    for leaf in ("spirit_use", "venus_race_entry"):                     # a guess refused is not retried
        assert is_deterministic_205(f"{NS}/{leaf}") is True
    assert is_deterministic_205(f"{NS}/venus_race_start") is False
    c = UmaClient.__new__(UmaClient)
    c._probe_102_depth = 0
    for leaf in ("race_out", "venus_race_end", "venus_race_out"):       # already-done cleanup on a resume
        assert c._should_note_error(f"{NS}/{leaf}", 102) is False
    assert c._should_note_error(f"{NS}/venus_race_entry", 102) is True
    # finish: the id-shaped slot release, as for Unity and Grand Live (a guess until a looped run)
    c.viewer_id, c.current_scenario_id, sent = 123, 5, {}
    c.call = lambda ep, payload, **k: sent.update(payload=payload) or {"data": {}}
    c.finish_career(current_turn=78, factor_lottery_id=1, target_trained_chara_id=514)
    assert sent["payload"] == {"target_viewer_id": 123, "target_trained_chara_id": 514}


def _probe(pinned, answers):
    calls = []

    class Fake:
        current_scenario_id = pinned
        _pin_scenario_from = UmaClient._pin_scenario_from

        def call(self, ep, args=None, **kw):
            calls.append(ep)
            if ep in answers:
                return answers[ep]
            raise Exception(f"API error 102 on {ep}: {{}}")
    f = Fake()
    try:
        return UmaClient.load_career(f), calls, f
    except Exception:
        return None, calls, f


def test_load_probe_leaves_scenarios_1_to_4_exactly_as_they_were():
    for pinned in (None, 1, 2, 3, 4):
        _, calls, _ = _probe(pinned, {})
        assert f"{NS}/load" not in calls and len(calls) == 4, (pinned, calls)


def test_a_session_pinned_to_grandmasters_loads_its_career_first():
    # the load response class lists only single_mode_load_common: a reply without the flat copy
    nested = {"data": {"single_mode_load_common": {"chara_info": {"scenario_id": 5, "turn": 30}},
                       "venus_data_set": {}}}
    res, calls, f = _probe(5, {f"{NS}/load": nested})
    assert calls == [f"{NS}/load"] and f.current_scenario_id == 5
    assert res["data"]["chara_info"]["turn"] == 30 and "venus_data_set" in res["data"]


def test_spirit_use_keeps_the_race_board():
    reply = {"data": {"chara_info": {"turn": 30, "vital": 80}, "venus_data_set": {"spirit_info_array": []}}}
    client, strategy = _Client(reply=reply), _strategy()
    decision = Decision("venus_spirit_use", {"current_turn": 30}, "")
    out = _runner()._venus_call(client, strategy, decision, prev_state=_state(30, spirits=[9040]))
    assert client.calls == [(f"{NS}/spirit_use", {"current_turn": 30})]
    assert out["data"]["race_condition_array"] == [{"program_id": 77}]
    assert out["data"]["venus_data_set"]["spirit_info_array"] == []
    assert out["data"]["chara_info"]["vital"] == 80 and 30 in strategy._wisdom_tried()


# ---------------- the guide's goddess plan ----------------

R, B, Y = 1, 9, 17      # one fragment id per colour: Darley red, Godolphin blue, Byerley yellow


def _board(colours):
    return {n: c for n, c in enumerate(colours, 1)}


def test_wisdom_colour_follows_fragments_1_and_5_as_seen_live():
    # Turns 11, 23, 43 and 65 of the 2026-12-02 career (the Wisdom that was then made).
    assert wisdom_goddess(_board([R, Y, R, B, R, B, Y, R]))[0] == DARLEY        # 1 = 5
    assert wisdom_goddess(_board([B, B, Y, Y, R, Y, Y, Y]))[0] == GODOLPHIN     # blue 2 > red 1
    assert wisdom_goddess(_board([Y, Y, Y, R, R, Y, R, Y]))[0] == BYERLEY       # yellow 5 > red 3
    assert wisdom_goddess(_board([Y, Y, R, R, B, B, Y, Y]))[0] == BYERLEY       # yellow 4 > blue 2
    # Turn 35 (Y,Y,Y,B,B,R,R,B: three each) came out blue, turn 73 (one each) yellow: a coin flip.
    assert wisdom_goddess(_board([Y, Y, Y, B, B, R, R, B])) == (0, [BYERLEY, GODOLPHIN])


def _vds(levels, turn_board=(), held=0):
    spirits = [{"spirit_num": n, "spirit_id": c} for n, c in enumerate(turn_board, 1)]
    if held:
        spirits.append({"spirit_num": 15, "spirit_id": held})
    return {"spirit_info_array": spirits,
            "venus_chara_info_array": [{"chara_id": g, "venus_level": lv} for g, lv in levels.items()],
            "venus_spirit_active_effect_info_array": []}


def test_target_brings_every_goddess_to_the_year_level():
    zero = {DARLEY: 0, GODOLPHIN: 0, BYERLEY: 0}
    assert target_goddess(_vds(zero), 1) == GODOLPHIN                      # blue first in year 1
    assert target_goddess(_vds({**zero, GODOLPHIN: 1}), 10) == DARLEY      # year-1 tie order
    assert target_goddess(_vds({**zero, GODOLPHIN: 1, DARLEY: 1}), 10) == BYERLEY
    assert target_goddess(_vds({**zero, GODOLPHIN: 1}), 17) == DARLEY      # closing race near
    assert target_goddess(_vds({**zero, GODOLPHIN: 1}, held=DARLEY), 17) == BYERLEY
    year2 = {DARLEY: 1, GODOLPHIN: 1, BYERLEY: 1}
    assert target_goddess(_vds(year2), 26) == BYERLEY                      # Byerley first, years 2-3
    assert target_goddess(_vds({DARLEY: 2, GODOLPHIN: 2, BYERLEY: 1}), 44) == BYERLEY   # red window, Darley met
    assert target_goddess(_vds({DARLEY: 3, GODOLPHIN: 3, BYERLEY: 3}), 66) == DARLEY    # all met
    assert target_goddess(_vds({DARLEY: 1, GODOLPHIN: 3, BYERLEY: 2}), 60) == DARLEY    # largest need
    assert target_goddess(_vds({DARLEY: 4, GODOLPHIN: 4, BYERLEY: 2}), 74) == BYERLEY   # finish FCM
    assert target_goddess(_vds({DARLEY: 3, GODOLPHIN: 3, BYERLEY: 3}), 75) == DARLEY


def _cmd_state(turn, board, spirits_by_command, held=0, levels=None):
    vds = _vds(levels or {DARLEY: 0, GODOLPHIN: 0, BYERLEY: 0}, board, held)
    vds["venus_chara_command_info_array"] = [
        {"command_type": 1, "command_id": cid, "spirit_id": sid, "is_boost": 0}
        for cid, sid in spirits_by_command.items()]
    return {"venus_data_set": vds}, {"turn": turn}


def test_a_key_slot_fragment_of_the_planned_colour_scores_like_a_deck_card():
    s = _strategy()
    data, chara = _cmd_state(5, [], {101: B, 102: R})       # empty board, plan Godolphin
    blue = s.steering_score(data["venus_data_set"], 5, B, False)
    red = s.steering_score(data["venus_data_set"], 5, R, False)
    assert blue == s.KEY_SLOT_WEIGHT and red == -s.KEY_SLOT_MISS
    data, _ = _cmd_state(5, [B, B], {})                      # slot 3: only the count matters
    assert s.steering_score(data["venus_data_set"], 5, B, False) == s.COUNT_WEIGHT
    assert s.steering_score(data["venus_data_set"], 5, R, False) == 0.0
    data, _ = _cmd_state(5, [B, B, B], {})                   # boosted: lands on 4 and 5
    assert s.steering_score(data["venus_data_set"], 5, B, True) == s.COUNT_WEIGHT + s.KEY_SLOT_WEIGHT
    data, _ = _cmd_state(5, [B] * 8, {}, held=GODOLPHIN)     # Wisdom waiting: no steering
    assert s.steering_score(data["venus_data_set"], 5, B, False) == 0.0


def test_a_ready_wisdom_is_never_held():
    s = _strategy()
    vds = _vds({DARLEY: 0, GODOLPHIN: 1, BYERLEY: 1}, [R] * 8, held=DARLEY)
    for turn, ctype in ((22, 1), (24, 1), (12, 7), (12, 3)):    # before a closing race, rest, outing
        assert s._wisdom_timing(vds, turn, ctype)[0] is True
    blue = _vds({}, [B] * 8, held=GODOLPHIN)
    assert s._wisdom_timing(blue, 22, 1)[0] is True and s._wisdom_timing(blue, 22, 3)[0] is True
    assert s._wisdom_timing(blue, 22, 7)[0] is False             # rest: _instead_of_rest pairs it with Wit


def test_fragment_type_breaks_a_tie_toward_speed_power_wit():
    assert [gm.spirit_type(i) for i in (1, 3, 5, 6, 9, 13, 17, 22, 7, 9040)] == [1, 3, 5, 6, 1, 5, 1, 6, 0, 0]
    s = _strategy()
    data, chara = _cmd_state(5, [B, B], {101: B, 102: B + 1})    # blue Speed vs blue Stamina
    saved, BaseTrainingStrategy._score_command = BaseTrainingStrategy._score_command, lambda *a: 0.0
    try:
        score = lambda cid: s._score_command({"command_type": 1, "command_id": cid}, data, chara, {})
        assert abs(score(101) - score(102) - s.FRAGMENT_TYPE_WEIGHT[1]) < 1e-9
    finally:
        BaseTrainingStrategy._score_command = saved


def _outing_chara(mood, done=(), card_step=0):
    outings = [{"chara_id": c, "is_outing": 1, "story_step": int(c in done)}
               for c in (DARLEY, GODOLPHIN, BYERLEY)]
    return {"motivation": mood,
            "support_card_array": [{"support_card_id": 30137, "position": 6}],
            "evaluation_info_array": [{"target_id": 6, "is_outing": 1, "story_step": card_step,
                                       "group_outing_info_array": outings}]}


def test_ancestor_outing_on_a_mood_drop_and_by_the_deadline():
    s = _strategy()
    enabled = [{"command_type": 3, "command_id": 390}, {"command_type": 3, "command_id": 0}]
    preset = {"motivation_threshold_year1": 3, "motivation_threshold_year2": 3}
    assert s._scheduled_recreation(enabled, 20, _outing_chara(5), preset) is None   # great mood
    pick = s._scheduled_recreation(enabled, 21, _outing_chara(4), preset)           # dropped
    assert pick["select_id"] == GODOLPHIN and s._pending_outing_is_card is False
    assert s._scheduled_recreation(enabled, 22, _outing_chara(4), preset) is None   # steady
    # Card steps follow once Darley is done; near 72 the outings left are forced.
    left = _outing_chara(5, done=(DARLEY, GODOLPHIN, BYERLEY))
    pick = s._scheduled_recreation(enabled, 66, left, preset)
    assert pick["select_id"] == DARLEY and s._pending_outing_is_card is True
    done = _outing_chara(5, done=(DARLEY, GODOLPHIN, BYERLEY), card_step=2)
    assert s._scheduled_recreation(enabled, 66, done, preset) is None
    assert s._scheduled_recreation(enabled, 72, _outing_chara(1), preset) is None   # past 72
    # Planned against turn 36: goal races eat free turns, so 4 outings at turn 25 are forced once
    # goals fill 26-35; from 36 on any outing left is taken.
    class _Planner:
        def _goals(self, chara):
            return [{"kind": "race", "turn": t} for t in range(26, 36) if t not in (30, 33)]
    s._gm_moods = {}
    four = _outing_chara(5, done=(DARLEY,))       # Godolphin, Byerley + 2 card steps
    assert s._scheduled_recreation(enabled, 25, four, preset) is None
    assert s._scheduled_recreation(enabled, 50, four, preset)["select_id"] == GODOLPHIN
    s.race_planner = _Planner()
    assert s._scheduled_recreation(enabled, 25, four, preset)["select_id"] == GODOLPHIN


def test_wit_training_gets_its_bonus():
    s = _strategy()
    from career_bot.core.training_brain import BaseTrainingStrategy
    orig = BaseTrainingStrategy._score_command
    BaseTrainingStrategy._score_command = lambda self, *a, **k: 0.0
    try:
        assert s._score_command({"command_type": 1, "command_id": 106}, {}, {}, {}) == s.WIT_BONUS
        assert s._score_command({"command_type": 1, "command_id": 101}, {}, {}, {}) == 0.0
    finally:
        BaseTrainingStrategy._score_command = orig


REST = Decision("command", {"command_type": 7, "command_id": 701, "current_turn": 30}, "rest")


def _rest_state(turn, vital, held=0, board=(), wit_fail=0, outings=False, levels=None):
    st = _state(turn)
    d = st["data"]
    d["venus_data_set"] = _vds(levels or {DARLEY: 1, GODOLPHIN: 1, BYERLEY: 1}, board, held)
    d["chara_info"].update({"vital": vital, "motivation": 5})
    if outings:
        d["chara_info"].update(_outing_chara(5))
    d["home_info"]["command_info_array"] = [
        {"command_type": 1, "command_id": 106, "is_enable": 1, "failure_rate": wit_fail},
        {"command_type": 3, "command_id": 390, "is_enable": 1},
        {"command_type": 7, "command_id": 701, "is_enable": 1}]
    return st


def test_steering_pays_nothing_once_the_wisdom_is_decided():
    s = _strategy()
    lv = {DARLEY: 1, GODOLPHIN: 1, BYERLEY: 1}
    same = _vds(lv, [Y, R, R, R, Y])                     # slots 1 and 5 both Byerley
    assert all(s.steering_score(same, 30, c, False) == 0.0 for c in (R, B, Y))
    split = _vds(lv, [Y, R, R, B, R])                    # 1 Byerley, 5 Darley, Darley leads 3-1, 3 empty
    assert s.steering_score(split, 30, Y, False) == s.COUNT_WEIGHT   # Byerley (needs 1 more in y2) can still win
    assert s.steering_score(split, 30, B, False) == 0.0              # a third colour changes nothing
    locked = _vds(lv, [Y, R, R, R, R, R])                # Darley leads 5-1 with 2 empty: decided
    assert s.steering_score(locked, 30, Y, False) == 0.0


def test_set_target_is_slot_ones_goddess_while_she_needs_a_level():
    s = _strategy()
    lv = {DARLEY: 1, GODOLPHIN: 2, BYERLEY: 1}
    vds = _vds(lv, [R])                                  # slot 1 Darley, she needs a level in year 2
    assert s._set_target(vds, 30, venus_board(vds)) == DARLEY
    assert s.steering_score(vds, 30, R, False) == s.COUNT_WEIGHT
    full = _vds({DARLEY: 2, GODOLPHIN: 2, BYERLEY: 1}, [R])          # Darley already at the year level
    s._gm_set_target = BYERLEY
    assert s._set_target(full, 30, venus_board(full)) == BYERLEY


def test_a_rest_with_a_held_wisdom_becomes_wisdom_then_wit():
    s = _strategy()
    st = _rest_state(30, 45, held=BYERLEY, board=[Y] * 8)
    with _Base(REST):
        d = s.next_decision(st, {})
        assert d.action == "venus_spirit_use" and "train Wit" in d.reason
        s.mark_decision_handled(d, accepted=True)
        st["data"]["venus_data_set"] = _vds({DARLEY: 1, GODOLPHIN: 1, BYERLEY: 2})
        d = s.next_decision(st, {})
    assert d.action == "command" and d.payload["command_id"] == 106 and d.payload["command_type"] == 1


def test_a_rest_with_outings_left_becomes_an_outing():
    s = _strategy()
    with _Base(REST):
        d = s.next_decision(_rest_state(30, 40, outings=True), {})
        assert d.payload["command_group_id"] == 390 and d.payload["select_id"] == GODOLPHIN
        assert s.next_decision(_rest_state(30, 15, outings=True), {}).payload["command_type"] == 7   # too low
        assert s.next_decision(_rest_state(38, 40, outings=True), {}).payload["command_type"] == 7   # camp
        assert s.next_decision(_rest_state(30, 40), {}).payload["command_type"] == 7                 # none left


def test_last_training_turn_trains_instead_of_resting():
    s = _strategy()
    s._command_stat_total = lambda c: c["gain"]
    board = [{"command_type": 1, "command_id": 101, "failure_rate": 8, "gain": 30},
             {"command_type": 1, "command_id": 102, "failure_rate": 25, "gain": 50},
             {"command_type": 1, "command_id": 106, "failure_rate": 0, "gain": 10}]
    assert s._rest_alternative(board, {}, {}, 77)["command_id"] == 101
    assert s._rest_alternative(board[1:], {}, {}, 77)["command_id"] == 106
    assert s._turn_quality_threshold(0.1, {"rest_threshold": 48}, 77) == 48


def test_stamina_goes_last_for_a_sprinter_once_it_reaches_the_floor():
    s = _strategy()
    s._gm_short_goals = {104101: True, 100101: False}
    assert s._goal_stat_emphasis({"card_id": 104101, "stamina": 250}, {})["stamina"] < 0.1
    saved = BaseTrainingStrategy._goal_stat_emphasis
    BaseTrainingStrategy._goal_stat_emphasis = lambda self, chara, preset: {"stamina": 0.2}
    try:
        assert s._goal_stat_emphasis({"card_id": 104101, "stamina": 150}, {}) == {"stamina": 0.2}
        assert s._goal_stat_emphasis({"card_id": 100101, "stamina": 450}, {}) == {"stamina": 0.2}
        # a stayer: Stamina goes last once it covers the longest goal (3200 m -> 500), not before
        s.race_planner = SimpleNamespace(
            _goals=lambda chara: [{"kind": "race", "program_id": 1}, {"kind": "race", "program_id": 2},
                                  {"kind": "finale"}],
            program={1: {"distance": 2500}, 2: {"distance": 3200}},
            STAMINA_NEED_BANDS=((2400, 400), (3000, 400), (99999, 500)))
        assert s._goal_stat_emphasis({"card_id": 100101, "stamina": 499}, {}) == {"stamina": 0.2}
        assert s._goal_stat_emphasis({"card_id": 100101, "stamina": 500}, {})["stamina"] < 0.1
        s.race_planner.program = {1: {"distance": 2000}, 2: {"distance": 2400}}   # no long goal
        assert s._goal_stat_emphasis({"card_id": 100101, "stamina": 900}, {}) == {"stamina": 0.2}
        # Junior and early Classic: Stamina last whatever it is; from turn 37 the need rule is back
        assert s._goal_stat_emphasis({"card_id": 100101, "stamina": 100, "turn": 36}, {})["stamina"] < 0.1
        assert s._goal_stat_emphasis({"card_id": 100101, "stamina": 100, "turn": 37}, {}) == {"stamina": 0.2}
        # ...but not with a long goal before Senior (Mihono Bourbon (Alt): Kikuka Sho 3000 m, turn 44)
        s.race_planner._goals = lambda chara: [{"kind": "race", "program_id": 2, "turn": 44}]
        s.race_planner.program = {2: {"distance": 3000}}
        assert s._goal_stat_emphasis({"card_id": 100101, "stamina": 100, "turn": 20}, {}) == {"stamina": 0.2}
        s.race_planner._goals = lambda chara: [{"kind": "race", "program_id": 2, "turn": 66}]   # Senior: rule stays
        assert s._goal_stat_emphasis({"card_id": 100101, "stamina": 100, "turn": 20}, {})["stamina"] < 0.1
    finally:
        BaseTrainingStrategy._goal_stat_emphasis = saved


def test_review_fixes_refused_wisdom_banking_turns_and_user_filters():
    s = _strategy()
    st = _rest_state(30, 45, held=GODOLPHIN, board=[B] * 8)
    with _Base(REST):
        d = s.next_decision(st, {})
        s.mark_decision_handled(d, accepted=False)          # refused: no Wit "under" it
        assert s.next_decision(st, {}).payload["command_type"] in (3, 7)
        # A pre-camp banking turn keeps its rest even with outings left.
        assert s.next_decision(_rest_state(34, 40, outings=True), {}).payload["command_type"] == 7
    # A forbidden facility (extra weight -1) is never the turn-77 pick.
    t = _strategy()
    t._command_stat_total = lambda c: c["gain"]
    board = [{"command_type": 1, "command_id": 103, "failure_rate": 0, "gain": 60},
             {"command_type": 1, "command_id": 101, "failure_rate": 0, "gain": 30}]
    t._extra_weight = lambda idx, turn, preset: -1 if idx == 3 else 0
    assert t._rest_alternative(board, {}, {}, 77)["command_id"] == 101
    # The set lock drops once a Wisdom forms.
    t._gm_set_target = BYERLEY
    t.steering_score(_vds({DARLEY: 1, GODOLPHIN: 1, BYERLEY: 1}, [Y] * 8, held=BYERLEY), 30, Y, False)
    assert t._gm_set_target is None


def test_grandmasters_clocks_only_for_a_missed_goal_or_the_finale():
    r = _runner()
    r._scenario_id = lambda preset: 5
    met = {"require": "Top 5"}
    assert r._clock_retry_allowed(met, True, 3, {}, 21) is False        # goal met: server says 205
    assert r._clock_retry_allowed(None, True, 4, {}, 78) is True         # finale: accepted
    assert r._clock_retry_allowed({"require": "WIN (1st)"}, True, 2, {}, 61) is True
    r._scenario_id = lambda preset: 4
    assert r._clock_retry_allowed(met, True, 3, {}, 21) is True


if __name__ == "__main__":
    failures = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except AssertionError as exc:
                failures += 1
                print(f"FAIL {name}: {exc}")
    sys.exit(1 if failures else 0)


def test_daiwa_runs_the_derby_not_the_oaks_on_turn_34():
    from career_bot.core.races import RacePlanner
    rp = RacePlanner(Path(__file__).resolve().parent.parent)
    st = {"data": {"chara_info": {"turn": 34, "card_id": 100901}, "race_condition_array": [{"program_id": 165}, {"program_id": 166}]}}
    assert rp.goal_program(st) == 166
    st["data"]["chara_info"]["card_id"] = 101801                       # anyone else: file order, unchanged
    assert rp.goal_program(st) in (0, 165, 166)
