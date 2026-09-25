#!/usr/bin/env python3
"""
Workout -> sleep analysis.

Question: does training (vigorous minutes, training load, workout timing/duration)
predict that night's sleep? Workout metrics on day D are aligned with the NEXT
night's sleep (log_date D+1), since the night after a workout is the one it would
affect. Computes correlations + group comparisons and writes a styled HTML report
to ~/Downloads (Cmd+A → paste into Google Docs).

Pure-Python stats: Pearson r with a Fisher-z / normal-approx two-tailed p-value
(math.erf) — good for n >= ~10, approximate below that. Observational only.
Optional Claude narrative if ANTHROPIC_API_KEY is set.

Usage:
    python scripts/analyze_workout_sleep.py                      # 2022-01-01 -> today
    python scripts/analyze_workout_sleep.py --start 2026-03-01   # prototype on loaded data
    python scripts/analyze_workout_sleep.py --start 2022-01-01 --end 2026-06-10
"""

import argparse
import math
import os
import re
import sys
from datetime import date, timedelta

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from dotenv import load_dotenv

load_dotenv(os.path.join(REPO_ROOT, ".env"), override=True)

from supabase import create_client

# Workout signals on day D, and the sleep outcomes they might shape on night D+1.
PREDICTORS = [
    ("active_min_vigorous", "Vigorous min"),
    ("workout_load", "Training load"),
    ("workout_duration_min", "Workout duration"),
    ("workout_last_end_hour", "Last workout end (hr)"),
]
OUTCOMES = [
    ("sleep_score", "Sleep score", True),
    ("sleep_duration_min", "Sleep duration", True),
    ("deep_sleep_min", "Deep sleep", True),
    ("rem_sleep_min", "REM sleep", True),
    ("awake_min", "Awake time", False),  # higher = worse
]
SELECT_COLS = (
    "log_date,sleep_score,sleep_duration_min,deep_sleep_min,rem_sleep_min,awake_min,"
    "active_min_vigorous,active_min_moderate,workout_count,workout_duration_min,"
    "workout_load,workout_last_end_hour,workout_avg_hr,workout_max_hr,"
    "weekly_intensity_vigorous,weekly_intensity_total"
)


# ── stats (pure python) ─────────────────────────────────────────────────────────

def pearson(xs, ys):
    n = len(xs)
    if n < 3:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    if sxx == 0 or syy == 0:
        return None
    return sxy / math.sqrt(sxx * syy)


def _norm_cdf(z):
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def fisher_p(r, n):
    """Two-tailed p for a correlation via Fisher z + normal approx."""
    if r is None or n < 5 or abs(r) >= 0.9999:
        return None
    z = 0.5 * math.log((1 + r) / (1 - r))
    zstat = abs(z * math.sqrt(n - 3))
    return 2 * (1 - _norm_cdf(zstat))


def mean_diff(a, b):
    """(mean_a, mean_b, n_a, n_b, p) for difference of means, normal approx."""
    na, nb = len(a), len(b)
    if na < 3 or nb < 3:
        return (sum(a) / na if na else None, sum(b) / nb if nb else None, na, nb, None)
    ma, mb = sum(a) / na, sum(b) / nb
    va = sum((x - ma) ** 2 for x in a) / (na - 1)
    vb = sum((x - mb) ** 2 for x in b) / (nb - 1)
    se = math.sqrt(va / na + vb / nb)
    p = 2 * (1 - _norm_cdf(abs(ma - mb) / se)) if se > 0 else None
    return ma, mb, na, nb, p


def sig_mark(p):
    if p is None:
        return ""
    return "**" if p < 0.01 else "*" if p < 0.05 else "·" if p < 0.10 else ""


# ── data ─────────────────────────────────────────────────────────────────────────

def fetch_rows(db, start, end):
    rows, page = [], 0
    while True:
        chunk = (db.table("daily_health_log").select(SELECT_COLS)
                 .gte("log_date", str(start)).lte("log_date", str(end))
                 .order("log_date").range(page * 1000, page * 1000 + 999)
                 .execute().data or [])
        rows += chunk
        if len(chunk) < 1000:
            break
        page += 1
    return rows


