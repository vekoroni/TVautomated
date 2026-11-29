"""Saved board provenance must describe its bound v3 research, not today's latest file."""
from copy import deepcopy
import hashlib
import json

import pytest

from macro_board.research_input_view import research_view


def fixture(tmp_path):
    from pathlib import Path
    source = Path(__file__).parent / 'fixtures/v3_chatgpt_20261128'
    registry = {}
    for key, pattern in [('v3_news_narrative', '*news*'), ('v3_event_calendar', '*calendar*')]:
        raw = next(source.glob(pattern)).read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        path = tmp_path / 'data/macro/delivery_v3/archive' / (sha + '.json')
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        registry[key] = {'sha256': sha}
    n = {'information_cutoff_utc': '2026-11-28T23:39:48+00:00',
         'governance': {'draft_handoff': {'evidence_registry': registry}},
         'sections': [{'key': 'house_view', 'data': {'statement': 'Supported draft', 'probability': None, 'status': 'MISSING'}},
                      {'key': 'etf_book', 'data': {'status': 'NOT_APPLICABLE', 'expressions': [], 'reason': 'Stand aside'}}]}
    return n


def test_bound_v3_qualitative_worlds_and_stand_aside_are_not_missing(tmp_path):
    n = fixture(tmp_path); before = deepcopy(n)
    view, originals = research_view(n, tmp_path / 'output', tmp_path)
    assert view['status'] == 'VERIFIED_V3_RESEARCH'
    assert len(originals) == 2
    assert len(view['feeds']['v3_news_narrative']['narrative']['scenarios']) == 3
    assert view['assessment']['scenarios'] == 'RANKED_QUALITATIVE_NO_PROBABILITIES'
    assert view['assessment']['option_valuation'] == 'NOT_APPLICABLE_NO_ETF_EXPRESSION'
    assert view['assessment']['house_view'] == 'DRAFT_PRESENT_PROBABILITY_NOT_SUPPLIED'
    assert view['assessment']['central_bank_call'] == 'NOT_SUPPLIED'
    assert n == before


def test_publication_uses_bound_hash_not_a_newer_intake_pointer(tmp_path):
    n = fixture(tmp_path)
    (tmp_path / 'data/macro/delivery_v3/latest_news_narrative.json').write_text('{"sha256":"new"}')
    first, originals = research_view(n, tmp_path / 'output', tmp_path)
    retained = tmp_path / 'output/accepted_feed_evidence'; retained.mkdir(parents=True)
    for sha, raw in originals.items(): (retained / (sha + '.json')).write_bytes(raw)
    for p in (tmp_path / 'data/macro/delivery_v3/archive').glob('*'): p.unlink()
    assert research_view(n, tmp_path / 'output', tmp_path)[0] == first


def test_bound_v3_tampering_fails_instead_of_claiming_verified(tmp_path):
    n = fixture(tmp_path)
    next((tmp_path / 'data/macro/delivery_v3/archive').glob('*')).write_bytes(b'{}')
    with pytest.raises(ValueError, match='v3 research hash'):
        research_view(n, tmp_path / 'output', tmp_path)


def test_missing_v3_is_legacy_not_silently_filled_from_latest(tmp_path):
    n = fixture(tmp_path); n['governance'] = {}
    view, originals = research_view(n, tmp_path / 'output', tmp_path)
    assert view['status'] == 'LEGACY_RESEARCH_ONLY'
    assert originals == {}


def test_empty_book_without_stand_aside_remains_an_assessment_gap(tmp_path):
    n = fixture(tmp_path); n['sections'][1]['data']['status'] = 'MISSING'
    view, _ = research_view(n, tmp_path / 'output', tmp_path)
    assert view['assessment']['option_valuation'] == 'OPTION_PAYOFF_UNASSESSED'


def test_stale_v3_is_disclosed_at_original_analysis_cutoff(tmp_path):
    n = fixture(tmp_path); n['information_cutoff_utc'] = '2026-12-01T23:39:48+00:00'
    view, _ = research_view(n, tmp_path / 'output', tmp_path)
    assert view['feeds']['v3_news_narrative']['freshness_at_analysis'] == 'STALE'


def test_shared_renderer_separates_qualitative_research_probability_and_no_expression(tmp_path):
    from pathlib import Path
    import subprocess
    n = fixture(tmp_path)
    view, _ = research_view(n, tmp_path / 'output', tmp_path)
    keys = ['what_changed', 'transmission', 'house_view', 'wrong_worlds', 'central_bank_vs_price',
            'forced_flows', 'confirmation_divergence', 'etf_book', 'what_changes_our_mind']
    existing = {s['key']: s['data'] for s in n['sections']}
    n.update(authority='ADVISORY_ONLY', narrative_id='fixture', status='RESEARCH_DRAFT',
             sections=[{'key': k, 'data': existing.get(k, {'status': 'UNASSESSED'})} for k in keys])
    binding = dict(authority='ADVISORY_ONLY', narrative_id='fixture', status='RESEARCH_DRAFT',
                   narrative=n, feed_chain={'status': 'VERIFIED_ALL_THREE_FEEDS', 'research_inputs': view})
    script = Path(__file__).parents[1] / 'intelligence-lab/static/macro-cycle.js'
    js = script.read_text(encoding='utf-8') + '\nconst host={innerHTML:""}; MacroCycleView.render(host,' + json.dumps(binding) + '); console.log(host.innerHTML);'
    html = subprocess.check_output(['node', '-e', js], text=True, encoding='utf-8')
    assert 'VERIFIED V3 RESEARCH' in html
    assert 'NOT APPLICABLE NO ETF EXPRESSION' in html
    assert 'DRAFT PRESENT PROBABILITY NOT SUPPLIED' in html
    assert 'Qualitative alternatives are present' in html
    assert 'SCN_20261128_TECH_RECOVERY' in html
    assert 'Authored probability: Not supplied' in html
