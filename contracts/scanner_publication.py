"""SCN-04: one immutable capture owner; latest is only an atomic pointer/view.

No provider, database or decision authority. Failed/partial packages remain as
evidence; a writer never removes another run, breaks a lock, or retries it.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
from uuid import uuid4

VERSION = 'scanner_capture_v1'
CONTRACT_COLUMNS = ('ticker', 'option_symbol', 'type', 'strike', 'expiry', 'bid', 'ask')
VMS_COLUMNS = ('ticker', 'decision', 'pipeline_tag', 'score')


def deduplicate_nominations(frame):
    """Only an observed provider symbol can prove duplicate exact identity."""
    if 'option_symbol' not in frame:
        return frame
    symbols = frame['option_symbol'].map(lambda x: x.strip() if isinstance(x, str) and x.strip() else None)
    return frame.loc[symbols.isna() | ~symbols.duplicated()].reset_index(drop=True)


def clean(value):
    """Strict JSON, with nonfinite numbers explicitly missing, never zero."""
    if isinstance(value, dict):
        return {str(k): clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if hasattr(value, 'item'):
        return clean(value.item())
    return str(value)


def json_bytes(value):
    return (json.dumps(clean(value), sort_keys=True, indent=2, allow_nan=False) + '\n').encode('utf8')


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def atomic_view(path, content):
    path = Path(path)
    temp = path.with_name(f'.{path.name}.{uuid4().hex}.tmp')
    try:
        with temp.open('xb') as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()  # exact temporary file created by this invocation only


def publish_capture(root, manifest, contracts, vms, *, acquisition=None, captures=None):
    """Publish a capture once, then atomically advance its pointer.

    Caller owns acquisition. Supplied clocks describe capture, not publication.
    Historical imports must say SAVED_REPLAY and retain unknown provenance.
    """
    manifest = dict(manifest)
    run_id = str(manifest['run_id'])
    if not re.fullmatch(r'[A-Za-z0-9_.-]+', run_id) or run_id in {'.', '..'}:
        raise ValueError('invalid scanner run_id')
    kind = manifest.get('run_kind', 'PRODUCTION')
    if kind not in {'PRODUCTION', 'TEST', 'SAVED_REPLAY'}:
        raise ValueError('invalid scanner run_kind')
    root = Path(root).resolve()
    if kind == 'TEST':
        root = root / 'test'
    root.mkdir(parents=True, exist_ok=True)
    lock = root / '.scanner_writer.lock'
    # x is the interprocess exclusion guard. Stale locks require operator review.
    with lock.open('x', encoding='utf8') as stream:
        stream.write(json.dumps({'pid': os.getpid(), 'run_id': run_id}))
    try:
        folder = root / 'runs' / run_id
        folder.parent.mkdir(exist_ok=True)
        folder.mkdir()  # never overwrite/reinterpret a prior immutable run
        c = contracts.copy()
        v = vms.copy()
        for name in ('request_parameters', 'deliverable'):
            if name in c:
                c[name] = c[name].map(lambda x: json.dumps(clean(x), sort_keys=True)
                    if isinstance(x, (dict, list)) else x)
        if not len(c.columns):
            c = c.reindex(columns=CONTRACT_COLUMNS)
        if not len(v.columns):
            v = v.reindex(columns=VMS_COLUMNS)
        acquisition_known = acquisition is not None
        if acquisition is None:
            acquisition = [{'ticker': t, 'status': 'SUCCESS',
                            'reason': 'SAVED_SUCCESS_ONLY_ATTEMPT_CENSUS_UNKNOWN'}
                           for t in v.get('ticker', [])]
        counts = dict(Counter(r['status'] for r in acquisition))
        if any(s not in {'SUCCESS', 'NO_DATA', 'ERROR'} for s in counts):
            raise ValueError('invalid scanner acquisition disposition')
        if acquisition_known:
            successful = {str(r['ticker']).upper() for r in acquisition if r['status'] == 'SUCCESS'}
            scored = {str(t).upper() for t in v.get('ticker', [])}
            if successful != scored:
                raise ValueError('scanner successful acquisition/scoreboard census mismatch')
        payloads = {
            'contracts': c.to_csv(index=False).encode('utf8'),
            'vms_scoreboard': v.to_csv(index=False).encode('utf8'),
            'acquisition': json_bytes(acquisition),
            'capture_evidence': json_bytes(captures or []),
        }
        files, hashes = {}, {}
        for name, content in payloads.items():
            path = folder / (name + ('.csv' if name in {'contracts', 'vms_scoreboard'} else '.json'))
            with path.open('xb') as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            files[name], hashes[name] = str(path), sha256(path)
        manifest.update(schema=VERSION, calc_version=VERSION, run_kind=kind,
                        files=files, hashes=hashes,
                        contract_count=len(c), universe_scanned=len(v),
                        acquisition_counts=counts, acquisition_count=len(acquisition),
                        acquisition_census='COMPLETE' if acquisition_known else 'UNASSESSED_LEGACY_ATTEMPTS',
                        evidence_status='CAPTURED' if captures else 'RAW_CAPTURE_UNAVAILABLE',
                        published_at=datetime.now(timezone.utc).isoformat(),
                        status=('UNASSESSED_LEGACY' if not acquisition_known else
                                'PARTIAL' if counts.get('ERROR') or counts.get('NO_DATA') else
                                'EMPTY' if not len(v) else 'COMPLETE'))
        manifest['package_manifest'] = str(folder / 'manifest.json')
        manifest_path = folder / 'manifest.json'
        with manifest_path.open('xb') as stream:
            stream.write(json_bytes(manifest))
            stream.flush()
            os.fsync(stream.fileno())
        pointer = dict(manifest, package_manifest_sha256=sha256(manifest_path))
        # Legacy CSVs remain views only. Authoritative consumers use files above.
        atomic_view(root / 'contracts_latest.csv', payloads['contracts'])
        atomic_view(root / 'vms_scoreboard_latest.csv', payloads['vms_scoreboard'])
        atomic_view(root / 'scanner_manifest.json', json_bytes(pointer))
        return pointer
    finally:
        lock.unlink()


def load_capture(path, *, allow_test=False):
    """Validate immutable hashes before exposing a new-format capture."""
    path = Path(path).resolve()
    pointer = json.loads(path.read_text(encoding='utf8'))
    if pointer.get('schema') != VERSION:
        raise ValueError('unverified legacy scanner manifest; explicit saved import required')
    if pointer.get('run_kind') == 'TEST' and not allow_test:
        raise ValueError('TEST scanner capture is not production input')
    manifest_path = Path(pointer['package_manifest']).resolve()
    if manifest_path != path:
        if sha256(manifest_path) != pointer.get('package_manifest_sha256'):
            raise ValueError('scanner package manifest hash mismatch')
        pinned = json.loads(manifest_path.read_text(encoding='utf8'))
        if {k: v for k, v in pointer.items() if k != 'package_manifest_sha256'} != pinned:
            raise ValueError('scanner pointer metadata differs from pinned package')
    else:
        pinned = pointer
    for name in ('contracts', 'vms_scoreboard', 'acquisition', 'capture_evidence'):
        file = Path(pinned['files'][name]).resolve()
        if file.parent != manifest_path.parent:
            raise ValueError('scanner artifact outside immutable package')
        if sha256(file) != pinned['hashes'][name]:
            raise ValueError(f'scanner artifact hash mismatch: {name}')
    return pointer
