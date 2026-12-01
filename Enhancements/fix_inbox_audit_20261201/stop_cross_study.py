"""Stop-cross study (pre-registered: STOP_CROSS_STUDY_PREREGISTRATION_20261201.md). Research only; never a gate.

Reads on-disk data only: cards (decisions JSON), the canonical price store (read-only), monitor option closes/marks,
execution_review (held positions). Writes stop_cross_events_20261201.csv beside this file.
Run from the repo root:  venv\\Scripts\\python.exe Enhancements\\fix_inbox_audit_20261201\\stop_cross_study.py
"""
from __future__ import annotations
import csv, glob, json, os, re, sqlite3
from datetime import date

ROOT = os.getcwd()
WORK = os.path.join(ROOT, 'data', 'scratch', 'workaround')
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'stop_cross_events_20261201.csv')
HORIZONS = (1, 3, 5, 10)
CODE = re.compile(r'([A-Z]{1,6})\s*(\d{6})([CP])(\d{8})')


def num(v):
    if isinstance(v, bool) or v is None:
        return None
    try:
        return float(str(v).strip())
    except ValueError:
        return None


def parse_stop(stop, side):
    n = num(stop)
    if n is not None:
        return n, 'NUMBER'
    if not isinstance(stop, str):
        return None, 'NO_STOP'
    word = r'(?:below|<)' if side == 'C' else r'(?:above|>)'   # amendment 1: < and > accepted
    m = re.search(word + r'\s*\$?(\d+(?:\.\d+)?)', stop, re.I)
    return (float(m.group(1)), 'TEXT') if m else (None, 'UNPARSEABLE')


def parse_invalidation(card, side):
    inv = card.get('invalidation')
    if isinstance(inv, dict):
        for key in ('campaign', 'trade'):
            v = inv.get(key)
            if isinstance(v, dict) and num(v.get('v')) is not None:
                return num(v['v']), 'invalidation.' + key
            if num(v) is not None:
                return num(v), 'invalidation.' + key
    text = ' '.join(str(card.get(k) or '') for k in ('stop', 'invalidation', 'thesis_invalidation'))
    word = 'above' if side == 'P' else 'below'
    m = re.search(r'thesis ends ' + word + r'\s+\$?(\d+(?:\.\d+)?)', text, re.I)
    return (float(m.group(1)), 'text') if m else (None, '')


def contract_of(card):
    for key in ('contract_taken', 'contract', 'planned_contract', 'contract_planned'):
        m = CODE.search(str(card.get(key) or '').replace(' ', ''))
        if m:
            return ''.join(m.groups())
    return ''


def norm(c):
    m = CODE.search(str(c or '').replace(' ', ''))
    return ''.join(m.groups()) if m else ''


# ---------- cards ----------
cards, excluded = [], {}
for path in glob.glob(os.path.join(WORK, 'handoff', '*', 'decisions', '*.json')):
    if re.search(r'_v\d+\.json$', path):
        continue
    folder = os.path.basename(os.path.dirname(os.path.dirname(path)))
    fd = re.search(r'(\d{4}-\d{2}-\d{2})', folder)
    try:
        card = json.load(open(path, encoding='utf-8'))
    except Exception:
        excluded['UNREADABLE'] = excluded.get('UNREADABLE', 0) + 1
        continue
    contract = contract_of(card)
    if not contract or not fd:
        excluded['NO_CONTRACT_OR_DATE'] = excluded.get('NO_CONTRACT_OR_DATE', 0) + 1
        continue
    side = CODE.search(contract).group(3)
    stop, how = parse_stop(card.get('stop'), side)
    if stop is None:
        excluded['STOP_' + how] = excluded.get('STOP_' + how, 0) + 1
        continue
    inv, inv_src = parse_invalidation(card, side)
    fill = card.get('fill') if isinstance(card.get('fill'), dict) else {}
    cards.append(dict(path=os.path.relpath(path, ROOT), folder=folder, card_date=fd.group(1),
                      ticker=str(card.get('ticker') or CODE.search(contract).group(1)).upper(), side=side,
                      contract=contract, counter=norm(card.get('contract_counter')), stop=stop, stop_src=how,
                      inv=inv, inv_src=inv_src, card_fill_date=str(fill.get('filled_at_utc') or '')[:10]))

# held positions from execution_review (MANAGE rows): first session held per contract
held_first = {}
for r in csv.DictReader(open(os.path.join(WORK, 'monitor', 'execution_review.csv'), encoding='utf-8')):
    if r['mode'].upper().startswith('MANAGE'):
        c = norm(r['card_contract'])
        if c and (c not in held_first or r['session'] < held_first[c]):
            held_first[c] = r['session']

# ---------- option prices per (contract, session): closes first, else last mark of the session ----------
opt = {}
for r in csv.DictReader(open(os.path.join(WORK, 'monitor', 'option_marks.csv'), encoding='utf-8')):
    c = norm(r['contract'])
    if c:
        opt[(c, r['session'])] = (num(r['bid']), num(r['ask']), 'mark:' + r['run'])
for r in csv.DictReader(open(os.path.join(WORK, 'monitor', 'option_closes.csv'), encoding='utf-8')):
    c = norm(r['contract'])
    if c and num(r['option_bid']) is not None:
        opt[(c, r['session'])] = (num(r['option_bid']), num(r['option_ask']), 'close')

