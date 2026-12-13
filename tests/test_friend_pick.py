import main
from discord_remote import build_run_body


def test_pick_friend(monkeypatch):
    monkeypatch.setattr(main, "support_map", {"1": {"name": "Alpha"}, "2": {"name": "Beta (Wit)"},
                                              "3": {"name": "Gamma"}, "9": {"name": "Beta"}})
    monkeypatch.setattr(main, "chara_map", {"100": "Gamma"})
    offered = {11: {"support_card_id": 2, "limit_break_count": 2},
               12: {"support_card_id": 2, "limit_break_count": 4},
               13: {"support_card_id": 1, "limit_break_count": 4},
               14: {"support_card_id": 3, "limit_break_count": 4}}
    # best-ranked card wins, higher limit break breaks the tie
    assert main.pick_friend(offered, [2, 1], [5], 0) == (12, 2, (0, -4))
    # same character as a deck card (9 = "Beta") is skipped; same character as the trainee too
    assert main.pick_friend(offered, [2, 3, 1], [9], 100) == (13, 1, (2, -4))
    assert main.pick_friend(offered, [7], [], 0) is None


def test_run_body_without_friend_pick():
    sess = {"selection": {"trainee": {"id": 103102}, "deck": {"id": 7, "cards": [{"id": 1}]},
                          "veterans": [{"instance_id": 1}, {"instance_id": 2}]}}
    body = build_run_body(sess, "P", 3, friend_pref=[30101], follow=True)
    assert body["friend_viewer_id"] == 0 and body["friend_pref"] == [30101] and body["follow_lender"]
