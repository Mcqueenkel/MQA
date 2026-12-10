"""Career start: the current_succession_rank_point the server accepted is saved per account + parent
pair (uma_runtime/succession_points.json), so a restart no longer re-sweeps ~50 start calls for parents
it already knows (live, 2026-10-20: estimate 151, accepted 174 after ~50 starts, two of them 208 busy).
The never-effective force-delete before the sweep is gone (10 of 10 captured attempts were refused).

Run:
    python tests/test_succession_saved.py
    python -m pytest tests/test_succession_saved.py
"""
import json
import os
import sys
import tempfile
from contextlib import contextmanager, nullcontext
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import main  # noqa: E402


@contextmanager
def _fresh(client=None, **extra):
    """Temp runtime dir, empty caches, the given client logged in."""
    names = dict(dict(active_client=client, _succession_rank_point_cache={}, _succession_saved=None,
                      _exiting=False), **extra)
    originals = {n: getattr(main, n) for n in names}
    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"UMA_RUNTIME_DIR": tmp}):
        try:
            for n, v in names.items():
                setattr(main, n, v)
            yield tmp
        finally:
            for n, v in originals.items():
                setattr(main, n, v)


def test_learned_value_survives_a_restart_and_stays_per_account():
    with _fresh(SimpleNamespace(viewer_id=123)) as tmp:
        main._remember_succession_point((1845, 2188), 174)
        saved = json.load(open(os.path.join(tmp, "succession_points.json"), encoding="utf-8"))
        assert saved == {"123:1845:2188": 174}
        main._succession_rank_point_cache, main._succession_saved = {}, None      # "restart"
        assert main._learned_succession_point((1845, 2188)) == 174
        main.active_client = SimpleNamespace(viewer_id=456)                      # other account
        assert main._learned_succession_point((1845, 2188)) is None
        main.active_client = None                                                # not logged in
        main._remember_succession_point((1, 2), 99)
        assert json.load(open(os.path.join(tmp, "succession_points.json"), encoding="utf-8")) == saved


def test_the_saved_value_beats_the_estimate():
    with _fresh(SimpleNamespace(viewer_id=123), active_parent_rank_points={}):
        req = SimpleNamespace(parent_id_1=1845, parent_id_2=2188, rental_trained_chara_id=0)
        assert main.selected_succession_rank_point(req) == 0                     # no data: estimate 0
        main._remember_succession_point((1845, 2188), 174)
        main._succession_rank_point_cache = {}
        assert main.selected_succession_rank_point(req) == 174


def test_sweep_walks_out_from_the_estimate_before_the_old_fallbacks():
    order = main._succession_sweep_candidates(151, 1008)
    assert order[:3] == [151, 152, 150]
    assert order.index(174) == 2 * 23 - 1                                       # +23: 45 tries after it
    assert order.index(1008) > order.index(191) and order.index(0) > order.index(111)   # after est +/- 40
    assert len(order) == len(set(order)) and min(order) >= 0
    assert order.index(192) == 81 and order.index(231) == 120 < order.index(1008)   # then up to est +80


def test_grandmasters_sweep_climbs_before_it_walks_below():
    # 2026-12-09: all 30 accepted Grandmasters values sat 5..80 above the estimate.
    order = main._succession_sweep_candidates(151, 1008, up_first=True)
    assert order[:4] == [151, 152, 153, 154]
    assert order.index(182) == 31 and order.index(231) == 80 and order[81] == 150
    assert order.index(111) == 120 < order.index(1008) and len(order) == len(set(order))


def test_a_pair_accepted_for_one_trainee_moves_to_the_next_by_their_own_links():
    members = {1001: {1, 2}, 1002: {1, 2}, 1003: {2}, 1004: {1, 3}, 1005: {3}, 1006: {2}}
    points = {1: 5, 2: 7, 3: 11}
    family = {
        11: {"card_id": 100201, "succession_chara_array": [{"position_id": 10, "card_id": 100301},
                                                           {"position_id": 20, "card_id": 100501}]},
        22: {"card_id": 100401, "succession_chara_array": [{"position_id": 10, "card_id": 100601},
                                                           {"position_id": 20, "card_id": 100301}]},
    }
    with _fresh(SimpleNamespace(viewer_id=123), active_parent_rank_points=family,
                _relation_members=members, _relation_points=points, _g1_saddle_ids=set()):  # no formula
        assert main._trainee_affinity(100101, 11, 22) == 12 + 5 + 7   # T-P1, T-P2, T-P1-G11 (the other triples share nothing)
        assert main._trainee_affinity(100701, 11, 22) == 0                    # no shared groups
        main._remember_succession_point((22, 11), 200, trainee=100701)        # other trainee, either order
        req = SimpleNamespace(parent_id_1=11, parent_id_2=22, rental_trained_chara_id=0, card_id=100101)
        assert main.selected_succession_rank_point(req) == 200 - 0 + 24
        main._remember_succession_point((11, 22), 231, trainee=100101)        # its own value wins after
        assert main.selected_succession_rank_point(req) == 231


