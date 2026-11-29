"""Reconciliation regressions: preserve disclosures, policies and data ownership."""
from pathlib import Path
import json,re
from contracts.lab_publication_disclosures import FIELDS
from contracts.lab_review_projection import HOME_FIELDS,CARD_FIELDS

ROOT=Path(__file__).resolve().parents[1]

def test_ten_field_restoration_survives_lane_display_merge():
    assert set(FIELDS)<=set(HOME_FIELDS)
    assert set(FIELDS)<=set(CARD_FIELDS)
    assert {'required_monitoring','ranking_score_source','ranking_score_100','ranking_score_eod_50'}<=set(CARD_FIELDS)
    assert {'saved_ladder_disclosure','lane_b_strategy_plans'}<=set(CARD_FIELDS)

def test_existing_full_timing_freshness_and_promotion_controls_remain():
    runner=(ROOT/'Run-MacroInputs.ps1').read_text(encoding='utf-8-sig')
    assert '$waitsPastGuard = ' in runner
    guard=next(line for line in runner.splitlines() if 'New-Step "market_guard"' in line)
    assert '@(0)' in guard and '@(0, 2)' not in guard
    assert 'exit 3 = DEFERRED writer busy' in runner
    assert json.loads((ROOT/'config/macro_delivery_v1.json').read_text())['publication_mode']=='FULL'
    assert json.loads((ROOT/'config/phantom_advisory_release_20261121.json').read_text())['promotions_enabled'] is False

def test_manual_basket_uses_the_bound_canonical_runs_owner(tmp_path,monkeypatch):
    from flask import Flask
    from contracts import lab_manual_selection as basket
    owner=tmp_path/'canonical/data/output/runs';owner.mkdir(parents=True)
    release=tmp_path/'release';release.mkdir()
    # A symlink or Windows junction has the same Path.resolve ownership rule.
    import subprocess,os
    alias=release/'output'
    if os.name=='nt':
        subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',
            f'New-Item -ItemType Junction -Path "{alias}" -Value "{owner.parent}" | Out-Null'],check=True,capture_output=True)
    else:alias.symlink_to(owner.parent,target_is_directory=True)
    seen=[]
    class Store:
        def __init__(self,p):seen.append(p)
        def listing(self):return {'entries':[],'version':0}
    monkeypatch.setattr(basket,'BasketStore',Store)
    app=Flask(__name__);basket.register_basket_routes(app,lambda:alias/'runs')
    assert app.test_client().get('/api/manual-selections').status_code==200
    assert seen==[owner.parent.parent/'intelligence_lab/manual_selections.sqlite']
