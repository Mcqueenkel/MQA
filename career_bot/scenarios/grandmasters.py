"""Grandmasters (scenario_id 5): namespace ``single_mode_venus/*``, state block ``venus_data_set``.

Where this comes from, and how far to trust it:

- Endpoint and field NAMES: the client's request/response classes (Steam build of 30 Nov 2026).
- Turn numbers, spirit ids, effects and stat caps: master.mdb at res_ver 10008800.
- Nothing has been checked against a captured career yet. Each guess below says UNVERIFIED and says
  what a capture has to show. A career's own log carries a ``venus`` row per event (runner._debug),
  so the first real run answers most of them.

What the scenario adds to an ordinary career:

- Trainings hand out fragments (``venus_chara_command_info_array``: which facility gives which
  fragment this turn). Eight fragments merge into one goddess's Wisdom.
- ``spirit_use {current_turn}`` spends a ready Wisdom: a one-turn effect, and that goddess's level
  goes up, which makes her permanent bonus stronger.
- Its own races on turns 24 / 48 / 72 (Growth Race, WBC, SWBC) and the closing Grandmasters, run
  through ``venus_race_entry -> venus_race_start -> venus_race_end -> venus_race_out`` instead of
  the ordinary ``race_*`` calls. They take no program id.
"""
import os
from pathlib import Path

from career_bot.core.base import Decision
from career_bot.core import goal_solver, value_model
from career_bot.core.training_brain import (BaseTrainingStrategy, GROUP_OUTING_COMMAND_ID,
                                            PRE_EVENT_BANK_TURNS, RACE_VALUE_CAMP_TURNS,
                                            SUMMER_CAMP_TURNS, TRAINING_COMMANDS)

# The goddesses' own support card (master.mdb support_card_group: outings with 9040/9041/9042, one
# each). The card's own story uses its signature chara 9040, once Darley's outing is done.
ANCESTOR_CARD = 30137

# Ordinary home-screen states (the runner's own base set, plus 6 = minigame, which it recovers).
HOME_PLAYING_STATES = {1, 2, 3, 4, 5, 6}

DARLEY, GODOLPHIN, BYERLEY = 9040, 9041, 9042      # red, blue, yellow (text_data 295)
GODDESSES = (DARLEY, GODOLPHIN, BYERLEY)
GODDESS_NAMES = {DARLEY: "Darley", GODOLPHIN: "Godolphin", BYERLEY: "Byerley"}

# Goddess levels to reach by each year's closing race (turns 24 / 48 / 72). The race pays each
# goddess's bonus only when her level is at least the year's number; all three at 3 give Firm Course
# Menace. 50 careers (2026-12-02) made ~10 Wisdoms by turn 72, enough for 3/3/3, but the old
# Darley-heavy targets (D3/D5) left Byerley short in 27 of 50 at turn 72 while Darley 4-5 bought
# nothing (no gold skill in 37 careers). So each goddess is brought to the year level first.
YEAR_LEVEL_TARGETS = {1: {DARLEY: 1, GODOLPHIN: 1, BYERLEY: 1},
                      2: {DARLEY: 2, GODOLPHIN: 2, BYERLEY: 2},
                      3: {DARLEY: 3, GODOLPHIN: 3, BYERLEY: 3}}


def darley_test():
    """On only while uma_runtime/gm_darley_test exists: a 10-career test of holding Darley's Wisdom
    5 turns for the closing race and spending it before a goal race on that turn. Delete the file and
    the old behaviour is back on the next decision, no restart."""
    root = os.environ.get("UMA_RUNTIME_DIR") or Path(__file__).resolve().parents[2] / "uma_runtime"
    return (Path(root) / "gm_darley_test").exists()


def spirit_goddess(spirit_id):
    """The goddess a fragment or Wisdom belongs to (master.mdb single_mode_venus_spirit_group:
    spirit 1-6 -> 9040, 9-14 -> 9041, 17-22 -> 9042; a Wisdom carries the goddess id), else 0."""
    sid = int(spirit_id or 0)
    if sid in GODDESSES:
        return sid
    for base, goddess in ((1, DARLEY), (9, GODOLPHIN), (17, BYERLEY)):
        if base <= sid <= base + 5:
            return goddess
    return 0


def venus_board(venus_data_set):
    """{slot: spirit_id} of spirit_info_array (slots 1-8 fragments, 9-14 merges, 15 the Wisdom)."""
    return {int(s.get("spirit_num") or 0): int(s.get("spirit_id") or 0)
            for s in (venus_data_set or {}).get("spirit_info_array") or []}


def held_wisdom(venus_data_set):
    """The goddess whose Wisdom sits unused in slot 15, else 0."""
    sid = venus_board(venus_data_set).get(15, 0)
    return spirit_goddess(sid) if sid >= 9000 else 0


