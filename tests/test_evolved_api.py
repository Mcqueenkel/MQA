"""Evolved-skill endpoints: GET /api/evolved_skills joins the owned cards with the master-data
evolved skills; POST /api/evolved_skills/upgrade spends items, so it must refuse without confirm,
refuse during a run, and send card/skill_upgrade exactly once."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

import main

EVOLVED = {
    "100101211": {"card_id": 100101, "rank": 3, "base_skill_id": 200012, "name": "Evolved A",
                  "effect": "does things", "conditions": [{"id": 1, "num": 1, "sub_num": 1, "text": "Win"}]},
    "999999211": {"card_id": 999999, "rank": 5, "base_skill_id": 1, "name": "Not owned",
                  "effect": "", "conditions": []},
}
BODY = {"card_id": 100101, "skill_id": 200012, "skill_level": 1, "new_skill_level": 2}


class FakeClient:
    def __init__(self, cards=()):
        self.cards = list(cards)
        self.calls = []

    def call(self, ep, args=None):
        self.calls.append((ep, args))
        return {"data": {"card_list": self.cards}}

    def call_once(self, ep, args=None):
        self.calls.append((ep, args))
        return {"data": {"data": {"card_data": {"card_id": args["card_id"]}, "item_data_array": [{"item_id": 1}]}}}

    skill_upgrade = main.UmaClient.skill_upgrade     # the real method, so the endpoint's real path runs


class FakeRunner:
    def __init__(self, running):
        self.running = running

    def snapshot(self):
        return {"running": self.running}


def _with(client, evolved=None, running=False):
    """Patch main's globals; returns the restore function."""
    saved = (main.active_client, main.career_runner, main.backend_loop_thread)
    main.active_client = client
    main.career_runner = FakeRunner(running)
    main.backend_loop_thread = None
    if evolved is not None:
        main.reference_data.evolved_skills = lambda: evolved   # instance attr shadows the class one

    def restore():
        main.active_client, main.career_runner, main.backend_loop_thread = saved
        main.reference_data.__dict__.pop("evolved_skills", None)
    return restore


def test_get_needs_login():
    restore = _with(None)
    try:
        r = TestClient(main.app).get("/api/evolved_skills").json()
        assert r == {"success": False, "detail": "Not logged in"}
    finally:
        restore()


def test_get_empty_data_tells_user_to_update():
    fake = FakeClient()
    restore = _with(fake, evolved={})
    try:
        r = TestClient(main.app).get("/api/evolved_skills").json()
        assert r["success"] is True and r["skills"] == [] and "restart" in r["detail"]
        assert fake.calls == []
    finally:
        restore()


def test_get_joins_owned_card():
    fake = FakeClient([{"card_id": 100101, "talent_level": 3}, {"card_id": 100201}])
    restore = _with(fake, evolved=EVOLVED)
    try:
        r = TestClient(main.app).get("/api/evolved_skills").json()
        assert r["success"] is True
        assert fake.calls == [("load/index", {"adid": ""})]
        assert len(r["skills"]) == 1                     # the unowned card's skill is left out
        s = r["skills"][0]
        assert s["evolved_skill_id"] == 100101211 and s["card_id"] == 100101
        assert s["name"] == "Evolved A" and s["rank"] == 3 and s["base_skill_id"] == 200012
        assert s["conditions"] == EVOLVED["100101211"]["conditions"]
        assert s["awakening_level"] == 3 and s["unlocked_rank"] is True

        fake.cards = [{"card_id": 100101, "talent_level": 2}]
        assert TestClient(main.app).get("/api/evolved_skills").json()["skills"][0]["unlocked_rank"] is False
        fake.cards = [{"card_id": 100101}]               # level unknown -> None, not a guess
        s = TestClient(main.app).get("/api/evolved_skills").json()["skills"][0]
        assert s["awakening_level"] is None and s["unlocked_rank"] is None
    finally:
        restore()


