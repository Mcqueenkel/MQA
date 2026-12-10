"""Batch report: which uma / running style / deck card / training mix scored best.

Reads the finished careers in uma_runtime/bot_logs and prints plain tables (and writes them to --out).

  python scripts/batch_report.py --since 2026-12-06T18:17            # the Grandmasters batch
  python scripts/batch_report.py --since 2026-12-06T18:17 --out uma_runtime/batch_report.md

READ IT HONESTLY
  * Running style is not chosen per career: MQA picks it from the uma's aptitudes (the preset style
    only holds if that aptitude is B or better), so every uma runs ONE style. A style's average is
    therefore the average of its umas: "Pace Chaser beat Late Surger" can just mean "these umas
    beat those umas". Only a same-uma test (preset auto_running_style off, one style per run) can
    separate them.
  * The within-uma table does separate them from the uma: it subtracts each uma's own mean first,
    so it shows which choices moved the score between two careers of the SAME uma. |r| under
    about 2/sqrt(n) is noise. Correlation, not cause.
  * Judge on the averages; one low career is usually a bad run (RNG).
"""
import argparse
import glob
import json
import math
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from career_bot.core.presets import resolve_running_style   # noqa: E402

STYLE = {1: "Front Runner", 2: "Pace Chaser", 3: "Late Surger", 4: "End Closer"}
STATS = ("speed", "stamina", "power", "guts", "wit")
CARDS = {20002: "Daiwa SR", 30066: "Bourbon SSR", 20027: "Nishino SR", 30019: "Urara SSR"}


