"""Learned turn-value model for Grandmasters training picks (the "AI training" layer).

What it learns: how much each stat still grows between a turn and the end of the career, per turn,
for one trainee + deck (9 quantiles per stat). With that it can value a training option by what
its gains are worth in the FINAL evaluation: rank is scored on final stats under the caps, with
rising value per point (the 50-point block table, 9.9 per point above 1200). The shared scorer
values a gain at today's stat, so it overvalues late Speed that will hit its cap anyway (50
careers, 2026-12-02: Speed ended within 15 of its cap in 34 of 49).

How it is used: a bounded VETO on the brain's training pick (GrandmastersStrategy). From turn
VM_FROM_TURN it swaps to another safe option only when the projected value beats the brain's pick
by more than VM_MARGIN rank points, at most VM_MAX_SWAPS turns per career. A fragment of the
goddess being steered for is priced higher (TGT_FRAG_VALUE on top of FRAG_VALUE) in both the
choice and the self-check, so a swap has to pay for any target fragment it gives up. Score
magnitudes are left alone, so rest/race thresholds don't move.

How it trains: after every finished Grandmasters career the runner stores a compact copy of its
boards (vm_careers.jsonl), refits the quantiles on the newest MAX_CAREERS careers of that key and
re-runs a 2-fold held-out replay ("self-check"). Until 2026-12-03 the model played only while
that replay gained more than 2 standard errors; now it always plays once it has the data. The
first refit bootstraps from the existing career_log files of the same trainee + deck.

Fixed prices (not learned, measured offline): SP 2.0, energy 1.0, fragment 30 rank points, +60
for a target-goddess fragment. A learned energy price made the replay pick Wit every turn
(-451..-820), so it stays fixed. Held-out replay on 55 careers (2026-12-02), turn 49+, margin 100:
+214 ±33 with no target price, +103 ±24 at +60 (about 1 swap per career); a hard "never drop a
target fragment" rule left only +36 ±12. From turn 33 (2026-12-03, 27 Ines Fujin careers): +769 ±70
against +371 ±73 from 49; the hook adds a bond guard before 49 because the replay can't see bonds.
Kill switch: env SWEEPY_AI_VALUE_MODEL=0.
"""
import glob
import hashlib
import json
import math
import os
import threading
import time
from pathlib import Path

from career_bot.core.ai_learn import _atomic_write_json, _read_jsonl

RATES = [0.5, 0.8, 1.0, 1.3, 1.6, 1.8, 2.1, 2.4, 2.6, 2.8, 2.9, 3.0, 3.1, 3.3, 3.4, 3.5,
         3.9, 4.1, 4.2, 4.3, 5.2, 5.5, 6.6, 6.8]          # per point, 50-point blocks up to 1200
# Above 1200 the game's rate climbs from 7.9 to 18.2 per point in 10-point steps (UmaPS
# rating_formula._R2, which matches real rank_score exactly); a flat 9.9 here overvalued Wit just
# past 1200 and undervalued Speed past ~1400. ABOVE_1200[k] = value of points 1201..1200+k.
_R2 = [79, 80, 81, 83, 84, 85, 86, 88, 89, 90, 92, 93, 94, 96, 97, 98, 100, 101, 102, 103, 105,
       106, 107, 109, 110, 111, 113, 114, 115, 117, 118, 119, 121, 122, 123, 124, 126, 127, 128,
       130, 131, 132, 134, 135, 136, 138, 139, 140, 141, 143, 144, 145, 147, 148, 149, 151, 152,
       153, 155, 156, 157, 159, 160, 161, 162, 164, 165, 166, 168, 169, 170, 172, 173, 174, 176,
       177, 178, 179, 181, 182, 182]
