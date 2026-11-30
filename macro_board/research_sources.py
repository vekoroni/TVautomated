"""Accepted v3 research projection for Macro, ETF board and downstream readers.

No legacy-file resurrection, inferred ETF stance, invented result or provider access.
"""
import json
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from contracts.macro_freshness import operational


def active_sources(reads, root, now):
    from contracts.macro_feed_lifecycle import legacy_feed_enabled, replacement_research_bindings
    from .sources import SourceRead
    if any(legacy_feed_enabled(feed, root) for feed in ("usmi", "news", "events")):
        return reads
    result = {k: v for k, v in reads.items()
              if k not in {"us_money_index", "enrichment", "event_payload", "research_delivery"}}
    try:
        bindings = replacement_research_bindings(root, now=now)
        for kind, row in bindings.items():
            doc = json.loads(Path(row["source_path"]).read_text(encoding="utf-8-sig"))
            cutoff = doc.get("evidence_cutoff_utc")
            checked = operational(cutoff, now)
            result["v3_" + kind] = SourceRead(
                {"news_narrative": "News Narrative", "event_calendar": "Event Calendar"}[kind],
                row["source_path"], checked["status"], cutoff, checked["age_hours"], doc,
                checked["reason"], {"sha256": row["sha256"], "generated_at_utc": row["generated_at_utc"],
                                    "freshness": checked, "authority": "ADVISORY_ONLY"})
    except (OSError, ValueError, KeyError, TypeError) as exc:
        result["replacement_research"] = SourceRead("Replacement research", "", "UNAVAILABLE", note=str(exc))
    return result


def calendar_events(doc):
    """Preserve native release rows; aliases are display-only, never fabricated values."""
    rows = []
    for kind in ("releases", "central_bank_decisions", "fed_speak"):
        for original in doc.get(kind) or []:
            row = dict(original)
            release = original.get("scheduled_release_utc") or original.get("release_time_utc")
            local = None
            try:
                local = datetime.fromisoformat(str(release).replace("Z", "+00:00")).astimezone(ZoneInfo("America/New_York"))
            except (ValueError, TypeError):
                pass
            row.update(kind=kind, name=original.get("indicator_name") or original.get("event_name") or original.get("event_id"),
                       date=local.date().isoformat() if local else None,
                       time_et=local.strftime("%H:%M") if local else None,
                       source="ACCEPTED_V3_EVENT_CALENDAR", release_time_utc=release,
                       information_cutoff_utc=doc.get("evidence_cutoff_utc"))
            rows.append(row)
    return rows


def attach_intel(intel, external):
    calendar = external.get("v3_event_calendar")
    news = external.get("v3_news_narrative")
    if calendar is None and news is None:
        return intel
    accepted = {}
    for kind, read in (("news_narrative", news), ("event_calendar", calendar)):
        if read is not None:
            accepted[kind] = {**read.public(), **read.extra}
    intel["active_research"] = accepted
    intel["usmi_intelligence"] = {"status": "RETIRED", "reason": "Replaced by accepted News Narrative; no numeric USMI score is inferred."}
    if calendar is not None:
        rows = calendar_events(calendar.data)
        intel["v3_calendar_events"] = rows
        intel["event_intelligence"] = {
            "status": "OK", "source": "ACCEPTED_V3_EVENT_CALENDAR",
            "freshness": calendar.status, "as_of": calendar.as_of,
            "events": rows, "events_total": len(rows),
            "sector_impacts": {}, "etf_cases": {},
            "limitations": ["Affected ETFs are exposure, not directional recommendations.",
                            "Missing actuals and conditional ETF cases remain unavailable."],
            "source_sha256": calendar.extra.get("sha256")}
    if news is not None:
        intel["news_narrative"] = {"status": news.status, "as_of": news.as_of,
                                  "source_sha256": news.extra.get("sha256"), "document": news.data}
    return intel