def build_pairs(rows):
    """Each pair = (workout features on day D, sleep on night D+1)."""
    by_date = {date.fromisoformat(r["log_date"]): r for r in rows}
    pairs = []
    for d, r in by_date.items():
        nxt = by_date.get(d + timedelta(days=1))
        if not nxt:
            continue
        pairs.append((r, nxt))
    return pairs


def col(pairs, which, key):
    """Aligned non-null values: which=0 workout-day, which=1 next-night."""
    out = []
    for w, s in pairs:
        v = (w if which == 0 else s).get(key)
        out.append(v)
    return out


# ── report ─────────────────────────────────────────────────────────────────────

def correlation_matrix(pairs):
    cells = {}
    for pk, _ in PREDICTORS:
        for ok, _, _ in OUTCOMES:
            xs, ys = [], []
            for w, s in pairs:
                xv, yv = w.get(pk), s.get(ok)
                if xv is not None and yv is not None:
                    xs.append(float(xv)); ys.append(float(yv))
            r = pearson(xs, ys)
            cells[(pk, ok)] = (r, len(xs), fisher_p(r, len(xs)))
    return cells


def group_comparisons(pairs):
    out = []
    # Workout day vs rest day -> next-night
    work = [s for w, s in pairs if (w.get("workout_count") or 0) > 0]
    rest = [s for w, s in pairs if (w.get("workout_count") or 0) == 0]
    out.append(("Workout day vs rest day → next night", work, rest, "workout", "rest"))
    # Late vs early workout (among workout days)
    wd = [(w, s) for w, s in pairs if (w.get("workout_count") or 0) > 0
          and w.get("workout_last_end_hour") is not None]
    late = [s for w, s in wd if w["workout_last_end_hour"] >= 19]
    early = [s for w, s in wd if w["workout_last_end_hour"] < 19]
    out.append(("Late workout (≥7pm) vs earlier → next night", late, early, "late", "early"))
    # High vigorous vs none
    vig_days = [(w, s) for w, s in pairs if w.get("active_min_vigorous") is not None]
    nonzero = sorted(w["active_min_vigorous"] for w, s in vig_days if w["active_min_vigorous"] > 0)
    if nonzero:
        med = nonzero[len(nonzero) // 2]
        high = [s for w, s in vig_days if w["active_min_vigorous"] >= med]
        none_ = [s for w, s in vig_days if w["active_min_vigorous"] == 0]
        out.append((f"High vigorous (≥{med}min) vs zero-vigorous → next night", high, none_, "high", "none"))
    return out


# ── question-specific analyses (dose / recovery / poor-night marker) ─────────────

DAILY_VIG_HIGH = 60      # hypothesis: > ~60 vigorous min/day hurts sleep
WEEKLY_VIG_HIGH = 180    # ... or > ~180 vigorous min/week
AWAKE_POOR = 45          # marker: > 45 min awake/night = poor (fatigue) sleep
DAILY_BINS = [(0, 0, "0"), (1, 29, "1–29"), (30, 59, "30–59"),
              (60, 89, "60–89"), (90, 10 ** 9, "90+")]
WEEKLY_BINS = [(0, 89, "<90"), (90, 149, "90–149"), (150, 209, "150–209"), (210, 10 ** 9, "210+")]


def _avg(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def _f(v, d=0):
    return "—" if v is None else f"{v:.{d}f}"


def dose_response(pairs):
    """Q1/Q3 — bin day-D vigorous load; mean next-night (D+1) sleep per bin."""
    def binned(key, bins):
        rows = []
        for lo, hi, label in bins:
            sub = [s for w, s in pairs if w.get(key) is not None and lo <= w[key] <= hi]
            rows.append((label, len(sub),
                         _avg([s.get("sleep_score") for s in sub]),
                         _avg([s.get("awake_min") for s in sub]),
                         _avg([s.get("deep_sleep_min") for s in sub])))
        return rows
    return {"daily": binned("active_min_vigorous", DAILY_BINS),
            "weekly": binned("weekly_intensity_vigorous", WEEKLY_BINS)}


def recovery_analysis(rows):
    """Q2 — (a) sleep on nights 1-4 after a high-vigorous day; (b) days from a
    poor night (awake>45) back to normal (awake<45 AND score >= personal median)."""
    by = {date.fromisoformat(r["log_date"]): r for r in rows}
    scores = sorted(r["sleep_score"] for r in rows if r.get("sleep_score") is not None)
    if len(scores) < 10:
        return None
    good = scores[len(scores) // 2]  # personal median = "normal/high" score

    traj = []
    for off in range(1, 5):
        sc, aw = [], []
        for d, r in by.items():
            v = r.get("active_min_vigorous")
            if v is not None and v >= DAILY_VIG_HIGH:
                nxt = by.get(d + timedelta(days=off))
                if nxt and nxt.get("sleep_score") is not None:
                    sc.append(nxt["sleep_score"]); aw.append(nxt.get("awake_min"))
        traj.append((off, len(sc), _avg(sc), _avg(aw)))

    days = sorted(by)
    durations = []
    for i, d in enumerate(days):
        r = by[d]
        if r.get("awake_min") is not None and r["awake_min"] > AWAKE_POOR:
            for j in range(i + 1, min(i + 15, len(days))):
                nr = by[days[j]]
                if (nr.get("awake_min") is not None and nr.get("sleep_score") is not None
                        and nr["awake_min"] < AWAKE_POOR and nr["sleep_score"] >= good):
                    durations.append((days[j] - d).days)
                    break
    durations.sort()
    return {"good": good,
            "base_score": _avg([r.get("sleep_score") for r in rows]),
            "base_awake": _avg([r.get("awake_min") for r in rows if r.get("sleep_score") is not None]),
            "traj": traj, "n_poor": len(durations),
            "rec_median": durations[len(durations) // 2] if durations else None}


def awake_marker(pairs):
    """Test the hypothesis that awake>45 nights track prior-day training (fatigue)
    vs late workout timing (discomfort)."""
    poor = [(w, s) for w, s in pairs if s.get("awake_min") is not None and s["awake_min"] > AWAKE_POOR]
    good = [(w, s) for w, s in pairs if s.get("awake_min") is not None and s["awake_min"] <= AWAKE_POOR]
    if len(poor) < 3 or len(good) < 3:
        return None
    g = lambda grp, key, src: _avg([(w if src == 0 else s).get(key) for w, s in grp])
    return {"n_poor": len(poor), "n_good": len(good),
            "score": (g(poor, "sleep_score", 1), g(good, "sleep_score", 1)),
            "vig": (g(poor, "active_min_vigorous", 0), g(good, "active_min_vigorous", 0)),
            "load": (g(poor, "workout_load", 0), g(good, "workout_load", 0)),
            "hour": (g(poor, "workout_last_end_hour", 0), g(good, "workout_last_end_hour", 0))}


def render_questions_html(dose, rec, mk):
    out = []
    if dose:
        def tbl(rows, unit):
            body = ""
            for label, n, score, awake, deep in rows:
                flag = ' <span style="color:#dc2626">⚠</span>' if (awake is not None and awake >= AWAKE_POOR) else ""
                body += (f'<tr><td style="padding:4px 8px;font-size:13px;color:#333">{label} {unit}</td>'
                         f'<td style="padding:4px 8px;text-align:right;font-size:12px;color:#999">{n}</td>'
                         f'<td style="padding:4px 8px;text-align:right;font-size:13px;font-weight:600">{_f(score,1)}</td>'
                         f'<td style="padding:4px 8px;text-align:right;font-size:13px">{_f(awake)}{flag}</td>'
                         f'<td style="padding:4px 8px;text-align:right;font-size:13px">{_f(deep)}</td></tr>')
            return body
        out.append(
            '<p style="font-size:10px;font-weight:700;color:#888;text-transform:uppercase;letter-spacing:.08em;margin:22px 0 6px">Dose–response: vigorous → next-night sleep (Q1/Q3)</p>'
            '<table style="width:100%;border-collapse:collapse"><tr style="color:#999;font-size:10px">'
            '<td style="padding:4px 8px">bin</td><td style="padding:4px 8px;text-align:right">n</td>'
            '<td style="padding:4px 8px;text-align:right">score</td><td style="padding:4px 8px;text-align:right">awake</td><td style="padding:4px 8px;text-align:right">deep</td></tr>'
            f'{tbl(dose["daily"], "min/day")}<tr><td colspan="5" style="height:6px"></td></tr>{tbl(dose["weekly"], "min/wk")}</table>'
            '<p style="font-size:11px;color:#888;margin:6px 0 0">Threshold = the bin where score peaks then falls and awake crosses 45 (⚠).</p>')
    if rec:
        traj = "".join(
            f'<tr><td style="padding:4px 8px;font-size:13px">Night +{off}</td>'
            f'<td style="padding:4px 8px;text-align:right;font-size:12px;color:#999">{n}</td>'
            f'<td style="padding:4px 8px;text-align:right;font-size:13px;font-weight:600">{_f(sc,1)}</td>'
            f'<td style="padding:4px 8px;text-align:right;font-size:13px">{_f(aw)}</td></tr>'
            for off, n, sc, aw in rec["traj"])
        recline = (f'Median <strong>{rec["rec_median"]} day(s)</strong> from a poor night (awake&gt;{AWAKE_POOR}) '
                   f'back to normal (awake&lt;{AWAKE_POOR} &amp; score≥{rec["good"]:.0f}), across {rec["n_poor"]} events.'
                   if rec["rec_median"] is not None else "Not enough poor-night events yet to estimate recovery time.")
        out.append(
            f'<p style="font-size:10px;font-weight:700;color:#888;text-transform:uppercase;letter-spacing:.08em;margin:22px 0 6px">Recovery after a hard day (vigorous ≥{DAILY_VIG_HIGH}min) (Q2)</p>'
            '<table style="width:100%;border-collapse:collapse"><tr style="color:#999;font-size:10px">'
            '<td style="padding:4px 8px">night after</td><td style="padding:4px 8px;text-align:right">n</td>'
            '<td style="padding:4px 8px;text-align:right">score</td><td style="padding:4px 8px;text-align:right">awake</td></tr>'
            f'{traj}</table><p style="font-size:12px;color:#555;margin:6px 0 0">Baseline: score {_f(rec["base_score"],1)}, awake {_f(rec["base_awake"])}. {recline}</p>')
    if mk:
        def row(label, pair, d=0):
            a, b = pair
            return (f'<tr><td style="padding:4px 8px;font-size:13px;color:#555">{label}</td>'
                    f'<td style="padding:4px 8px;text-align:right;font-size:13px;font-weight:600">{_f(a,d)}</td>'
                    f'<td style="padding:4px 8px;text-align:right;font-size:13px">{_f(b,d)}</td></tr>')
        out.append(
            f'<p style="font-size:10px;font-weight:700;color:#888;text-transform:uppercase;letter-spacing:.08em;margin:22px 0 6px">Poor-night marker: awake &gt;{AWAKE_POOR}min (n={mk["n_poor"]}) vs ≤{AWAKE_POOR} (n={mk["n_good"]})</p>'
            '<table style="width:100%;border-collapse:collapse"><tr style="color:#999;font-size:10px">'
            f'<td style="padding:4px 8px">prior-day / that night</td><td style="padding:4px 8px;text-align:right">awake&gt;{AWAKE_POOR}</td><td style="padding:4px 8px;text-align:right">awake≤{AWAKE_POOR}</td></tr>'
            f'{row("Sleep score (that night)", mk["score"], 1)}{row("Prior-day vigorous min", mk["vig"])}'
            f'{row("Prior-day training load", mk["load"])}{row("Prior workout end hour", mk["hour"], 1)}</table>'
            '<p style="font-size:11px;color:#888;margin:6px 0 0">Higher prior vigorous/load on awake&gt;45 nights → fatigue/overreaching (your hypothesis). Higher prior end-hour → timing/arousal.</p>')
    return "".join(out)


def claude_narrative(meta, cells, groups, dose=None, rec=None, mk=None):
    try:
        from anthropic import Anthropic
    except Exception:
        return None
    key = os.getenv("ANTHROPIC_API_KEY")
    if not key:
        return None
    lines = []
    for (pk, ok), (r, n, p) in cells.items():
        if r is not None and n >= 10:
            lines.append(f"{pk} vs next-night {ok}: r={r:.2f} (n={n}, p={'NA' if p is None else round(p,3)})")
    grp_lines = []
    for title, a, b, la, lb in groups:
        for ok, label, _ in OUTCOMES[:3]:
            av = [s[ok] for s in a if s.get(ok) is not None]
            bv = [s[ok] for s in b if s.get(ok) is not None]
            ma, mb, na, nb, p = mean_diff(av, bv)
            if ma is not None and mb is not None:
                grp_lines.append(f"{title} — {label}: {la}={ma:.0f} (n={na}) vs {lb}={mb:.0f} (n={nb}), p={'NA' if p is None else round(p,3)}")

    qv = []
    if dose:
        qv.append("DAILY vigorous→next-night [bin=n,score,awake]: " + "; ".join(
            f"{lbl}={n},{_f(sc,1)},{_f(aw)}" for lbl, n, sc, aw, _d in dose["daily"]))
        qv.append("WEEKLY vigorous→next-night [bin=n,score,awake]: " + "; ".join(
            f"{lbl}={n},{_f(sc,1)},{_f(aw)}" for lbl, n, sc, aw, _d in dose["weekly"]))
    if rec:
        qv.append(f"Recovery: baseline score {_f(rec['base_score'],1)}/awake {_f(rec['base_awake'])}; "
                  f"after vigorous≥{DAILY_VIG_HIGH}min day, nights+1..4 score=" +
                  "/".join(_f(sc, 1) for _o, _n, sc, _aw in rec["traj"]) +
                  f"; median days poor(awake>{AWAKE_POOR})→normal={rec['rec_median']} (n={rec['n_poor']})")
    if mk:
        qv.append(f"awake>{AWAKE_POOR} vs ≤: score {_f(mk['score'][0],1)}v{_f(mk['score'][1],1)}; "
                  f"prior-vig {_f(mk['vig'][0])}v{_f(mk['vig'][1])}; "
                  f"prior-load {_f(mk['load'][0])}v{_f(mk['load'][1])}; "
                  f"prior-endhr {_f(mk['hour'][0],1)}v{_f(mk['hour'][1],1)}")

    prompt = (
        f"You are analyzing one person's Garmin data, {meta['start']} to {meta['end']} "
        f"({meta['n_pairs']} day-pairs, {meta['n_workout']} workout days). They have NO "
        f"manual notes — only workout/sleep data. Workout metrics for day D are paired with "
        f"the NEXT night's sleep (D+1). Using the QUESTION VIEWS, answer in ~200 words: "
        f"(1) at what daily/weekly vigorous load does sleep start to suffer (score drops / awake "
        f"rises past {AWAKE_POOR})? (2) days to recover after a hard day / poor night? (3) the "
        f"ideal daily & weekly vigorous range for best sleep? (4) is awake>{AWAKE_POOR} driven "
        f"more by prior training (fatigue) or late workout timing? Numbers + directions plainly; "
        f"flag small-n/null. Observational — 'associated', not 'causes'. No preamble, plain prose.\n\n"
        f"CORRELATIONS (r, next-night):\n" + "\n".join(lines) +
        f"\n\nGROUP MEANS:\n" + "\n".join(grp_lines) +
        f"\n\nQUESTION VIEWS:\n" + "\n".join(qv)
    )
    try:
        client = Anthropic(api_key=key)
        msg = client.messages.create(
            model=os.getenv("CLAUDE_MODEL", "claude-haiku-4-5-20251001"),
            max_tokens=400,
            messages=[{"role": "user", "content": prompt}],
        )
        return msg.content[0].text.strip()
    except Exception as e:
        return f"(Claude narrative unavailable: {e})"


def render_html(meta, cells, groups, narrative, extra=""):
    def fmt_cell(r, n, p):
        if r is None:
            return '<td style="text-align:center;color:#bbb">—</td>'
        mark = sig_mark(p)
        color = "#16a34a" if r > 0 else "#dc2626"
        weight = "700" if mark in ("*", "**") else "400"
        return (f'<td style="text-align:center;font-weight:{weight}">'
                f'<span style="color:{color}">{r:+.2f}{mark}</span>'
                f'<br><span style="font-size:10px;color:#999">n={n}</span></td>')

    head = "".join(f'<th style="padding:6px 8px;font-size:11px;color:#666">{lbl}</th>'
                   for _, lbl, _ in OUTCOMES)
    matrix_rows = ""
    for pk, plabel in PREDICTORS:
        tds = "".join(fmt_cell(*cells[(pk, ok)]) for ok, _, _ in OUTCOMES)
        matrix_rows += (f'<tr><td style="padding:6px 8px;font-size:13px;font-weight:600;'
                        f'color:#222">{plabel}</td>{tds}</tr>')

    group_html = ""
    for title, a, b, la, lb in groups:
        rows_html = ""
        for ok, label, higher_good in OUTCOMES[:4]:
            av = [s[ok] for s in a if s.get(ok) is not None]
            bv = [s[ok] for s in b if s.get(ok) is not None]
            ma, mb, na, nb, p = mean_diff(av, bv)
            if ma is None or mb is None:
                continue
            diff = ma - mb
            good = (diff > 0) == higher_good
            dcolor = "#16a34a" if good else "#dc2626"
            rows_html += (
                f'<tr><td style="padding:4px 8px;font-size:13px;color:#555">{label}</td>'
                f'<td style="padding:4px 8px;text-align:right;font-size:13px">{ma:.0f}</td>'
                f'<td style="padding:4px 8px;text-align:right;font-size:13px">{mb:.0f}</td>'
                f'<td style="padding:4px 8px;text-align:right;font-size:13px;font-weight:600;color:{dcolor}">'
                f'{diff:+.0f}{sig_mark(p)}</td></tr>')
        if rows_html:
            group_html += (
                f'<div style="margin:14px 0;border:1px solid #eee;border-radius:8px;overflow:hidden">'
                f'<div style="background:#fafafa;padding:8px 12px;font-size:12px;font-weight:700;color:#333">{title}</div>'
                f'<table style="width:100%;border-collapse:collapse">'
                f'<tr style="color:#999;font-size:10px"><td style="padding:4px 8px">metric</td>'
                f'<td style="padding:4px 8px;text-align:right">{la}</td>'
                f'<td style="padding:4px 8px;text-align:right">{lb}</td>'
                f'<td style="padding:4px 8px;text-align:right">Δ</td></tr>'
                f'{rows_html}</table></div>')

    narr_html = ""
    if narrative:
        n2 = re.sub(r"(?m)^#{1,6}\s*", "", narrative)          # strip markdown headers
        n2 = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", n2)  # bold
        n2 = n2.replace("\n\n", "</p><p>").replace("\n", "<br>")
        narr_html = (f'<div style="background:#f7f8ff;border-left:3px solid #4f6ef7;padding:16px 18px;'
                     f'border-radius:0 8px 8px 0;margin:16px 0"><p style="margin:0 0 8px;font-size:10px;'
                     f'font-weight:700;color:#4f6ef7;text-transform:uppercase;letter-spacing:.08em">Interpretation</p>'
                     f'<div style="font-size:14px;line-height:1.7;color:#222"><p>{n2}</p></div></div>')

    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"></head>
<body style="margin:0;background:#f5f5f5;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,sans-serif">
<div style="max-width:680px;margin:24px auto;background:#fff;border-radius:12px;overflow:hidden;box-shadow:0 2px 16px rgba(0,0,0,.08)">
  <div style="background:#111;padding:24px 32px">
    <p style="margin:0 0 4px;font-size:11px;color:#888;text-transform:uppercase;letter-spacing:.1em">Workout → Sleep Analysis</p>
    <h1 style="margin:0;font-size:22px;color:#fff">{meta['start']} – {meta['end']}</h1>
    <p style="margin:6px 0 0;font-size:12px;color:#888">{meta['n_pairs']} day-pairs · {meta['n_workout']} workout days · workout[D] → sleep[D+1]{meta['prelim']}</p>
  </div>
  <div style="padding:20px 32px">
    {narr_html}
    <p style="font-size:10px;font-weight:700;color:#888;text-transform:uppercase;letter-spacing:.08em;margin:18px 0 6px">Correlations (Pearson r)</p>
    <table style="width:100%;border-collapse:collapse">
      <tr><th></th>{head}</tr>
      {matrix_rows}
    </table>
    <p style="font-size:11px;color:#888;margin:8px 0 0">Green = positive, red = negative. ** p&lt;.01 · * p&lt;.05 · · p&lt;.10 (Fisher-z, approx).</p>

    <p style="font-size:10px;font-weight:700;color:#888;text-transform:uppercase;letter-spacing:.08em;margin:22px 0 6px">Group comparisons (mean next-night sleep)</p>
    {group_html}
    {extra}

    <div style="margin-top:20px;padding:12px 14px;background:#fafafa;border-radius:8px;font-size:12px;color:#777;line-height:1.6">
      <strong>Caveats:</strong> Observational — associations, not causation. Workout day D paired with next night (D+1). Significance is an approximation (Fisher-z / normal); treat small-n rows as directional only. No manual notes (sleep environment, alcohol, stress) are controlled for.
    </div>
  </div>
</div></body></html>"""


def main():
    ap = argparse.ArgumentParser(description="Workout → sleep analysis report")
    ap.add_argument("--start", default="2022-01-01")
    ap.add_argument("--end", help="default: today")
    ap.add_argument("--out", help="output HTML path (default ~/Downloads/...)")
    args = ap.parse_args()

    start = date.fromisoformat(args.start)
    end = date.fromisoformat(args.end) if args.end else date.today()

    db = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_KEY"])
    rows = fetch_rows(db, start, end)
    pairs = build_pairs(rows)
    # only pairs where the next night actually has a sleep score are useful
    pairs = [(w, s) for w, s in pairs if s.get("sleep_score") is not None]
    n_workout = sum(1 for w, s in pairs if (w.get("workout_count") or 0) > 0)

    if len(pairs) < 5:
        print(f"Only {len(pairs)} usable day-pairs in {start}→{end} "
              f"(need sleep on D+1). Sleep data likely not backfilled past 2022 yet.")
        sys.exit(0)

    # actual sleep coverage drives the "real" range label
    sdates = sorted(date.fromisoformat(s["log_date"]) for w, s in pairs)
    meta = {"start": str(sdates[0]), "end": str(sdates[-1]),
            "n_pairs": len(pairs), "n_workout": n_workout,
            "prelim": "  · PRELIMINARY (partial data)" if (end - start).days > 400 and len(pairs) < 300 else ""}

    cells = correlation_matrix(pairs)
    groups = group_comparisons(pairs)
    dose = dose_response(pairs)
    rec = recovery_analysis(rows)
    mk = awake_marker(pairs)
    narrative = claude_narrative(meta, cells, groups, dose, rec, mk)
    extra = render_questions_html(dose, rec, mk)
    html = render_html(meta, cells, groups, narrative, extra)

    out = args.out or os.path.expanduser(
        f"~/Downloads/workout_sleep_analysis_{meta['start']}_{meta['end']}.html")
    with open(out, "w") as f:
        f.write(html)
    print(f"n_pairs={len(pairs)}  n_workout={n_workout}  range={meta['start']}→{meta['end']}")
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