ABOVE_1200 = [0.0]
for _c in range(1201, 2001):
    ABOVE_1200.append(ABOVE_1200[-1] + _R2[0 if _c <= 1209 else 1 if _c <= 1219 else (_c - 1200) // 10] / 10)
QS = 9
SP_VALUE = 2.0
ENERGY_VALUE = 1.0
FRAG_VALUE = 30.0
TGT_FRAG_VALUE = 60.0
MIN_CAREERS = 6
# Before this turn a swap may not train fewer unbonded deck partners than the brain's pick: the
# value can't see bond growth. Options carry that count as a 6th field; the replay applies it too.
BOND_FREE_TURN = 49
DECK_PARTNERS = range(1, 7)
LIVE_MIN_ROWS = 8
# Every stored career, any trainee and deck: the model a new trainee + deck uses until it has
# MIN_CAREERS of its own (the user's choice, 2026-12-02). It passes the same self-check.
POOL_KEY = "5:*"
MAX_CAREERS = 60
TRIM_LINES = 200
STATS = ("speed", "stamina", "power", "guts", "wit")
CAP_KEYS = ("max_speed", "max_stamina", "max_power", "max_guts", "max_wiz")
GAIN_INDEX = {1: 0, 2: 1, 3: 2, 4: 3, 5: 4, 30: 5, 10: 6}   # target_type -> gains7 slot
CAREERS_NAME = "vm_careers.jsonl"
MODEL_NAME = "value_model.json"

_LOCK = threading.Lock()
_CACHE = {}


def enabled_by_env():
    return os.environ.get("SWEEPY_AI_VALUE_MODEL", "1") != "0"


def _dir(base_dir):
    from career_bot.runner import runtime_output_root      # lazy: runner imports this module
    return runtime_output_root(base_dir) / "ai"


def G(x):
    """Evaluation value of one stat at x (the block table)."""
    x = max(0.0, float(x))
    total, lo = 0.0, 0
    for rate in RATES:
        hi = lo + 50
        if x <= lo:
            return total
        total += (min(x, hi) - lo) * rate
        lo = hi
    # max(): at 1151-1199 a negative k read the END of ABOVE_1200 (+10,600), so passing 1200 looked like
    # a 10,000-point loss and the model steered every career's Speed away from it (2026-12-13..15).
    k = max(0.0, min(x, 2000.0) - 1200)
    i = int(k)
    part = ABOVE_1200[i] + (k - i) * (ABOVE_1200[min(i + 1, 800)] - ABOVE_1200[i])
    return total + part + max(0.0, x - 2000) * 18.2


def key_of(card_id, support_ids):
    deck = ",".join(sorted(str(int(s)) for s in support_ids or []))
    return f"5:{int(card_id or 0)}:{hashlib.sha1(deck.encode()).hexdigest()[:8]}"


def key(chara):
    chara = chara or {}
    return key_of(chara.get("card_id"),
                  [c.get("support_card_id") for c in chara.get("support_card_array") or []])


# ---------------- the value function ----------------
def _rem_for(model, turn):
    rem = (model or {}).get("rem") or {}
    if not rem:
        return None
    turns = sorted(int(t) for t in rem)
    earlier = [t for t in turns if t <= int(turn)]
    if not earlier:
        return None
    return rem[str(earlier[-1])]


def option_value(model, turn, stats, caps, gains7, fail, frag, tgt=0):
    """Projected rank value of one option, or None when the model has no row for this turn."""
    q = _rem_for(model, turn)
    if q is None:
        return None
    keep = 1.0 - max(0.0, min(100.0, float(fail or 0))) / 100.0
    stat_v = 0.0
    for i, name in enumerate(STATS):
        g = float(gains7[i] or 0)
        if g <= 0:
            continue
        cur, cap = float(stats[i] or 0), float(caps[i] or 99999)
        rs = q.get(name) or [0]
        stat_v += sum(G(min(cap, cur + r + g)) - G(min(cap, cur + r)) for r in rs) / len(rs)
    stat_v += SP_VALUE * float(gains7[5] or 0)
    frag_v = (FRAG_VALUE + (TGT_FRAG_VALUE if tgt else 0.0)) * float(frag or 0)
    return stat_v * keep + ENERGY_VALUE * float(gains7[6] or 0) + frag_v * keep


def unbonded(partners, bonds):
    """Deck partners on a training whose bond is still below 80 (TrainingBrain._bondable_count)."""
    return sum(1 for p in partners or [] if int(p) in DECK_PARTNERS and int(bonds.get(int(p), 0) or 0) < 80)


def bond_guard(turn, options, cid, base_cid):
    """The base instead of `cid` when, before BOND_FREE_TURN, it trains fewer unbonded partners."""
    if int(turn) >= BOND_FREE_TURN or int(cid) == int(base_cid):
        return int(cid)
    nb = {int(o[0]): o[5] for o in options if len(o) > 5}
    if int(cid) in nb and int(base_cid) in nb and nb[int(cid)] < nb[int(base_cid)]:
        return int(base_cid)
    return int(cid)


def pick(model, turn, stats, caps, options, base_cid, margin):
    """(cid, delta): the best option when it beats the base by more than `margin`, else the base.
    options = [[cid, fail, gains7, frag, tgt], ...]. Pure; shared by the live hook and the replay."""
    base = next((o for o in options if int(o[0]) == int(base_cid)), None)
    if base is None:
        return int(base_cid), 0.0
    base_v = option_value(model, turn, stats, caps, base[2], base[1], base[3], base[4])
    if base_v is None:
        return int(base_cid), 0.0
    limit = max(10, int(base[1] or 0))
    best_cid, best_v = int(base_cid), base_v
    for o in sorted(options, key=lambda o: int(o[0])):
        if int(o[1] or 0) > limit:
            continue
        v = option_value(model, turn, stats, caps, o[2], o[1], o[3], o[4])
        if v is not None and v > best_v + 1e-9:
            best_cid, best_v = int(o[0]), v
    if best_cid != int(base_cid) and best_v - base_v > margin:
        return best_cid, best_v - base_v
    return int(base_cid), 0.0


# ---------------- fitting ----------------
def _quantiles(values):
    vals = sorted(values)
    n = len(vals)
    return [int(vals[min(n - 1, int((i + 0.5) * n / QS))]) for i in range(QS)]


def fit_rem(careers):
    by_turn = {}
    for c in careers:
        final = c.get("final") or [0] * 5
        for row in c.get("rows") or []:
            slot = by_turn.setdefault(str(int(row["t"])), [[] for _ in STATS])
            done = next((o for o in row.get("o") or [] if int(o[0]) == int(row.get("pick", row["base"]))), None)
            keep = 1 - float(done[1] or 0) / 100 if done else 0.0
            for i in range(5):
                own = float(done[2][i] or 0) * keep if done else 0.0
                slot[i].append(max(0, int(int(final[i] or 0) - int(row["s"][i] or 0) - own)))
    return {t: {STATS[i]: _quantiles(v[i]) for i in range(5)} for t, v in by_turn.items() if v[0]}


def _replay(model, career, from_turn, margin, max_swaps):
    """Held-out value of letting the model swap on one logged career, and its swap count."""
    dS, dSP, dE, dF, dT, swaps = [0.0] * 5, 0.0, 0.0, 0.0, 0.0, 0
    for row in sorted(career.get("rows") or [], key=lambda r: r["t"]):
        if row["t"] < from_turn or swaps >= max_swaps:
            continue
        cid, _ = pick(model, row["t"], row["s"], row["c"], row["o"], row["base"], margin)
        cid = bond_guard(row["t"], row["o"], cid, row["base"])
        played = int(row.get("pick", row["base"]))
        if cid != int(row["base"]):
            swaps += 1
        if cid == played:
            continue
        a = next(o for o in row["o"] if int(o[0]) == cid)
        b = next(o for o in row["o"] if int(o[0]) == played)
        ka, kb = 1 - float(a[1] or 0) / 100, 1 - float(b[1] or 0) / 100
        for i in range(5):
            dS[i] += float(a[2][i] or 0) * ka - float(b[2][i] or 0) * kb
        dSP += float(a[2][5] or 0) * ka - float(b[2][5] or 0) * kb
        dE += float(a[2][6] or 0) - float(b[2][6] or 0)
        dF += float(a[3] or 0) * ka - float(b[3] or 0) * kb
        dT += float(a[3] or 0) * int(bool(a[4])) * ka - float(b[3] or 0) * int(bool(b[4])) * kb
    final, caps = career.get("final") or [0] * 5, career.get("caps") or [99999] * 5
    value = sum(G(min(caps[i], final[i] + dS[i])) - G(min(caps[i], final[i])) for i in range(5))
    return value + SP_VALUE * dSP + ENERGY_VALUE * dE + FRAG_VALUE * dF + TGT_FRAG_VALUE * dT, swaps


def self_check(careers, from_turn, margin, max_swaps):
    """Deterministic 2-fold held-out replay: fit on one parity, replay the other."""
    vals, swaps = [], 0
    for fold in (0, 1):
        train = [c for i, c in enumerate(careers) if i % 2 != fold]
        test = [c for i, c in enumerate(careers) if i % 2 == fold]
        if not train or not test:
            continue
        model = {"rem": fit_rem(train)}
        for c in test:
            v, s = _replay(model, c, from_turn, margin, max_swaps)
            vals.append(v)
            swaps += s
    n = len(vals)
    if n < 2:
        return {"mean": 0.0, "se": 0.0, "n": n, "swaps_per_career": 0.0}
    mean = sum(vals) / n
    sd = math.sqrt(sum((v - mean) ** 2 for v in vals) / (n - 1))
    return {"mean": round(mean, 1), "se": round(sd / math.sqrt(n), 1), "n": n,
            "swaps_per_career": round(swaps / n, 2)}


# ---------------- persistence ----------------
def _read_model_file(base_dir):
    path = _dir(base_dir) / MODEL_NAME
    try:
        st = path.stat()
    except OSError:
        return {}
    sig = (str(path), st.st_mtime_ns, st.st_size)
    if _CACHE.get("sig") != sig:
        try:
            _CACHE["data"] = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            _CACHE["data"] = {}
        _CACHE["sig"] = sig
    return _CACHE.get("data") or {}


def load(base_dir, model_key):
    """The model for this trainee + deck once it has MIN_CAREERS careers, else the pooled model of
    every trainee; None without enough data (or on error). Always on since 2026-12-03 (the user's
    call): the self-check is still fitted and logged ("enabled" = it passed), but no longer gates."""
    try:
        models = _read_model_file(base_dir).get("models") or {}
        ok = lambda m: int(m.get("n") or 0) >= MIN_CAREERS and m.get("rem")
        for m in (models.get(model_key) or {}, models.get(POOL_KEY) or {}):
            if ok(m):
                return m
    except Exception:
        pass
    return None


def _careers_for(base_dir, model_key):
    return [c for c in _read_jsonl(_dir(base_dir) / CAREERS_NAME)
            if isinstance(c, dict) and (model_key == POOL_KEY or c.get("key") == model_key)]


def _fit(base_dir, data, model_key, from_turn, margin, max_swaps):
    careers = _careers_for(base_dir, model_key)[-MAX_CAREERS:]
    check = self_check(careers, from_turn, margin, max_swaps)
    on = len(careers) >= MIN_CAREERS and check["mean"] > 0 and check["mean"] > 2 * check["se"]
    data["models"][model_key] = {"n": len(careers), "rem": fit_rem(careers), "enabled": on,
                                 "selfcheck": check, "fitted_ts": int(time.time())}
    print(f"value model {model_key}: n={len(careers)} selfcheck {check['mean']:+.0f} "
          f"±{check['se']:.0f} ({check['swaps_per_career']} swaps/career) -> "
          f"{'ON' if on else 'OFF'}", flush=True)
    return data["models"][model_key]


def _trim(path):
    rows = [c for c in _read_jsonl(path) if isinstance(c, dict)]
    if len(rows) <= TRIM_LINES:
        return
    keep, seen = [], {}
    for c in reversed(rows):                       # newest MAX_CAREERS per key
        k = c.get("key")
        if seen.get(k, 0) < MAX_CAREERS:
            seen[k] = seen.get(k, 0) + 1
            keep.append(c)
    tmp = path.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(c) + "\n" for c in reversed(keep)), encoding="utf-8")
    os.replace(tmp, path)


