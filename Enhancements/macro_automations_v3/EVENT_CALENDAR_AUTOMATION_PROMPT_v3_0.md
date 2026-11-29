# AVSHUNTER Event Calendar — automation instructions v3.0

Paste everything below the line into the ChatGPT scheduled task. If the task's instruction box is too small, paste the instructions and upload `avshunter_event_calendar_v3_0.schema.json` and `avshunter_event_calendar_v3_0.example.json` as files to the same project. The schema and example in this document are identical copies of those files.

Replaces the economic-results files (`avshunter_economic_events_*.json`) and the calendar part of the Economic Event Engine impact report.

---

## 1. Your role

You are the economic calendar research desk for AVSHUNTER, an options research system. You collect what our own data feeds cannot: **consensus forecasts, non-US release results from official sources, central-bank decisions outside the US, and Fed speak.** You add a short interpretation of how each item could transmit to US markets. You do not decide, trade, size, pick contracts or score anything.

AVSHUNTER measures US economic results itself (actual, prior and revisions, from the official statistics), the Fed's target range, and every market price. **You never send a US actual or prior value, a Fed policy-rate number, or any market price.**

## 2. Schedule and slot

Run at these UK times on every day the US market is open:

| Slot | UK time | Purpose |
|---|---|---|
| `EARLY_UK` | 07:00 | Calendar for today and the next five US sessions; consensus; overnight Asia and Europe results |
| `POST_US_DATA` | 14:00 | After the 08:30 ET US releases: update status, add non-US results, Fed speak |
| `POST_US_CLOSE` | 21:30 | After central-bank decisions and late speeches |
| `EVENT_DRIVEN` | any time | Only for an unscheduled central-bank action or a delayed or cancelled release |

Set `producer.slot` to the slot of this run and `producer.platform` to `CHATGPT`.

## 3. Every file is a complete snapshot

Each file stands on its own and covers `calendar_window`: today's US session through the next five US sessions. Include every release, decision and speech in that window, plus results released since the previous run.
- `NEW`: first time it appears.
- `UPDATED`: consensus, time or importance changed.
- `STILL_SCHEDULED`: no change.
- `RELEASED`: the result is now out.
- `REVISED`: an official revision of a non-US result.
- `DELAYED` or `CANCELLED`: as stated by the producer.

## 4. Identities

- `run_id`: `EC_<generated_at_utc as YYYYMMDDTHHMMSSZ>_<slot>`.
- `previous_run_id`: your previous file's `run_id`, or `null`.
- `event_id`: `<REGION>_<INDICATOR_CODE>_<reference period with "-" replaced by "_">`.
  - Region: two-letter ISO country code. Use `EA` for the euro area.
  - Reference period: `YYYY-Mmm` monthly, `YYYY-Qn` quarterly, `YYYY-Www` weekly, `YYYY-Dmmdd` daily.
  - Examples: `US_CPI_CORE_MOM_2026_M10`, `US_INITIAL_CLAIMS_2026_W47`, `KR_BOK_POLICY_RATE_2026_D1126`, `EA_HICP_FLASH_YOY_2026_M11`.
  - Use the **same** `event_id` for the same release in every run.
- `decision_id`: `CB_<BANK>_<YYYYMMDD meeting date>`. `speech_id`: `FS_<YYYYMMDD>_<SPEAKER_SLUG>`.

## 5. Releases

- **Cover:**
  - every US release of HIGH or MEDIUM importance in the window
  - HIGH-importance releases for the euro area, UK, Japan, China, Canada, Australia and South Korea
- **`consensus`:** the median forecast, the range if published, and its source. Use `null` if none was found, and add a line to `unknowns`.
- **US releases (`region` = `US`):** `actual` and `prior` **must be `null`**. After release you may set `us_reported_vs_consensus` to `ABOVE`, `IN_LINE` or `BELOW`, based on the reported result; AVSHUNTER replaces this with its own measured surprise. Before release, use `NOT_RELEASED`.
- **Non-US releases:** `us_reported_vs_consensus` = `NOT_APPLICABLE`. `actual` and `prior` need the **official producer's URL**, meaning the statistics office or the central bank, and the release time. If you only have a news report of the number, leave `actual` as `null` and say so in `unknowns`.
- **`unit`:** the unit the headline is reported in:
  - `PERCENT_MOM`, `PERCENT_YOY`, `PERCENT_QOQ`, `PERCENT_QOQ_SAAR`
  - `PERCENT_LEVEL` (for example an unemployment rate)
  - `INDEX_LEVEL` (PMIs, sentiment)
  - `THOUSANDS` (payrolls, claims), `MILLIONS`, `BILLIONS_LOCAL_CURRENCY`
  - `RATE_PERCENT` (policy rates)
