"""WP01 acceptance replay, 18 Nov - 1 Dec 2026: position_state.py run once per session (post-close) on the real positions.

Positions and working orders are rebuilt from the Tastytrade fills and orders read on 1 Dec (read-only). Underlying
highs, lows and closes come from the canonical price store, and option bid/ask from MarketData close chains (Phantom),
both opened read-only. Fires are the monitor's own records in execution_review.csv. Cards are today's files, so a card
edited after a session is read as it is now; this is a known limit of the replay.
Writes wp01_replay_20261201.md beside this file. Nothing in monitor\\ is written.
"""
from __future__ import annotations
import json, os, sqlite3, sys
from datetime import date, datetime, timezone

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'data', 'scratch', 'workaround'))
import position_state as ps  # noqa: E402

RULES = ps.load_rules(os.path.join(ROOT, 'config', 'position_exit_rules_v1.json'))
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'wp01_replay_20261201.md')

# (contract, quantity, average cost, opened on, closed on or None, sell fill) from the Tastytrade orders
HOLDINGS = [('SMCI261218C00025000', 1, 2.26, '2026-11-18', '2026-11-23', 2.54),
            ('GRAB270115C00003000', 1, 0.15, '2026-11-20', None, None),
            ('POET270115P00003000', 2, 0.32, '2026-11-25', None, None),
            ('AM270115C00020000', 1, 1.15, '2026-11-25', None, None),
            ('QBTS270115P00007000', 1, 0.56, '2026-11-30', '2026-12-01', 0.38),
            ('VFC270115C00022500', 1, 0.50, '2026-12-01', None, None),
            ('SABR270115C00005500', 1, 0.77, '2025-01-24', None, None)]
# working GTC sells (contract, price, placed on, order id)
WORKING = [('AM270115C00020000', 1.90, '2026-11-25', 530528860), ('VFC270115C00022500', 0.89, '2026-12-01', 532223585)]
# the monitors' own fire records (execution_review.csv)
FIRES = [{'contract': 'SMCI261218C00025000', 'rule': 'GUARD', 'at': '2026-11-19',
          'evidence': 'BE guard + gap-fail fired intraday and on the close (execution_review 19 Nov)', 'confidence': 'High'},
         {'contract': 'GRAB270115C00003000', 'rule': 'EXPECTATION_EXIT', 'at': '2026-11-25',
          'evidence': 'card exit: no 15:50 print >= 2.95 in 3 sessions (execution_review 27 Nov)', 'confidence': 'High'},
         {'contract': 'POET270115P00003000', 'rule': 'EXPECTATION_EXIT', 'at': '2026-11-27',
          'evidence': 'close 3.88 above the 3.78 expectation line (execution_review 27 Nov)', 'confidence': 'Medium'}]
SESSIONS = ['2026-11-18', '2026-11-19', '2026-11-20', '2026-11-23', '2026-11-24', '2026-11-25', '2026-11-27', '2026-11-30', '2026-12-01']


def sym(c):
    t = ps.OCC.search(c).group(1)
    return t.ljust(6) + c[len(t):]


bars = sqlite3.connect('file:' + os.path.join(ROOT, 'data', 'canonical', 'historical_prices.sqlite') + '?mode=ro', uri=True)
chains = sqlite3.connect('file:' + os.path.join(ROOT, 'data', 'phantom', 'phantom_history.db') + '?mode=ro', uri=True)
cards = ps.load_cards(os.path.join(ROOT, 'data', 'scratch', 'workaround', 'handoff'))
counters = {}
for card in cards:
    for c, role in ps._card_contracts(card).items():
        if role == 'COUNTER':
            counters[str(card.get('ticker')).upper()] = c

state, lines = None, ['# WP01 acceptance replay, 18 Nov - 1 Dec 2026', '',
                      'position_state.py run once per session after the close, on the real positions (Tastytrade fills and orders), '
                      'store highs/lows/closes and MarketData close quotes. Read-only. Cards as they are on disk today.', '']
for s in SESSIONS:
    held = [h for h in HOLDINGS if h[3] <= s and (h[4] is None or h[4] > s)]
    positions = [{'symbol': sym(c), 'quantity': q, 'quantity-direction': 'Long', 'average-open-price': str(a), 'mark-price': ''}
                 for c, q, a, *_ in held]
    orders = [{'id': oid, 'status': 'Live', 'time-in-force': 'GTC', 'price': str(p),
               'legs': [{'action': 'Sell to Close', 'symbol': sym(c), 'quantity': 1, 'remaining-quantity': 1}]}
              for c, p, placed, oid in WORKING if placed <= s and any(h[0] == c for h in held)]
    fills = [{'symbol': sym(c), 'action': 'Sell to Close', 'fill-price': str(f), 'filled-at': closed + 'T15:00:00Z'}
             for c, q, a, o, closed, f in HOLDINGS if closed == s]
    unds, quotes = {}, {}
    for c, *_ in held:
        t = ps.OCC.search(c).group(1)
        r = bars.execute("SELECT high, low, close FROM ohlcv_daily WHERE ticker=? AND substr(trading_date,1,10)=?", (t, s)).fetchone()
        if r:
            unds[t] = {'high': r[0], 'low': r[1], 'close': r[2], 'last': r[2]}
        for k in (c, counters.get(t)):
            if not k:
                continue
            q = chains.execute("SELECT bid, ask FROM chain_snapshots WHERE ticker=? AND option_symbol=? AND substr(quote_date,1,10)=?",
                               (t, k, s)).fetchone()
            if q:
                quotes[k] = {'bid': q[0], 'ask': q[1]}
    broker = {'positions': positions, 'orders': orders, 'fills': fills, 'read_at_utc': s + 'T21:20:00Z'}
    state = ps.build_state(broker, cards, state, {'underlyings': unds, 'quotes': quotes}, date.fromisoformat(s),
                           datetime.fromisoformat(s + 'T21:20:00+00:00'), RULES, fires=[f for f in FIRES if f['at'] <= s])
    lines += [f'## {s}', '']
    for r in state['positions']:
        extra = f", crossed {r['crossed_at']} ({r.get('fired_rule')}), {r.get('sessions_unactioned')} session(s) without a decision" if r.get('crossed_at') and r['state'] == 'STOP_CROSSED' else ''
        lines.append(f"- **{r['state']}** {r['contract']} x{r.get('quantity')}{extra}" + (f" [{', '.join(r['flags'])}]" if r.get('flags') else '')
                     + (f" - push" if r.get('push') else ''))
        first = str(r.get('ticket') or '').splitlines()[:1]
        if first and r['state'] not in ('STOP_CROSSED',):
            lines.append(f"  {first[0]}")
    lines.append('')
smci = []
open(OUT, 'w', encoding='utf-8').write('\n'.join(lines))
print('\n'.join(lines))