def _append(base_dir, career):
    path = _dir(base_dir) / CAREERS_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(career) + "\n")
    _trim(path)


def _row_from_log_turn(t, caps):
    """A compact row from one career_log turn, or None when it isn't a training turn."""
    cmd = t.get("current_command") or {}
    if int(cmd.get("command_type") or 0) != 1:
        return None
    from career_bot.scenarios.grandmasters import spirit_goddess
    venus = t.get("venus") or {}
    target = int(venus.get("target_goddess") or 0)
    spirits = {int(c.get("command_id") or 0): c for c in venus.get("command_spirits") or []
               if int(c.get("command_type") or 0) == 1 and int(c.get("spirit_id") or 0)}
    bonds = {int(k): int(v or 0) for k, v in (t.get("bond") or {}).items()}
    names = {"speed": 0, "stamina": 1, "power": 2, "guts": 3, "wit": 4, "skill_point": 5, "energy": 6}
    opts = []
    for b in t.get("server_command_board") or []:
        if int(b.get("command_type") or 0) != 1 or not int(b.get("is_enable", 1) or 0):
            continue
        g7 = [0] * 7
        for name, v in (b.get("gains") or {}).items():
            if name in names:
                g7[names[name]] = int(v or 0)
        cid = int(b.get("command_id") or 0)
        sp = spirits.get(cid)
        frag = (2 if int(sp.get("is_boost") or 0) else 1) if sp else 0
        tgt = int(bool(sp and target and spirit_goddess(sp.get("spirit_id")) == target))
        opts.append([cid, int(b.get("failure_rate") or 0), g7, frag, tgt, unbonded(b.get("partners"), bonds)])
    base = int(cmd.get("command_id") or 0)
    stats = t.get("stats") or {}
    if not opts or not any(o[0] == base for o in opts):
        return None
    return {"t": int(t.get("turn") or 0), "s": [int(stats.get(s) or 0) for s in STATS],
            "c": list(caps), "base": base, "pick": base, "o": opts}