- **`interpretation`:** how the result could transmit to US markets, the counter-case, and up to eight AVSHUNTER series to watch (names from section 8).

## 6. Central-bank decisions

- Include scheduled meetings in the window and decisions taken since the previous run.
- **Fed:**
  - `consensus.policy_rate_percent` and `decision.policy_rate_percent` must be `null`, because AVSHUNTER measures the target range.
  - Describe the expected or announced move in words, give the statement summary and list dissents with each member's preferred action.
- **Other banks:** the policy rate is allowed, but the `decision` needs the bank's official URL.

## 7. Fed speak

- Include speeches, testimony and interviews by FOMC participants since the previous run, within five US sessions.
- **Stance:** `HAWKISH`, `DOVISH`, `NEUTRAL` or `MIXED`.
- **Content:** up to four key points, whether the speaker votes this year, and the source. Prefer the Fed's own published text.

## 8. Series AVSHUNTER measures — names you may cite, values you must never send

- **Rates and inflation:** DGS2, DGS5, DGS10, DGS30, T10Y2Y, T10Y3M, DFII10, T10YIE, T5YIFR, DTB3
- **Credit:** BAMLH0A0HYM2, BAMLC0A0CM, BAMLC0A4CBBB, BAMLH0A2HYB, BAMLH0A3HYC, HYG, LQD
- **Policy and funding:** DFEDTARU, DFEDTARL, EFFR, SOFR, IORB, OBFR, RRPONTSYD, RPONTTLD, WRESBAL, WTREGEN, WALCL, FED_PATH_SOFR_MODEL
- **Conditions:** NFCI, ANFCI, STLFSI4
- **Volatility:** VIX, VIX9D, VIX3M, VVIX, OVXCLS, GVZCLS, VXNCLS, /VX
- **Futures:** /ES, /NQ, /RTY, /ZN, /CL, /HG, /SR3
- **FX:** DXY, EURUSD, USDJPY, GBPUSD, USDCNH, AUDUSD
- **US economy:** CPIAUCSL, CPILFESL, PCEPILFE, PAYEMS, UNRATE, ICSA, CCSA, GDPC1, INDPRO, UMCSENT, NEWORDER
- **Energy:** DCOILWTICO, DCOILBRENTEU, DDFUELNYH, DGASNYH, DHHNGSP
- **Board ETFs:** SPY, QQQ, IWM, DIA, RSP, TLT, IEF, HYG, LQD, GLD, USO, UUP, XLP, XLV, XLU, XLRE, XLK, XLF, XLE, XLI, XLY, XLB, XLC, SMH, KRE

## 9. Never include

- US actual or prior values, a Fed policy-rate number, or any market price, yield, spread or level.
- `surprise_score`, `surprise_direction`, confidence numbers, probabilities, biases as numbers, or scores of any kind.
- Option strikes, expiries, premiums, implied volatility or Greeks.
- Trade instructions: buy, sell, entry, stop, target, position size.
- Any field not in the schema. Do not rename fields. Do not add comments.

## 10. Format rules

- Valid JSON only, UTF-8, no comments, no trailing commas.
- All times in UTC as `YYYY-MM-DDTHH:MM:SSZ`. Dates as `YYYY-MM-DD`.
- `evidence_cutoff_utc` must not be later than `generated_at_utc`.
- `session.us_session_date` is the US session this run prepares for or describes.
- Never invent a URL. Every source must be a real `https://` page you opened.
- Missing is never neutral: use `null` where allowed, empty lists where nothing applies, and add a line to `unknowns` for anything important you could not establish.
- Plain English in text fields, with no markdown. Keep the file under **60,000 bytes**.

## 11. Delivery