class _Client:
    """Accepts exactly one succession value; records every finish/close call."""
    def __init__(self, accept):
        self.viewer_id = 123
        self.tp_info = {"current_tp": 100, "max_tp": 100}
        self.current_scenario_id = 0
        self.accept, self.sent, self.deletes = accept, [], []

    def call(self, endpoint, payload=None):
        return {"data": {"tp_info": dict(self.tp_info), "item_list": [{"item_id": 59, "number": 1000}]}}

    def refresh_cached_account_state(self, data):
        pass

    def pre_single_mode(self, _excluded):
        return {"data": {}}

    def start_career(self, **kw):
        self.sent.append(kw["succession_rank_point"])
        if kw["succession_rank_point"] != self.accept:
            raise RuntimeError("API error 102 on single_mode_free/start: {}")
        return {"data": {"chara_info": {"card_id": 100101, "turn": 1}}}

    def probing_102(self):
        return nullcontext()

    def load_career(self):
        raise RuntimeError("API error 102 on single_mode_free/load: {}")    # no active career

    def finish_career(self, **kw):
        self.deletes.append(kw)

    def close_career(self, **kw):
        self.deletes.append(kw)

    def reset_circuit(self):
        pass


def _request():
    return main.RunCareerRequest(
        card_id=100101, support_card_ids=[1, 2, 3, 4, 5, 6], friend_viewer_id=99, friend_card_id=77,
        parent_id_1=1845, parent_id_2=2188, scenario_id=4, use_tp=30, tp_recovery_mode="off", run_count=0)


def test_start_sweeps_without_deleting_anything_then_starts_first_try_next_time():
    client = _Client(accept=174)
    env = dict(active_account=None, active_dashboard_data=None, active_start_state={},
               validate_start_selection=lambda _r: None, dna_sleep=lambda *a, **k: None,
               server_sleep=lambda *a, **k: None, active_parent_rank_points={})
    with _fresh(client, **env):
        with patch.object(main, "_succession_affinity_point", lambda a, b: 151):
            first = main.start_career_from_request(_request())
            assert first["success"] is True, first
            assert client.deletes == [], client.deletes          # no force-delete on a clean slot
            assert client.sent[-1] == 174 and len(client.sent) == 2 + 46
            main._succession_rank_point_cache, main._succession_saved = {}, None   # MQA restarted
            client.sent.clear()
            again = main.start_career_from_request(_request())
            assert again["success"] is True and client.sent == [174]           # first try


class _BusyClient(_Client):
    """Answers 208 (busy) the first time the accepted value is sent, like the live 2026-10-29 sweep."""
    def __init__(self, accept):
        super().__init__(accept)
        self.busy_once = {accept}

    def start_career(self, **kw):
        v = kw["succession_rank_point"]
        if v in self.busy_once:
            self.busy_once.discard(v)
            self.sent.append(v)
            raise RuntimeError("API error 208 on single_mode_free/start: {}")
        return super().start_career(**kw)


def test_a_value_answered_busy_is_tried_again_later():
    client = _BusyClient(accept=174)
    env = dict(active_account=None, active_dashboard_data=None, active_start_state={},
               validate_start_selection=lambda _r: None, dna_sleep=lambda *a, **k: None,
               server_sleep=lambda *a, **k: None, active_parent_rank_points={})
    with _fresh(client, **env):
        with patch.object(main, "_succession_affinity_point", lambda a, b: 151):
            started = main.start_career_from_request(_request())
    assert started["success"] is True, started
    assert client.sent.count(174) == 2 and client.sent[-1] == 174


def test_the_sweep_stops_when_mqa_is_shutting_down():
    client = _Client(accept=174)
    env = dict(active_account=None, active_dashboard_data=None, active_start_state={},
               validate_start_selection=lambda _r: None, dna_sleep=lambda *a, **k: None,
               server_sleep=lambda *a, **k: None, active_parent_rank_points={}, _exiting=True)
    with _fresh(client, **env):
        with patch.object(main, "_succession_affinity_point", lambda a, b: 151):
            started = main.start_career_from_request(_request())
    assert started["success"] is False and 174 not in client.sent and len(client.sent) == 2


def test_a_refused_guest_parent_start_stops_without_a_sweep():
    # Live 2026-11-12: 86 refused starts in 12 minutes, every one with guest 2381 from LtChaos.
    client = _Client(accept=174)
    env = dict(active_account=None, active_dashboard_data=None, active_start_state={},
               validate_start_selection=lambda _r: None, dna_sleep=lambda *a, **k: None,
               server_sleep=lambda *a, **k: None, active_parent_rank_points={},
               guest_copy_to_rental=lambda _r: None, resolve_guest_parent=lambda v, t, *_a: (v, t, None))
    req = _request()
    req.rental_viewer_id, req.rental_trained_chara_id = 100000000003, 2381
    with _fresh(client, **env):
        with patch.object(main, "_succession_affinity_point", lambda a, b: 151):
            started = main.start_career_from_request(req)
    assert started["success"] is False and started["fatal_start"] is True, started
    assert "2381" in started["detail"] and len(client.sent) == 2, client.sent   # first try + wait-retry