def career_from_log(log):
    """A compact career from a career_log dict (scenario 5, completed), or None."""
    if int(log.get("scenario_id") or 0) != 5 or (log.get("summary") or {}).get("outcome") != "completed":
        return None
    ident = log.get("identity") or {}
    k = key_of(ident.get("card_id"), [c.get("support_card_id") for c in ident.get("support_deck") or []])
    caps, rows = [99999] * 5, []
    for t in log.get("turns") or []:
        sc = t.get("stat_caps") or {}
        if sc:
            caps = [int(sc.get(c) or 99999) for c in CAP_KEYS]
        row = _row_from_log_turn(t, caps)
        if row:
            rows.append(row)
    fs = (log.get("summary") or {}).get("final_stats") or {}
    if len(rows) < 20 or not fs:
        return None
    return {"key": k, "ts": 0, "final": [int(fs.get(s) or 0) for s in STATS], "caps": caps, "rows": rows}


def bootstrap_from_logs(base_dir, model_key, limit=MAX_CAREERS):
    from career_bot.runner import runtime_output_root
    out = []
    files = sorted(glob.glob(str(runtime_output_root(base_dir) / "bot_logs" / "career_log_*.json")),
                   key=os.path.getmtime, reverse=True)
    for f in files:
        if len(out) >= limit:
            break
        try:
            with open(f, encoding="utf-8") as fh:
                c = career_from_log(json.load(fh))
        except Exception:
            continue
        if c and c["key"] == model_key:
            out.append(c)
    return list(reversed(out))


