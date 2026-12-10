"""Auto-pick the two owned inheritance parents for a trainee (RunCareerRequest.auto_parents).

Every pair of eligible roster parents is scored as inheritance affinity (the succession point MQA
computes, which drives how often sparks proc) + the sparks this trainee can use: blue stars weighted
by its stat priority, pink stars only for an aptitude a career goal or its running style needs that
is below A. Grandparents (each parent's positions 10/20) count at half weight. A pair whose succession
point the server already accepted for this trainee gets a bonus, so a new roster entry only displaces
it when clearly better (each new pair costs a start-102 sweep).

Eligibility (from 5,101 captured starts): own roster copies only (use_type 0, no owner, is_saved),
two different characters, neither the trainee's character (by card_id // 100). Grandparents may
repeat the trainee. succession_num has no limit (accepted up to 352).
"""
from career_bot.core import goal_solver

BLUE = {1: "speed", 2: "stamina", 3: "power", 4: "guts", 5: "wit"}            # factor_id // 100
PINK = {11: "turf", 12: "dirt", 21: "nige", 22: "senko", 23: "sashi", 24: "oikomi",
        31: "short", 32: "mile", 33: "middle", 34: "long"}                       # factor_id // 100
BLUE_RANK_W = (1.0, 0.8, 0.6, 0.4, 0.2)   # by the trainee's stat priority
# ponytail: hand weights (no career data with varied parents to fit them); calibrate from logs later.
STAR_POINTS = 5          # affinity points one fully weighted blue star is worth
PINK_STARS = 2.0         # a needed pink star counts as two blue stars
GRANDPARENT = 0.5
KNOWN_POINT_BONUS = 20   # affinity points for a pair with an accepted succession point (no sweep)


def trainee_needs(card_id, plan=None):
    """(blue weight per stat, set of pink aptitudes worth raising) for a trainee card."""
    if plan is None:
        plan = goal_solver.solve(card_id) or {}
        if not plan:   # ponytail: card_aptitudes.json lacks newer cards; regenerate it from master.mdb if this shows up
            print(f"[parents] no aptitude/goal plan for card {card_id}: default stat weights, no pink needs", flush=True)
    order = plan.get("stat_priority") or ["speed", "power", "stamina", "wit", "guts"]
    blue_w = {s: BLUE_RANK_W[i] for i, s in enumerate(order[:5])}
    grades = {v: k for k, v in goal_solver.GRADE.items()}
    apt = {k: grades.get(v, 0) for k, v in (plan.get("aptitude_grades") or {}).items()}
    used = set()
    for g in plan.get("goals") or []:
        if g.get("fit"):                       # a race goal with a known distance and ground
            used.update((g.get("band"), g.get("ground")))
    style = (plan.get("recommended_style") or {}).get("key")
    if style:
        used.add(style)
    return blue_w, {a for a in used if a and 0 < apt.get(a, 0) < 7}


def member_value(factors, blue_w, pink_need):
    """Blue-star equivalents of one family member's sparks for this trainee."""
    v = 0.0
    for f in factors or []:
        fid = int(f.get("factor_id") or 0)
        kind, stars = fid // 100, fid % 10
        if kind in BLUE:
            v += stars * blue_w.get(BLUE[kind], 0)
        elif PINK.get(kind) in pink_need:
            v += stars * PINK_STARS
    return v


def spark_value(rec, blue_w, pink_need):
    v = member_value(rec.get("factor_info_array"), blue_w, pink_need)
    for sc in rec.get("succession_chara_array") or []:
        if sc.get("position_id") in (10, 20):
            v += GRANDPARENT * member_value(sc.get("factor_info_array"), blue_w, pink_need)
    return v


def eligible(rec, trainee_chara):
    return (int(rec.get("use_type") or 0) == 0 and not int(rec.get("owner_viewer_id") or 0)
            and int(rec.get("is_saved", 1) or 0) == 1 and int(rec.get("trained_chara_id") or 0)
            and int(rec.get("card_id") or 0) // 100 != trainee_chara)


def pick(card_id, roster, affinity, known=lambda p1, p2: False, needs=None):
    """Best (p1, p2, score, sparks, affinity) from roster records, or None if fewer than 2 fit.
    affinity(p1, p2) -> int|None; known(p1, p2) -> True when that ordered pair has an accepted
    succession point for this trainee (that order is then sent)."""
    blue_w, pink_need = needs or trainee_needs(card_id)
    t_chara = int(card_id) // 100
    cands = [r for r in roster or [] if eligible(r, t_chara)]
    value = {int(r["trained_chara_id"]): spark_value(r, blue_w, pink_need) for r in cands}
    chara = {int(r["trained_chara_id"]): int(r.get("card_id") or 0) // 100 for r in cands}
    ids = sorted(value)
    best = None
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            if chara[a] == chara[b]:
                continue
            aff = affinity(a, b) or 0
            order = (b, a) if known(b, a) and not known(a, b) else (a, b)
            score = aff + STAR_POINTS * (value[a] + value[b]) + (KNOWN_POINT_BONUS if known(*order) else 0)
            if best is None or score > best[2]:
                best = (*order, score, value[a] + value[b], aff)
    return best
