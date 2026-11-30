"""ACK two-hour policy and accepted v3 downstream handoff: saved data only."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
import hashlib
import json
import os
import pytest
from contracts.macro_freshness import assess, operational, source_view
from macro_board import sources

UTC = timezone.utc
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    import socket
    def denied(*a, **k):
        raise AssertionError("No providers/network in saved-data tests")
    monkeypatch.setattr(socket.socket, "connect", denied)
    monkeypatch.setattr(socket, "create_connection", denied)


@pytest.mark.parametrize("hour", [12, 16, 22])  # pre-market, regular, post-market in ET
@pytest.mark.parametrize("seconds,state", [(7199,"FRESH"),(7200,"FRESH"),(7201,"STALE"),(-1,"FUTURE_TIMESTAMP")])
def test_two_hour_exact_boundary_all_segments(hour, seconds, state):
    now = datetime(2026,11,30,hour,tzinfo=UTC)
    stamp = (now - timedelta(seconds=seconds)).isoformat()
    assert operational(stamp, now)["status"] == state
    assert sources.freshness(stamp, now, 48)[0] == state


@pytest.mark.parametrize("stamp", [None,"","2026-11-30","2026-11","2026-11-30T15:00:00","bad"])
def test_missing_or_unverified_clock_never_fresh(stamp):
    assert assess(stamp, datetime(2026,11,30,16,tzinfo=UTC))["status"] == "UNKNOWN"


def test_rewrite_does_not_reset_json_or_csv_age(tmp_path):
    now = datetime(2026,11,30,16,tzinfo=UTC)
    path = tmp_path/"source.json"
    path.write_text(json.dumps({"as_of_utc":"2026-11-30T12:00:00Z"}))
    os.utime(path, (now.timestamp(), now.timestamp()))
    read = sources.read_json("fixture",path,["as_of_utc"],48,now)
    assert read.status == "STALE" and read.age_hours == 4
    path.write_text("{}")
    assert sources.read_json("fixture",path,[],48,now).status == "UNKNOWN"
    path = tmp_path/"source.csv"
    path.write_text("as_of,value\n2026-11-30T12:00:00Z,1\n")
    assert sources.read_csv("fixture",path,"as_of",48,now).status == "STALE"
    path.write_text("as_of,value\n2026-11-30,1\n")
    assert sources.read_csv("fixture",path,"as_of",48,now).status == "UNKNOWN"


def test_fresh_packet_analysis_cannot_hide_old_evidence(tmp_path):
    path = tmp_path/"packet.json"
    path.write_text(json.dumps({"evidence_cutoff_utc":"2026-11-30T10:00:00Z",
        "as_of_utc":"2026-11-30T15:59:00Z","_builder_metadata":{"built_at":"2026-11-30T16:00:00Z"}}))
    read = sources.read_json("LLM macro packet",path,["as_of_utc"],30,datetime(2026,11,30,16,tzinfo=UTC))
    assert read.status == "STALE" and read.age_hours == 6


def test_read_time_assessment_preserves_archived_status_and_values():
    saved = {"x":{"status":"FRESH","as_of":"2026-11-30T12:00:00Z","value":7},
             "bad":{"status":"INVALID","as_of":"2026-11-30T15:59:00Z"}}
    before = deepcopy(saved)
    view = source_view(saved,datetime(2026,11,30,16,tzinfo=UTC))
    assert view["x"]["status"] == "STALE" and view["x"]["value"] == 7
    assert view["bad"]["status"] == "INVALID" and saved == before


def test_live_saved_research_projects_calendar_and_preserves_missing_actuals():
    # Only accepted archives are read. No intake, publication, DB or provider writes.
    if not (ROOT/"data/macro/delivery_v3/latest_event_calendar.json").is_file():
        pytest.skip("Local accepted archive not present; mandatory synthetic calendar tests remain")
    from macro_board.research_sources import active_sources, attach_intel
    from macro_board.build_board import build_intel, DEFAULT_CONFIG
    from macro_board.etf_intelligence import project
    cfg = json.loads(DEFAULT_CONFIG.read_text())
    now = datetime(2026,11,30,16,5,tzinfo=UTC)
    reads = active_sources({},ROOT,now)
    assert set(reads) == {"v3_news_narrative","v3_event_calendar"}
    hashes = {k:hashlib.sha256(Path(v.path).read_bytes()).hexdigest() for k,v in reads.items()}
    intel = build_intel(reads, {},t7=cfg["etf_intelligence"])
    rows = intel["v3_calendar_events"]
    wanted = {r["event_id"]:r for r in rows if any(s in r.get("event_id","") for s in ("CHICAGO","DALLAS"))}
    assert len(wanted) == 2
    assert all(r["actual"] is None and r["status"]=="SCHEDULED" for r in wanted.values())
    assert all(r["name"] and r["date"]=="2026-11-30" and r["time_et"] for r in wanted.values())
    payload = {"as_of_session":"2026-11-27","built_at_utc":now.isoformat(),
       "build":{"kind":"INTRADAY"},"etfs":{},"intel":intel,
       "external":{k:r.public() for k,r in reads.items()},"session_plan":{"next_session":"2026-11-30"}}
    result = project(payload,cfg)
    assert result["usmi_intelligence"]["status"] == "RETIRED"
    assert result["event_intelligence"]["status"] == "OK"
    assert result["event_intelligence"]["as_of"] == reads["v3_event_calendar"].as_of
    assert len(result["events_next_close"]) >= 2
    assert result["meta"]["measured_freshness"]["status"] == "STALE"
    assert all(k not in result["meta"]["sources"] for k in ("us_money_index","enrichment","event_payload"))
    assert all(hashlib.sha256(Path(reads[k].path).read_bytes()).hexdigest()==h for k,h in hashes.items())


def test_invalid_accepted_receipt_is_not_replaced_by_raw_folder_file(monkeypatch):
    import contracts.macro_feed_lifecycle as lifecycle
    from macro_board.research_sources import active_sources
    def bad(*a, **k): raise ValueError("ACTIVE_RESEARCH_RECEIPT_MISMATCH")
    monkeypatch.setattr(lifecycle,"replacement_research_bindings",bad)
    assert active_sources({},ROOT,datetime(2026,11,30,16,tzinfo=UTC))["replacement_research"].status=="UNAVAILABLE"


def test_native_calendar_projection_without_private_archives():
    from macro_board.research_sources import attach_intel
    doc={"evidence_cutoff_utc":"2026-11-30T14:00:00Z","releases":[
        {"event_id":"CHICAGO_FIXTURE","indicator_name":"Chicago fixture",
         "scheduled_release_utc":"2026-11-30T14:45:00Z","status":"SCHEDULED","actual":None,"consensus":{"value":0}},
        {"event_id":"DALLAS_FIXTURE","indicator_name":"Dallas fixture",
         "scheduled_release_utc":"2026-11-30T15:30:00Z","status":"SCHEDULED","actual":0,"consensus":None}]}
    before=deepcopy(doc)
    read=sources.SourceRead("Event Calendar","fixture","STALE",doc["evidence_cutoff_utc"],3,doc,
        extra={"sha256":"a"*64})
    result=attach_intel({},{"v3_event_calendar":read})
    rows=result["v3_calendar_events"]
    assert [row["date"] for row in rows]==["2026-11-30"]*2
    assert rows[0]["actual"] is None and rows[1]["actual"]==0
    assert rows[0]["consensus"]["value"]==0
    assert result["event_intelligence"]["freshness"]=="STALE"
    assert result["usmi_intelligence"]["status"]=="RETIRED" and doc==before


def test_closed_weekend_policy_is_separate():
    now = datetime(2026,11,29,12,tzinfo=UTC)
    assert operational("2026-11-29T02:00:00Z",now,legacy_hours=30)["status"] == "FRESH"


def test_authored_input_same_session_does_not_mean_two_hour_fresh():
    from macro_board.cycle_narrative import authored_input_freshness
    author={"as_of_utc":"2026-11-30T15:59:00Z","evidence_cutoff_utc":"2026-11-30T12:00:00Z"}
    checked=authored_input_freshness(author,"2026-11-30",{"authored_input_max_age_sessions":1},
        now=datetime(2026,11,30,16,tzinfo=UTC))
    assert checked["session_age_status"]=="CURRENT"
    assert checked["status"]=="STALE" and checked["operational_freshness"]["age_hours"]==4


def test_lab_publication_source_view_uses_consumed_hash_not_latest():
    from contracts.macro_freshness import publication_sources
    digest="a"*64
    chain={"status":"VERIFIED_ACTIVE_REPLACEMENT_FEEDS","feeds":{},
           "research_inputs":{"feeds":{}}}
    for kind in ("news_narrative","event_calendar"):
        chain["feeds"][kind]={"status":"VERIFIED","accepted_raw_sha256":digest,"analysis_consumed_sha256":digest}
        chain["research_inputs"]["feeds"]["v3_"+kind]={"sha256":digest,"evidence_cutoff_utc":"2026-11-30T12:00:00Z"}
    old={"us_money_index":{"status":"MISSING"}}
    before=deepcopy(chain)
    view=publication_sources(old,{"feed_chain":chain},datetime(2026,11,30,16,tzinfo=UTC))
    assert set(view)=={"v3_news_narrative","v3_event_calendar"}
    assert all(row["status"]=="STALE" and row["analysis_consumed_sha256"]==digest for row in view.values())
    assert chain==before and "us_money_index" in old
    chain["feeds"]["event_calendar"]["analysis_consumed_sha256"]="b"*64
    assert publication_sources(old,{"feed_chain":chain},datetime(2026,11,30,16,tzinfo=UTC))["v3_event_calendar"]["status"]=="INVALID"
