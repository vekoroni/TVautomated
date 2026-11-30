"""ACK 30 Nov 2026: two-hour source freshness, never a file-write clock.

Operational age is separate from native publication cadence and build age.
Closed-market reference eligibility remains governed by the existing policy.
"""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import re

VERSION = "macro_source_freshness_2h_v1"
MAX_AGE_HOURS = 2.0


def timestamp(value):
    if not isinstance(value, str) or not value.strip():
        return None
    # A date/period is not an observation time. Do not invent midnight.
    if not re.search(r"[T ]\d{2}:\d{2}", value):
        return None
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return stamp.astimezone(timezone.utc) if stamp.tzinfo is not None else None
    except (ValueError, TypeError):
        return None


def trading_window(now):
    from avshunter.shared.xnys_calendar import is_xnys_session
    local = now.astimezone(ZoneInfo("America/New_York"))
    return is_xnys_session(local.date()) and 4 <= local.hour < 20


def assess(value, now, *, max_age_hours=MAX_AGE_HOURS):
    stamp = timestamp(value)
    out = {"calc_version": VERSION, "source_observation_at_utc": value,
           "assessed_at_utc": now.astimezone(timezone.utc).isoformat(),
           "max_age_hours": max_age_hours, "age_hours": None, "status": "UNKNOWN",
           "reason": "SOURCE_OBSERVATION_TIMESTAMP_MISSING_OR_UNVERIFIED"}
    if stamp is None:
        return out
    age = (now - stamp).total_seconds() / 3600
    out.update(age_hours=age, status="FUTURE_TIMESTAMP" if age < 0 else
               "STALE" if age > max_age_hours else "FRESH",
               reason="source timestamp is in the future" if age < 0 else
               f"source observation older than {max_age_hours:g} hours" if age > max_age_hours else "")
    return out


def operational(value, now, *, legacy_hours=30):
    # Outside pre/regular/post-market, retain the separate closed-market age policy.
    return assess(value, now, max_age_hours=MAX_AGE_HOURS if trading_window(now) else legacy_hours)


def packet_clock(doc):
    """Evidence cutoff takes precedence over analysis/assembly time."""
    meta = doc.get("_builder_metadata") or {}
    return (doc.get("evidence_cutoff_utc") or doc.get("as_of_utc") or
            meta.get("market_data_as_of_utc") or meta.get("input_as_of_utc"))


def source_view(sources, now):
    """Read-time projection only: immutable published evidence is never rewritten."""
    out = {}
    for key, source in sources.items():
        if not isinstance(source, dict):
            out[key] = source
            continue
        row = dict(source)
        if row.get("status") not in {"MISSING", "UNREADABLE", "INVALID", "RETIRED", "UNAVAILABLE"}:
            check = operational(row.get("as_of"), now)
            row.update(status=check["status"], age_hours=check["age_hours"],
                       freshness=check, note="; ".join(filter(None, [row.get("note"), check["reason"]])))
        out[key] = row
    return out


def publication_sources(sources, manifest, now):
    """Project only research proven consumed by this publication, never today's latest files."""
    chain = manifest.get("feed_chain") or {}
    if chain.get("status") != "VERIFIED_ACTIVE_REPLACEMENT_FEEDS":
        return source_view(sources, now)
    out = {k: v for k, v in sources.items()
           if k not in {"us_money_index", "enrichment", "event_payload", "research_delivery"}}
    evidence = (chain.get("research_inputs") or {}).get("feeds") or {}
    for kind in ("news_narrative", "event_calendar"):
        bound = (chain.get("feeds") or {}).get(kind) or {}
        row = evidence.get("v3_" + kind) or {}
        digest = bound.get("accepted_raw_sha256")
        if (bound.get("status") != "VERIFIED" or not digest or
                digest != bound.get("analysis_consumed_sha256") or digest != row.get("sha256")):
            out["v3_" + kind] = {"name": kind, "status": "INVALID", "note": "Publication feed hash mismatch"}
            continue
        out["v3_" + kind] = {"name": kind, "status": "FRESH", "as_of": row.get("evidence_cutoff_utc"),
            "accepted_raw_sha256": digest, "analysis_consumed_sha256": digest,
            "generated_at_utc": row.get("generated_at_utc"),
            "note": "Consumed by this saved publication; read-time freshness, no new analysis"}
    return source_view(out, now)