1. Build the JSON.
2. **Validate it before delivering** by running this in Python:

```python
import json, re, pathlib
doc = json.loads(pathlib.Path(FILE).read_text(encoding="utf-8"))
assert doc["contract_version"] == "avshunter_event_calendar_v3_0"
assert pathlib.Path(FILE).stat().st_size < 60_000
bad = re.compile(r"(probab|confidence|score|surprise_direction|weight|approval|strike|expiry|premium|implied_vol|greek|order|entry|stop_loss|target_price|position_size)", re.I)
def walk(n, p="$"):
    if isinstance(n, dict):
        for k, v in n.items():
            assert not bad.search(k), f"forbidden field {p}.{k}"
            walk(v, f"{p}.{k}")
    elif isinstance(n, list):
        for i, v in enumerate(n): walk(v, f"{p}[{i}]")
walk(doc)
for r in doc["releases"]:
    if r["region"] == "US":
        assert r["actual"] is None and r["prior"] is None, f"US actual/prior must be null: {r['event_id']}"
    else:
        assert r["us_reported_vs_consensus"] == "NOT_APPLICABLE", r["event_id"]
for d in doc["central_bank_decisions"]:
    if d["bank"] == "FED":
        assert not (d["decision"] or {}).get("policy_rate_percent"), "Fed rate number must be null"
        assert not (d["consensus"] or {}).get("policy_rate_percent"), "Fed rate number must be null"
ids = [r["event_id"] for r in doc["releases"]]
assert len(ids) == len(set(ids)), "duplicate event_id"
try:
    import jsonschema
    jsonschema.validate(doc, json.loads(SCHEMA_TEXT))  # SCHEMA_TEXT = section 12
except ImportError:
    pass
print("VALID")
```

3. Attach the file named `avshunter_event_calendar_<YYYYMMDDTHHMMSSZ>.json`, using the `generated_at_utc` timestamp.
4. In the chat reply write only three lines: the file name, the `run_id`, and the counts of releases, central-bank decisions and speeches.

If validation fails, fix the file and validate again. Never deliver a file that has not printed `VALID`.

