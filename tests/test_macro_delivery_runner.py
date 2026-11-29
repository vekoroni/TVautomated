"""Runner wiring and its real offline delivery CLI; no provider/model calls."""
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]

def test_research_intake_precedes_gex_and_stops_inside_setup_loop():
    text=(ROOT/'Run-MacroInputs.ps1').read_text(encoding='utf-8-sig')
    assert text.index('$setup += New-Step "research_delivery"') < text.index('$setup += New-Step "gex"')
    setup_loop=text[text.index('    foreach ($s in $setup) {\n'):]
    assert setup_loop.index("$s.Key -eq 'research_delivery'") < setup_loop.index('if ($Sequential)')
    assert 'Research intake failed before GEX/providers' in setup_loop

@pytest.mark.skipif(shutil.which('powershell.exe') is None,reason='Windows PowerShell required')
def test_research_only_plan_contains_no_paid_producers():
    result=subprocess.run(['powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-File',str(ROOT/'Run-MacroInputs.ps1'),
        '-PlanOnly','-Session','PreOpen','-ResearchDeliveryOnly','-NowET','2026-10-22 07:00'],capture_output=True,text=True,timeout=90,cwd=ROOT)
    assert result.returncode==0,result.stderr
    assert 'Macro research JSON delivery' in result.stdout
    assert 'VIX engine v4.1' not in result.stdout
    assert 'Macro packet (build_macro_json)' not in result.stdout
    assert 'ETF macro board' not in result.stdout

def test_cli_missing_accepted_sources_fails_closed_and_writes_no_model_output(tmp_path):
    (tmp_path/'config').mkdir()
    shutil.copyfile(ROOT/'config/macro_delivery_v1.json',tmp_path/'config/macro_delivery_v1.json')
    result=subprocess.run([sys.executable,'-B',str(ROOT/'scripts/sync_macro_feeds.py'),'--root',str(tmp_path)],
                          capture_output=True,text=True,timeout=30)
    # The integrity guard requires accepted originals before an advisory view.
    # A freshness/degraded receipt alone is not proof of a usable feed.
    assert result.returncode==1,result.stderr
    receipt=json.loads((tmp_path/'data/macro/delivery/latest_receipt.json').read_text())
    assert receipt['status']=='WAITING_FOR_MANIFEST'
    assert not (tmp_path/'dropbox/macro/macro_advisory_latest.json').exists()
    assert not (tmp_path/'dropbox/macro/macro_intelligence_latest.json').exists()
