"""Evolved skills (the client's "skill upgrade", 1 Dec 2026 update).

An evolved skill replaces the gold a trainee card unlocks at awakening level 3 or 5, and sits in a
skill group of its own. Three things are covered:
  1. skill_upgrade_progress reads the per-condition progress the server sends in chara_info.
  2. synthesize_evolved_skills writes data/evolved_skills.json, and writes nothing from a
     pre-update master.mdb (so a stale mdb never replaces a good file with an empty one).
  3. SkillBuyer counts an owned evolved skill as owning its base gold, and never offers an evolved
     skill as a purchase.

Run:
    python tests/test_evolved_skills.py
    python -m pytest tests/test_evolved_skills.py
"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from career_bot.core import master_data  # noqa: E402
from career_bot.core.data_store import DataStore  # noqa: E402
from career_bot.core.skills import SkillBuyer, skill_upgrade_progress  # noqa: E402

EVOLVED, GOLD, WHITE = 100101111, 201351, 201352     # Gluttonous Ruler <- Gourmand (gold) / its white


# --- 1. progress ---------------------------------------------------------------------------------

def test_progress_rows():
    chara = {"skill_upgrade_info_array": [
        {"condition_id": 10010101, "total_count": 600, "current_count": 450},
        {"condition_id": 10010102, "total_count": 3, "current_count": 3},
        {"condition_id": 10010103, "total_count": 1, "current_count": 2},
        {"condition_id": 10010104, "total_count": 0, "current_count": 0},
    ]}
    assert skill_upgrade_progress(chara) == [
        {"condition_id": 10010101, "current": 450, "total": 600, "done": False},
        {"condition_id": 10010102, "current": 3, "total": 3, "done": True},
        {"condition_id": 10010103, "current": 2, "total": 1, "done": True},
        {"condition_id": 10010104, "current": 0, "total": 0, "done": False},   # no target = not done
    ]


def test_progress_is_empty_without_the_array():
    assert skill_upgrade_progress(None) == []
    assert skill_upgrade_progress({}) == []
    assert skill_upgrade_progress({"skill_upgrade_info_array": None}) == []


# --- 2. data/evolved_skills.json -----------------------------------------------------------------

def _master(descriptions):
    return {
        "tables": {
            "skill_upgrade_description": descriptions,
            "skill_upgrade_condition": [
                {"id": 10010102, "description_id": 100101111, "num": 2, "sub_num": 1},
                {"id": 10010101, "description_id": 100101111, "num": 1, "sub_num": 1},
                {"id": 99999999, "description_id": 555, "num": 1, "sub_num": 1},
            ],
            "available_skill_set": [
                {"id": 2, "available_skill_set_id": 100101, "skill_id": WHITE, "need_rank": 0},
                {"id": 12, "available_skill_set_id": 100101, "skill_id": GOLD, "need_rank": 3},
                {"id": 14, "available_skill_set_id": 100101, "skill_id": 200511, "need_rank": 5},
            ],
        },
        "text": {
            "cat_47_text": [{"index": EVOLVED, "text": "Gluttonous Ruler"}, {"index": GOLD, "text": "Gourmand"}],
            "cat_48_text": [{"index": EVOLVED, "text": "Recover endurance."}],
            "cat_290_text": [{"index": 10010101, "text": "Attain at least 600 Stamina"},
                             {"index": 10010102, "text": "Obtain at least 3 skills"}],
        },
    }


def _tmp_base():
    base = tempfile.mkdtemp()
    os.makedirs(os.path.join(base, "data"))
    return base


def test_synthesize_writes_the_entry():
    base = _tmp_base()
    result = master_data.synthesize_evolved_skills(base, _master(
        [{"id": 100101111, "card_id": 100101, "rank": 3, "skill_id": EVOLVED, "start_date": 1}]))
    assert result == {"file": "evolved_skills.json", "skills": 1}
    with open(os.path.join(base, "data", "evolved_skills.json"), encoding="utf-8") as fh:
        written = json.load(fh)
    assert written == {str(EVOLVED): {
        "card_id": 100101,
        "rank": 3,
        "base_skill_id": GOLD,
        "base_skill_name": "Gourmand",
        "name": "Gluttonous Ruler",
        "effect": "Recover endurance.",
        "conditions": [
            {"id": 10010101, "num": 1, "sub_num": 1, "text": "Attain at least 600 Stamina"},
            {"id": 10010102, "num": 2, "sub_num": 1, "text": "Obtain at least 3 skills"},
        ],
    }}
    assert DataStore(base).evolved_skills() == written


def test_synthesize_keeps_the_file_when_the_mdb_predates_the_update():
    base = _tmp_base()
    path = os.path.join(base, "data", "evolved_skills.json")
    assert master_data.synthesize_evolved_skills(base, _master([]))["skills"] == 0
    assert master_data.synthesize_evolved_skills(base, {"tables": {}, "text": {}})["skills"] == 0
    assert not os.path.exists(path)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write('{"1": {"base_skill_id": 2}}')
    master_data.synthesize_evolved_skills(base, _master([]))
    with open(path, encoding="utf-8") as fh:
        assert json.load(fh) == {"1": {"base_skill_id": 2}}


def test_missing_file_reads_as_empty():
    assert DataStore(_tmp_base()).evolved_skills() == {}


# --- 3. the skill buyer --------------------------------------------------------------------------

class _Store:
    def __init__(self, evolved):
        self._evolved = evolved

    def skill_data(self):
        return {
            str(GOLD): {"name": "Gourmand", "rarity": 2, "group_id": 20135, "grade_value": 508,
                        "need_skill_point": 180, "tags": []},
            str(WHITE): {"name": "Eat Fast", "rarity": 1, "group_id": 20135, "grade_value": 217,
                         "need_skill_point": 160, "tags": []},
            str(EVOLVED): {"name": "Gluttonous Ruler", "rarity": 6, "group_id": 10010111,
                           "grade_value": 633, "need_skill_point": 0, "tags": []},
        }

    def evolved_skills(self):
        return self._evolved


class _Client:
    def __init__(self):
        self.sent = []

    def gain_skills(self, payload, turn, retry_205=3):
        self.sent.append(payload)
        return {"data": {"chara_info": {"turn": turn}}}


def _buyer(evolved):
    return SkillBuyer("/__nope__", data_store=_Store(evolved))


def _chara(owned):
    return {"turn": 30, "skill_point": 2000,
            "skill_array": [{"skill_id": sid, "level": 1} for sid in owned],
            "skill_tips_array": [{"group_id": 20135, "rarity": 2, "level": 0},
                                 {"group_id": 10010111, "rarity": 6, "level": 0}]}


def test_owned_evolved_skill_counts_as_its_base_gold():
    sb = _buyer({str(EVOLVED): {"base_skill_id": GOLD}})
    assert sb._candidates(_chara([EVOLVED, WHITE]), {}) == []
    # ...and the last gate before the request refuses it too
    client, chara = _Client(), _chara([EVOLVED, WHITE])
    item = {"skill_id": GOLD, "cost": 180}
    _, bought = sb._buy_batch(client, {"data": {"chara_info": chara}}, [item], 30)
    assert bought == 0 and client.sent == []
    assert item["preflight_error"] == "already_owned_tier"


def test_base_gold_is_still_offered_without_the_evolved_skill(monkeypatch):
    from career_bot.core import skills
    monkeypatch.setattr(skills, "NO_AWAKENING_GOLDS", False)   # off by default since 2026-12-10
    sb = _buyer({str(EVOLVED): {"base_skill_id": GOLD}})
    assert [c["skill_id"] for c in sb._candidates(_chara([WHITE]), {})] == [GOLD]


def test_empty_map_changes_nothing():
    sb = _buyer({})
    assert sb.evolved_base == {}
    assert [c["skill_id"] for c in sb._candidates(_chara([EVOLVED, WHITE]), {})] == [GOLD]


def test_evolved_skill_is_never_a_purchase():
    sb = _buyer({})
    assert all(EVOLVED not in ids for ids in sb.group_to_skill_ids.values())
    assert EVOLVED not in [c["skill_id"] for c in sb._candidates(_chara([]), {})]


def test_progress_is_printed_only_when_it_changes(capsys=None):
    import contextlib
    import io
    import threading
    from types import SimpleNamespace
    from career_bot.runner import CareerRunner

    r = CareerRunner.__new__(CareerRunner)
    r.lock, r.status = threading.Lock(), {}
    r.data_store = SimpleNamespace(evolved_skills=lambda: {
        "1": {"name": "Gluttonous Ruler", "conditions": [{"id": 11, "text": "Attain at least 600 Stamina"}]}})

    def say(turn, rows):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            r._log_evolved_progress({"turn": turn, "skill_upgrade_info_array": rows})
        return out.getvalue()

    assert "no progress reported" in say(1, [])
    assert say(2, []) == ""                                              # once, not every turn
    row = {"condition_id": 11, "total_count": 600, "current_count": 300}
    assert "Gluttonous Ruler: Attain at least 600 Stamina [300/600]" in say(3, [row])
    assert say(4, [row]) == ""
    out = say(5, [dict(row, current_count=600), {"condition_id": 99, "total_count": 2, "current_count": 0}])
    assert "[600/600 DONE]" in out and "condition 99 [0/2]" in out
    assert r.status["log"][-1]["action"] == "evolved_skill"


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
