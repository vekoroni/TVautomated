"""Calculation-bound reuse, never a blanket stale-assessment waiver. Offline only."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import types
import pytest
from scripts import phantom_greek_assessment as a
from tests.test_phantom_greek_assessment import row, setup_db

ROOT=Path(__file__).resolve().parents[1]
LEGACY=('PHANTOM_AMERICAN_ASSESSMENT_V1_180361779d259d912260',
        'PHANTOM_AMERICAN_ASSESSMENT_V1_32dcd399bade821fb4bd')

@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def deny(*args,**kwargs):raise AssertionError('NO_NETWORK')
    monkeypatch.setattr(socket.socket,'connect',deny)
    monkeypatch.setattr(socket,'create_connection',deny)

@pytest.fixture
def tree(tmp_path):
    for name in ('scripts/phantom_greek_assessment.py','domain/option_valuation.py',
                 'scripts/phantom_option_quality.py','config/governed_constants_v1.json',
                 'config/phantom_assessment_compatibility_v1.json'):
        target=tmp_path/name;target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(ROOT/name,target)
    return tmp_path

def test_unrelated_settings_and_eol_do_not_invalidate(tree):
    identity=a.calculation_identity(tree)
    path=tree/'config/governed_constants_v1.json';policy=json.loads(path.read_text())
    policy['iv_skew_labels']={'another_label':123};policy['vol_stand_down']={'elsewhere':999}
    path.write_text(json.dumps(policy,indent=3))
    assert a.calculation_identity(tree)==identity
    for name in ('scripts/phantom_greek_assessment.py','domain/option_valuation.py'):
        path=tree/name;path.write_bytes(path.read_bytes().replace(b'\r\n',b'\n').replace(b'\n',b'\r\n'))
    assert a.calculation_identity(tree)==identity
    assert set(LEGACY)<=a.compatible_versions(tree)

@pytest.mark.parametrize('name',['scripts/phantom_greek_assessment.py','domain/option_valuation.py',
                                'scripts/phantom_option_quality.py','option_valuation'])
def test_real_dependency_change_disables_legacy_reuse(tree,name):
    if name=='option_valuation':
        path=tree/'config/governed_constants_v1.json';p=json.loads(path.read_text())
        p['option_valuation']['crr_steps']=999;path.write_text(json.dumps(p))
    else:
        path=tree/name;path.write_text(path.read_text()+'\n# changed dependency\n')
    assert not set(LEGACY)&a.compatible_versions(tree)

def test_missing_manifest_is_current_only(tree):
    (tree/'config/phantom_assessment_compatibility_v1.json').unlink()
    assert len(a.compatible_versions(tree))==1
    assert not set(LEGACY)&a.compatible_versions(tree)

@pytest.mark.parametrize('version',LEGACY)
def test_legacy_rows_remain_qualified_without_rewrite(tmp_path,version):
    db,p,r=setup_db(tmp_path)
    with sqlite3.connect(p) as c:
        a.ensure_schema(c);a.assess_and_store(c,[r])
        payload=json.loads(c.execute('SELECT payload_json FROM phantom_greek_assessments').fetchone()[0])
        payload['calc_version']=version
        c.execute('UPDATE phantom_greek_assessments SET calc_version=?,payload_json=?',
                  (version,json.dumps(payload)))
        before=c.execute('SELECT * FROM phantom_greek_assessments').fetchall()
        audit=c.execute('SELECT count(*) FROM phantom_greek_assessment_audit').fetchone()[0]
        assert a.session_assessment(c,'2026-11-27',['NAN'])['unassessed_rows']==0
        out=a.effective_rows(c,[r])[0]
        assert out['assessment_version_compatibility']=='PROVEN_EQUIVALENT_LEGACY'
        assert out['assessment_status']==payload['status']
        assert a.assess_and_store(c,[r])['changed']==0
        assert c.execute('SELECT * FROM phantom_greek_assessments').fetchall()==before
        assert c.execute('SELECT count(*) FROM phantom_greek_assessment_audit').fetchone()[0]==audit
        c.execute('UPDATE chain_snapshots SET bid=bid+0.01')
        assert a.session_assessment(c,'2026-11-27',['NAN'])['unassessed_rows']==1

def test_unknown_version_is_not_waived(tmp_path):
    db,p,r=setup_db(tmp_path)
    with sqlite3.connect(p) as c:
        a.ensure_schema(c);a.assess_and_store(c,[r])
        c.execute("UPDATE phantom_greek_assessments SET calc_version='UNKNOWN'")
        assert a.session_assessment(c,'2026-11-27',['NAN'])['unassessed_rows']==1
        assert a.effective_rows(c,[r])[0]['assessment_status']=='STALE'

def test_pricing_results_equal_pre_fix_source():
    # Public ancestor contains the identical verified blob; no private release
    # commit is required for this test to work in a fresh GitHub checkout.
    raw=subprocess.check_output(['git','show','ced4c84:scripts/phantom_greek_assessment.py'],cwd=ROOT)
    assert hashlib.sha256(raw.replace(b'\r\n',b'\n')).hexdigest()=='f4c996b5acd9e4c7ee385380a3107565920ab37707bfdd0f4adfa74b120ced57'
    original=types.ModuleType('original_assessment');original.__file__=a.__file__
    exec(compile(raw,'original_assessment','exec'),original.__dict__)
    records=[row(),row(iv=.3,greeks_quality='VENDOR_COMPLETE'),row(bid=0),
             row(underlying_price=None),row(strike=29,underlying_price=36.28,dte=7,bid=5.7,mid=7.225,ask=8.75)]
    old=original.assess_rows(deepcopy(records));new=a.assess_rows(deepcopy(records))
    for left,right in zip(old,new):
        left.pop('calc_version');right.pop('calc_version');assert left==right