def finish_career(base_dir, model_key, rows, final, caps, from_turn, margin, max_swaps):
    """Store a finished career, refit the key's model and re-run its self-check. Never raises."""
    with _LOCK:
        try:
            data = _read_model_file(base_dir) or {}
            data = {"version": 1, "models": dict(data.get("models") or {}),
                    "bootstrapped": list(data.get("bootstrapped") or [])}
            if (len(_careers_for(base_dir, model_key)) < MIN_CAREERS
                    and model_key not in data["bootstrapped"]):
                for c in bootstrap_from_logs(base_dir, model_key):
                    if c["final"] != list(final):        # the live career's own log: stored below
                        _append(base_dir, c)
                data["bootstrapped"].append(model_key)
            if rows and len(rows) >= LIVE_MIN_ROWS and any(final):
                _append(base_dir, {"key": model_key, "ts": int(time.time()), "final": list(final),
                                   "caps": list(caps), "rows": rows})
            own = _fit(base_dir, data, model_key, from_turn, margin, max_swaps)
            _fit(base_dir, data, POOL_KEY, from_turn, margin, max_swaps)
            path = _dir(base_dir) / MODEL_NAME
            path.parent.mkdir(parents=True, exist_ok=True)
            _atomic_write_json(path, data)
            return own
        except Exception as exc:
            print(f"value model refit failed: {exc}", flush=True)
            return None


def status(base_dir):
    return {k: {"n": m.get("n"), "enabled": m.get("enabled"), "selfcheck": m.get("selfcheck")}
            for k, m in ((_read_model_file(base_dir).get("models")) or {}).items()}