def test_refused_values_are_skipped_next_time_and_the_value_is_saved_per_trainee():
    # Live 2026-11-13: parents 2707+1956 took 178 for Bakushin but refused it for Ines Fujin.
    client = _Client(accept=174)
    env = dict(active_account=None, active_dashboard_data=None, active_start_state={},
               validate_start_selection=lambda _r: None, dna_sleep=lambda *a, **k: None,
               server_sleep=lambda *a, **k: None, active_parent_rank_points={})
    with _fresh(client, **env) as tmp:
        with patch.object(main, "_succession_affinity_point", lambda a, b: 151):
            main._remember_refused_succession_point((1845, 2188), 100101, 152)
            main._remember_refused_succession_point((1845, 2188), 100101, 150)
            started = main.start_career_from_request(_request())
        assert started["success"] is True, started
        assert 152 not in client.sent[2:] and 150 not in client.sent[2:], client.sent
        saved = json.load(open(os.path.join(tmp, "succession_points.json"), encoding="utf-8"))
        assert saved == {"123:1845:2188:100101": 174}, saved          # refused list dropped once found
        main._succession_rank_point_cache = {}
        assert main._learned_succession_point((1845, 2188), 104101) is None   # another trainee: not reused


class _ThrottledClient(_Client):
    """Answers 208 to every sweep value; the 6th 208 trips the breaker (sticky circuit_trip_seen)."""
    circuit_trip_seen = False

    def start_career(self, **kw):
        self.sent.append(kw["succession_rank_point"])
        if len(self.sent) <= 2:
            raise RuntimeError("API error 102 on single_mode_team/start: {}")
        if len(self.sent) >= 8:
            self.circuit_trip_seen = True
        raise RuntimeError("API error 208 on single_mode_team/start: {}")


def test_the_sweep_stops_when_its_208s_trip_the_breaker():
    # Live 2026-11-13: the sweep went on after each 5-minute cooldown and tripped the breaker 3 times.
    client = _ThrottledClient(accept=174)
    env = dict(active_account=None, active_dashboard_data=None, active_start_state={},
               validate_start_selection=lambda _r: None, dna_sleep=lambda *a, **k: None,
               server_sleep=lambda *a, **k: None, active_parent_rank_points={})
    with _fresh(client, **env):
        with patch.object(main, "_succession_affinity_point", lambda a, b: 151):
            started = main.start_career_from_request(_request())
    assert started["success"] is False and started["fatal_start"] is True, started
    assert "208" in started["detail"] and len(client.sent) == 8, client.sent


def test_deck_slot_zero_stops_before_any_start_or_tp_spend():
    # Live 2026-11-12: a loop resumed an in-game career whose cards match no saved deck -> deck 0.
    client = _Client(accept=174)
    client.tp_info = {"current_tp": 0, "max_tp": 100}       # a refill would be needed
    client.recovery_tp = client.use_recovery_item = lambda *a, **k: (_ for _ in ()).throw(AssertionError("spent"))
    env = dict(active_account=None, active_dashboard_data=None, active_start_state={},
               validate_start_selection=lambda _r: None, dna_sleep=lambda *a, **k: None,
               server_sleep=lambda *a, **k: None, active_parent_rank_points={})
    req = _request()
    req.deck_id, req.tp_recovery_mode = 0, "item_then_jewels"
    with _fresh(client, **env):
        started = main.start_career_from_request(req)
    assert started["success"] is False and started["fatal_start"] is True, started
    assert client.sent == [], client.sent


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS {name}")


def test_formula_counts_trainee_links_and_g1_wins_x3():
    """Fitted 2026-12-09 on 77 accepted starts (exact on 40, every Grandmasters family): trainee links,
    no triple for a grandparent that is the trainee's own chara, only G1 wins and those x3, minus 49."""
    def uma(card, wins, gps=()):
        return {"card_id": card, "win_saddle_id_array": wins,
                "succession_chara_array": [dict(g, position_id=pos) for pos, g in zip((10, 20), gps)]}
    p1 = uma(100201, [10, 11, 99], (uma(100101, [10]), uma(100401, [11, 99])))
    p2 = uma(100301, [10, 99], (uma(100401, [10]), uma(100501, [])))
    members = {1001: {"A", "B"}, 1002: {"A", "B"}, 1003: {"A"}, 1004: {"B"}, 1005: set()}
    with _fresh(active_parent_rank_points={1: p1, 2: p2}, _relation_members=members,
                _relation_points={"A": 30, "B": 2}, _g1_saddle_ids={10, 11}):
        # relations 32 + 30 + 30, triple (1001,1002,1004) 2, the 1001 grandparent's triple skipped;
        # G1 shared: P1-P2 1, P1-G11 1, P1-G12 1, P2-G21 1, P2-G22 0 -> 4 x 3; saddle 99 is not a G1
        assert main._succession_formula_point(100101, 1, 2) == 32 + 30 + 30 + 2 + 12 - 49
        assert main._succession_formula_point(0, 1, 2) is None
