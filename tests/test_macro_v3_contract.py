"""v3 automation contracts: every condition GPT writes is one AVSHUNTER can assess; the prompt, schema and registry
never drift apart; GPT never sends a measured value, a probability or an approval."""
import copy
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
D = ROOT / 'Enhancements/macro_automations_v3'

from contracts.macro_v3_contract import invalidation_table, validate, validate_file  # noqa: E402


def news():
    return json.loads((D / 'avshunter_news_narrative_v3_0.example.json').read_text(encoding='utf-8'))


def calendar():
    return json.loads((D / 'avshunter_event_calendar_v3_0.example.json').read_text(encoding='utf-8'))


def test_both_examples_are_valid():
    assert validate_file(D / 'avshunter_news_narrative_v3_0.example.json') == []
    assert validate_file(D / 'avshunter_event_calendar_v3_0.example.json') == []


def test_invalidation_list_is_the_registry_and_the_schema_and_prompt_match_it():
    table = invalidation_table()
    assert 'VIXCLS' not in table and 'DCOILWTICO' not in table and 'WALCL' not in table   # copy, cross-check, non-contract unit
    assert {'BAMLH0A0HYM2', 'VIX', '/CL', 'DFEDTARU', 'SOFR', 'SPY'} <= set(table)
    schema = json.loads((D / 'avshunter_news_narrative_v3_0.schema.json').read_text(encoding='utf-8'))
    assert schema['$defs']['invalidation_series']['enum'] == list(table)
    assert schema['$defs']['level_condition']['properties']['series'] == {'$ref': '#/$defs/invalidation_series'}
    prompt = (D / 'NEWS_NARRATIVE_AUTOMATION_PROMPT_v3_0.md').read_text(encoding='utf-8')
    rows = re.findall(r'^\| `([^`]+)` \|', prompt.split('## 7a.')[1].split('## 8.')[0], re.M)
    assert rows == list(table)


def test_prompt_embeds_exact_copies_of_the_schema_and_example():
    for name, kind in (('NEWS_NARRATIVE', 'news_narrative'), ('EVENT_CALENDAR', 'event_calendar')):
        p = (D / f'{name}_AUTOMATION_PROMPT_v3_0.md').read_text(encoding='utf-8')
        blocks = re.findall(r'```json\n(.*?)\n```', p, re.S)
        assert json.loads(blocks[0]) == json.loads((D / f'avshunter_{kind}_v3_0.schema.json').read_text(encoding='utf-8'))
        assert json.loads(blocks[1]) == json.loads((D / f'avshunter_{kind}_v3_0.example.json').read_text(encoding='utf-8'))


def test_a_condition_on_an_unmeasured_series_wrong_unit_or_closing_operator_is_rejected():
    for change, needle in (({'series': 'DGS30'}, 'not on the invalidation list'),
                           ({'unit': 'INDEX_POINTS'}, 'takes PERCENT or BASIS_POINTS'),
                           ({'series': 'SOFR', 'operator': 'CLOSES_ABOVE'}, 'not a closing value'),
                           ({'series': 'USO', 'unit': 'USD_PER_BARREL'}, 'USO takes USD')):
        doc = news()
        doc['narrative']['scenarios'][0]['invalidation'][0].update(change)
        assert any(needle in e for e in validate(doc)), (change, validate(doc))
    doc = news()
    doc['narrative']['scenarios'][0]['invalidation'][0].update(level=400, unit='BASIS_POINTS')
    assert validate(doc) == []


def test_measured_values_probabilities_and_approval_are_refused():
    doc = news(); doc['narrative']['scenarios'][0]['probability'] = 0.6
    assert validate(doc)
    doc = news(); doc['approval'] = {'state': 'ACK_APPROVED_ADVISORY'}
    assert any('approval' in e for e in validate(doc))
    doc = news(); doc['narrative']['scenarios'] = [s for s in doc['narrative']['scenarios'] if s['type'] != 'STAND_ASIDE']
    assert any('STAND_ASIDE' in e for e in validate(doc))
    doc = calendar(); doc['automatic_execution'] = True
    assert validate(doc)


def test_size_cap_and_unknown_contract():
    assert any('cap is 120000' in e for e in validate(news(), size_bytes=120_000))
    assert validate({'contract_version': 'avshunter_us_money_index_v2_1'})
