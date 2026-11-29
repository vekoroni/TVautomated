"""v3 phase 2a (ACK 28 Nov 2026, "switch to v3"): the macro build's research input comes from the latest accepted v3
files, hash-bound in the input manifest and ranked above the older research feeds; a missing v3 file is named, never
filled. The older feeds still load with their own staleness, so nothing that validates them breaks."""
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHATGPT = ROOT / 'tests/fixtures/v3_chatgpt_20261128'
NOW = datetime(2026, 11, 28, 15, 0, tzinfo=timezone.utc)

from contracts import macro_v3_intake as intake  # noqa: E402


def received(tmp_path):
    (tmp_path / 'dropbox/macro').mkdir(parents=True)
    for f in CHATGPT.glob('*.json'):
        shutil.copy(f, tmp_path / 'dropbox/macro' / f.name)
    intake.receive(tmp_path, now=NOW)
    return tmp_path


def empty_payload():
    return {'data': {}, 'files_found': [], 'files_missing': [], 'files_found_by_key': {}, 'loaded_at': NOW.isoformat()}


def test_latest_accepted_v3_files_become_research_inputs_bound_by_their_archive_bytes(tmp_path):
    root = received(tmp_path)
    payload = empty_payload()
    status = intake.attach_v3_research(payload, root, now=NOW)
    assert set(status) == {'v3_news_narrative', 'v3_event_calendar'}
    for key in status:
        entry = payload['data'][key]
        assert entry['status'] == 'CURRENT' and entry['authority'] == 'ADVISORY_ONLY'
        path = Path(payload['files_found_by_key'][key])
        assert path.is_file() and 'delivery_v3' in str(path) and 'archive' in str(path)
        import hashlib
        assert hashlib.sha256(path.read_bytes()).hexdigest() == entry['sha256']
        assert entry['document']['contract_version'].startswith('avshunter_')
    assert payload['data']['v3_news_narrative']['supersedes'] == ['us_money_index_advisory', 'news_research_advisory']
    assert payload['data']['v3_event_calendar']['supersedes'] == ['events_research_advisory']


def test_a_missing_v3_file_is_named_never_filled(tmp_path):
    payload = empty_payload()
    status = intake.attach_v3_research(payload, tmp_path, now=NOW)
    assert status == {'v3_news_narrative': 'MISSING', 'v3_event_calendar': 'MISSING'}
    assert 'v3_news_narrative' not in payload['data']
    assert {'v3_news_narrative:MISSING', 'v3_event_calendar:MISSING'} <= set(payload['files_missing'])


def test_a_stale_v3_file_is_still_used_but_labelled_stale(tmp_path):
    root = received(tmp_path)
    payload = empty_payload()
    later = datetime(2026, 11, 30, 15, 0, tzinfo=timezone.utc)
    intake.attach_v3_research(payload, root, now=later)
    assert payload['data']['v3_news_narrative']['status'] == 'STALE'
    assert payload['data']['v3_news_narrative']['age_hours'] > 30


def test_prompt_ranks_v3_above_the_older_feeds_and_the_ledger_consumes_it(tmp_path):
    import build_macro_json as builder
    from domain.macro_input_governance import build_macro_input_manifest, build_macro_prompt_context
    root = received(tmp_path)
    payload = empty_payload()
    payload['data']['macro_csv'] = 'Date,X\n2026-11-27,1\n'
    intake.attach_v3_research(payload, root, now=NOW)
    payload['input_manifest'] = build_macro_input_manifest(payload['files_found_by_key'], payload['files_missing'],
                                                           data=payload['data'], required_keys=())
    ledger = build_macro_prompt_context(payload)['input_consumption_ledger']
    assert ledger['v3_news_narrative']['status'] == 'CONSUMED' and ledger['v3_event_calendar']['status'] == 'CONSUMED'
    entries = {e['key']: e for e in payload['input_manifest']['entries']}
    assert entries['v3_news_narrative']['sha256'] == payload['data']['v3_news_narrative']['sha256']
    text = builder.format_data_for_prompt(payload)
    assert 'V3 RESEARCH PRECEDENCE' in text
    assert text.index('V3 RESEARCH PRECEDENCE') < text.index('GOVERNED MACRO INPUT CONTEXT')
    assert 'UKMTO' in text                                   # the v3 news content reaches the model
    assert 'US_PAYROLLS_NONFARM_2026_M11' in text             # the v3 calendar content reaches the model


def test_a_tampered_archive_is_left_out_with_its_reason(tmp_path):
    root = received(tmp_path)
    pointer = json.loads((root / 'data/macro/delivery_v3/latest_news_narrative.json').read_text(encoding='utf-8'))
    (root / pointer['stored_at']).write_bytes(b'{}')
    payload = empty_payload()
    status = intake.attach_v3_research(payload, root, now=NOW)
    assert status['v3_news_narrative'] == 'INTEGRITY_FAILED' and 'v3_news_narrative' not in payload['data']
    assert 'v3_news_narrative:INTEGRITY_FAILED' in payload['files_missing']


def test_the_builder_attaches_v3_before_the_manifest_and_prompt_are_built():
    text = (ROOT / 'build_macro_json.py').read_text(encoding='utf-8')
    attach = text.index('attach_v3_research(payload')
    assert attach < text.index("data_str = format_data_for_prompt(payload)")
    assert attach < text.rindex("payload['input_manifest'] = build_macro_input_manifest(")
