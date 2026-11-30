"""v3 macro automation intake, phase 1: side by side (ACK 28 Nov 2026). Advisory, no consumer.

Receives the two v3 ChatGPT files saved in dropbox/macro (avshunter_news_narrative_<stamp>.json and
avshunter_event_calendar_<stamp>.json), validates each with contracts/macro_v3_contract (the same rules the prompt's
own self-check runs), archives the exact bytes by SHA-256 with a receipt, and keeps a latest pointer per feed. A
rejected file is quarantined with its reasons and the file is left where it is. Nothing here raises for a bad file,
and nothing here writes or changes the three old feeds or any pipeline input.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / 'config' / 'macro_v3_intake_v1.json'


def load_config(path: Path | None = None) -> dict:
    return json.loads(Path(path or CONFIG_PATH).read_text(encoding='utf-8'))


def _utc(value: str) -> datetime:
    return datetime.fromisoformat(str(value).replace('Z', '+00:00')).astimezone(timezone.utc)


def _iso(when: datetime) -> str:
    return when.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(value, indent=1, sort_keys=True), encoding='utf-8')
    tmp.replace(path)


def _changes(kind: str, doc: dict) -> dict:
    """Counts of NEW / UPDATED / STILL_ACTIVE / RETRACTED per item list: what changed since the last run."""
    lists = ({'developments': doc.get('developments'), 'event_guards': doc.get('event_guards')} if kind == 'news_narrative'
             else {'releases': doc.get('releases'), 'central_bank_decisions': doc.get('central_bank_decisions')})
    out = {}
    for name, items in lists.items():
        counts: dict = {}
        for item in items or []:
            if isinstance(item, dict):
                counts[item.get('change') or 'NOT_STATED'] = counts.get(item.get('change') or 'NOT_STATED', 0) + 1
        out[name] = counts
    return out


def receive(root: Path = ROOT, *, cfg: dict | None = None, now: datetime | None = None) -> dict:
    from contracts.macro_v3_contract import validate
    cfg = cfg or load_config()
    root, now = Path(root), now or datetime.now(timezone.utc)
    home, state = root / cfg['macro_directory'], root / cfg['state_directory']
    state.mkdir(parents=True, exist_ok=True)
    lock = state / 'intake.lock'
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return {'status': 'DEFERRED_INTAKE_BUSY', 'files': []}
    os.write(fd, str(os.getpid()).encode()); os.close(fd)
    try:
        results = []
        for kind, feed in cfg['feeds'].items():
            pattern = re.compile(feed['pattern'])
            for path in sorted(p for p in home.glob('*.json') if pattern.match(p.name)):
                raw = path.read_bytes()
                sha = hashlib.sha256(raw).hexdigest()
                receipt_path = state / 'receipts' / (sha + '.json')
                if receipt_path.exists():
                    results.append({'file': path.name, 'feed': kind, 'sha256': sha, 'status': 'ALREADY_RECEIVED'})
                    continue
                problems, doc = [], None
                try:
                    doc = json.loads(raw.decode('utf-8-sig'))
                    problems = validate(doc, size_bytes=len(raw))
                except (UnicodeError, ValueError) as exc:
                    problems = [f'$: not valid JSON ({type(exc).__name__})']
                if doc is not None and not problems:
                    if doc.get('contract_version') != feed['contract_version']:
                        problems.append(f'$: a {kind} file must carry {feed["contract_version"]}')
                    stamp = pattern.match(path.name).group(1)
                    generated = str(doc.get('generated_at_utc') or '')
                    if generated.replace('-', '').replace(':', '') != stamp:
                        problems.append(f'$: file name time {stamp} differs from generated_at_utc {generated}')
                status = 'REJECTED' if problems else 'ACCEPTED'
                target = state / ('archive' if status == 'ACCEPTED' else 'quarantine') / (sha + '.json')
                target.parent.mkdir(parents=True, exist_ok=True)
                if not target.exists():
                    shutil.copyfile(path, target)
                chat = (cfg.get('producer_chat_ids') or {}).get(kind)
                receipt = {'contract_version': 'macro_v3_intake_receipt_v1', 'feed': kind, 'file': path.name, 'sha256': sha,
                           'bytes': len(raw), 'status': status, 'problems': problems, 'received_at_utc': _iso(now),
                           'stored_at': str(target.relative_to(root)).replace('\\', '/'),
                           'provenance': {'source_chat': chat, 'status': 'CHAT_RECORDED_NOT_MESSAGE_BOUND' if chat
                                          else 'MANUAL_DOWNLOAD_CHAT_NOT_RECORDED'},
                           'authority': 'ADVISORY_ONLY_NO_CONSUMER'}
                if status == 'ACCEPTED':
                    receipt.update(run_id=doc.get('run_id'), previous_run_id=doc.get('previous_run_id'),
                                   generated_at_utc=doc.get('generated_at_utc'), evidence_cutoff_utc=doc.get('evidence_cutoff_utc'),
                                   slot=(doc.get('producer') or {}).get('slot'), platform=(doc.get('producer') or {}).get('platform'),
                                   changes=_changes(kind, doc))
                _write(receipt_path, receipt)
                results.append({'file': path.name, 'feed': kind, 'sha256': sha, 'status': status, 'problems': problems})
        latest = {kind: _update_latest(state, kind) for kind in cfg['feeds']}
        report = {'contract_version': 'macro_v3_intake_report_v1', 'checked_at_utc': _iso(now), 'phase': cfg['phase'],
                  'status': 'REJECTIONS' if any(r['status'] == 'REJECTED' for r in results) else 'OK',
                  'files': results, 'latest': latest}
        _write(state / 'intake_latest.json', report)
        return report
    finally:
        lock.unlink(missing_ok=True)


def _update_latest(state: Path, kind: str) -> dict | None:
    """Newest accepted file by generated_at_utc, with lineage to the accepted run before it."""
    rows = []
    for p in (state / 'receipts').glob('*.json'):
        r = json.loads(p.read_text(encoding='utf-8'))
        if r.get('feed') == kind and r.get('status') == 'ACCEPTED':
            rows.append(r)
    if not rows:
        return None
    rows.sort(key=lambda r: (r['generated_at_utc'], r['file']))
    current, prior = rows[-1], (rows[-2] if len(rows) > 1 else None)
    lineage = ('FIRST_ACCEPTED_RUN' if prior is None else 'CONTINUOUS' if current.get('previous_run_id') == prior.get('run_id')
               else 'GAP_PREVIOUS_RUN_NOT_RECEIVED')
    pointer = {k: current.get(k) for k in ('file', 'sha256', 'stored_at', 'run_id', 'previous_run_id', 'generated_at_utc',
                                            'evidence_cutoff_utc', 'slot', 'platform', 'changes', 'provenance')}
    pointer.update(feed=kind, lineage=lineage, accepted_runs=len(rows))
    _write(state / f'latest_{kind}.json', pointer)
    return pointer


def read_latest(root: Path, kind: str, *, cfg: dict | None = None, now: datetime | None = None) -> dict:
    """The latest accepted document, hash-checked against its archive copy, with its freshness. Never raises."""
    cfg = cfg or load_config()
    state = Path(root) / cfg['state_directory']
    pointer_path = state / f'latest_{kind}.json'
    if not pointer_path.exists():
        return {'status': 'MISSING', 'reason': 'no accepted v3 file yet', 'feed': kind}
    pointer = json.loads(pointer_path.read_text(encoding='utf-8'))
    try:
        raw = (Path(root) / pointer['stored_at']).read_bytes()
    except OSError:
        return {'status': 'INTEGRITY_FAILED', 'reason': 'archive copy missing', 'feed': kind}
    if hashlib.sha256(raw).hexdigest() != pointer['sha256']:
        return {'status': 'INTEGRITY_FAILED', 'reason': 'archive bytes differ from the receipt', 'feed': kind}
    from contracts.macro_freshness import operational
    doc = json.loads(raw.decode('utf-8-sig'))
    checked = operational(doc.get('evidence_cutoff_utc'), now or datetime.now(timezone.utc),
                          legacy_hours=float(cfg['stale_after_hours']))
    return {'status': 'CURRENT' if checked['status'] == 'FRESH' else checked['status'],
            'age_hours': checked['age_hours'], 'freshness': checked,
            'pointer': pointer, 'document': json.loads(raw.decode('utf-8-sig')), 'feed': kind}


# v3 phase 2a (ACK 28 Nov 2026, "switch to v3"): which older research inputs each v3 feed supersedes where they overlap.
SUPERSEDES = {'news_narrative': ['us_money_index_advisory', 'news_research_advisory'],
              'event_calendar': ['events_research_advisory']}


def attach_v3_research(payload: dict, root: Path = ROOT, *, cfg: dict | None = None, now: datetime | None = None) -> dict:
    """Put the latest accepted v3 files into the macro build's research input, bound by their archive bytes.

    A missing or failing feed is named in files_missing and never filled. A stale feed is used and labelled STALE.
    The older research feeds are not removed; the prompt ranks v3 above them where they overlap."""
    cfg = cfg or load_config()
    root = Path(root)
    status = {}
    for kind in cfg['feeds']:
        key = 'v3_' + kind
        latest = read_latest(root, kind, cfg=cfg, now=now)
        status[key] = latest['status']
        if latest['status'] not in ('CURRENT', 'STALE'):
            payload.setdefault('files_missing', []).append(f"{key}:{latest['status']}")
            continue
        p = latest['pointer']
        payload['data'][key] = {
            'contract': cfg['feeds'][kind]['contract_version'], 'status': latest['status'], 'age_hours': latest['age_hours'],
            'authority': 'ADVISORY_ONLY', 'source_kind': 'LLM', 'file': p['file'], 'sha256': p['sha256'],
            'generated_at_utc': p['generated_at_utc'], 'run_id': p['run_id'], 'lineage': p['lineage'],
            'evidence_cutoff_utc': latest['document'].get('evidence_cutoff_utc'),
            'freshness': latest.get('freshness'),
            'provenance': (p.get('provenance') or {}).get('status'), 'supersedes': SUPERSEDES.get(kind, []),
            'document': latest['document']}
        payload.setdefault('files_found', []).append(p['file'])
        payload.setdefault('files_found_by_key', {})[key] = str((root / p['stored_at']).resolve())
    payload['v3_research_status'] = status
    return status


__all__ = ['load_config', 'receive', 'read_latest', 'attach_v3_research', 'SUPERSEDES']