# ---------- amendment 1: MarketData close chains (Phantom, read-only) are the primary option price source ----------
from datetime import timedelta
PH = sqlite3.connect('file:' + os.path.join(ROOT, 'data', 'phantom', 'phantom_history.db') + '?mode=ro', uri=True)
_ph_cache = {}


def ph_dates(contract):
    if contract not in _ph_cache:
        t = CODE.search(contract).group(1)
        rows = PH.execute("SELECT quote_date, bid, ask FROM chain_snapshots WHERE ticker=? AND option_symbol=? "
                          "AND quote_date>='2026-10-01' ORDER BY quote_date", (t, contract)).fetchall()
        _ph_cache[contract] = [(d[:10], b, a) for d, b, a in rows]
    return _ph_cache[contract]


def price(contract, session):
    """(bid, ask, source) for a contract at a session close: MarketData first (exact, then SHIFTED <= 3 days), else monitor."""
    if not contract:
        return None, None, 'NO_CONTRACT'
    s = date.fromisoformat(session)
    for d, b, a in ph_dates(contract):
        dd = date.fromisoformat(d)
        if dd == s and b is not None:
            return float(b), (float(a) if a is not None else None), 'MD'
        if s < dd <= s + timedelta(days=3) and b is not None:
            return float(b), (float(a) if a is not None else None), 'MD_SHIFTED:' + d
    m = opt.get((contract, session))
    if m and m[0] is not None:
        return m[0], m[1], 'MONITOR_' + m[2]
    return None, None, 'MISSING'


# ---------- stock closes (read-only store) ----------
db = os.path.join(ROOT, 'data', 'canonical', 'historical_prices.sqlite')
con = sqlite3.connect(f'file:{db}?mode=ro', uri=True)
tickers = sorted({c['ticker'] for c in cards})
bars = {}
for t in tickers:
    rows = con.execute("SELECT trading_date, close FROM ohlcv_daily WHERE ticker=? AND trading_date>='2026-10-01' "
                       "ORDER BY trading_date", (t,)).fetchall()
    bars[t] = [(d[:10], float(c)) for d, c in rows if c is not None]
con.close()

# sell-to-close fill dates from Tastytrade (read-only, 1 Dec 2026)
SOLD_ON = {'QBTS270115P00007000': '2026-12-01', 'SMCI261218C00025000': '2026-11-23', 'OI261218P00005000': '2026-11-18',
           'BILI270115P00015000': '2026-10-26', 'VALE261113P00013000': '2026-10-22', 'VXX261120P00017000': '2026-10-16'}

# ---------- events ----------
events = []
for c in cards:
    series = bars.get(c['ticker'], [])
    start = c['card_date']
    held_from = held_first.get(c['contract']) or c['card_fill_date'] or ''
    if held_from:
        start = max(start, held_from)
    idx = next((i for i, (d, cl) in enumerate(series) if d > c['card_date'] and d >= start and
                ((c['side'] == 'C' and cl < c['stop']) or (c['side'] == 'P' and cl > c['stop']))), None)
    if idx is None:
        continue
    d0, close0 = series[idx]
    sold = SOLD_ON.get(c['contract'])          # a position sold before the cross was not held at the cross
    is_held = bool(held_from) and held_from <= d0 and not (sold and sold < d0)
    ev = dict(c, cross_date=d0, close_at_cross=close0, group='HELD' if is_held else 'CARDED',
              thesis='UNKNOWN')
    if c['inv'] is not None:
        broken = close0 < c['inv'] if c['side'] == 'C' else close0 > c['inv']
        ev['thesis'] = 'BROKEN' if broken else 'INTACT'
    ev['bid0'], ev['ask0'], ev['src0'] = price(c['contract'], d0)
    ev['ctr_bid0'], ev['ctr_ask0'], ev['ctr_src0'] = price(c['counter'], d0)
    for h in HORIZONS:
        j = idx + h
        if j >= len(series):
            ev[f'stock_rec_{h}'] = 'NOT_YET'
            ev[f'bid_{h}'] = ev[f'ctr_bid_{h}'] = None
            continue
        dh, clh = series[j]
        ev[f'date_{h}'] = dh
        ev[f'stock_rec_{h}'] = 'Y' if ((c['side'] == 'C' and clh >= c['stop']) or (c['side'] == 'P' and clh <= c['stop'])) else 'N'
        ev[f'bid_{h}'], _, ev[f'src_{h}'] = price(c['contract'], dh)
        ev[f'ctr_bid_{h}'], _, ev[f'ctr_src_{h}'] = price(c['counter'], dh)
    events.append(ev)
PH.close()

cols = ['ticker', 'side', 'contract', 'group', 'folder', 'card_date', 'stop', 'stop_src', 'inv', 'inv_src', 'thesis', 'cross_date',
        'close_at_cross', 'bid0', 'ask0', 'src0', 'counter', 'ctr_bid0', 'ctr_ask0', 'ctr_src0']
for h in HORIZONS:
    cols += [f'date_{h}', f'stock_rec_{h}', f'bid_{h}', f'src_{h}', f'ctr_bid_{h}', f'ctr_src_{h}']
with open(OUT, 'w', newline='', encoding='utf-8') as fh:
    w = csv.DictWriter(fh, fieldnames=cols + ['path'], extrasaction='ignore')
    w.writeheader()
    w.writerows(sorted(events, key=lambda e: e['cross_date']))
print('cards with a parsed stop', len(cards), 'excluded', excluded)
print('cross events', len(events), 'held', sum(e['group'] == 'HELD' for e in events))
print('wrote', OUT)
