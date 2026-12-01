"""H1-H4 statistics for the pre-registered stop-cross study. Reads stop_cross_events_20261201.csv and the exit fills
below (Tastytrade, read 1 Dec 2026). Writes stop_cross_results_20261201.json. Research only; never a gate."""
import csv, json, math, os, itertools
from datetime import datetime, timezone, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
ev = list(csv.DictReader(open(os.path.join(HERE, 'stop_cross_events_20261201.csv'), encoding='utf-8')))
f = lambda v: None if v in ('', None) else float(v)


def binom_le(k, n, p=0.5):
    return sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k + 1))


def wilson(k, n, z=1.96):
    if n == 0:
        return (None, None)
    ph = k / n
    d = 1 + z * z / n
    c = (ph + z * z / (2 * n)) / d
    h = z * math.sqrt(ph * (1 - ph) / n + z * z / (4 * n * n)) / d
    return (round(c - h, 3), round(c + h, 3))


def fisher_one_sided(a, b, c, d):
    """P(X >= a) for the 2x2 [[a,b],[c,d]] (row 1 = intact: a recovered, b not)."""
    n1, n2, k = a + b, c + d, a + c
    tot = math.comb(n1 + n2, k)
    return sum(math.comb(n1, x) * math.comb(n2, k - x) for x in range(a, min(n1, k) + 1)) / tot


def mw_one_sided(x, y):
    """Exact permutation P(mean(x) - mean(y) <= observed), x expected lower."""
    obs = sum(x) / len(x) - sum(y) / len(y)
    pool = x + y
    cnt = tot = 0
    for idx in itertools.combinations(range(len(pool)), len(x)):
        xs = [pool[i] for i in idx]
        ys = [pool[i] for i in range(len(pool)) if i not in idx]
        tot += 1
        cnt += (sum(xs) / len(xs) - sum(ys) / len(ys)) <= obs + 1e-12
    return cnt / tot


res = {'events_total': len(ev), 'events_held': sum(e['group'] == 'HELD' for e in ev)}

# ---------------- H1 ----------------
h1 = [e for e in ev if f(e['bid0']) is not None and f(e['bid_5']) is not None]
wins = [e for e in h1 if f(e['bid_5']) > f(e['bid0'])]
k, n = len(wins), len(h1)
res['H1'] = {'n_measured': n, 'hold_beats_sell': k, 'share': round(k / n, 3) if n else None, 'wilson95': wilson(k, n),
             'p_one_sided_less_than_half': round(binom_le(k, n), 4) if n else None,
             'by_thesis': {}, 'horizons': {}}
for th in ('INTACT', 'BROKEN', 'UNKNOWN'):
    s = [e for e in h1 if e['thesis'] == th]
    w = sum(f(e['bid_5']) > f(e['bid0']) for e in s)
    res['H1']['by_thesis'][th] = {'n': len(s), 'hold_beats_sell': w, 'wilson95': wilson(w, len(s))}