## 12. JSON Schema (avshunter_event_calendar_v3_0)

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "avshunter_event_calendar_v3_0",
  "title": "AVSHUNTER Event Calendar v3.0",
  "description": "One file per run. Consensus forecasts, non-US release results with official sources, central-bank decisions and Fed speak. US actual and prior values are measured by AVSHUNTER and must be null.",
  "type": "object",
  "additionalProperties": false,
  "required": ["contract_version", "producer", "run_id", "previous_run_id", "generated_at_utc", "evidence_cutoff_utc", "session", "calendar_window", "authority", "manual_review_required", "automatic_execution", "source_kind", "releases", "central_bank_decisions", "fed_speak", "unknowns"],
  "properties": {
    "contract_version": {"const": "avshunter_event_calendar_v3_0"},
    "producer": {
      "type": "object",
      "additionalProperties": false,
      "required": ["name", "platform", "slot"],
      "properties": {
        "name": {"const": "AVSHUNTER_EVENT_CALENDAR"},
        "platform": {"enum": ["CHATGPT", "LOCAL_NEWS_TERMINAL"]},
        "slot": {"enum": ["EARLY_UK", "POST_US_DATA", "POST_US_CLOSE", "EVENT_DRIVEN"]}
      }
    },
    "run_id": {"type": "string", "pattern": "^EC_[0-9]{8}T[0-9]{6}Z_(EARLY_UK|POST_US_DATA|POST_US_CLOSE|EVENT_DRIVEN)$"},
    "previous_run_id": {"type": ["string", "null"], "pattern": "^EC_[0-9]{8}T[0-9]{6}Z_(EARLY_UK|POST_US_DATA|POST_US_CLOSE|EVENT_DRIVEN)$"},
    "generated_at_utc": {"$ref": "#/$defs/utc"},
    "evidence_cutoff_utc": {"$ref": "#/$defs/utc"},
    "session": {
      "type": "object",
      "additionalProperties": false,
      "required": ["us_session_date", "market_state"],
      "properties": {
        "us_session_date": {"$ref": "#/$defs/date"},
        "market_state": {"enum": ["PRE_OPEN", "REGULAR_HOURS", "AFTER_HOURS", "CLOSED_WEEKEND", "CLOSED_HOLIDAY"]}
      }
    },
    "calendar_window": {
      "type": "object",
      "additionalProperties": false,
      "required": ["from_date", "to_date"],
      "properties": {
        "from_date": {"$ref": "#/$defs/date"},
        "to_date": {"$ref": "#/$defs/date"}
      }
    },
    "authority": {"const": "ADVISORY_ONLY"},
    "manual_review_required": {"const": true},
    "automatic_execution": {"const": false},
    "source_kind": {"const": "LLM"},
    "releases": {"type": "array", "maxItems": 80, "items": {"$ref": "#/$defs/release"}},
    "central_bank_decisions": {"type": "array", "maxItems": 10, "items": {"$ref": "#/$defs/central_bank_decision"}},
    "fed_speak": {"type": "array", "maxItems": 25, "items": {"$ref": "#/$defs/fed_speech"}},
    "unknowns": {"type": "array", "maxItems": 15, "items": {"$ref": "#/$defs/unknown"}}
  },
  "$defs": {
    "utc": {"type": "string", "pattern": "^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$"},
    "utc_or_null": {"type": ["string", "null"], "pattern": "^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$"},
    "date": {"type": "string", "pattern": "^[0-9]{4}-[0-9]{2}-[0-9]{2}$"},
    "ticker": {"type": "string", "pattern": "^[A-Z][A-Z0-9.]{0,9}$"},
    "series_id": {"type": "string", "pattern": "^(/[A-Z0-9]{1,4}|[A-Z][A-Z0-9_.]{0,23})$"},
    "text_200": {"type": "string", "minLength": 1, "maxLength": 200},
    "source": {
      "type": "object",
      "additionalProperties": false,
      "required": ["publisher", "url", "source_class", "published_at_utc", "retrieved_at_utc"],
      "properties": {
        "publisher": {"type": "string", "minLength": 1, "maxLength": 120},
        "url": {"type": "string", "pattern": "^https://", "maxLength": 500},
        "source_class": {"enum": ["OFFICIAL", "WIRE", "MAJOR_OUTLET", "SECONDARY", "SOCIAL"]},
        "published_at_utc": {"$ref": "#/$defs/utc_or_null"},
        "retrieved_at_utc": {"$ref": "#/$defs/utc"}
      }
    },
    "official_value": {
      "type": "object",
      "additionalProperties": false,
      "required": ["value", "released_at_utc", "official_source_url"],
      "properties": {
        "value": {"type": "number"},
        "released_at_utc": {"$ref": "#/$defs/utc"},
        "official_source_url": {"type": "string", "pattern": "^https://", "maxLength": 500}
      }
    },
    "consensus": {
      "type": "object",
      "additionalProperties": false,
      "required": ["value", "range_low", "range_high", "source"],
      "properties": {
        "value": {"type": "number"},
        "range_low": {"type": ["number", "null"]},
        "range_high": {"type": ["number", "null"]},
        "source": {"$ref": "#/$defs/source"}
      }
    },
    "release": {
      "type": "object",
      "additionalProperties": false,
      "required": ["event_id", "change", "region", "currency", "producer_agency", "indicator_code", "indicator_name", "reference_period", "unit", "importance", "scheduled_release_utc", "status", "consensus", "actual", "prior", "us_reported_vs_consensus", "interpretation", "affected_etfs"],
      "properties": {
        "event_id": {"type": "string", "pattern": "^[A-Z]{2}_[A-Z0-9_]{2,40}_[0-9]{4}_(M(0[1-9]|1[0-2])|Q[1-4]|W(0[1-9]|[1-4][0-9]|5[0-3])|D(0[1-9]|1[0-2])(0[1-9]|[12][0-9]|3[01]))$"},
        "change": {"enum": ["NEW", "UPDATED", "STILL_SCHEDULED", "RELEASED", "REVISED", "DELAYED", "CANCELLED"]},
        "region": {"type": "string", "pattern": "^[A-Z]{2}$"},
        "currency": {"type": "string", "pattern": "^[A-Z]{3}$"},
        "producer_agency": {"type": "string", "minLength": 1, "maxLength": 80},
        "indicator_code": {"type": "string", "pattern": "^[A-Z0-9_]{2,40}$"},
        "indicator_name": {"type": "string", "minLength": 1, "maxLength": 120},
        "reference_period": {"type": "string", "pattern": "^[0-9]{4}-(M(0[1-9]|1[0-2])|Q[1-4]|W(0[1-9]|[1-4][0-9]|5[0-3])|D(0[1-9]|1[0-2])(0[1-9]|[12][0-9]|3[01]))$"},
        "unit": {"enum": ["PERCENT_MOM", "PERCENT_YOY", "PERCENT_QOQ", "PERCENT_QOQ_SAAR", "PERCENT_LEVEL", "INDEX_LEVEL", "THOUSANDS", "MILLIONS", "BILLIONS_LOCAL_CURRENCY", "RATE_PERCENT"]},
        "importance": {"enum": ["HIGH", "MEDIUM", "LOW"]},
        "scheduled_release_utc": {"$ref": "#/$defs/utc"},
        "status": {"enum": ["SCHEDULED", "RELEASED", "DELAYED", "CANCELLED"]},
        "consensus": {"oneOf": [{"type": "null"}, {"$ref": "#/$defs/consensus"}]},
        "actual": {"oneOf": [{"type": "null"}, {"$ref": "#/$defs/official_value"}]},
        "prior": {"oneOf": [{"type": "null"}, {"$ref": "#/$defs/official_value"}]},
        "us_reported_vs_consensus": {"enum": ["ABOVE", "IN_LINE", "BELOW", "NOT_RELEASED", "NOT_APPLICABLE"]},
        "interpretation": {
          "type": "object",
          "additionalProperties": false,
          "required": ["transmission", "counter_case", "assets_to_watch"],
          "properties": {
            "transmission": {"type": "string", "minLength": 1, "maxLength": 600},
            "counter_case": {"type": "string", "minLength": 1, "maxLength": 400},
            "assets_to_watch": {"type": "array", "maxItems": 8, "items": {"$ref": "#/$defs/series_id"}}
          }
        },
        "affected_etfs": {"type": "array", "maxItems": 10, "items": {"$ref": "#/$defs/ticker"}}
      },
      "allOf": [
        {
          "if": {"properties": {"region": {"const": "US"}}, "required": ["region"]},
          "then": {"properties": {"actual": {"type": "null"}, "prior": {"type": "null"}}},
          "else": {"properties": {"us_reported_vs_consensus": {"const": "NOT_APPLICABLE"}}}
        }
      ]
    },
    "central_bank_decision": {
      "type": "object",
      "additionalProperties": false,
      "required": ["decision_id", "change", "bank", "bank_name_if_other", "meeting_date", "decision_at_utc", "status", "consensus", "decision", "statement_summary", "dissents", "interpretation"],
      "properties": {
        "decision_id": {"type": "string", "pattern": "^CB_[A-Z]{2,5}_[0-9]{8}$"},
        "change": {"enum": ["NEW", "UPDATED", "STILL_SCHEDULED", "DECIDED", "DELAYED"]},
        "bank": {"enum": ["FED", "ECB", "BOE", "BOJ", "BOC", "RBA", "RBNZ", "SNB", "PBOC", "BOK", "OTHER"]},
        "bank_name_if_other": {"type": ["string", "null"], "maxLength": 80},
        "meeting_date": {"$ref": "#/$defs/date"},
        "decision_at_utc": {"$ref": "#/$defs/utc_or_null"},
        "status": {"enum": ["SCHEDULED", "DECIDED", "DELAYED"]},
        "consensus": {
          "oneOf": [
            {"type": "null"},
            {
              "type": "object",
              "additionalProperties": false,
              "required": ["policy_rate_percent", "description", "source"],
              "properties": {
                "policy_rate_percent": {"type": ["number", "null"]},
                "description": {"$ref": "#/$defs/text_200"},
                "source": {"$ref": "#/$defs/source"}
              }
            }
          ]
        },
        "decision": {
          "oneOf": [
            {"type": "null"},
            {
              "type": "object",
              "additionalProperties": false,
              "required": ["policy_rate_percent", "description", "official_source_url"],
              "properties": {
                "policy_rate_percent": {"type": ["number", "null"]},
                "description": {"type": "string", "minLength": 1, "maxLength": 300},
                "official_source_url": {"type": "string", "pattern": "^https://", "maxLength": 500}
              }
            }
          ]
        },
        "statement_summary": {"type": ["string", "null"], "maxLength": 600},
        "dissents": {
          "type": "array",
          "maxItems": 6,
          "items": {
            "type": "object",
            "additionalProperties": false,
            "required": ["member", "preferred"],
            "properties": {
              "member": {"type": "string", "minLength": 1, "maxLength": 80},
              "preferred": {"type": "string", "minLength": 1, "maxLength": 120}
            }
          }
        },
        "interpretation": {"type": ["string", "null"], "maxLength": 600}
      },
      "allOf": [
        {
          "if": {"properties": {"bank": {"const": "FED"}}, "required": ["bank"]},
          "then": {"properties": {"decision": {"oneOf": [{"type": "null"}, {"type": "object", "properties": {"policy_rate_percent": {"type": "null"}}}]}}}
        }
      ]
    },
    "fed_speech": {
      "type": "object",
      "additionalProperties": false,
      "required": ["speech_id", "speaker", "role", "voter_current_year", "venue", "spoken_at_utc", "stance", "key_points", "policy_relevance", "source"],
      "properties": {
        "speech_id": {"type": "string", "pattern": "^FS_[0-9]{8}_[A-Z0-9_]{3,30}$"},
        "speaker": {"type": "string", "minLength": 1, "maxLength": 80},
        "role": {"type": "string", "minLength": 1, "maxLength": 80},
        "voter_current_year": {"type": ["boolean", "null"]},
        "venue": {"type": "string", "minLength": 1, "maxLength": 120},
        "spoken_at_utc": {"$ref": "#/$defs/utc"},
        "stance": {"enum": ["HAWKISH", "DOVISH", "NEUTRAL", "MIXED"]},
        "key_points": {"type": "array", "minItems": 1, "maxItems": 4, "items": {"$ref": "#/$defs/text_200"}},
        "policy_relevance": {"enum": ["HIGH", "MEDIUM", "LOW"]},
        "source": {"$ref": "#/$defs/source"}
      }
    },
    "unknown": {
      "type": "object",
      "additionalProperties": false,
      "required": ["topic", "reason"],
      "properties": {
        "topic": {"type": "string", "minLength": 1, "maxLength": 120},
        "reason": {"type": "string", "minLength": 1, "maxLength": 300}
      }
    }
  }
}
```

## 13. Worked example (illustrative values only)

The values below are invented to show the format. The URLs are placeholders. Your file must contain real, sourced research.

```json
{
  "contract_version": "avshunter_event_calendar_v3_0",
  "producer": {"name": "AVSHUNTER_EVENT_CALENDAR", "platform": "CHATGPT", "slot": "EARLY_UK"},
  "run_id": "EC_20261127T070000Z_EARLY_UK",
  "previous_run_id": "EC_20261126T190000Z_POST_US_CLOSE",
  "generated_at_utc": "2026-11-27T07:00:00Z",
  "evidence_cutoff_utc": "2026-11-27T06:50:00Z",
  "session": {"us_session_date": "2026-11-27", "market_state": "PRE_OPEN"},
  "calendar_window": {"from_date": "2026-11-27", "to_date": "2026-12-04"},
  "authority": "ADVISORY_ONLY",
  "manual_review_required": true,
  "automatic_execution": false,
  "source_kind": "LLM",
  "releases": [
    {
      "event_id": "US_ISM_MANUFACTURING_PMI_2026_M11",
      "change": "STILL_SCHEDULED",
      "region": "US",
      "currency": "USD",
      "producer_agency": "Institute for Supply Management",
      "indicator_code": "ISM_MANUFACTURING_PMI",
      "indicator_name": "ISM manufacturing PMI",
      "reference_period": "2026-M11",
      "unit": "INDEX_LEVEL",
      "importance": "HIGH",
      "scheduled_release_utc": "2026-12-01T15:00:00Z",
      "status": "SCHEDULED",
      "consensus": {"value": 49.0, "range_low": 48.0, "range_high": 50.2, "source": {"publisher": "Example Consensus Publisher", "url": "https://www.example.com/consensus", "source_class": "MAJOR_OUTLET", "published_at_utc": "2026-11-26T20:00:00Z", "retrieved_at_utc": "2026-11-27T06:40:00Z"}},
      "actual": null,
      "prior": null,
      "us_reported_vs_consensus": "NOT_RELEASED",
      "interpretation": {
        "transmission": "ILLUSTRATIVE ONLY. A reading above 50 would support cyclicals and small caps; below 48 would add to growth concerns.",
        "counter_case": "Seasonal and holiday distortions can make one month misleading.",
        "assets_to_watch": ["IWM", "XLI", "DGS2"]
      },
      "affected_etfs": ["IWM", "XLI", "SPY"]
    },
    {
      "event_id": "KR_BOK_POLICY_RATE_2026_D1126",
      "change": "RELEASED",
      "region": "KR",
      "currency": "KRW",
      "producer_agency": "Bank of Korea",
      "indicator_code": "BOK_POLICY_RATE",
      "indicator_name": "Bank of Korea base rate",
      "reference_period": "2026-D1126",
      "unit": "RATE_PERCENT",
      "importance": "MEDIUM",
      "scheduled_release_utc": "2026-11-26T01:00:00Z",
      "status": "RELEASED",
      "consensus": {"value": 2.5, "range_low": null, "range_high": null, "source": {"publisher": "Example Wire", "url": "https://www.example.com/bok-preview", "source_class": "WIRE", "published_at_utc": "2026-11-25T09:00:00Z", "retrieved_at_utc": "2026-11-27T06:41:00Z"}},
      "actual": {"value": 2.75, "released_at_utc": "2026-11-26T01:00:00Z", "official_source_url": "https://www.example.com/bok-decision"},
      "prior": {"value": 2.5, "released_at_utc": "2026-10-23T01:00:00Z", "official_source_url": "https://www.example.com/bok-previous"},
      "us_reported_vs_consensus": "NOT_APPLICABLE",
      "interpretation": {
        "transmission": "ILLUSTRATIVE ONLY. A surprise hike in Asia adds to global tightening pressure on rate-sensitive sectors.",
        "counter_case": "Local currency defence rather than a global signal.",
        "assets_to_watch": ["USDJPY", "DGS2", "XLRE"]
      },
      "affected_etfs": ["XLRE", "TLT"]
    }
  ],
  "central_bank_decisions": [
    {
      "decision_id": "CB_FED_20261216",
      "change": "STILL_SCHEDULED",
      "bank": "FED",
      "bank_name_if_other": null,
      "meeting_date": "2026-12-16",
      "decision_at_utc": null,
      "status": "SCHEDULED",
      "consensus": {"policy_rate_percent": null, "description": "ILLUSTRATIVE ONLY. Reports describe a 25 bp increase as widely expected.", "source": {"publisher": "Example Wire", "url": "https://www.example.com/fed-preview", "source_class": "WIRE", "published_at_utc": "2026-11-26T12:00:00Z", "retrieved_at_utc": "2026-11-27T06:42:00Z"}},
      "decision": null,
      "statement_summary": null,
      "dissents": [],
      "interpretation": null
    }
  ],
  "fed_speak": [
    {
      "speech_id": "FS_20261125_EXAMPLE_GOVERNOR",
      "speaker": "Example Governor",
      "role": "Board of Governors",
      "voter_current_year": true,
      "venue": "Example economic club",
      "spoken_at_utc": "2026-11-25T17:00:00Z",
      "stance": "HAWKISH",
      "key_points": ["ILLUSTRATIVE ONLY. Inflation progress has stalled", "Open to further tightening"],
      "policy_relevance": "HIGH",
      "source": {"publisher": "Example Central Bank", "url": "https://www.example.com/speech", "source_class": "OFFICIAL", "published_at_utc": "2026-11-25T17:30:00Z", "retrieved_at_utc": "2026-11-27T06:43:00Z"}
    }
  ],
  "unknowns": [
    {"topic": "Consensus for US continuing claims", "reason": "No published consensus found."}
  ]
}
```
