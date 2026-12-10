"""MANT: a multi_item_use the server refuses (205) must not be re-sent as-is after the runner's reload
(live 2026-11-28 turn 46: the same 5-item batch 205'd 12 times, the career was given up and the
endless loop ended). Also: with Miracle Cure picked, no specific cure is sent beside it."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from career_bot.scenarios.mant_items import MantItemManager  # noqa: E402


class _RefusingClient:
    def __init__(self):
        self.sent = []

    def use_items(self, payload, turn):
        self.sent.append(sorted(int(p["item_id"]) for p in payload))
        raise RuntimeError("API error 205 on single_mode_free/multi_item_use: {}")


def _turn46():
    items = [{"item_id": 1202, "num": 1}, {"item_id": 1205, "num": 1}, {"item_id": 4103, "num": 1},
             {"item_id": 4201, "num": 2}, {"item_id": 2301, "num": 1}]
    chara = {"turn": 46, "vital": 40, "max_vital": 100, "motivation": 2,
             "chara_effect_id_array": [3, 5]}   # Skin Outbreak (Rich Hand Cream) + Migraine (no cure owned)
    return {"data": {"chara_info": chara, "free_data_set": {"user_item_info_array": items}}}


def test_a_refused_batch_is_not_resent_after_the_reload():
    im, client = MantItemManager(), _RefusingClient()
    for _ in range(5):                      # the runner reloads (reset_scoped_failures) after each 205
        im.use_items(client, _turn46(), {})
        im.reset_scoped_failures()
    assert 4201 in client.sent[0] and 4103 not in client.sent[0], client.sent
    assert len(client.sent) <= 2, client.sent        # then nothing is left to send this turn
    assert len(set(map(tuple, client.sent))) == len(client.sent), client.sent   # never the same batch twice


def test_the_next_turn_may_try_the_items_again():
    im, client = MantItemManager(), _RefusingClient()
    im.use_items(client, _turn46(), {})
    im.reset_scoped_failures()
    nxt = _turn46()
    nxt["data"]["chara_info"]["turn"] = 47
    im.use_items(client, nxt, {})
    assert 4201 in client.sent[-1], client.sent


if __name__ == "__main__":
    test_a_refused_batch_is_not_resent_after_the_reload()
    test_the_next_turn_may_try_the_items_again()
    print("PASS")