def test_post_needs_login():
    restore = _with(None)
    try:
        r = TestClient(main.app).post("/api/evolved_skills/upgrade", json=dict(BODY, confirm=True)).json()
        assert r == {"success": False, "detail": "Not logged in"}
    finally:
        restore()


def test_post_without_confirm_sends_nothing():
    fake = FakeClient()
    restore = _with(fake)
    try:
        r = TestClient(main.app).post("/api/evolved_skills/upgrade", json=BODY).json()
        assert r["success"] is False and "spends items" in r["detail"] and "unverified" in r["detail"]
        assert fake.calls == []
    finally:
        restore()


def test_post_with_confirm_sends_exactly_once():
    fake = FakeClient()
    restore = _with(fake)
    try:
        r = TestClient(main.app).post("/api/evolved_skills/upgrade", json=dict(BODY, confirm=True)).json()
        assert fake.calls == [("card/skill_upgrade", BODY)]
        assert r == {"success": True, "card_data": {"card_id": 100101}, "item_data_array": [{"item_id": 1}]}
    finally:
        restore()


def test_post_error_is_not_retried():
    class Failing(FakeClient):
        def call_once(self, ep, args=None):
            self.calls.append((ep, args))
            raise RuntimeError("API error 102 on card/skill_upgrade")
    fake = Failing()
    restore = _with(fake)
    try:
        r = TestClient(main.app).post("/api/evolved_skills/upgrade", json=dict(BODY, confirm=True)).json()
        assert r["success"] is False and "102" in r["detail"]
        assert len(fake.calls) == 1
    finally:
        restore()


def test_post_refused_while_running():
    fake = FakeClient()
    restore = _with(fake, running=True)
    try:
        r = TestClient(main.app).post("/api/evolved_skills/upgrade", json=dict(BODY, confirm=True)).json()
        assert r["success"] is False and "runner is active" in r["detail"]
        assert fake.calls == []
    finally:
        restore()


def test_post_rejects_values_the_real_client_never_sends():
    fake = FakeClient()
    restore = _with(fake)
    try:
        for bad in ({"confirm": "yes"}, {"confirm": 1}, {"card_id": -5}, {"skill_id": 0},
                    {"skill_level": "1"}, {"new_skill_level": 2 ** 40}, {"card_id": True}):
            r = TestClient(main.app).post("/api/evolved_skills/upgrade", json={**BODY, "confirm": True, **bad})
            assert r.status_code == 422, (bad, r.status_code)
        assert fake.calls == []
    finally:
        restore()


def test_post_refused_while_another_upgrade_is_in_flight():
    fake = FakeClient()
    restore = _with(fake)
    main._skill_upgrade_lock.acquire()
    try:
        r = TestClient(main.app).post("/api/evolved_skills/upgrade", json=dict(BODY, confirm=True)).json()
        assert r["success"] is False and "in progress" in r["detail"] and fake.calls == []
    finally:
        main._skill_upgrade_lock.release()
        restore()
    assert main._skill_upgrade_lock.acquire(blocking=False)      # and a finished one frees it
    main._skill_upgrade_lock.release()


def test_post_says_so_when_the_outcome_is_unknown():
    class Dropped(FakeClient):
        def call_once(self, ep, args=None):
            self.calls.append((ep, args))
            raise RuntimeError("Network error on card/skill_upgrade: timed out")
    fake = Dropped()
    restore = _with(fake)
    try:
        r = TestClient(main.app).post("/api/evolved_skills/upgrade", json=dict(BODY, confirm=True)).json()
        assert r["success"] is False and "outcome unknown" in r["detail"] and len(fake.calls) == 1
    finally:
        restore()


def test_get_sends_nothing_while_running():
    # load/index on the client a career is using would break the run's session sequence
    fake = FakeClient()
    restore = _with(fake, evolved={"100101111": {"card_id": 100101, "rank": 3}}, running=True)
    try:
        r = TestClient(main.app).get("/api/evolved_skills").json()
        assert r["success"] is False and fake.calls == []
    finally:
        restore()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("test_evolved_api: OK")