def load(since, scenario, preset_name):
    names = json.loads((ROOT / "data" / "chara_list.json").read_text(encoding="utf-8"))
    rows = []
    for f in sorted(glob.glob(str(ROOT / "uma_runtime" / "bot_logs" / "career_log_*.json"))):
        try:
            d = json.loads(Path(f).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        s, ident = d.get("summary") or {}, d.get("identity") or {}
        if (d.get("status") != "finished" or d.get("outcome") != "completed" or d.get("started_at", "") < since
                or int(d.get("scenario_id") or 0) != scenario or len(d.get("turns") or []) < 70   # a resumed career has a partial log
                or (preset_name and d.get("preset_name") != preset_name)):
            continue
        preset = json.loads((ROOT / "data" / "presets" / f"{d['preset_name']}.json").read_text(encoding="utf-8"))
        deck = {int(c["support_card_id"]) for c in ident.get("support_deck") or []}
        cid = str(ident.get("card_id"))
        r = {"uma": names.get(cid, cid), "score": s["rank_score"], "fans": s["fans"], "total": s["stat_total"],
             "skills": s["skills_bought"], "style": resolve_running_style(preset, ident.get("aptitudes")),
             "cards": "+".join(CARDS[c] for c in sorted(deck) if c in CARDS), "rest": s["actions"].get("recreation", 0),
             "races": s["races"]}
        venus = {t["turn"]: t.get("venus") or {} for t in d["turns"]}
        r["start"] = d["started_at"]
        r["darley_races"] = sum(any(e["chara_id"] == 9040 and e["begin_turn"] <= rt <= e["end_turn"]
                                    for e in venus.get(rt, {}).get("active_effects") or []) for rt in (24, 48, 72))
        r.update({f"final_{k}": v for k, v in (s.get("final_stats") or {}).items()})
        r.update({f"train_{k}": v for k, v in (s.get("training_by_stat") or {}).items()})
        rows.append(r)
    return rows


def mean_sd(xs):
    return st.mean(xs), (st.stdev(xs) if len(xs) > 1 else 0.0)


def table(title, groups, key_label):
    out = [f"\n{title}", f"{key_label:<36}{'n':>4}{'avg score':>11}{'sd':>7}{'min':>8}{'max':>8}{'fans':>10}{'stats':>7}{'skills':>7}"]
    for k, rs in sorted(groups.items(), key=lambda kv: -st.mean(r["score"] for r in kv[1])):
        m, sd = mean_sd([r["score"] for r in rs])
        out.append(f"{k:<36}{len(rs):>4}{m:>11.0f}{sd:>7.0f}{min(r['score'] for r in rs):>8}{max(r['score'] for r in rs):>8}"
                   f"{st.mean(r['fans'] for r in rs):>10,.0f}{st.mean(r['total'] for r in rs):>7.0f}{st.mean(r['skills'] for r in rs):>7.1f}")
    return out


def within_uma(rows):
    """Pooled correlation of (feature - uma mean) with (score - uma mean)."""
    by = defaultdict(list)
    for r in rows:
        by[r["uma"]].append(r)
    by = {k: v for k, v in by.items() if len(v) >= 3}
    n = sum(len(v) for v in by.values())
    out = []
    for f in sorted(k for k in rows[0] if k.startswith(("final_", "train_")) or k in ("total", "skills", "fans", "rest", "races")):
        xs, ys = [], []
        for rs in by.values():
            mx, my = st.mean(r[f] for r in rs), st.mean(r["score"] for r in rs)
            xs += [r[f] - mx for r in rs]
            ys += [r["score"] - my for r in rs]
        if len(set(xs)) > 1:
            out.append((st.correlation(xs, ys), f))
    return n, len(by), sorted(out, key=lambda t: -abs(t[0]))


def report(rows):
    if not rows:
        return "No finished careers match."
    g = lambda key: _group(rows, key)
    out = [f"{len(rows)} careers, avg score {st.mean(r['score'] for r in rows):.0f}"]
    out += table("PER UMA", g(lambda r: f"{r['uma']} ({STYLE[r['style']]})"), "uma (style raced)")
    out += table("BY RUNNING STYLE (one style per uma: confounded with the uma, see header)", g(lambda r: STYLE[r["style"]]), "style")
    out += table("BY DECK (the 4th and 5th support cards)", g(lambda r: r["cards"]), "cards")
    n, k, rs = within_uma(rows)
    if rs:
        choice = lambda f: f.startswith("train_") or f in ("rest", "races")
        out += [f"\nWITHIN THE SAME UMA (n={n} careers, {k} umas; noise below |r| {2 / math.sqrt(max(n - k, 1)):.2f})",
                "what the bot chose (r with score; train_* = trainings at that facility)"]
        out += [f"  {f:<16}{r:>+6.2f}" for r, f in rs if choice(f)]
        out += ["what the score came from (outcomes, not choices)"] + [f"  {f:<16}{r:>+6.2f}" for r, f in rs if not choice(f)]
    return "\n".join(out)


SPLIT_ROWS = (("score", "rank score"), ("total", "stat total"), ("final_speed", "speed"), ("final_stamina", "stamina"),
              ("final_power", "power"), ("final_guts", "guts"), ("final_wit", "wit"), ("fans", "fans"),
              ("skills", "skills bought"), ("darley_races", "closing races with Darley active (of 3)"))


def split_report(rows, split, want=50.0):
    """Careers started before `split` against careers started after it, uma by uma. `noise` is two
    standard errors of the difference: a change inside it is not a result."""
    out = [f"\nBEFORE vs AFTER {split} (same umas only; need +{want:.0f}% on stats to call it a win)"]
    for uma in sorted({r["uma"] for r in rows if r["start"] < split} & {r["uma"] for r in rows if r["start"] >= split}):
        b = [r for r in rows if r["uma"] == uma and r["start"] < split]
        a = [r for r in rows if r["uma"] == uma and r["start"] >= split]
        out += [f"\n{uma}: {len(b)} careers before, {len(a)} after", f"  {'':<42}{'before':>9}{'after':>9}{'change':>9}{'noise':>8}"]
        for key, label in SPLIT_ROWS:
            (mb, sb), (ma, sa) = mean_sd([r[key] for r in b]), mean_sd([r[key] for r in a])
            noise = 2 * math.sqrt(sb ** 2 / len(b) + sa ** 2 / len(a))
            pct = lambda x: f"{x / mb * 100:+.1f}%" if mb else "n/a"
            out.append(f"  {label:<42}{mb:>9.1f}{ma:>9.1f}{pct(ma - mb):>9}{pct(noise):>8}")
        gain = st.mean(r["total"] for r in a) / st.mean(r["total"] for r in b) * 100 - 100
        out.append(f"  stat total {gain:+.1f}%: {'+%.0f%% reached' % want if gain >= want else 'NOT +%.0f%%' % want}")
    return "\n".join(out) if len(out) > 1 else "\nBEFORE vs AFTER: no uma has careers on both sides yet."


def _group(rows, key):
    d = defaultdict(list)
    for r in rows:
        d[key(r)].append(r)
    return d


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--since", required=True, help="career start time, e.g. 2026-12-06T18:17")
    ap.add_argument("--scenario", type=int, default=5)
    ap.add_argument("--preset", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--split", default="", help="also compare careers before/after this start time")
    a = ap.parse_args()
    rows = load(a.since, a.scenario, a.preset)
    text = report(rows) + (split_report(rows, a.split) if a.split else "")
    print(text)
    if a.out:
        Path(a.out).write_text(text + "\n", encoding="utf-8")
