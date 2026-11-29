"""S2.4 (merged macro design, ACK 27 Nov 2026).

Business rule: for each FRED series AVSHUNTER knows when FRED last updated it (its own clock, US Central
time as FRED reports it) and when the next release is scheduled, so a refresh re-reads a series after its
publication, not before. A row without a usable clock is UNKNOWN, never assumed.
"""
from contracts.fred_publication import publication_clock

ROWS = [
    {"series": "SOFR", "frequency": "D", "fred_last_updated": "2026-11-25 07:02:30-06", "next_release_date": ""},
    {"series": "PCE", "frequency": "M", "fred_last_updated": "2026-11-25 07:42:51-06", "next_release_date": "2026-12-23"},
    {"series": "BROKEN", "frequency": "D", "fred_last_updated": "", "next_release_date": ""},
]


def test_daily_series_clock_is_its_last_update_time_of_day():
    clock = publication_clock(ROWS)["SOFR"]
    assert clock["status"] == "KNOWN"
    assert clock["last_updated_utc"] == "2026-11-25T13:02:30Z"
    assert clock["typical_update_time_utc"] == "13:02"
    assert clock["next_release_date"] is None


def test_scheduled_release_date_is_carried_when_published():
    clock = publication_clock(ROWS)["PCE"]
    assert clock["next_release_date"] == "2026-12-23"
    assert clock["typical_update_time_utc"] == "13:42"


def test_missing_clock_is_unknown_not_assumed():
    assert publication_clock(ROWS)["BROKEN"] == {"status": "UNKNOWN", "reason": "no fred_last_updated"}
