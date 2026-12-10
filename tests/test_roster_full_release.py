"""2511 on career start = trainee roster full: release the 50 newest unprotected trainees once,
retry, and never release a second batch before a start succeeds."""
import os
import sys

TESTS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(TESTS))
sys.path.insert(0, TESTS)

import main  # noqa: E402
from test_main_review_fixes import FakeClient, _start_env  # noqa: E402

E2511 = "API error 2511 on single_mode_free/start: {}"


def _roster():
    # ids 1..80, id N created on day N; 80 newest is locked, 79 is a parent, 78 a guest copy
    rows = [{"trained_chara_id": i, "create_time": f"2026-01-01 00:00:{i:02d}" if i < 60
             else f"2026-02-01 00:00:{i - 60:02d}", "is_locked": 0} for i in range(1, 81)]
    rows[79]["is_locked"] = 1
    rows[77]["use_type"] = 1
    return rows


class RosterClient(FakeClient):
    def __init__(self, start_errors):
        super().__init__(start_errors=start_errors)
        self.removed = []

    def call(self, endpoint, payload=None):
        res = super().call(endpoint, payload)
        res["data"]["trained_chara"] = _roster()
        return res

    def remove_trained_chara(self, ids):
        self.removed.append(list(ids))


def _start(client):
    req = main.RunCareerRequest(card_id=100101, support_card_ids=[1, 2, 3, 4, 5, 6], friend_viewer_id=99,
                                friend_card_id=77, parent_id_1=79, parent_id_2=11, scenario_id=4,
                                use_tp=30, run_count=0, deck_id=1)
    with _start_env(client):
        return main.start_career_from_request(req)


def test_releases_50_newest_unprotected_then_starts():
    main._roster_release_pending = False
    client = RosterClient([E2511])
    assert _start(client)["success"] is True
    assert client.start_calls == 2
    [ids] = client.removed
    assert len(ids) == 50
    assert not {80, 79, 78, 11} & set(ids)          # locked, both parents, guest copy kept
    assert ids == [77, 76, 75, 74, 73, 72, 71, 70, 69, 68, 67, 66, 65, 64, 63, 62, 61, 60] + list(range(59, 27, -1))
    assert main._roster_release_pending is False


def test_second_2511_stops_without_releasing_more():
    main._roster_release_pending = False
    client = RosterClient([E2511, E2511])
    r = _start(client)
    assert r["success"] is False and r["fatal_start"] is True
    r = _start(RosterClient([E2511]))                # the loop's next attempt
    assert r["fatal_start"] is True and "Nothing more was released" in r["detail"]
    assert len(client.removed) == 1
    main._roster_release_pending = False


if __name__ == "__main__":
    test_releases_50_newest_unprotected_then_starts()
    test_second_2511_stops_without_releasing_more()
    print("ok")