for h in (1, 3, 5, 10):
    s = [e for e in ev if f(e['bid0']) is not None and f(e[f'bid_{h}']) is not None]
    w = sum(f(e[f'bid_{h}']) > f(e['bid0']) for e in s)
    med = sorted(f(e[f'bid_{h}']) / f(e['bid0']) - 1 for e in s if f(e['bid0']) > 0)
    res['H1']['horizons'][h] = {'n': len(s), 'hold_beats_sell': w,
                                'median_hold_return_vs_sell': round(med[len(med) // 2], 3) if med else None}

# ---------------- H2 ----------------
h2 = []
for e in ev:
    b0, b5, a0, c5 = f(e['bid0']), f(e['bid_5']), f(e['ctr_ask0']), f(e['ctr_bid_5'])
    if None in (b0, b5, a0, c5):
        continue
    hold = b5 - b0
    hedge = b5 + c5 - a0 - b0
    h2.append({'ticker': e['ticker'], 'cross': e['cross_date'], 'hold': round(hold, 3), 'hedge': round(hedge, 3), 'sell': 0.0,
               'hedge_minus_hold': round(hedge - hold, 3), 'hedge_best': hedge > max(hold, 0.0)})
nb = sum(r['hedge_best'] for r in h2)
diffs = sorted(r['hedge_minus_hold'] for r in h2)
pos = sum(d > 0 for d in diffs)
res['H2'] = {'n_measured': len(h2), 'hedge_best_of_three': nb, 'median_hedge_minus_hold': diffs[len(diffs) // 2] if diffs else None,
             'sign_test_p_hedge_gt_hold': round(1 - binom_le(pos - 1, len(diffs)), 4) if diffs else None, 'rows': h2}

# ---------------- H3 ----------------
def rec(th):
    s = [e for e in ev if e['thesis'] == th and e['stock_rec_5'] in ('Y', 'N')]
    return sum(e['stock_rec_5'] == 'Y' for e in s), len(s)
ai, ni = rec('INTACT')
ab, nbk = rec('BROKEN')
res['H3'] = {'intact': {'recovered': ai, 'n': ni, 'wilson95': wilson(ai, ni)},
             'broken': {'recovered': ab, 'n': nbk, 'wilson95': wilson(ab, nbk)},
             'p_fisher_one_sided': round(fisher_one_sided(ai, ni - ai, ab, nbk - ab), 4) if ni and nbk else None,
             'all_with_outcome': {'recovered': sum(e['stock_rec_5'] == 'Y' for e in ev),
                                  'n': sum(e['stock_rec_5'] in ('Y', 'N') for e in ev)}}

# ---------------- H4 ----------------
# Sell-to-close fills from Tastytrade (read-only, 1 Dec 2026): contract, fill time UTC, fill price
fills = [('QBTS270115P00007000', '2026-12-01T17:15:02Z', 0.38), ('SMCI261218C00025000', '2026-11-23T14:35:12Z', 2.54),
         ('OI261218P00005000', '2026-11-18T20:53:39Z', 0.50), ('BILI270115P00015000', '2026-10-26T15:58:10Z', 2.19),
         ('VALE261113P00013000', '2026-10-22T13:30:06Z', 0.74), ('VXX261120P00017000', '2026-10-16T13:32:12Z', 0.90)]
marks = list(csv.DictReader(open(os.path.join(ROOT, 'data', 'scratch', 'workaround', 'monitor', 'option_marks.csv'), encoding='utf-8')))


def et_offset(dt):  # US DST 2026 ends Sunday 1 Nov
    return timedelta(hours=-4) if dt < datetime(2026, 11, 1, 6, tzinfo=timezone.utc) else timedelta(hours=-5)


h4 = []
for c, ts, px in fills:
    t = datetime.fromisoformat(ts.replace('Z', '+00:00'))
    et = t + et_offset(t)
    best = None
    for m in marks:
        if m['contract'].replace(' ', '') != c or not m.get('time_utc') or not m.get('mid'):
            continue
        try:
            mt = datetime.fromisoformat(m['time_utc'].replace('Z', '+00:00'))
        except ValueError:
            continue
        if mt.tzinfo is None:
            mt = mt.replace(tzinfo=timezone.utc)
        if mt.date() != t.date():
            continue
        gap = abs((mt - t).total_seconds()) / 60
        if best is None or gap < best[0]:
            best = (gap, float(m['mid']), float(m['bid'] or 0), m['run'])
    blackout = et.hour == 9 and 30 <= et.minute < 45
    row = {'contract': c, 'fill_utc': ts, 'fill_et': et.strftime('%H:%M'), 'fill': px, 'blackout_0930_0945': blackout}
    if best:
        row.update(mark_run=best[3], mark_gap_min=round(best[0]), mid=best[1], bid=best[2],
                   fill_vs_mid_pct=round((px / best[1] - 1) * 100, 1) if best[1] else None,
                   confidence='LOW' if best[0] > 60 else 'OK')
    else:
        row.update(mark_run='NONE', confidence='NO_MARK')
    h4.append(row)
g1 = [r['fill_vs_mid_pct'] for r in h4 if r.get('fill_vs_mid_pct') is not None and r['confidence'] == 'OK' and (r['blackout_0930_0945'] or r['fill_vs_mid_pct'] < 0)]
g2 = [r['fill_vs_mid_pct'] for r in h4 if r.get('fill_vs_mid_pct') is not None and r['confidence'] == 'OK' and not (r['blackout_0930_0945'] or r['fill_vs_mid_pct'] < 0)]
res['H4'] = {'fills': h4, 'n_ok_marks': len(g1) + len(g2), 'rushed_or_below_mid': g1, 'other': g2,
             'p_permutation_one_sided': round(mw_one_sided(g1, g2), 4) if g1 and g2 else None}

# ---------------- Benjamini-Hochberg ----------------
ps = {'H1': res['H1']['p_one_sided_less_than_half'], 'H2': res['H2']['sign_test_p_hedge_gt_hold'],
      'H3': res['H3']['p_fisher_one_sided'], 'H4': res['H4']['p_permutation_one_sided']}
valid = sorted([(p, k) for k, p in ps.items() if p is not None])
m = len(valid)
bh = {}
for q in (0.10, 0.05):
    passed = set()
    for i, (p, k) in enumerate(valid, 1):
        if p <= i / m * q:
            passed = {kk for _, kk in valid[:i]}
    bh[str(q)] = sorted(passed)
res['p_values'] = ps
res['BH_significant'] = bh
json.dump(res, open(os.path.join(HERE, 'stop_cross_results_20261201.json'), 'w', encoding='utf-8'), indent=1, default=str)
print(json.dumps({k: v for k, v in res.items() if k not in ('H2',)}, indent=1, default=str)[:4000])
print('H2', json.dumps({k: v for k, v in res['H2'].items()}, default=str)[:2500])
