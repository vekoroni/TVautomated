import argparse, json, numpy as np
from scipy.stats import norm
# Hold-matched race: target (intraday touch) vs stop (intraday touch at the stop plus the ATR buffer by default; a daily CLOSE
# beyond with --stop-basis close) vs neither, over the sessions left to the planned exit (ACK 22 Nov 2026, any-time rule),
# then the held contract (and the card's contract) valued at each outcome, exit at mid less a quarter of the spread.
a = argparse.ArgumentParser()
a.add_argument("--side", required=True, choices=["PUT", "CALL"]); a.add_argument("--spot", type=float, required=True)
a.add_argument("--vol", type=float, required=True, help="annualised realised vol, store RV20 preferred (0.30 = 30%%)")
a.add_argument("--sessions", type=int, required=True, help="sessions left to the planned exit")
a.add_argument("--target", type=float, required=True); a.add_argument("--stop", type=float, required=True)
a.add_argument("--card-tf", type=float, help="card's measured target-first rate (0-1) on its own clock")
a.add_argument("--card-sessions", type=int); a.add_argument("--card-spot", type=float)
a.add_argument("--contract", action="append", default=[], help="label,strike,iv,cost,spread,dte_now (repeatable)")
a.add_argument("--stop-basis", choices=["intraday", "close"], default="intraday"); a.add_argument("--atr", type=float, help="ATR14 daily, for the 0.25 ATR stop buffer")
a.add_argument("--stop-buffer-atr", type=float, default=0.25)
a.add_argument("--r", type=float, default=0.04); a.add_argument("--paths", type=int, default=40000); a.add_argument("--seed", type=int, default=7)
x = a.parse_args(); rng = np.random.default_rng(x.seed); SPD = 26; put = x.side == "PUT"
BUF = (x.stop_buffer_atr * x.atr if x.atr else 0.0) if x.stop_basis == "intraday" else 0.0   # no ATR given: no buffer, said in the basis
LINE = x.stop + BUF if put else x.stop - BUF
def opt(S, K, s, T):
    T = np.maximum(T, 1e-6); d1 = (np.log(S / K) + (x.r + .5 * s * s) * T) / (s * np.sqrt(T)); d2 = d1 - s * np.sqrt(T)
    return K * np.exp(-x.r * T) * norm.cdf(-d2) - S * norm.cdf(-d1) if put else S * norm.cdf(d1) - K * np.exp(-x.r * T) * norm.cdf(d2)
def race(S0, sessions):
    dt = 1 / 252 / SPD; n = sessions * SPD
    P = S0 * np.exp(np.cumsum(-.5 * x.vol ** 2 * dt + x.vol * np.sqrt(dt) * rng.standard_normal((x.paths, n)), 1))
    hit = (P <= x.target) if put else (P >= x.target); ti = np.where(hit.any(1), hit.argmax(1), 10 ** 9)
    if x.stop_basis == "intraday":                       # the stop acts on any print through the line
        st = (P >= LINE) if put else (P <= LINE); si = np.where(st.any(1), st.argmax(1), 10 ** 9)
    else:                                                # close basis: a daily close beyond the stop
        C = P[:, SPD - 1::SPD]; st = (C > x.stop) if put else (C < x.stop)
        sd = np.where(st.any(1), st.argmax(1), 10 ** 9); si = np.where(sd < 10 ** 9, (sd + 1) * SPD - 1, 10 ** 9)
    tf, sf = ti < si, si < ti; return tf, sf, ~(tf | sf), P[:, -1]
tf, sf, ne, PT = race(x.spot, x.sessions); p = np.array([tf.mean(), sf.mean(), ne.mean()])
out = {"basis": f"GBM no drift, vol {x.vol}, {x.sessions} sessions, target touch intraday, stop {'on a daily close' if x.stop_basis == 'close' else f'intraday at {LINE:g}' + ('' if x.atr else ' (no ATR given: no buffer)')}, {x.paths} paths",
       "no_edge": {"target_first": round(p[0], 3), "stop_first": round(p[1], 3), "neither": round(p[2], 3)}}
pe = None
if x.card_tf is not None and x.card_sessions and x.card_spot:
    b0 = race(x.card_spot, x.card_sessions)[0].mean(); m = x.card_tf / b0 if b0 > 0 else float("nan")
    pe = p.copy(); pe[0] = min(.95, p[0] * m); pe[1:] = p[1:] / p[1:].sum() * (1 - pe[0])
    out["card_edge"] = {"multiplier_vs_random": round(m, 2), "card_rate": x.card_tf, "no_edge_on_card_clock": round(b0, 3),
                        "target_first": round(pe[0], 3), "stop_first": round(pe[1], 3), "neither": round(pe[2], 3),
                        "note": "card history scaled to the new clock: Medium; store replay (race_replay_store.py) is preferred"}
out["contracts"] = []
for c in x.contract:
    lab, K, iv, cost, spr, dte = c.split(","); K, iv, cost, spr, dte = map(float, (K, iv, cost, spr, dte)); hc = spr / 4
    mid = max(1, x.sessions // 2); vt = float(opt(x.target, K, iv, (dte - mid * 7 / 5) / 365)) - hc
    vs = float(opt(x.stop * (1.002 if put else .998), K, iv, (dte - (x.sessions - 1) * 7 / 5) / 365)) - hc
    vn = float((opt(PT[ne], K, iv, (dte - x.sessions * 7 / 5) / 365) - hc).mean()) if ne.any() else float("nan")
    row = {"contract": lab, "cost": cost, "ret_target": round(vt / cost - 1, 3), "ret_stop": round(vs / cost - 1, 3), "ret_neither_avg": round(vn / cost - 1, 3),
           "ev_no_edge": round((p @ [vt, vs, vn]) / cost - 1, 3)}
    if pe is not None: row["ev_card_edge"] = round((pe @ [vt, vs, vn]) / cost - 1, 3)
    out["contracts"].append(row)
print(json.dumps(out, indent=1))