def wisdom_goddess(board):
    """Whose Wisdom eight fragments make. Live merges (career 2026-12-02, 11 Wisdoms): fragment 1's
    colour always climbs to crystal 13 and fragment 5's to crystal 14; equal colours give that
    goddess, else the one of the two with more of the eight fragments, a tie being a coin flip
    (seen both ways). Returns (goddess, or 0 while undecided; the candidates)."""
    first, fifth = spirit_goddess(board.get(1)), spirit_goddess(board.get(5))
    if not first or not fifth:
        return 0, [g for g in (first, fifth) if g]
    if first == fifth:
        return first, [first]
    counts = {g: sum(1 for n in range(1, 9) if spirit_goddess(board.get(n)) == g) for g in (first, fifth)}
    if counts[first] == counts[fifth]:
        return 0, [first, fifth]
    return max(counts, key=counts.get), [first, fifth]


def venus_levels(venus_data_set):
    return {int(r.get("chara_id") or 0): int(r.get("venus_level") or 0)
            for r in (venus_data_set or {}).get("venus_chara_info_array") or []}


def venus_year(turn):
    return 1 if turn <= 24 else 2 if turn <= 48 else 3 if turn <= 72 else 4


def _counted_levels(venus_data_set):
    """Goddess levels, counting a Wisdom already held as used."""
    levels = venus_levels(venus_data_set)
    held = held_wisdom(venus_data_set)
    if held:
        levels[held] = levels.get(held, 0) + 1
    return levels, held


def goddess_need(venus_data_set, turn):
    """{goddess: levels still missing for this year's target (after 72: for 3 each)}."""
    levels, _ = _counted_levels(venus_data_set)
    targets = YEAR_LEVEL_TARGETS[min(venus_year(turn), 3)]
    return {g: targets[g] - levels.get(g, 0) for g in GODDESSES}


def target_goddess(venus_data_set, turn, red_window=8):
    """Whose Wisdom the fragments being collected now should make: the goddess furthest below this
    year's level, so every goddess is paid at the year's closing race. Ties go to Darley inside
    `red_window` turns of that race (+35 race bonus), else Godolphin first in year 1 (the guide:
    hints and friendship early) and Byerley first in years 2-3 (rainbows when trainings are high).
    The red window gives Darley only while she still needs a level. Every need met: Darley.
    After turn 72: the lowest goddess still below 3 (Firm Course Menace), Byerley first, else Darley."""
    year = venus_year(turn)
    levels, held = _counted_levels(venus_data_set)
    if year > 3:
        low = [g for g in (BYERLEY, GODOLPHIN, DARLEY) if levels.get(g, 0) < 3]
        return min(low, key=lambda g: levels.get(g, 0)) if low else DARLEY
    need = goddess_need(venus_data_set, turn)
    red = year * 24 - turn <= red_window
    if red and held != DARLEY and need[DARLEY] > 0:
        return DARLEY
    if max(need.values()) <= 0:
        return DARLEY
    order = ((DARLEY, GODOLPHIN, BYERLEY) if red else
             (GODOLPHIN, DARLEY, BYERLEY) if year == 1 else (BYERLEY, GODOLPHIN, DARLEY))
    return max(order, key=lambda g: need[g])      # max keeps the first of equal needs


def venus_wisdom_ready(venus_data_set, turn):
    """True when a goddess's Wisdom is waiting to be used and no Wisdom effect is running this turn.

    spirit_info_array rows are {spirit_num (slot), spirit_id, effect_group_id}. Fragment ids are
    1-6 / 9-14 / 17-22 (stat + 0 / 8 / 16 for the three goddesses); a Wisdom carries the goddess's
    own id (9040 Darley Arabian, 9041 Godolphin Barb, 9042 Byerley Turk: text_data 295).
    UNVERIFIED: that a merged Wisdom shows up in this array under the goddess id. All eight base
    slots (spirit_num 1-8) holding a fragment is accepted as well, in case it doesn't; rows in
    higher slots are merged fragments and don't count toward the eight."""
    vds = venus_data_set or {}
    rows = [(int(s.get("spirit_num") or 0), int(s.get("spirit_id") or 0))
            for s in vds.get("spirit_info_array") or []]
    base_slots = {num for num, sid in rows if 1 <= num <= 8 and 0 < sid < 9000}
    if not (any(sid >= 9000 for _, sid in rows) or len(base_slots) == 8):
        return False
    return not any(int(e.get("begin_turn") or 0) <= turn <= int(e.get("end_turn") or 0)
                   for e in vds.get("venus_spirit_active_effect_info_array") or [])


