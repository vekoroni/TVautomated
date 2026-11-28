# Exact macro-only release file list

Base: published 00ea11a. No other unpublished ancestry is included. No data, receipts, Lane B source, scheduler/budget configs or runner files are changed.

## Foundation — 188a52f277648fa910533173ac15bb8462ef2b14

- Enhancements/FIX_STATUS_REGISTER_20261121.md
- Enhancements/FULL_HANDOFF_FOUNDATION_20261128.md
- Enhancements/macro_automations_v3/avshunter_event_calendar_v3_0.example.json
- Enhancements/macro_automations_v3/avshunter_event_calendar_v3_0.schema.json
- Enhancements/macro_automations_v3/avshunter_news_narrative_v3_0.example.json
- Enhancements/macro_automations_v3/avshunter_news_narrative_v3_0.schema.json
- build_macro_json.py
- config/fred_publication_v1.json
- config/futures_symbols_v1.json
- config/macro_intake_overlay_v1.json
- config/macro_operating_cycle_v1.json
- config/macro_v3_intake_v1.json
- contracts/fred_publication.py
- contracts/macro_health.py
- contracts/macro_intake_integrity.py
- contracts/macro_producer_check.py
- contracts/macro_v3_contract.py
- contracts/macro_v3_intake.py
- contracts/tastytrade_futures.py
- domain/macro_input_governance.py
- intelligence-lab/static/macro-cycle.js
- macro_board/conditions.py
- macro_board/config/macro_board_config_v1.json
- macro_board/cycle_authoring.py
- macro_board/cycle_drivers.py
- macro_board/cycle_evidence.py
- macro_board/cycle_governance.py
- macro_board/cycle_io.py
- macro_board/cycle_narrative.py
- macro_board/cycle_publication.py
- macro_board/cycle_scoring.py
- macro_board/cycle_tripwires.py
- macro_board/intake_overlay.py
- macro_board/operating_cycle.py
- macro_board/sources.py
- macro_board/tests/test_day_story.py
- tests/js/test_macro_cycle_driver_detail.js
- tests/js/test_macro_cycle_evidence_completeness.js
- tests/js/test_macro_cycle_fed_path_model.js
- tests/js/test_macro_cycle_readable.js
- tests/js/test_macro_cycle_tripwire_table.js
- tests/test_build_macro_json_anthropic_workspace.py
- tests/test_build_macro_json_response_repair.py
- tests/test_macro_authored_call_identity.py
- tests/test_macro_authored_input_staleness.py
- tests/test_macro_builder_governed_integration.py
- tests/test_macro_builder_health_publication.py
- tests/test_macro_cycle_import_refusal.py
- tests/test_macro_enrichment_discovery_options.py
- tests/test_macro_evidence_completeness.py
- tests/test_macro_fact_provenance.py
- tests/test_macro_feed_chain_missing_feed.py
- tests/test_macro_fred_publication_clock.py
- tests/test_macro_full_handoff_foundation.py
- tests/test_macro_futures_reader.py
- tests/test_macro_governed_drivers.py
- tests/test_macro_narrative_template.py
- tests/test_macro_rates_band.py
- tests/test_macro_replay_no_lookahead.py
- tests/test_macro_scheduler_foundation.py
- tests/test_macro_stale_writer_lock.py
- tools/macro_narrative.py

## FULL handoff commit

- Enhancements/FIX_STATUS_REGISTER_20261121.md
- Enhancements/FULL_HANDOFF_RELEASE_CHANGELOG_20261128.md
- Enhancements/FULL_HANDOFF_RELEASE_FILE_LIST_20261128.md
- Enhancements/FULL_NARRATIVE_ETF_HANDOFF_20261128.md
- build_macro_json.py
- config/macro_narrative_draft_v1.schema.json
- config/macro_operating_cycle_v1.json
- config/macro_research_input_v2.schema.json
- intelligence-lab/static/macro-cycle.js
- macro_board/board_template.html
- macro_board/build_board.py
- macro_board/cycle_narrative.py
- macro_board/full_narrative_handoff.py
- macro_board/operating_cycle.py
- tests/js/test_macro_cycle_readable.js
- tests/test_full_narrative_builder_integration.py
- tests/test_full_narrative_handoff.py
- tools/macro_narrative.py

Acceptance: 779 final clean-branch Python tests pass with zero skips; five shared-renderer JS checks pass; saved synthetic-response nine-section/paired-reader replay and desktop/mobile display pass. No actual new house view or model compliance is asserted. No providers, paid builds, pipeline, live deployment, merge or tag.
