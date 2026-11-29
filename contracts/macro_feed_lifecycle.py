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