class GrandmastersStrategy(BaseTrainingStrategy):
    scenario_id = 5

    # The trainee's career goals are the schedule, as in URA and Grand Live.
    RACE_POLICY = {**BaseTrainingStrategy.RACE_POLICY,
                   "goal_races_only": True, "scheduled_override": False, "optional_races": False,
                   "optional_race_guard": True}

    # Base 1200 + master.mdb single_mode_scenario id 5 (max_speed 300, max_stamina 200, max_pow 300,
    # max_guts 100, max_wiz 100), as [SPD, STA, PWR, GUT, WIT].
    DEFAULT_STAT_CAPS = (1500, 1400, 1500, 1300, 1300)

    # master.mdb single_mode_venus_sprace_data.turn_num: Growth Race, WBC, SWBC.
    VENUS_RACE_TURNS = (24, 48, 72)

    # Score for a training that hands out a fragment, and the extra when it is boosted. Scale: a stat
    # point scores 0.01 in _score_command_base, so 1.0 here is worth about 100 stat points.
    FRAGMENT_WEIGHT = 0.3
    FRAGMENT_BOOST_WEIGHT = 0.3
    # Steering (guide: "match fragment 1 and fragment 5"): a fragment of the set's goddess landing in
    # slot 1 or 5 earns KEY_SLOT_WEIGHT; in another slot it only helps the count that breaks a
    # 1-vs-5 disagreement. The wrong colour in slot 1 or 5 costs a little. Nothing is paid once a
    # fragment can no longer change the Wisdom (50 careers: 231 decided-set turns still paid).
    KEY_SLOT_WEIGHT = 1.5
    KEY_SLOT_MISS = 0.5
    COUNT_WEIGHT = 0.4
    # A Darley Wisdom made this close to a closing race waits for it (+35 race bonus, +50 energy).
    # The user's 2026-12-06 change is a 10-career test (see darley_test): hold 5 turns, not 3. Of 37
    # careers only 11-22% had a Darley waiting the turn before a closing race, and one finished 4-5
    # turns out was spent early.
    RED_HOLD_TURNS = 3
    RED_HOLD_TURNS_TEST = 5
    # Standing bonus for Wit training (the guide's deck is 2 Speed + 2 Wit), about 100 stat points
    # on the scale above, tuned so 2-3 rainbow Wit stacks win. 50 careers: top 10 averaged 1244 Wit
    # vs 1013 for the bottom 10, and replays lose 87-500 score when it is changed.
    WIT_COMMANDS = (106, 605)
    WIT_BONUS = 1.0
    # A sprint/mile trainee won every goal at 177-218 Stamina (50 careers, 2026-12-02): once Stamina
    # reaches this, it goes last in the career-goal emphasis (replay: about +137 score per career).
    STAMINA_FLOOR = 200
    # User's call (2026-12-09): little Stamina in Junior/Classic. Up to this turn Stamina goes last in the
    # emphasis, so a Stamina tile wins only on its own raw score; turns 37-48 keep the need-based rule so
    # a long goal at the end of Classic (Oguri Cap (Alt): 2500 m on turn 48) still gets its Stamina.
    STAMINA_LATE_TURN = 36
    SPRINT_EMPHASIS = {"speed": 0.3333, "power": 0.2667, "wit": 0.2, "guts": 0.1333, "stamina": 0.0667}
    # The finale is turn 78, so 77 is the last training: banked energy has no later use there.
    LAST_TRAINING_TURN = 77
    # A Godolphin/Byerley Wisdom held on a rest turn goes on a safe Wit training instead.
    WISDOM_WIT_MAX_FAIL = 10
    WISDOM_WIT_MIN_VITAL = 35
    # A rest is swapped for an ancestor outing only from this energy (an outing gives ~13 less).
    OUTING_FOR_REST_MIN_VITAL = 20
    # The learned value model (core/value_model.py): from this turn it may overrule the training
    # pick when another safe option is worth more than VM_MARGIN rank points at the projected
    # final stats, on at most VM_MAX_SWAPS turns per career. Env SWEEPY_AI_VALUE_MODEL=0 = off.
    # From turn 33 since 2026-12-03 (the user's call): a held-out replay of 27 Ines Fujin careers
    # gained +769 ±70 from 33 against +371 ±73 from 49 (Bakushin: +34 / +39, no change). The replay
    # can't see bonds, so before VM_BOND_FREE_TURN a swap never trains fewer unbonded partners.
    VM_FROM_TURN = 33
    VM_BOND_FREE_TURN = value_model.BOND_FREE_TURN
    VM_MARGIN = 100.0
    VM_MAX_SWAPS = 6
    # Ancestor outings: all done before turn 72. Taken on a mood drop, or once the turns left before
    # Races a trainee MUST run (user, 2026-12-07), as {chara_id: ((turn, program_id), ...)}. Oguri Cap:
    # 2 G1s between turn 49 and the summer camp (61): Osaka Hai (turn 54, turf 2000 m) and Victoria Mile
    # (turn 57, turf 1600 m), both A for her. Not Takarazuka/Yasuda: Hakodate Kinen is her goal on 60,
    # and the optional-race guard would drop anything within 2 turns of it.
    MUST_RACES = {1006: ((54, 3), (57, 5))}

    # 72 (camp and scenario races excluded) are down to the outings left plus this slack.
    OUTING_DEADLINE = 72
    OUTING_SLACK = 4
    CARD_OUTING_STEPS = 2       # ponytail: Throne's count; a step the card lacks stalls and is blocked

    def next_decision(self, state, preset):
        decision = self._next_decision(state, preset)
        try:
            self._vm_settle(decision)
        except Exception as exc:
            print(f"value model settle skipped: {exc}", flush=True)
        return decision

    def _vm_settle(self, decision):
        """Keep this turn's value-model row and swap only if the decision trains the recorded pick.
        The pick is scored before the rest, race, outing and Wisdom gates, so it often never runs."""
        p = getattr(decision, "payload", None) or {}
        turn = int(p.get("current_turn") or 0)
        rows = getattr(self, "_vm_rows", None) or {}
        if turn not in rows:
            return
        if not (decision.action == "command" and int(p.get("command_type") or 0) == 1
                and int(p.get("command_id") or 0) == rows[turn]["pick"]):
            rows.pop(turn, None)
            (getattr(self, "_vm_swaps", None) or {}).pop(turn, None)

    def _next_decision(self, state, preset):
        data = (state or {}).get("data") or {}
        chara = data.get("chara_info") or {}
        vds = data.get("venus_data_set") or {}
        # A special screen may report turn 0 (Grand Live's Concert does); keep the last real one.
        turn = int(chara.get("turn") or 0) or int(getattr(self, "_last_turn", 0) or 0)
        self._last_turn = turn

        # Finishing and pending events belong to the shared brain, in its own order.
        if ("single_mode_finish_common" in data or data.get("unchecked_event_array")
                or chara.get("state") == 3):
            return super().next_decision(state, preset)

        if turn and self._venus_race_pending(chara, vds):
            # A race already entered (race_start_info is set) resumes from venus_race_start.
            return Decision("venus_race", {"current_turn": turn,
                                           "entered": bool(vds.get("race_start_info"))},
                            "Grandmasters scenario race")

        decision = super().next_decision(state, preset)
        action = getattr(decision, "action", None)
        pid = self._must_race(state, chara, turn) if action in ("command", "idle") else 0
        if pid:   # goal, forced and fan races came back as "race" above; this one replaces a training
            self._raced_turns.add(turn)
            return Decision("race", {"program_id": pid, "current_turn": turn, "_strategy": self},
                            "must-run G1: " + self.race_planner.label(pid))
        if (turn and action == "idle" and turn not in self._race_tried()
                and (turn in self.VENUS_RACE_TURNS or turn > self.VENUS_RACE_TURNS[-1])):
            # Nothing else to do on a scenario-race turn, or after the last one (the closing
            # Grandmasters): the race is what the game is waiting for.
            return Decision("venus_race", {"current_turn": turn, "entered": False},
                            "Grandmasters scenario race (nothing else offered)")
        # Spend a ready Wisdom on a turn that trains: its effect lasts this one turn and every
        # goddess's effect is about training (energy and training level, hints, friendship in every
        # facility). The runner re-decides afterwards, so the training is picked on the new board.
        ctype = int((decision.payload or {}).get("command_type") or 0) if action == "command" else 0
        if (action == "race" and turn in self.VENUS_RACE_TURNS and held_wisdom(vds) == DARLEY
                and darley_test()):
            # A closing-race turn can open with an ordinary goal race (turn 72: Arima Kinen). Spend
            # Darley first, or her Wisdom waits until the turn after the race it was held for
            # (37 careers: held at turn 71, used at 73). Blue/yellow are training effects: not here.
            ctype = 1
        if (ctype and not getattr(self, "_venus_wisdom_off", False)
                and turn not in self._wisdom_tried() and venus_wisdom_ready(vds, turn)):
            use, why = self._wisdom_timing(vds, turn, ctype)
            if use:
                return Decision("venus_spirit_use", {"current_turn": turn}, why)
        if ctype == 7:
            return self._instead_of_rest(data, chara, vds, turn, decision, preset)
        return decision

    def _must_race(self, state, chara, turn):
        """The program to run this turn for a trainee with MUST_RACES, or 0. Not when the game does not
        offer it or an entry was already refused (planner.rejected), so a bad guess is one request."""
        pid = dict(self.MUST_RACES.get(int(chara.get("card_id") or 0) // 100, ())).get(turn, 0)
        if not pid:
            return 0
        planner = self.race_planner
        return 0 if pid not in planner.available_programs(state) or (turn, pid) in planner.rejected else pid

    def _allowed_trainings(self, training, chara, preset, turn):
        """The trainings the scorer would accept: under the user's stat caps, not forbidden
        (extra weight -1), not over max_failure_rate. For the picks that replace a rest."""
        preset = preset or {}
        max_fail = preset.get("max_failure_rate")
        return [c for c in self._stat_capped_trainings(training or [], chara, preset)
                if self._extra_weight(TRAINING_COMMANDS.get(int(c.get("command_id") or 0)), turn, preset) != -1
                and (max_fail is None or float(c.get("failure_rate") or 0) <= float(max_fail))]

    def _instead_of_rest(self, data, chara, vds, turn, decision, preset=None):
        """A rest turn, three better uses (50 careers: 38 rests held a Wisdom, 184 came with outings
        still left). 1) A Godolphin/Byerley Wisdom is spent and Wit is trained under it (the Wisdom
        is used and the Wit training adds a fragment). 2) The same turn's re-decision after that
        Wisdom: train the Wit. 3) An ancestor outing still to do replaces the rest."""
        enabled = [c for c in ((data.get("home_info") or {}).get("command_info_array") or [])
                   if c.get("is_enable", 1)]
        vital = int(chara.get("vital") or 0)
        wits = self._allowed_trainings([c for c in enabled if c.get("command_type") == 1
                                        and int(c.get("command_id") or 0) in self.WIT_COMMANDS],
                                       chara, preset, turn)
        wit = wits[0] if wits else None
        wit_ok = (wit is not None and (preset or {}).get("grandmasters_wit_over_rest", True)
                  and int(wit.get("failure_rate") or 0) <= self.WISDOM_WIT_MAX_FAIL
                  and vital >= self.WISDOM_WIT_MIN_VITAL)
        if (getattr(self, "_wit_after_wisdom", None) == turn and wit_ok
                and not getattr(self, "_venus_wisdom_off", False)):
            return self._command_decision(wit, chara, "Wit training under the Wisdom (instead of a rest)")
        if (wit_ok and held_wisdom(vds) in (GODOLPHIN, BYERLEY)
                and not getattr(self, "_venus_wisdom_off", False)
                and turn not in self._wisdom_tried() and venus_wisdom_ready(vds, turn)):
            self._wit_after_wisdom = turn
            return Decision("venus_spirit_use", {"current_turn": turn},
                            f"use {GODDESS_NAMES[held_wisdom(vds)]} Wisdom and train Wit instead of a rest")
        if (turn < self.OUTING_DEADLINE and turn not in SUMMER_CAMP_TURNS
                and turn not in PRE_EVENT_BANK_TURNS and vital >= self.OUTING_FOR_REST_MIN_VITAL
                and not getattr(self, "_scheduled_outing_blocked", False)):
            outing = next((c for c in enabled if c.get("command_type") == 3
                           and int(c.get("command_id") or 0) == GROUP_OUTING_COMMAND_ID), None)
            left = self._ancestor_outings(chara) if outing else []
            if left:
                self._pending_outing_is_card = (left[0] == DARLEY
                                                and self._char_outing_state(chara, DARLEY)[1] >= 1)
                return self._command_decision(self._outing_command(outing, left[0]), chara,
                                              "ancestor outing instead of a rest")
        return decision

    @staticmethod
    def _command_decision(command, chara, reason):
        ctype = int(command.get("command_type") or 1)
        cid = command.get("command_id")
        return Decision("command", {
            "command_type": ctype,
            "command_id": 0 if ctype == 3 else cid,
            "command_group_id": cid if ctype == 3 else command.get("command_group_id", 0),
            "select_id": command.get("select_id", 0),
            "current_turn": chara.get("turn", 0),
            "current_vital": chara.get("vital", 0),
        }, reason)

    def _wisdom_timing(self, vds, turn, command_type):
        """(use now?, why). Godolphin and Byerley pay on a training turn, so they go on the next one.
        Darley is kept for a closing race within RED_HOLD_TURNS (used on the race turn itself, before
        its training) and otherwise spent on a training turn or in place of a rest (+50 energy,
        mood up). Any other command (recreation, infirmary) keeps the Wisdom for later."""
        goddess = held_wisdom(vds)
        race_turn = next((t for t in self.VENUS_RACE_TURNS if t >= turn), 0)
        if goddess == DARLEY:
            hold = self.RED_HOLD_TURNS_TEST if darley_test() else self.RED_HOLD_TURNS
            if race_turn and 0 < race_turn - turn <= hold:
                return False, f"hold Darley's Wisdom for the turn-{race_turn} race"
            if command_type in (1, 7):
                return True, ("Darley's Wisdom on the race turn" if turn == race_turn
                              else "Darley's Wisdom instead of a rest" if command_type == 7
                              else "use Darley's Wisdom")
            return False, "Darley's Wisdom waits for a training or rest turn"
        if command_type == 1:
            return True, f"use {GODDESS_NAMES.get(goddess, 'the ready')} Wisdom"
        return False, "Wisdom waits for a training turn"

    def _venus_race_pending(self, chara, vds):
        """The game is parked on a scenario race: one was entered, or the screen state is one no
        ordinary turn uses. UNVERIFIED: the real playing_state values (Unity's cup uses 7/8/9, Grand
        Live's Concert 10). Until a capture names them, any non-home state counts, once per turn."""
        if vds.get("race_start_info"):
            return True
        ps = int(chara.get("playing_state") or 1)
        turn = int(getattr(self, "_last_turn", 0) or 0)
        return ps not in HOME_PLAYING_STATES and turn not in self._race_tried()

    def _score_command(self, command, data, chara, preset):
        base = super()._score_command(command, data, chara, preset)
        if int((command or {}).get("command_type") or 0) != 1:
            return base
        if int(command.get("command_id") or 0) in self.WIT_COMMANDS:
            base += self.WIT_BONUS
        vds = (data or {}).get("venus_data_set") or {}
        for row in vds.get("venus_chara_command_info_array") or []:
            if (row.get("command_id") == command.get("command_id")
                    and int(row.get("command_type") or 1) == 1 and int(row.get("spirit_id") or 0)):
                boosted = bool(int(row.get("is_boost") or 0))
                base += self.FRAGMENT_WEIGHT + (self.FRAGMENT_BOOST_WEIGHT if boosted else 0.0)
                base += self.steering_score(vds, int((chara or {}).get("turn") or 0),
                                            int(row["spirit_id"]), boosted)
                break
        return base

    def steering_score(self, vds, turn, spirit_id, boosted):
        """Score for where this training's fragment lands on the board. A boosted facility hands out
        two fragments (50 careers: 531 of 727 boosted picks), never past slot 8."""
        board = venus_board(vds)
        if board.get(15, 0) >= 9000:
            self._gm_set_target = None      # the set is over: the next one starts from the plan
            return 0.0                      # a Wisdom waits: the next fragments start a new set
        filled = sum(1 for n in range(1, 9) if 0 < board.get(n, 0) < 9000)
        landing = [n for n in (filled + 1, filled + 2)[:2 if boosted else 1] if n <= 8]
        colour = spirit_goddess(spirit_id)
        first, fifth = spirit_goddess(board.get(1)), spirit_goddess(board.get(5))
        if first and fifth:
            # Slots 1 and 5 are set: the Wisdom is theirs, decided by the count (merge rule).
            if first == fifth:
                return 0.0
            counts = {g: sum(1 for n in range(1, 9) if spirit_goddess(board.get(n)) == g)
                      for g in (first, fifth)}
            if abs(counts[first] - counts[fifth]) > 8 - filled:
                return 0.0                  # a lead the empty slots can't overturn
            need = goddess_need(vds, turn)
            wanted = max((first, fifth), key=lambda g: need.get(g, 0))
            if need.get(wanted, 0) <= 0 or colour != wanted:
                return 0.0
            return self.COUNT_WEIGHT * len(landing)
        mine = colour == self._set_target(vds, turn, board)
        score = 0.0
        for slot in landing:
            if slot in (1, 5):
                score += self.KEY_SLOT_WEIGHT if mine else -self.KEY_SLOT_MISS
            elif mine:
                score += self.COUNT_WEIGHT
        return score

    def _set_target(self, vds, turn, board):
        """The goddess this set of eight is built for, locked once slot 1 is filled: slot 1's goddess
        while she still needs a level, else the plan from the set's start. Inside the red window
        before a year race, a Darley still short for it takes over while slot 5 is open.
        (50 careers: 74 sets flipped target mid-way, and most of them missed both.)"""
        planned = target_goddess(vds, turn)
        first = spirit_goddess(board.get(1))
        if not first:
            self._gm_set_target = planned
            return planned
        need = goddess_need(vds, turn)
        prev = getattr(self, "_gm_set_target", None)
        target = (first if need.get(first, 0) > 0
                  else prev if prev and need.get(prev, 0) > 0 else planned)
        year = venus_year(turn)
        if (year <= 3 and year * 24 - turn <= 8 and need.get(DARLEY, 0) > 0
                and not spirit_goddess(board.get(5))):
            target = DARLEY
        self._gm_set_target = target
        return target

    def _ancestor_outings(self, chara):
        """select_ids of the ancestor outings still to do, in order: each goddess unlocked and not
        done, then the card's own steps once Darley's outing is done."""
        left = []
        for chara_id in (GODOLPHIN, BYERLEY, DARLEY):
            io, ss = self._char_outing_state(chara, chara_id)
            if io == 1 and ss < 1:
                left.append(chara_id)
        if not getattr(self, "_card_outing_blocked", False):
            io, ss = self._card_row_state(chara, ANCESTOR_CARD)
            if io == 1 and self._char_outing_state(chara, DARLEY)[1] >= 1:
                left += [DARLEY] * max(0, self.CARD_OUTING_STEPS - ss)
        return left

    def _scheduled_recreation(self, enabled, turn, chara, preset):
        """Ancestor outing (390, select_id = goddess) on a mood drop, or when the deadline closes in."""
        if (getattr(self, "_scheduled_outing_blocked", False) or not turn
                or turn >= self.OUTING_DEADLINE or turn in RACE_VALUE_CAMP_TURNS):
            return None
        mood = int(chara.get("motivation") or 3)
        moods = getattr(self, "_gm_moods", None) or {}
        self._gm_moods = moods
        moods[turn] = mood
        outing = next((c for c in enabled if c.get("command_type") == 3
                       and int(c.get("command_id") or 0) == GROUP_OUTING_COMMAND_ID), None)
        left = self._ancestor_outings(chara) if outing else []
        if not left:
            return None
        before = [t for t in moods if t < turn]
        dropped = bool(before) and mood < moods[max(before)]
        low = mood < self._mood_threshold(turn, preset)
        planner = getattr(self, "race_planner", None)
        goal_turns = {int(g.get("turn") or 0) for g in (planner._goals(chara) if planner else [])
                      if g.get("kind") == "race"}
        busy = RACE_VALUE_CAMP_TURNS | set(self.VENUS_RACE_TURNS) | goal_turns
        usable = sum(1 for t in range(turn, self.OUTING_DEADLINE) if t not in busy)
        if not (dropped or low or usable <= len(left) + self.OUTING_SLACK):
            return None
        self._pending_outing_is_card = (left[0] == DARLEY
                                        and self._char_outing_state(chara, DARLEY)[1] >= 1)
        return self._outing_command(outing, left[0])

    # ---------------- learned value model ----------------
    def _pick_scored_training(self, training, data, chara, preset, turn):
        score, best = super()._pick_scored_training(training, data, chara, preset, turn)
        if (not (self.VM_FROM_TURN <= turn < self.LAST_TRAINING_TURN) or best is None
                or int(best.get("command_type") or 0) != 1 or not value_model.enabled_by_env()
                or (preset or {}).get("value_model") is False):
            return score, best
        try:
            options = self._vm_options(training, data, chara, preset, turn)
            base_cid = int(best.get("command_id") or 0)
            if not any(o[0] == base_cid for o in options):
                return score, best
            stats = [int(chara.get(s) or 0) for s in ("speed", "stamina", "power", "guts", "wiz")]
            caps = [int(chara.get(c) or 99999) for c in value_model.CAP_KEYS]
            rows = self._vm_state("_vm_rows")
            rows[turn] = {"t": turn, "s": stats, "c": caps, "base": base_cid, "pick": base_cid, "o": options}
            if getattr(self, "_vm_key", None) is None:
                self._vm_key = value_model.key(chara)
            if not hasattr(self, "_vm_model"):
                base_dir = getattr(getattr(self, "race_planner", None), "base_dir", None)
                self._vm_model = value_model.load(base_dir, self._vm_key) if base_dir else None
            swaps = self._vm_state("_vm_swaps")
            if self._vm_model is None or (turn not in swaps and len(swaps) >= self.VM_MAX_SWAPS):
                return score, best
            cid, delta = value_model.pick(self._vm_model, turn, stats, caps, options, base_cid, self.VM_MARGIN)
            chosen = next((c for c in training if int(c.get("command_id") or 0) == cid), None)
            if value_model.bond_guard(turn, options, cid, base_cid) != cid:
                chosen = None                # would give up bond growth the model doesn't price
            if cid != base_cid and chosen is not None:
                rows[turn]["pick"] = cid
                frm = next(o for o in options if o[0] == base_cid)
                to = next(o for o in options if o[0] == cid)
                swaps[turn] = {"turn": turn, "from": base_cid, "to": cid, "delta": round(delta),
                               "from_gains": frm[2], "to_gains": to[2], "fail": to[1]}
                return score, chosen
            swaps.pop(turn, None)
        except Exception as exc:
            print(f"value model skipped on turn {turn}: {exc}", flush=True)
        return score, best

    def _vm_state(self, name):
        val = getattr(self, name, None)
        if val is None:
            val = {}
            setattr(self, name, val)
        return val

    def _vm_options(self, training, data, chara, preset, turn):
        """[[cid, fail, gains7, frag, tgt]] for the trainings the scorer would accept."""
        vds = (data or {}).get("venus_data_set") or {}
        target = getattr(self, "_gm_set_target", None) or target_goddess(vds, turn)
        spirits = {int(r.get("command_id") or 0): r for r in vds.get("venus_chara_command_info_array") or []
                   if int(r.get("command_type") or 1) == 1 and int(r.get("spirit_id") or 0)}
        out = []
        for c in self._allowed_trainings(training, chara, preset, turn):
            if int(c.get("command_type") or 0) != 1:
                continue
            g7 = [0] * 7
            for item in c.get("params_inc_dec_info_array") or []:
                slot = value_model.GAIN_INDEX.get(int(item.get("target_type") or 0))
                if slot is not None:
                    g7[slot] += int(item.get("value") or 0)
            cid = int(c.get("command_id") or 0)
            sp = spirits.get(cid)
            frag = (2 if int(sp.get("is_boost") or 0) else 1) if sp else 0
            tgt = int(bool(sp and spirit_goddess(sp.get("spirit_id")) == target))
            out.append([cid, int(c.get("failure_rate") or 0), g7, frag, tgt, self._bondable_count(c, chara)])
        return out

    def _command_reason(self, command, chara=None):
        reason = super()._command_reason(command, chara)
        turn = int((chara or {}).get("turn") or 0)
        swap = (getattr(self, "_vm_swaps", None) or {}).get(turn)
        if swap and int((command or {}).get("command_id") or 0) == swap["to"]:
            name = lambda cid: ("Speed", "Stamina", "Power", "Guts", "Wit")[TRAINING_COMMANDS.get(cid, 0)]
            reason += f" | value-model: {name(swap['to'])} over {name(swap['from'])} (+{swap['delta']})"
        return reason

    def _rest_alternative(self, training, chara, preset, turn):
        if turn >= self.LAST_TRAINING_TURN:
            # Last training turn: a rest banks energy nothing will use. Train the best safe tile,
            # else Wit (no strong-board guard: there is no later board to bank for).
            allowed = self._allowed_trainings(training, chara, preset, turn)
            safe = [c for c in allowed if int(c.get("failure_rate") or 0) <= 10
                    and TRAINING_COMMANDS.get(int(c.get("command_id") or 0)) != 4]
            if safe:
                return max(safe, key=self._command_stat_total)
            cap = int((preset or {}).get("grandmasters_wit_rest_max", 10))
            wit = next((c for c in allowed if TRAINING_COMMANDS.get(int(c.get("command_id") or 0)) == 4
                        and int(c.get("failure_rate") or 0) < cap), None)
            if wit is not None:
                return wit
        return self._wit_rest_alternative(training, chara, preset, turn, "grandmasters")

    def _turn_quality_threshold(self, best_score, preset, turn):
        if turn >= self.LAST_TRAINING_TURN:
            return int(preset.get("rest_threshold") or 48)     # no weak-board banking at the end
        return super()._turn_quality_threshold(best_score, preset, turn)

    def _goal_stat_emphasis(self, chara, preset):
        """Stamina last once it reaches STAMINA_FLOOR, for a trainee whose race goals are all sprint
        or mile, or once it reaches the need of the career's longest goal race (> 2400 m) for a
        stayer; otherwise the career-goal solver's own order.
        The stayer half (2026-12-04): Special Week ended at 987 Stamina and Rudolf at 718 against a
        500 need, still training it at 2.4-2.8 rank points per point while Wit/Power paid 5-7. Replay
        of 164 careers with the flat career-wide need: +85 +/-24 per career (about a third of that
        survives counting only picks the live bot made), 0 for sprinters. Safe for the goals by
        construction: it only fires once Stamina already covers every long goal."""
        stamina = int((chara or {}).get("stamina") or 0)
        card = int((chara or {}).get("card_id") or 0)
        if (card and 0 < int((chara or {}).get("turn") or 0) <= self.STAMINA_LATE_TURN
                and not self._long_goals_need(chara, before_turn=49)):
            # Not for a trainee with a long goal in Junior/Classic: Mihono Bourbon (Alt) failed Kikuka
            # Sho (3000 m, turn 44) at 212-283 Stamina in 3 of 4 careers on 2026-12-13.
            return dict(self.SPRINT_EMPHASIS)
        floor = self.STAMINA_FLOOR if self._short_goals(card) else self._long_goals_need(chara)
        if floor and stamina >= floor:
            return dict(self.SPRINT_EMPHASIS)
        return super()._goal_stat_emphasis(chara, preset)

    def _long_goals_need(self, chara, before_turn=None):
        """Highest Stamina need (RacePlanner.STAMINA_NEED_BANDS) over the career's race goals longer
        than 2400 m, or 0 when it has none (a middle-distance trainee: no evidence, order unchanged)."""
        planner = getattr(self, "race_planner", None)
        if not hasattr(planner, "_goals"):
            return 0
        need = 0
        for g in planner._goals(chara) or []:     # every goal of the career, not filtered by turn
            if g.get("kind") != "race" or (before_turn and int(g.get("turn") or 0) >= before_turn):
                continue
            pid = int(g.get("program_id") or ((g.get("program_ids") or [0])[0]) or 0)
            dist = int((planner.program.get(pid) or {}).get("distance") or 0)
            if dist > 2400:
                need = max(need, next(v for upper, v in planner.STAMINA_NEED_BANDS if dist <= upper))
        return need

    def _short_goals(self, card_id):
        cache = getattr(self, "_gm_short_goals", None)
        if cache is None:
            cache = self._gm_short_goals = {}
        if card_id not in cache:
            try:
                goals = [g for g in (goal_solver.solve(card_id) or {}).get("goals") or []
                         if g.get("kind") == "race"]
                cache[card_id] = bool(goals) and all(g.get("band") in ("short", "mile") for g in goals)
            except Exception:
                cache[card_id] = False
        return cache[card_id]

    # Once-per-turn guards. Created on first use because tests build a strategy without __init__;
    # the runner commits them through mark_decision_handled, as it does for Grand Live.
    def _wisdom_tried(self):
        if getattr(self, "_venus_wisdom_turns", None) is None:
            self._venus_wisdom_turns = set()
        return self._venus_wisdom_turns

    def _race_tried(self):
        if getattr(self, "_venus_race_turns", None) is None:
            self._venus_race_turns = set()
        return self._venus_race_turns

    def mark_decision_handled(self, decision, accepted=False):
        """Accepted or refused, a scenario call is tried once per turn, so a refusal can't loop.

        A Wisdom use that fails is not tried again this career: when it is ready is a guess, and a
        wrong guess would otherwise send a refused request on every training turn."""
        turn = int((getattr(decision, "payload", None) or {}).get("current_turn") or 0)
        if decision.action == "venus_spirit_use" and not accepted:
            self._venus_wisdom_off = True
            self._wit_after_wisdom = None
        if not turn:
            return
        if decision.action == "venus_spirit_use":
            self._wisdom_tried().add(turn)
        elif decision.action == "venus_race":
            self._race_tried().add(turn)
