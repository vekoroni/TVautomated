"""Evening consumes the accepted FULL packet; retired sidecars are never reattached."""
import json
from pathlib import Path

def legacy_feed_enabled(feed, root=None):
    root=Path(root) if root is not None else Path(__file__).resolve().parents[1]
    path=root/'config/macro_feed_lifecycle_v1.json'
    if not path.exists():return True  # explicit backwards-compatible archival replay
    policy=json.loads(path.read_text(encoding='utf-8-sig'))
    if policy.get('contract_version')!='macro_feed_lifecycle_v1':
        raise ValueError('MACRO_FEED_LIFECYCLE_INVALID')
    return feed not in policy['retired_legacy_feeds']


def replacement_research_bindings(root, *, now=None):
    """Validate the agreed active archives; retirement is not a provenance waiver.

    None means archival legacy mode. Stale research retains its original clocks
    and limitation; missing, rejected, future or changed archives stop intake.
    """
    from datetime import datetime, timezone
    import hashlib
    from contracts.macro_v3_intake import load_config, read_latest
    from contracts.macro_v3_contract import validate
    root=Path(root)
    if any(legacy_feed_enabled(feed,root) for feed in ('usmi','news','events')):
        return None
    policy=json.loads((root/'config/macro_feed_lifecycle_v1.json').read_text(encoding='utf-8-sig'))
    kinds=policy.get('active_feed_families')
    if kinds!=['news_narrative','event_calendar']:
        raise ValueError('ACTIVE_RESEARCH_POLICY_INVALID')
    cfg=load_config(root/'config/macro_v3_intake_v1.json')
    now=now or datetime.now(timezone.utc);result={}
    state=root/cfg['state_directory']
    for kind in kinds:
        row=read_latest(root,kind,cfg=cfg,now=now)
        if row['status'] not in ('CURRENT','STALE'):
            raise ValueError('ACTIVE_RESEARCH_UNAVAILABLE:'+kind+':'+row['status'])
        pointer=row['pointer'];digest=pointer['sha256']
        archive=root/pointer['stored_at']
        if archive.resolve()!=(state/'archive'/(digest+'.json')).resolve():
            raise ValueError('ACTIVE_RESEARCH_ARCHIVE_PATH_INVALID:'+kind)
        raw=archive.read_bytes()
        receipt=json.loads((state/'receipts'/(digest+'.json')).read_text(encoding='utf-8-sig'))
        if receipt.get('status')!='ACCEPTED' or receipt.get('feed')!=kind or receipt.get('sha256')!=digest or hashlib.sha256(raw).hexdigest()!=digest:
            raise ValueError('ACTIVE_RESEARCH_RECEIPT_MISMATCH:'+kind)
        generated=datetime.fromisoformat(pointer['generated_at_utc'].replace('Z','+00:00'))
        if generated>now or pointer['generated_at_utc']!=row['document'].get('generated_at_utc') or validate(row['document'],size_bytes=len(raw)) or row['document'].get('contract_version')!=cfg['feeds'][kind]['contract_version']:
            raise ValueError('ACTIVE_RESEARCH_CONTRACT_OR_CLOCK_INVALID:'+kind)
        result[kind]={'status':row['status'],'sha256':digest,'source_path':str(archive),
            'generated_at_utc':pointer['generated_at_utc'],'age_hours':row['age_hours'],
            'evidence_cutoff_utc':row['document'].get('evidence_cutoff_utc'),
            'freshness':row.get('freshness'),
            'provenance':pointer.get('provenance'),'run_id':pointer.get('run_id')}
    return result
