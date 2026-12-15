"""PS-derived Grandmasters rules: T77 legacy, goddess-card fragment colour, Godolphin card payout,
gold/white hint pricing, aptitude-weighted skill grade, stat value above 1200."""
from career_bot.scenarios.grandmasters import GrandmastersStrategy, DARLEY, GODOLPHIN, BYERLEY
from career_bot.core.skills import SkillBuyer
from career_bot.core.value_model import G


def _gm(levels, board=()):
    g = GrandmastersStrategy.__new__(GrandmastersStrategy)
    g._gm_set_target = None
    g._event_data = {"venus_data_set": {
        "venus_chara_info_array": [{"chara_id": c, "venus_level": l} for c, l in levels.items()],
        "spirit_info_array": [{"spirit_num": n, "spirit_id": s} for n, s in board]}}
    return g


def _event(story, nums):
    return {"story_id": int(story), "event_contents_info": {
        "choice_array": [{"gain_select_id_index": n} for n in nums]}}


def test_legacy_takes_the_highest_lv4_goddess():
    g = _gm({DARLEY: 5, GODOLPHIN: 3, BYERLEY: 3})
    assert g.choose_from_event(_event(400005430, [1, 4, 6]), 77) == 0       # not option 4
    g = _gm({DARLEY: 4, GODOLPHIN: 5, BYERLEY: 3})
    assert g.choose_from_event(_event(400005430, [1, 3, 6]), 77) == 1       # Godolphin Lv5


def test_card_event_follows_the_target_goddess():
    g = _gm({DARLEY: 2, GODOLPHIN: 2, BYERLEY: 0})          # year 2: Byerley furthest behind
    assert g.choose_from_event(_event(830137003, [1, 2, 3]), 30) == 2
    g._gm_set_target = DARLEY
    assert g.choose_from_event(_event(830137003, [1, 2, 3]), 30) == 0


def test_godolphin_counts_normal_cards_only():
    g = GrandmastersStrategy.__new__(GrandmastersStrategy)
    data = {"venus_data_set": {"venus_spirit_active_effect_info_array": [
        {"chara_id": GODOLPHIN, "begin_turn": 40, "end_turn": 40}]}}
    chara = {"turn": 40, "support_card_array": [{"position": 1, "support_card_id": 30010},
                                                {"position": 3, "support_card_id": 30137}]}
    cmd = {"command_id": 101, "training_partner_array": [1, 3, 102]}
    assert g._godolphin_cards(cmd, data, chara, {}) == 1
    assert g._godolphin_cards(cmd, data, {**chara, "turn": 41}, {}) == 0
    assert g._godolphin_cards(cmd, data, chara, {"grandmasters_godolphin_cards": False}) == 0


def test_white_hint_and_aptitude():
    b = SkillBuyer.__new__(SkillBuyer)
    b.skill_to_group_id = {202552: 20255}
    b._tip_levels = {(20255, 1): 3}
    assert b._white_hint(202552) == 3
    b.skill_tags = {1: [101, 203], 2: [201], 3: []}
    b._apt = {101: 7, 201: 1, 203: 7}
    assert (b._rank_grade(1, 200), b._rank_grade(2, 217), b._rank_grade(3, 100)) == (220, 152, 100)


def test_stat_value_follows_the_game_table():
    # rating_formula._SCORE_TABLE differences: 1201 -> 7.9/pt, 1450->1500 = 571
    assert round(G(1201) - G(1200), 1) == 7.9
    assert round(G(1500) - G(1450)) == 571


def test_stat_value_rises_at_every_point():
    assert all(0 < G(x + 1) - G(x) < 20 for x in range(0, 2000))
