"""Saved-only macro operating cycle and automatic board-publication adapter.

No provider/client imports. Writes only its own cycle directory. CLI reads the
saved board and a short mode=ro SQLite snapshot; never runs a board or pipeline.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3

import pandas as pd

from . import conditions
from .cycle_evidence import short_windows, forced_calendar
from .cycle_io import encoded, digest, capture, writer, publish, read_records, append_records, atomic
from .cycle_narrative import assemble, validate_author_input, tripwires
from .cycle_scoring import forward_calls, score_forward, forward_summary, score_calls, instant

ROOT = Path(__file__).resolve().parents[1]
# S5.1 (27 Nov 2026): the one owner of the saved raw inputs a cycle captures (board adapter, CLI and replay tool).
RAW_INPUT_KEYS = ('macro_packet', 'bond_state', 'liquidity_monitor', 'us_money_index', 'enrichment', 'enrichment_delta',
                  'event_payload', 'forward_bias', 'vix_term_snapshot', 'futures_snapshot')
POLICY = ROOT / 'config/macro_operating_cycle_v1.json'


def load_policy(path=POLICY):
    policy = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    if policy['authority'] != 'ADVISORY_ONLY': raise ValueError('Macro cycle must remain advisory')
    return policy


def _safe(value):
    # Pandas frames become selected logical rows, not a physical DB/WAL fingerprint.
    if isinstance(value, pd.DataFrame): return value.reset_index().astype(str).to_dict('records')
    return value


def make_windows(fred, closes, board_config, policy):
    sessions = closes.index
    series = {}
    for name in ('DGS2', 'DGS10', 'WALCL', 'WTREGEN', 'RRPONTSYD', 'VIXCLS', 'DEXUSEU', 'SPREAD_2Y10Y'):
        series[name] = conditions.fred_point_in_time(fred, name, 'weekly' if name in ('WALCL', 'WTREGEN') else 'daily', sessions, board_config)
    for name in ('SPY', 'QQQ', 'IWM', 'HYG', 'LQD', 'USO', 'UUP'):
        if name in closes: series['PRICE:' + name] = closes[name]
    result = short_windows(series, sessions, policy)
    for name, rows in result.items():
        for row in rows.values():
            if isinstance(row, dict):
                row['source'] = 'saved FRED release-lag aligned' if not name.startswith('PRICE:') else 'saved split-adjusted ETF prices'
    return result


def _documents(raw):
    out = {}
    mapping = {'macro_packet': 'packet', 'bond_state': 'bond', 'liquidity_monitor': 'liquidity',
               'us_money_index': 'usmi', 'enrichment': 'news', 'enrichment_delta': 'news', 'event_payload': 'events'}
    import io
    for key, (name, data) in raw.items():
        if key not in mapping: continue
        if name.lower().endswith('.csv'):
            frame = pd.read_csv(io.BytesIO(data)); obj = json.loads(frame.tail(1).to_json(orient='records'))
            out[mapping[key]] = obj[0] if obj else {}
        else:
            out[mapping[key]] = json.loads(data.decode('utf-8-sig'))
    return out


def _authored(path, cutoff, *, approvals=None, expected_handoff=None):
    """S9 (28 Nov 2026): ACK's approval comes from the AVSHUNTER ledger keyed by content hash and is applied in
    memory only (the authored file is never written); an invalid file fails in plain English."""
    if not path.exists():
        if (expected_handoff or {}).get('installed'):
            raise ValueError('Narrative handoff says installed but its input file is missing')
        return None
    from .cycle_authoring import apply_ledger_approval, plain
    author = json.loads(path.read_text(encoding='utf-8-sig'))
    if (author.get('draft_handoff') or {}).get('version') and (author.get('approval') or {}).get('state') != 'RESEARCH_DRAFT':
        raise ValueError('Generated input cannot carry its own approval; ACK ledger required')
    ledger = Path(approvals) if approvals is not None else ROOT / load_policy()['author_approvals']
    author = apply_ledger_approval(author, ledger)
    if (author.get('draft_handoff') or {}).get('version'):
        if expected_handoff is None:
            return None  # A historical/legacy packet cannot consume a later automatic draft.
        expected = expected_handoff or {}
        if author['draft_handoff'].get('input_manifest_sha256') != expected.get('input_manifest_sha256'):
            raise ValueError('Generated narrative does not match this FULL input manifest')
        approved = (author.get('approval') or {}).get('state') == 'ACK_APPROVED_ADVISORY'
        if expected.get('status') != 'DRAFT_READY_FOR_ACK' and not approved:
            return None  # Never substitute an older generated draft for a failed new handoff.
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected.get('author_sha256') and not approved:
            raise ValueError('Generated narrative bytes changed; explicit ACK review required')
    try:
        validate_author_input(author)
    except ValueError as exc:
        raise ValueError('Authored house view rejected: ' + plain(str(exc))) from exc
    if instant(author.get('evidence_cutoff_utc', author['as_of_utc'])) > instant(cutoff): raise ValueError('Authored evidence is newer than the cycle cutoff')
    return author


_CALL_PROVENANCE = ('record_id', 'kind', 'known_at_utc', 'authored_input_sha256', 'approval_state', 'authority', 'content_sha256')


def _call_content(row):
    """The authored content of a call, without provenance or approval (legacy journal rows included)."""
    return {k: v for k, v in row.items() if k not in _CALL_PROVENANCE}


def run_cycle(payload, *, output_dir, **kwargs):
    # Serialize the whole transaction; lower-level journals also guard direct callers.
    with writer(Path(output_dir) / 'cycle_writer'):
        return _run_cycle(payload, output_dir=output_dir, **kwargs)


def _replay_fred_view(fred, as_of, fetched_at_utc, cutoff):
    """S2.5 (27 Nov 2026): a history fetched after the cutoff is limited to what each series' publication rule says was
    public by then; a series without a rule is excluded. A history fetched by the cutoff (live) is used as read."""
    if fetched_at_utc is None or instant(fetched_at_utc) <= instant(cutoff):
        return fred, {}, 'LIVE_AS_FETCHED'
    from contracts.fred_publication import published_by
    kept, excluded = {}, {}
    for name, column in fred.loc[:str(as_of)].items():
        observed = column.dropna()
        flags = [published_by(name, d, as_of) for d in observed.index]
        if any(f is None for f in flags):
            excluded[name] = 'EXCLUDED_NO_PUBLICATION_RULE_IN_REPLAY'
            continue
        kept[name] = observed[[bool(f) for f in flags]]
    return pd.DataFrame(kept).reindex(fred.index), excluded, 'REPLAY_PUBLICATION_RULES'


def _run_cycle(payload, *, opens, closes, fred, raw, board_config, output_dir, policy=None,
              author=None, observations=None, archive_calls=None, fred_fetched_at_utc=None):
    policy = policy or load_policy()
    output_dir = Path(output_dir)
    # Every operation below uses an explicit clock. No hidden current-time scoring.
    cutoff = payload['built_at_utc']; instant(cutoff)
    if author:
        validate_author_input(author)
        if instant(author.get('evidence_cutoff_utc', author['as_of_utc'])) > instant(cutoff): raise ValueError('Future authored evidence')
        assembly = payload.get('cycle_assembly_utc', cutoff)
        if instant(author.get('authored_at_utc', author['as_of_utc'])) > instant(assembly): raise ValueError('Authorship newer than assembly; supply an explicit assembly clock')
    raw = dict(raw)
    for expression in (author or {}).get('etf_book', []):
        quote = expression.get('saved_option_quote') or {}
        path = quote.get('source_path')
        if not path or str(path).startswith(('http:', 'https:', '\\\\')): continue
        try:
            data = Path(path).read_bytes(); sha = hashlib.sha256(data).hexdigest()
            if sha == quote.get('source_sha256'): raw['option_quote_' + sha] = (Path(path).name, data)
        except OSError: pass  # Explicit OPTION_PAYOFF_UNASSESSED below, not a fabricated quote.
    for observation in observations or []:
        source = observation.get('source_path')
        if not source or str(source).startswith(('http:', 'https:', '\\\\')):
            raise ValueError('Authored outcome needs a local saved source_path; no fetch permitted')
        data = Path(source).read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        if sha != observation.get('source_sha256'):
            raise ValueError('Authored outcome saved-source hash mismatch')
        if 'outcome' not in observation:
            saved = json.loads(data.decode('utf-8-sig'))
            rows = saved if isinstance(saved, list) else saved.get('observations', [saved])
            fields = ('series', 'unit', 'source', 'value', 'observed_at_utc', 'published_at_utc', 'status', 'vintage', 'benchmark', 'contract', 'roll_rule', 'settlement')
            if not any(all(r.get(k) == observation.get(k) for k in fields) for r in rows):
                raise ValueError('Typed outcome values disagree with archived source rows')
        raw['outcome_evidence_' + sha] = (Path(source).name, data)
    as_of = date.fromisoformat(payload['as_of_session'])
    from avshunter.shared.xnys_calendar import is_xnys_session, session_bounds
    if not is_xnys_session(as_of) or session_bounds(as_of)[1] > instant(cutoff):
        raise ValueError('Reference close must be completed at the knowledge cutoff')
    opens, closes = opens.loc[:str(as_of)], closes.loc[:str(as_of)]
    # Histories are evidence-as-read, not asserted point-in-time release vintages.
    fred, fred_exclusions, fred_basis = _replay_fred_view(fred, as_of, fred_fetched_at_utc, cutoff)
    windows = make_windows(fred, closes, board_config, policy)
    calendar = forced_calendar(as_of, closes, policy)
    sources = _documents(raw)
    sources['fred_latest'] = {k: {'value': float(v.dropna().iloc[-1]),
                                'observation_date': str(v.dropna().index[-1].date()),
                                'status': 'AS_READ_REVISED_HISTORY_NOT_VINTAGE_CERTIFIED'}
                               for k, v in fred.loc[:str(as_of)].items() if len(v.dropna())}
    sources['fred_frame'] = fred.loc[:str(as_of)]  # S4 governed readings (the same rows captured as fred_history)
    manifest = {}
    with writer(output_dir):
        for key, (name, data) in raw.items(): manifest[key] = capture(output_dir, name, data)
        for key, obj in [('board_payload', payload), ('selected_open_rows', _safe(opens)),
                         ('selected_close_rows', _safe(closes)), ('fred_history', _safe(fred)),
                         ('policy', policy), ('board_config', board_config), ('authored_input', author),
                         ('authored_outcomes', observations or [])]:
            manifest[key] = capture(output_dir, key, encoded(obj))
        # Runtime evidence is bound even when calc_version has not changed.
        runtime = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(Path(__file__).parent.glob('cycle_*.py'))}
        runtime[Path(__file__).name] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        from . import full_narrative_handoff
        runtime['full_narrative_handoff.py'] = hashlib.sha256(Path(full_narrative_handoff.__file__).read_bytes()).hexdigest()
        manifest['runtime'] = capture(output_dir, 'runtime_hashes', encoded(runtime))
    previous = None
    pointer = output_dir / 'latest.json'
    if pointer.exists():
        p = json.loads(pointer.read_text()); blob = Path(p['json']).read_bytes()
        if hashlib.sha256(blob).hexdigest() != p['sha256']: raise ValueError('Previous narrative hash mismatch')
        previous = json.loads(blob)
        # A retry of the identical capture should not create an endless version chain.
        if previous.get('input_manifest') == manifest:
            report = json.loads((output_dir / 'runs' / (previous['narrative_id'] + '.json')).read_text())
            return {**report, 'idempotent': True}
    narrative = assemble(payload, sources, windows, calendar, policy, manifest, author, previous)
    from .cycle_governance import classify_saved
    narrative['fred_basis'] = fred_basis
    narrative['fred_replay_exclusions'] = fred_exclusions
    narrative['market_scenario_outcome'] = classify_saved((author or {}).get('market_scenarios') or {}, closes, cutoff, manifest['selected_close_rows']['sha256'])
    # S7 (28 Nov 2026): one measurement owner, shared with the intake overlay (S5 registry, own units and dates).
    from .cycle_tripwires import measure_all
    measurements = measure_all(fred, closes, raw, as_of, policy, board_config)
    futures_rows = (json.loads(raw['futures_snapshot'][1].decode('utf-8-sig')).get('rows', [])
                    if 'futures_snapshot' in raw else [])
    # S6.4: Fed-path MODEL from /SR3 plus the dated target range; context only, never changes the policy state.
    policy_dims = ((narrative.get('driver_readings') or {}).get('policy') or {}).get('dimensions')
    if isinstance(policy_dims, dict):
        from contracts.tastytrade_futures import fed_path_model
        policy_dims['fed_path_model'] = fed_path_model(futures_rows, policy_dims.get('administered_setting'), str(as_of))
    narrative['measurements'] = measurements
    narrative['tripwire_observations'] = tripwires(author, measurements, (previous or {}).get('tripwire_observations'), policy)
    # The ID covers the alert observations too, not only prose and driver states.
    narrative.pop('narrative_id')
    narrative['narrative_id'] = 'macro_' + str(as_of) + '_' + digest(narrative)[:24]
    calendar_record = {'contract_version': 'macro_forced_flow_calendar_v1', 'calc_version': policy['calc_version'],
                       'authority': 'ADVISORY_ONLY', 'input_hashes': {k: v['sha256'] for k, v in manifest.items()}, **calendar}
    calendar_path = output_dir / 'calendars' / ('forced_flow_calendar_' + str(as_of) + '_' + digest(calendar_record)[:24] + '.json')
    with writer(output_dir):
        from .cycle_io import immutable
        immutable(calendar_path, encoded(calendar_record))
    current_calls = []
    if 'forward_bias' in raw:
        import io
        name, data = raw['forward_bias']
        rows = pd.read_csv(io.BytesIO(data)).fillna('').to_dict('records')
        current_calls = forward_calls(rows, cutoff, hashlib.sha256(data).hexdigest(), policy)
    calls_path = output_dir / 'forward_calls.jsonl'
    existing_calls = {r['record_id']: r for r in read_records(calls_path)}
    candidates = {}
    for call in list(archive_calls or []) + current_calls:
        rid = call['record_id']
        if rid in existing_calls:
            old = existing_calls[rid]
            # Identical captured forecast remains frozen under its ORIGINAL policy.
            # Unrelated governance/runtime changes are not new forecast evidence.
            provenance = {'known_at_utc', 'calc_version', 'policy_sha256'}
            if {k: v for k, v in old.items() if k not in provenance} != {k: v for k, v in call.items() if k not in provenance}:
                raise ValueError('Forward call identity conflict')
            if instant(call['known_at_utc']) < instant(old['known_at_utc']):
                raise ValueError('Earlier publication evidence found; explicit clock correction required')
            continue  # Same bytes are the same call, not a fresh forecast on each board refresh.
        if rid not in candidates or instant(call['known_at_utc']) < instant(candidates[rid]['known_at_utc']):
            candidates[rid] = call
    append_records(calls_path, list(candidates.values()))
    calls = read_records(calls_path)
    bars = pd.DataFrame({'open': opens['SPY'], 'close': closes['SPY']}) if 'SPY' in opens and 'SPY' in closes else pd.DataFrame()
    outcomes = score_forward(calls, bars, cutoff)
    append_records(output_dir / 'forward_scores.jsonl', outcomes, ignore_on_conflict=('assessed_at_utc',))
    authored_calls = []
    for kind in ('wrong_worlds', 'event_calls', 'playbook_choices', 'forced_flow_predictions', 'event_forecasts'):
        for call in (author or {}).get(kind, []):
            if kind == 'event_forecasts':
                call = {**call, 'due_at_utc': call['resolution']['window_end_utc']}
            # S1.2 (ACK Q3 27 Nov 2026): a call is bound to its own content, not to the whole authored file, and
            # carries no approval state; approval is a separate record keyed by the authored input's hash.
            authored_calls.append({**call, 'content_sha256': digest(call), 'record_id': digest([call['call_id'], digest(call)]),
                                   'kind': kind, 'known_at_utc': author.get('authored_at_utc', author['as_of_utc']),
                                   'authored_input_sha256': manifest['authored_input']['sha256'],
                                   'authority': 'ADVISORY_ONLY'})
    existing_authored = read_records(output_dir / 'authored_calls.jsonl')
    previous_calls = {c['call_id']: c for c in existing_authored}
    for call in authored_calls:
        if call['call_id'] in previous_calls and _call_content(call) != _call_content(previous_calls[call['call_id']]):
            raise ValueError('Changed authored call requires a new call_id/correction lineage')
    append_records(output_dir / 'authored_calls.jsonl', [c for c in authored_calls if c['call_id'] not in previous_calls])
    approval_state = narrative['governance']['approval_state']
    if author:
        append_records(output_dir / 'authored_approvals.jsonl', [{
            'record_id': digest([manifest['authored_input']['sha256'], approval_state]),
            'authored_input_sha256': manifest['authored_input']['sha256'], 'approval_state': approval_state,
            'recorded_at_utc': cutoff, 'authority': 'ADVISORY_ONLY'}], ignore_on_conflict=('recorded_at_utc',))
    approvals = {r['authored_input_sha256']: r['approval_state'] for r in read_records(output_dir / 'authored_approvals.jsonl')}
    current_ids = {c['call_id'] for c in authored_calls}
    all_authored = [{**c, 'approval_state': approval_state if c['call_id'] in current_ids
                     else approvals.get(c.get('authored_input_sha256'), c.get('approval_state', 'LEGACY_NOT_ASSERTED'))}
                    for c in read_records(output_dir / 'authored_calls.jsonl')]
    authored_scores = score_calls(all_authored, observations or [], cutoff)
    append_records(output_dir / 'daily_scores.jsonl', authored_scores, ignore_on_conflict=('assessed_at_utc',))
    # Advance the narrative pointer only after all required journals succeeded.
    target = publish(output_dir, narrative)
    report = {'status': narrative['status'], 'narrative_id': narrative['narrative_id'], 'narrative': str(target),
              'authority': 'ADVISORY_ONLY', 'source_captures': len(manifest), 'provider_calls': 0,
              'forward': forward_summary(calls, outcomes), 'authored_calls': len(all_authored),
              'authored_status_counts': {s: sum(r['status'] == s for r in authored_scores) for s in sorted({r['status'] for r in authored_scores})},
              'driver_states': {k: {'state': v['state'], 'status': v['status']} for k, v in narrative['driver_readings'].items()},
              'knowledge_cutoff_utc': cutoff, 'reference_session': str(as_of)}
    report['forced_flow_calendar'] = str(calendar_path)
    report['tripwires'] = narrative['tripwire_observations']
    with writer(output_dir):
        from .cycle_io import immutable
        immutable(output_dir / 'runs' / (narrative['narrative_id'] + '.json'), encoded(report))
        atomic(output_dir / 'run_latest.json', encoded(report))
    return report


def archive_inventory(folder, policy):
    """Use board capture clocks, never infer a timezone from file names."""
    folder = Path(folder); by_sha = {}; skipped = []; clock_evidence = []
    for path in sorted((folder / 'snapshots').glob('board_*.json')):
        doc = json.loads(path.read_text(encoding='utf-8-sig'))
        entry = (doc.get('inputs') or {}).get('forward_bias') or {}
        if not entry.get('archived_as'): continue
        saved = folder / 'inputs' / entry['archived_as']
        if not saved.is_file():
            skipped.append({'snapshot': str(path), 'reason': 'ARCHIVED_CALL_BYTES_MISSING'}); continue
        data = saved.read_bytes(); sha = hashlib.sha256(data).hexdigest()
        if sha != entry.get('sha256'): raise ValueError('Archived forward-call hash mismatch')
        clock = doc.get('built_at_utc')
        if not clock:
            skipped.append({'snapshot': str(path), 'reason': 'PUBLICATION_CLOCK_UNKNOWN'}); continue
        instant(clock)
        clock_evidence.append({'snapshot': str(path), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                               'forward_source_sha256': sha, 'built_at_utc': clock})
        if sha not in by_sha or instant(clock) < instant(by_sha[sha][0]): by_sha[sha] = (clock, data)
    calls = []
    import io
    for sha, (clock, data) in sorted(by_sha.items()):
        calls.extend(forward_calls(pd.read_csv(io.BytesIO(data)).fillna('').to_dict('records'), clock, sha, policy))
    artifacts = list((folder / 'inputs').glob('*forward_bias*.csv'))
    orphaned = [{'artifact': str(p), 'reason': 'NO_VERIFIED_PUBLICATION_CLOCK_LINK'} for p in artifacts
                if hashlib.sha256(p.read_bytes()).hexdigest() not in by_sha]
    return calls, {'distinct_archived_artifacts': len(by_sha), 'call_rows': len(calls), 'exclusions': skipped,
                   'archived_csv_files': len(artifacts), 'unlinked_artifacts': orphaned,
                   'publication_clock_evidence': clock_evidence,
                   'clock_convention': 'EARLIEST_SAVED_BOARD_PUBLICATION_REFERENCING_BYTES'}


def board_adapter(payload, *, opens, closes, fred, external, board_config, output_dir, replay=False):
    raw = {name: (read.file.name, read.file.read_bytes()) for name, read in external.items()
           if read.file and read.file.is_file() and name in RAW_INPUT_KEYS}
    policy = load_policy()
    packet = json.loads(raw['macro_packet'][1].decode('utf-8-sig')) if 'macro_packet' in raw else {}
    handoff = (packet.get('_builder_metadata') or {}).get('narrative_handoff')
    if handoff and handoff.get('input_manifest_sha256') != (packet.get('_builder_metadata') or {}).get('input_manifest_sha256'):
        raise ValueError('Narrative handoff/packet input-manifest mismatch')
    author = _authored(ROOT / policy['author_input'], payload['built_at_utc'], expected_handoff=handoff)
    if handoff:
        payload = {**payload, 'cycle_authoring_handoff': handoff}
    if author and author.get('input_contract_version') == 'macro_research_input_v2':
        payload = {**payload, 'cycle_assembly_utc': datetime.now(timezone.utc).isoformat()}
    obs_path = ROOT / policy['outcome_input']
    observations = json.loads(obs_path.read_text(encoding='utf-8-sig')) if obs_path.exists() else []
    folder = Path(output_dir) / 'operating_cycle'
    return run_cycle(payload, opens=opens, closes=closes, fred=fred, raw=raw, board_config=board_config,
                     output_dir=folder, policy=policy, author=author, observations=observations)


def _fred_fetched_at(master_path):
    """Latest fetch time recorded in the FRED series manifest beside the master (S2.5). When it is unknown the
    replay is treated as fetched now, so publication rules apply (conservative; never a look-ahead)."""
    import csv
    from datetime import datetime, timezone
    manifest = Path(master_path).with_name('avshunter_fred_series_manifest.csv')
    stamps = []
    if manifest.exists():
        for row in csv.DictReader(manifest.read_text(encoding='utf-8-sig').splitlines()):
            try:
                stamps.append(instant(str(row.get('fetched_utc') or '').strip()))
            except (ValueError, AttributeError):
                continue
    latest = max(stamps) if stamps else datetime.now(timezone.utc)
    return latest.strftime('%Y-%m-%dT%H:%M:%SZ')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--board', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--backfill-forward', action='store_true')
    args = p.parse_args()
    html = args.board.read_text(encoding='utf-8'); marker = 'const BOARD='
    start = html.index(marker) + len(marker)
    payload, _ = json.JSONDecoder().raw_decode(html[start:])
    config = json.loads((ROOT / 'macro_board/config/macro_board_config_v1.json').read_text())
    from . import sources as src
    tickers = sorted(set(load_policy()['trend_etfs']) | {'HYG', 'LQD', 'USO', 'UUP'})
    # Existing loader is mode=ro; promptly closes its connection after the bounded query.
    opens, closes, _ = src.load_prices(ROOT / config['sources']['price_db'], tickers, config['history_start'])
    fred = src.load_fred(ROOT / config['sources']['fred_master'])
    kind = (payload.get('build') or {}).get('kind', 'EVENING')
    suffix = '' if kind == 'EVENING' else '_' + kind.lower()
    snapshot = args.board.parent / 'snapshots' / f"board_{payload['as_of_session']}{suffix}.json"
    doc = json.loads(snapshot.read_text())
    if doc['built_at_utc'] != payload['built_at_utc']: raise ValueError('Board/snapshot revision mismatch')
    raw = {'saved_board': (args.board.name, args.board.read_bytes())}
    for key, entry in doc.get('inputs', {}).items():
        if key not in RAW_INPUT_KEYS: continue
        if entry.get('archived_as'):
            path = args.board.parent / 'inputs' / entry['archived_as']; data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() != entry['sha256']: raise ValueError('Saved input hash mismatch')
            raw[key] = (path.name, data)
    packet = json.loads(raw['macro_packet'][1].decode('utf-8-sig')) if 'macro_packet' in raw else {}
    handoff = (packet.get('_builder_metadata') or {}).get('narrative_handoff')
    if handoff and handoff.get('input_manifest_sha256') != (packet.get('_builder_metadata') or {}).get('input_manifest_sha256'):
        raise ValueError('Narrative handoff/packet input-manifest mismatch')
    policy = load_policy(); author = _authored(ROOT / policy['author_input'], payload['built_at_utc'], expected_handoff=handoff)
    if handoff: payload = {**payload, 'cycle_authoring_handoff': handoff}
    calls, inventory = archive_inventory(args.board.parent, policy) if args.backfill_forward else ([], {})
    # Never backfill a future publication into an earlier cutoff.
    calls = [c for c in calls if instant(c['known_at_utc']) <= instant(payload['built_at_utc'])]
    # Preserve the verified historical CSV bytes before existing rolling retention
    # can remove them. Unlinked artifacts stay unassessed; copying grants no clock.
    if args.backfill_forward:
        with writer(args.output):
            for path in (args.board.parent / 'inputs').glob('*forward_bias*.csv'):
                capture(args.output, path.name, path.read_bytes())
            for path in (args.board.parent / 'snapshots').glob('board_*.json'):
                capture(args.output, path.name, path.read_bytes())
    report = run_cycle(payload, opens=opens, closes=closes, fred=fred, raw=raw, board_config=config,
                       output_dir=args.output, author=author, archive_calls=calls,
                       fred_fetched_at_utc=_fred_fetched_at(ROOT / config['sources']['fred_master']))
    report['archive_inventory'] = inventory
    with writer(args.output):
        from .cycle_io import immutable
        immutable(args.output / 'archive_inventories' / (digest(inventory) + '.json'), encoded(inventory))
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == '__main__': main()
