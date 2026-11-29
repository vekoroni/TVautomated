"""v3 automations beside the old feeds on the board (phase 1, ACK 28 Nov 2026). Display only, never raises.

Reads the latest accepted v3 files through contracts.macro_v3_intake.read_latest (hash-checked archive copies) and
summarises them next to the three old feeds, so ACK can compare the two before any consumer is switched. Nothing here
feeds a gate, score, rank, the cycle or the pipeline (CLAUDE.md rule 6).
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

OLD_FEEDS = (('us_money_index', 'US Money Index', 'news_narrative'), ('enrichment', 'News enrichment delta', 'news_narrative'),
             ('event_payload', 'Economic events', 'event_calendar'))


def _count(items, key):
    out = {}
    for item in items or []:
        if isinstance(item, dict):
            out[item.get(key) or 'NOT_STATED'] = out.get(item.get(key) or 'NOT_STATED', 0) + 1
    return out


WHEN_WRITTEN = {'TRIGGERED': 'MET_WHEN_WRITTEN', 'NOT_TRIGGERED': 'NOT_MET_WHEN_WRITTEN'}


def when_written(doc: dict, measure) -> dict:
    """Each invalidation condition and event-call resolution judged against AVSHUNTER's measured value for the last US
    session completed at the file's evidence cutoff (ACK 28 Nov 2026). GPT never sees these values (D-1), so a
    threshold can already be met when it is written; that is labelled, never hidden. Never raises."""
    from avshunter.shared.xnys_calendar import session_state
    from macro_board.cycle_tripwires import tripwires
    from macro_board.operating_cycle import load_policy
    narrative = doc.get('narrative') or {}
    alerts = [{'alert_id': f"{s.get('scenario_id')}#{i}", 'condition': c, 'meaning': 'invalidation'}
              for s in narrative.get('scenarios') or [] for i, c in enumerate(s.get('invalidation') or [])]
    alerts += [{'alert_id': f"{e.get('call_id')}#resolution", 'condition': e['resolution'], 'meaning': 'resolution'}
               for e in narrative.get('event_calls') or [] if isinstance(e.get('resolution'), dict)]
    try:
        cutoff = datetime.fromisoformat(str(doc['evidence_cutoff_utc']).replace('Z', '+00:00'))
        session = session_state(cutoff)[2].isoformat()
    except (KeyError, TypeError, ValueError):
        return {'session': None, 'checks': {a['alert_id']: {'label': 'UNASSESSED_WHEN_WRITTEN', 'reason': 'EVIDENCE_CUTOFF_UNREADABLE'} for a in alerts}}
    if measure is None:
        return {'session': session, 'checks': {a['alert_id']: {'label': 'UNASSESSED_WHEN_WRITTEN', 'reason': 'NO_MEASUREMENTS_SUPPLIED'} for a in alerts}}
    try:
        measurements = measure(session)
        rows = tripwires({'alerts': alerts}, measurements, load_policy())
    except Exception as exc:
        return {'session': session, 'checks': {a['alert_id']: {'label': 'UNASSESSED_WHEN_WRITTEN', 'reason': type(exc).__name__} for a in alerts}}
    checks = {}
    for r in rows:
        m = r.get('measurement') or {}
        checks[r['call_id']] = {'label': WHEN_WRITTEN.get(r['status'], 'UNASSESSED_WHEN_WRITTEN'), 'status': r['status'],
                                'reason': r.get('reason'), 'measured': m.get('value'), 'unit': m.get('unit'),
                                'observation_date': m.get('observation_date'), 'conversion': r.get('conversion')}
    return {'session': session, 'checks': checks}


def _remembered(state: Path | None, sha: str | None, doc: dict, measure) -> dict:
    """The first complete when-written assessment of a file is kept (the snapshot only holds the latest close)."""
    import json
    memo = state / 'when_written' / f'{sha}.json' if state is not None and sha else None
    if memo is not None and memo.exists():
        return {**json.loads(memo.read_text(encoding='utf-8')), 'recorded': True}
    written = when_written(doc, measure)
    complete = written['checks'] and all(c.get('label') != 'UNASSESSED_WHEN_WRITTEN' for c in written['checks'].values())
    if memo is not None and complete:
        memo.parent.mkdir(parents=True, exist_ok=True)
        tmp = memo.with_suffix('.tmp'); tmp.write_text(json.dumps(written, indent=1, sort_keys=True), encoding='utf-8'); tmp.replace(memo)
    return {**written, 'recorded': bool(complete)}


def _news(doc: dict, measure=None, *, state: Path | None = None, sha: str | None = None) -> dict:
    narrative = doc.get('narrative') or {}
    written = _remembered(state, sha, doc, measure)
    return {'developments': len(doc.get('developments') or []), 'developments_by_change': _count(doc.get('developments'), 'change'),
            'developments_by_status': _count(doc.get('developments'), 'status'),
            'headlines': [{'headline': d.get('headline'), 'change': d.get('change'), 'status': d.get('status'),
                           'independent_sources': d.get('independent_source_count')} for d in (doc.get('developments') or [])[:8]],
            'event_guards': len(doc.get('event_guards') or []), 'candidate_tickers': len(doc.get('candidate_tickers') or []),
            'house_view': narrative.get('house_view'), 'shared_deadline_utc': narrative.get('shared_deadline_utc'),
            'scenarios': [{'rank': s.get('rank'), 'type': s.get('type'), 'description': s.get('description'),
                           'invalidation': [{**c, 'when_written': written['checks'].get(f"{s.get('scenario_id')}#{i}")}
                                            for i, c in enumerate(s.get('invalidation') or [])]}
                          for s in sorted(narrative.get('scenarios') or [], key=lambda s: s.get('rank') or 99)],
            'event_call_resolutions': [{'call_id': e.get('call_id'), **e['resolution'],
                                        'when_written': written['checks'].get(f"{e.get('call_id')}#resolution")}
                                       for e in narrative.get('event_calls') or [] if isinstance(e.get('resolution'), dict)],
            'when_written_session': written['session'], 'when_written_recorded': written.get('recorded', False),
            'met_when_written': sum(1 for c in written['checks'].values() if c.get('label') == 'MET_WHEN_WRITTEN'),
            'unknowns': len(doc.get('unknowns') or [])}


def _calendar(doc: dict, now: datetime) -> dict:
    releases = doc.get('releases') or []
    ahead = sorted((r for r in releases if r.get('region') == 'US' and str(r.get('scheduled_release_utc') or '') >= now.strftime('%Y-%m-%dT%H:%M:%SZ')),
                   key=lambda r: r['scheduled_release_utc'])
    return {'releases': len(releases), 'releases_by_region': _count(releases, 'region'), 'releases_by_status': _count(releases, 'status'),
            'next_us_releases': [{'name': r.get('indicator_name'), 'at_utc': r.get('scheduled_release_utc'), 'importance': r.get('importance'),
                                  'status': r.get('status')} for r in ahead[:8]],
            'central_bank_decisions': len(doc.get('central_bank_decisions') or []), 'fed_speak': len(doc.get('fed_speak') or []),
            'window': doc.get('calendar_window'), 'unknowns': len(doc.get('unknowns') or [])}


def build(root: Path, external: dict, *, now: datetime | None = None, measure=None) -> dict:
    """``measure(session)`` returns cycle_tripwires.measure_all measurements for that session (the board supplies it)."""
    now = now or datetime.now(timezone.utc)
    try:
        import json
        from contracts.macro_v3_intake import load_config, read_latest
        cfg = load_config()
        feeds = {}
        for kind in cfg['feeds']:
            latest = read_latest(root, kind, cfg=cfg, now=now)
            row = {k: latest.get(k) for k in ('status', 'reason', 'age_hours')}
            if 'pointer' in latest:
                p = latest['pointer']
                row.update({k: p.get(k) for k in ('file', 'generated_at_utc', 'slot', 'run_id', 'lineage', 'accepted_runs', 'changes')},
                           provenance=(p.get('provenance') or {}).get('status'))
                row['summary'] = (_news(latest['document'], measure, state=Path(root) / cfg['state_directory'], sha=p.get('sha256'))
                                  if kind == 'news_narrative' else _calendar(latest['document'], now))
            feeds[kind] = row
        report_path = Path(root) / cfg['state_directory'] / 'intake_latest.json'
        report = json.loads(report_path.read_text(encoding='utf-8')) if report_path.exists() else {}
        rejected = [{'file': f['file'], 'problems': (f.get('problems') or [])[:5]} for f in report.get('files', []) if f.get('status') == 'REJECTED']
        comparison = []
        for key, label, replacement in OLD_FEEDS:
            read = external.get(key)
            public = read.public() if read is not None and hasattr(read, 'public') else {}
            comparison.append({'old_feed': label, 'old_status': public.get('status', 'MISSING'), 'old_as_of': public.get('as_of'),
                               'v3_feed': replacement, 'v3_status': feeds.get(replacement, {}).get('status'),
                               'v3_generated_at_utc': feeds.get(replacement, {}).get('generated_at_utc')})
        return {'status': 'OK', 'phase': cfg['phase'], 'authority': 'DISPLAY_ONLY_NO_CONSUMER', 'feeds': feeds,
                'intake': {'checked_at_utc': report.get('checked_at_utc'), 'status': report.get('status', 'NOT_RUN'), 'rejected': rejected},
                'comparison': comparison}
    except Exception as exc:  # display only: a named failure, never a board crash
        return {'status': 'FAILED', 'reason': f'{type(exc).__name__}: {str(exc)[:160]}', 'feeds': {}, 'comparison': []}


__all__ = ['build']
