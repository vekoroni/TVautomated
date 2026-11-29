"""S2.3 (merged macro design, R2 one owner per fact, ACK 27 Nov 2026).

Business rules:
- The FRED monitor is the only module that fetches FRED series histories. The liquidity monitor, macro
  module, VIX engine and bond state read the monitor's archived observations, so one series has one value
  per date across all macro outputs.
- The monitor fetches before the producers run and reuses that archive when it merges afterwards.
- A series the store cannot provide with its integrity intact is MISSING; there is no fallback API call.
Market intelligence's release-day readings (FRED release calendar and just-published prints) remain a
documented, separate capture.
"""
import csv
import hashlib
import json
import re
from pathlib import Path

import pytest

from contracts import fred_store

ROOT = Path(__file__).resolve().parents[1]


def _store(tmp_path, series="DGS10", points=(("2026-11-23", "4.92"), ("2026-11-24", "4.91"), ("2026-11-25", "4.85")),
           query_end="2026-11-24"):
    obs = [{"date": d, "value": v, "realtime_start": "2026-11-26", "realtime_end": "2026-11-26"} for d, v in points]
    data = json.dumps(obs, sort_keys=True, separators=(",", ":")).encode()
    digest = hashlib.sha256(data).hexdigest()
    raw = tmp_path / "fred_archive" / "raw"
    raw.mkdir(parents=True)
    (raw / f"{digest}.json").write_bytes(data)
    with (tmp_path / fred_store.MANIFEST_NAME).open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["series", "publication_query_end", "publication_evidence_sha256",
                                           "publication_evidence_archive"])
        w.writeheader()
        w.writerow({"series": series, "publication_query_end": query_end, "publication_evidence_sha256": digest,
                    "publication_evidence_archive": str(raw / f"{digest}.json")})
    return raw / f"{digest}.json"


def test_store_returns_the_monitors_archived_values_up_to_its_query_end(tmp_path):
    _store(tmp_path)
    s = fred_store.load_series("DGS10", store_dir=tmp_path)
    assert list(s.round(2)) == [4.92, 4.91]
    assert str(s.index[-1].date()) == "2026-11-24"


def test_placeholder_values_are_dropped_not_zeroed(tmp_path):
    _store(tmp_path, points=(("2026-11-23", "."), ("2026-11-24", "4.91")))
    assert list(fred_store.load_series("DGS10", store_dir=tmp_path)) == [4.91]


def test_a_tampered_archive_is_unavailable(tmp_path):
    _store(tmp_path).write_bytes(b"[]")
    with pytest.raises(fred_store.FredStoreUnavailable, match="hash"):
        fred_store.load_series("DGS10", store_dir=tmp_path)


def test_an_uncollected_series_is_unavailable(tmp_path):
    _store(tmp_path)
    with pytest.raises(fred_store.FredStoreUnavailable, match="not collected"):
        fred_store.load_series("DGS2", store_dir=tmp_path)


PRODUCERS = ["Enhancements/colab/avshunter_liquidity_monitor_v3_7.py", "Enhancements/colab/avshunter_macro_module_v2_8.py",
             "Enhancements/colab/avshunter_vix_engine_v4_1.py", "bond_macro_intelligence.py"]


@pytest.mark.parametrize("path", PRODUCERS)
def test_producers_read_fred_from_the_single_owner(path):
    text = (ROOT / path).read_text(encoding="utf-8")
    assert "fred/series/observations" not in text, f"{path} still fetches FRED observations itself"
    assert "fredgraph.csv" not in text, f"{path} still uses the keyless FRED CSV endpoint"
    assert "fred_store" in text


def test_runner_fetches_fred_before_the_producers_and_reuses_it_when_merging():
    text = (ROOT / "Run-MacroInputs.ps1").read_text(encoding="utf-8")
    fetch = text.index('New-Step "fred_fetch"')
    producers = text.index("$producers = @(")
    assert fetch < producers
    merge = re.search(r'New-Step "fred" .*?@\("--merge-only"\)', text)
    assert merge, "the publish-phase FRED step must reuse the fetched archive"
    assert '"--fetch-only"' in text[fetch:producers]


def test_monitor_supports_fetch_only_and_merge_only():
    text = (ROOT / "Enhancements/colab/avshunter_fred_monitor_v2_6.py").read_text(encoding="utf-8")
    assert '"--fetch-only"' in text and '"--merge-only"' in text
