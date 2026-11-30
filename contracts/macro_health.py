"""Research-feed health: evidence completeness is separate from JSON validity.

Pure assessment; no score, rank, gate, capital or execution authority.
"""
from datetime import datetime, timezone, timedelta
from typing import Mapping

# These disclosures cannot confer market, capital or execution authority.
NON_BLOCKING_LIMITATIONS = {
    'USMI_PARTIAL_EVIDENCE',
    'VIX_PRIMARY_SOURCE_FAILED_FALLBACK_VALIDATED',
    'FRED_FUTURE_OBSERVATIONS_DISCARDED',
    'USMI_RETAINED_EVIDENCE', 'NEWS_RETAINED_EVIDENCE', 'EVENTS_RETAINED_EVIDENCE',
    'CLOSED_MARKET_VIX_REFERENCE', 'CLOSED_MARKET_INPUT_LIMITATIONS',
}


def health_exit_code(health, *, schema_valid=True):
    """Fail closed for genuine degradation, including older saved health objects."""
    if not schema_valid:
        return 1
    if health.get('status') == 'DEGRADED' or health.get('blocking_issues'):
        return 2
    if health.get('status') not in {'AVAILABLE', 'AVAILABLE_WITH_LIMITATIONS'}:
        return 2
    return 0


def _research_freshness(extras, now, producer_checks=None):
    """Use source clocks and the existing board age/session policy, never file mtime."""
    import json
    from pathlib import Path
    from contracts.macro_feed_delivery import source_observation_time
    from macro_board.sources import freshness
    policy = json.loads((Path(__file__).resolve().parents[1] /
                         'macro_board/config/macro_board_config_v1.json').read_text(encoding='utf-8'))['freshness']
    packets = {'usmi': extras.get('us_money_index'), 'news': extras.get('macro_enrichment_delta'),
               'events': extras.get('economic_events')}
    result, issues = {}, []
    for feed, packet in packets.items():
        if not packet:
            continue  # Missing/invalid packets have separate blocking issues below.
        if not isinstance(packet, Mapping):
            result[feed] = {'status': 'INVALID_PACKET', 'source_observation_at_utc': None,
                            'reason': 'research packet must be an object'}
            issues.append(feed.upper() + '_INVALID_PACKET')
            continue
        try:
            if feed == 'usmi':
                # The normalized sidecar owns the observation clock, independently
                # of receipt time or the time the producer repackaged its research.
                stamp = packet.get('market_data_as_of_utc') or source_observation_time(feed, packet.get('source_payload') or packet)
            else:
                stamp = source_observation_time(feed, packet)
            state = timestamp_health(stamp, now)
            if state != 'DATED':
                status, note = state, 'source observation timestamp is unavailable or invalid'
            else:
                maximum = policy['us_money_index_max_age_hours'] if feed == 'usmi' else 48 if feed == 'events' else policy['external_file_max_age_hours']
                status, note = freshness(stamp, now, float(maximum))
        except (ValueError, TypeError, KeyError) as error:
            stamp, status, note = None, 'INVALID_TIMESTAMP', str(error)
        evidence_status = status
        check = (producer_checks or {}).get(feed) or {}
        check_state, checked_at = check.get('status', 'UNVERIFIED'), None
        if check_state == 'VERIFIED':
            try:
                from contracts.macro_feed_delivery import _stamp
                bound = (extras.get('research_source_manifest') or {}).get(feed) or {}
                if check.get('feed') != feed or check.get('packet_sha256') != bound.get('accepted_raw_sha256'):
                    raise ValueError('PRODUCER_CHECK_PACKET_MISMATCH')
                if _stamp(check.get('evidence_cutoff_utc')) != _stamp(stamp):
                    raise ValueError('PRODUCER_CHECK_EVIDENCE_MISMATCH')
                checked_at = check['checked_at_utc']
                if _stamp(checked_at) > now or _stamp(checked_at) < _stamp(stamp):
                    raise ValueError('PRODUCER_CHECK_CHRONOLOGY')
                maximum = policy['us_money_index_max_age_hours'] if feed == 'usmi' else 48 if feed == 'events' else policy['external_file_max_age_hours']
                check_fresh, _ = freshness(checked_at, now, float(maximum))
                check_state = 'CURRENT' if check_fresh == 'FRESH' else 'STALE'
                if status == 'STALE' and check_state == 'CURRENT' and check.get('outcome') == 'NO_MATERIAL_CHANGE':
                    # A fresh producer check is disclosed, but never re-dates old evidence.
                    issues.append(feed.upper() + '_RETAINED_EVIDENCE')
            except (ValueError, TypeError, KeyError):
                check_state, checked_at = 'INVALID', None
        result[feed] = {'status': status, 'evidence_status': evidence_status,
                        'source_observation_at_utc': stamp, 'producer_checked_at_utc': checked_at,
                        'producer_check_status': check_state,
                        'producer_check_receipt_sha256': check.get('receipt_sha256'),
                        'producer_check_source_chat': check.get('source_chat'),
                        'producer_check_source_message': check.get('source_message'),
                        'reason': note, 'clock_basis': 'SOURCE_OBSERVATION_AND_VERIFIED_PRODUCER_CHECK'}
        if check_state == 'INVALID':
            issues.append(feed.upper() + '_PRODUCER_CHECK_INVALID')
        if status not in {'FRESH', 'CURRENT_CHECK_RETAINED_EVIDENCE'}:
            issues.append(feed.upper() + '_' + status)
    return result, issues

def timestamp_health(value, now=None):
    now = now or datetime.now(timezone.utc)
    try:
        stamp = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        if stamp.tzinfo is None:
            return 'TIMEZONE_MISSING'
        return 'FUTURE_TIMESTAMP' if stamp > now else 'DATED'
    except (ValueError, TypeError):
        return 'TIMESTAMP_MISSING'

def assess_macro_health(macro, *, report=None, now=None, producer_checks=None):
    now = now or datetime.now(timezone.utc)
    extras = macro.get('extras') or {}
    quality = (report or {}).get('data_quality') or {}
    issues = []
    source_health = {}
    overnight = (extras.get('overnight') or {}).get('document') or {}
    groups = overnight.get('groups') or {}
    from contracts.macro_closed_market import assess as assess_closed_market
    closed_market=assess_closed_market(overnight,now)
    closed_nonblocking=set()
    from contracts.futures_freshness import classify_futures_quote, CONFIG
    for group in ('us_futures', 'rates_commodities', 'fx', 'volatility', 'us_premarket', 'asia', 'europe'):
        rows = groups.get(group) or []
        details = []
        for row in rows:
            state = row.get('state', 'MISSING')
            stale = bool(row.get('stale'))
            stamp_value = row.get('last_bar_utc')
            if stamp_value:
                try:
                    stamp_dt = datetime.fromisoformat(stamp_value.replace('Z', '+00:00'))
                    if stamp_dt.tzinfo is None: raise ValueError('timezone')
                    age = (now-stamp_dt).total_seconds()/60
                    live_clock = group in ('us_futures','rates_commodities','fx','volatility','us_premarket') or state=='INTRADAY'
                    stale = stale or (live_clock and age > CONFIG['stale_after_minutes']) or age < 0
                    if group in ('us_futures', 'rates_commodities') and state not in ('MISSING_REFERENCE','MISSING','FUTURE_QUOTE'):
                        assessed = classify_futures_quote(now, stamp_dt, CONFIG['stale_after_minutes'])
                        state, stale = assessed['state'], assessed['stale']
                    elif age < 0: state = 'FUTURE_QUOTE'
                    elif state == 'CLOSED':
                        from zoneinfo import ZoneInfo
                        expected=now.astimezone(ZoneInfo(row.get('exchange_tz') or 'UTC')).date()
                        # A completed Friday session remains Friday after local midnight on Saturday.
                        # This is a weekend correction; unknown exchange holidays are not inferred.
                        while expected.weekday()>=5: expected-=timedelta(days=1)
                        if row.get('session_date') != expected.isoformat():
                            state, stale = 'STALE_SESSION', True
                except (ValueError, TypeError):
                    state, stale = 'INVALID_TIMESTAMP', True
            else:
                state, stale = 'TIMESTAMP_MISSING', True
            from zoneinfo import ZoneInfo
            et=now.astimezone(ZoneInfo('America/New_York'))
            # A closed Saturday has no live quote obligation. Require an actual
            # late Friday bar; Thursday/early Friday bars remain stale.
            not_live=False
            if et.weekday()==5 and stamp_value and row.get('last') is not None and group in ('us_futures','rates_commodities','fx','volatility','us_premarket'):
                try:
                    quote=datetime.fromisoformat(stamp_value.replace('Z','+00:00')).astimezone(ZoneInfo('America/New_York'))
                    close_hour=20 if group=='us_premarket' else 16 if group=='volatility' else 17
                    expected=et.date()-timedelta(days=1)
                    cutoff=quote.replace(hour=close_hour,minute=0,second=0,microsecond=0)-timedelta(minutes=CONFIG['stale_after_minutes'])
                    if quote.date()==expected and quote>=cutoff and quote<=et:
                        state,stale,not_live='MARKET_CLOSED_LAST_SESSION',False,True
                except (ValueError,TypeError): pass
            from contracts.macro_source_sessions import classify_source_session
            session_assessment = classify_source_session(group, row, now, CONFIG['stale_after_minutes'])
            if session_assessment is not None:
                state, stale, not_live = (session_assessment[k] for k in ('state', 'stale', 'not_live'))
            missing = row.get('last') is None or state.startswith('MISSING')
            from contracts.macro_freshness import operational, trading_window
            operational_age = operational(stamp_value, now)
            age_only_reference = (not stale and not missing and state in {'CLOSED','MARKET_CLOSED_LAST_SESSION','NOT_YET_OPEN'}
                                  and operational_age['status'] == 'STALE')
            if trading_window(now) and operational_age['status'] != 'FRESH':
                stale = True
            details.append({'symbol':row.get('symbol'), 'state':state, 'stale':stale,
                            'operational_freshness': operational_age,
                            'reference_only': age_only_reference,
                            'missing':missing, 'last_bar_utc':stamp_value,'not_live':not_live,
                            'source_state':row.get('state'), 'source_stale':row.get('stale'),
                            'session_assessment':session_assessment})
        symbols={x.get('symbol') for x in rows}
        # S6.2 (28 Nov 2026): required symbol sets come from the one owner, config/futures_symbols_v1.json.
        from contracts.tastytrade_futures import health_symbols
        required=health_symbols(group=group) if group in ('us_futures','rates_commodities') else set()
        expected = len(required) or 1
        incomplete = len(rows)<expected or not required<=symbols or any(x['missing'] for x in details)
        degraded = incomplete or any(x['stale'] for x in details)
        source_health[group] = {'status':'MISSING' if not rows else 'DEGRADED' if degraded else 'AVAILABLE',
                               'expected_minimum':expected, 'received':len(rows), 'instruments':details}
        prefix = 'FUTURES' if group=='us_futures' else group.upper()
        if incomplete: issues.append(prefix+'_MISSING')
        if any(x['stale'] for x in details): issues.append(prefix+'_STALE')
        if not incomplete and any(x['stale'] for x in details) and all(
                not x['stale'] or x['reference_only'] for x in details):
            source_health[group]['status'] = 'AVAILABLE_WITH_LIMITATIONS'
            closed_nonblocking.add(prefix+'_STALE')
            for x in details:
                if x['reference_only']:
                    x['analysis_eligibility'] = ('PREOPEN_REFERENCE_NOT_CURRENT_SESSION_UNVERIFIED'
                        if x['state']=='NOT_YET_OPEN' else 'COMPLETED_SESSION_REFERENCE_NOT_CURRENT')
        if any(x['state']=='REOPEN_PENDING' for x in details): issues.append(prefix+'_REOPEN_PENDING')
        if closed_market['active'] and group in closed_market['limited_groups'] and not incomplete:
            # Only the named stale observations may be unavailable. Never excuse
            # an open FX pair, future clock, missing value or invalid timestamp.
            eligible={x['symbol'] for x in closed_market['observations'] if x['group']==group}
            bad=[x for x in details if x['stale']]
            if all(x['symbol'] in eligible and x['state'] not in {'FUTURE_QUOTE','INVALID_TIMESTAMP','TIMESTAMP_MISSING','INVALID_VALUE'} for x in bad):
                if bad:
                    source_health[group]['status']='AVAILABLE_WITH_LIMITATIONS'
                    closed_nonblocking.add(prefix+'_STALE')
                    issues.append('CLOSED_MARKET_INPUT_LIMITATIONS')
                source_health[group]['closed_market_limitations']=[x for x in closed_market['observations'] if x['group']==group]
                for detail in details:
                    if detail['symbol'] in eligible and (detail['stale'] or group=='volatility'):
                        detail['not_live']=True
                        detail['analysis_eligibility']='COMPLETED_SESSION_REFERENCE' if group=='volatility' else 'CURRENT_OBSERVATION_UNAVAILABLE'
                if group=='volatility':source_health[group]['completed_session_reference']=closed_market['vix_reference']
    source_health['closed_market']=closed_market
    from contracts.macro_collection_health import assess_collection
    collection = assess_collection(overnight, now)
    source_health['collection'] = collection
    if collection['warnings']:
        source_health['volatility']['warnings'] = collection['warnings']
        issues.extend(warning['code'] for warning in collection['warnings'])
    if collection['fatal_errors']:
        issues.append('MARKET_REFRESH_COLLECTION_ERRORS')
    if collection['vix_fallback']['status'] == 'INVALID':
        source_health['volatility']['status'] = 'DEGRADED'
        issues.append('VIX_FALLBACK_INVALID')
    module_source = extras.get('macro_module_source_health') or {}
    dxy = module_source.get('dxy_source')
    source_health['dollar_index'] = {'source':dxy, 'as_of':module_source.get('as_of'),
        'status':'MISSING' if not dxy or dxy=='NONE' else 'PROXY' if 'PROXY' in dxy else 'AVAILABLE'}
    if not dxy or dxy=='NONE': issues.append('DOLLAR_INDEX_MISSING')
    elif 'PROXY' in dxy: issues.append('DOLLAR_INDEX_PROXY')
    needed_session=overnight.get('us_reference_session')
    gex=dict(extras.get('gex_source_health') or {})
    gex['authority']='ADVISORY_ONLY_OI_GAMMA_PROXY_NOT_DEALER_INVENTORY'
    if not gex or gex.get('validation_status')!='VALIDATED':
        gex['status']='UNAVAILABLE';issues.append('GEX_UNAVAILABLE')
    elif needed_session and gex.get('session_date')!=needed_session:
        gex['status']='STALE_SESSION';issues.append('GEX_STALE_SESSION')
    else: gex['status']='AVAILABLE'
    source_health['gex']=gex
    dxy_date=module_source.get('dxy_observation_date')
    source_health['dollar_index']['observation_date']=dxy_date
    if dxy and dxy!='NONE':
        if not dxy_date:
            issues.append('DOLLAR_INDEX_DATE_UNVERIFIED')
            source_health['dollar_index']['status']='DATE_UNVERIFIED'
        elif str(dxy_date)>now.date().isoformat():
            issues.append('DOLLAR_INDEX_FUTURE_OBSERVATION')
            source_health['dollar_index']['status']='FUTURE_OBSERVATION'
        elif needed_session and dxy_date<needed_session:
            issues.append('DOLLAR_INDEX_STALE')
            source_health['dollar_index']['status']='STALE'
    if any('FRED' in str(x) for x in module_source.get('errors',[])):
        issues.append('MACRO_MODULE_FRED_ERRORS')
    if macro.get('_builder_metadata', {}).get('schema_validation') == 'FAIL':
        issues.append('SCHEMA_INVALID')
    if quality.get('fred_series_retrieved') == 0:
        issues.append('FRED_NO_COVERAGE')
    elif quality.get('fred_series_retrieved') is None:
        issues.append('FRED_COVERAGE_UNASSESSED')
    else:
        fred_errors = [str(item) for item in (report or {}).get('collection_errors', []) if str(item).startswith('FRED ')]
        import re
        # Only the collector's exact safety-discard diagnostic is informational.
        # Failed requests, unknown diagnostics and genuine gaps remain blocking.
        discard = re.compile(r'^FRED [A-Z0-9_]+: dropped [1-9][0-9]* future-dated obs \(latest \d{4}-\d{2}-\d{2}\)$')
        if any(discard.fullmatch(item) for item in fred_errors):
            issues.append('FRED_FUTURE_OBSERVATIONS_DISCARDED')
        if any(not discard.fullmatch(item) for item in fred_errors):
            issues.append('FRED_PARTIAL_COVERAGE')
    source_health['fred']={'series_retrieved':quality.get('fred_series_retrieved'),
        'status':'MISSING' if quality.get('fred_series_retrieved')==0 else 'UNASSESSED' if quality.get('fred_series_retrieved') is None else 'PARTIAL' if 'FRED_PARTIAL_COVERAGE' in issues else 'AVAILABLE',
        'errors':[x for x in (report or {}).get('collection_errors',[]) if str(x).startswith('FRED ')]}
    from contracts.source_transport import CONFIG as FRED_CONFIG
    series_health=[]
    frequency_aliases={'DAILY':'D','WEEKLY':'W','BIWEEKLY':'BW','MONTHLY':'M','QUARTERLY':'Q','ANNUAL':'A'}
    for item in extras.get('fred_series_health') or []:
        from contracts.fred_publication import assess_observation, GOOD, resolve_guidance
        row=assess_observation(item,now)
        try:
            captured=datetime.fromisoformat(str(row.get('fetched_utc')).replace('Z','+00:00'))
            if captured.tzinfo is None: raise ValueError('timezone')
            row['source_refresh_status']='RECENT_FETCH'
            if captured>now:
                row['source_refresh_status']='INVALID_FETCH_TIMESTAMP'
                issues.append('FRED_MANIFEST_STALE_OR_INVALID')
            elif (now-captured).total_seconds()>FRED_CONFIG['manifest_max_age_hours']*3600:
                row['source_refresh_status']='LAST_SUCCESSFUL_CHECK_OLD'
        except (ValueError,TypeError):
            row['source_refresh_status']='FETCH_TIMESTAMP_MISSING'
            issues.append('FRED_MANIFEST_TIMESTAMP_MISSING')
        if row['source_refresh_status'] in {'INVALID_FETCH_TIMESTAMP','FETCH_TIMESTAMP_MISSING'}: row['assessed_status']='COLLECTION_FAILURE'
        row['freshness_cause']='OBSERVATION_LAG' if row['assessed_status']=='STALE' and row['source_refresh_status']=='RECENT_FETCH' else 'COLLECTION_LAG' if row['source_refresh_status']!='RECENT_FETCH' else 'NONE'
        series_health.append(row)
    coverage_count=quality.get('fred_series_retrieved')
    source_health['fred']['producer_reported_series_retrieved']=coverage_count
    if series_health:
        coverage_count=sum(bool(row.get('last_observation')) and (row.get('provider') or 'FRED')=='FRED' for row in series_health)
        source_health['fred']['series_retrieved']=coverage_count
        source_health['fred']['coverage_basis']='CURRENT_SERIES_MANIFEST'
        if 'FRED_NO_COVERAGE' in issues and coverage_count:
            issues.remove('FRED_NO_COVERAGE');issues.append('FRED_PRODUCER_NO_COVERAGE')
    source_health['fred']['series']=series_health
    if not series_health: issues.append('FRED_SERIES_FRESHNESS_UNASSESSED')
    else:
        from contracts.fred_publication import resolve_guidance
        gaps=resolve_guidance(series_health)
        source_health['fred']['guidance_gaps']=gaps
        source_health['fred']['accepted_latest_public']=[r['series'] for r in series_health if r['assessed_status']=='LATEST_PUBLIC_RELEASE']
        source_health['fred']['publication_lags']=[r['series'] for r in series_health if r['assessed_status']=='EXPECTED_PUBLICATION_LAG']
        source_health['fred']['status']='DEGRADED' if gaps else 'AVAILABLE_WITH_PUBLICATION_LAGS'
        for gap in gaps: issues.append('FRED_SERIES_'+gap['status'])
    rejection = extras.get('us_money_index_status') or {}
    usmi = extras.get('us_money_index') or {}
    if rejection.get('status') == 'INVALID_UNAVAILABLE':
        issues.append('USMI_REJECTED')
    if usmi.get('quality_issues'):
        issues.append('USMI_PARTIAL_EVIDENCE')
    if not usmi:
        issues.append('USMI_UNAVAILABLE')
    if not extras.get('macro_enrichment_delta'):
        issues.append('NEWS_UNAVAILABLE')
    if not extras.get('economic_events'):
        issues.append('EVENTS_UNAVAILABLE')
    for feed, keys in {'news': ('news_status',), 'events': ('events_status', 'event_status')}.items():
        if any((extras.get(key) or {}).get('status') == 'INVALID_UNAVAILABLE' for key in keys):
            issues.append(feed.upper() + '_REJECTED')
    research, research_issues = _research_freshness(extras, now, producer_checks)
    source_health['research_freshness'] = research
    issues.extend(research_issues)
    lifecycle=extras.get('research_feed_lifecycle') or {}
    if lifecycle.get('mode')=='ACTIVE_V3':
        bindings=lifecycle.get('bindings') or {}
        valid=set(bindings)=={'news_narrative','event_calendar'} and all(
            r.get('status') in ('CURRENT','STALE') and len(str(r.get('sha256','')))==64
            for r in bindings.values())
        if valid:
            issues=[i for i in issues if i not in {'USMI_UNAVAILABLE','NEWS_UNAVAILABLE','EVENTS_UNAVAILABLE'}]
            source_health['active_research']=bindings
            if any(r['status']=='STALE' for r in bindings.values()):
                issues.append('V3_RESEARCH_STALE_RETAINED_EVIDENCE')
        else:
            issues.append('ACTIVE_V3_RESEARCH_UNAVAILABLE')
    stamp = timestamp_health(macro.get('as_of_utc'), now)
    if stamp != 'DATED':
        issues.append(stamp)
    issues = list(dict.fromkeys(issues))
    limitations=NON_BLOCKING_LIMITATIONS|closed_nonblocking|{'V3_RESEARCH_STALE_RETAINED_EVIDENCE'}
    warnings = [issue for issue in issues if issue in limitations]
    blocking = [issue for issue in issues if issue not in limitations]
    return {'contract_version': 'macro_health_v1', 'authority': 'ADVISORY_ONLY',
            'status': 'DEGRADED' if blocking else 'AVAILABLE_WITH_LIMITATIONS' if warnings else 'AVAILABLE',
            'blocking_issues': blocking, 'warnings': warnings,
            'build_readiness': 'BLOCKED' if blocking else 'READY_WITH_LIMITATIONS' if warnings else 'READY',
            'research_limitations': {'usmi': usmi.get('quality_issues', [])},
            'schema_status': macro.get('_builder_metadata', {}).get('schema_validation', 'NOT_ASSESSED'),
            'fred_series_retrieved': coverage_count,
            'issues': issues,
            'source_health': source_health,
            'feeds': ({'usmi':'RETIRED','news':'RETIRED','events':'RETIRED',**{k:v.get('status') for k,v in (lifecycle.get('bindings') or {}).items()}} if lifecycle.get('mode')=='ACTIVE_V3' else {'usmi': 'PARTIAL' if usmi and usmi.get('quality_issues') else 'AVAILABLE' if usmi else 'UNAVAILABLE',
                      'news': 'AVAILABLE' if extras.get('macro_enrichment_delta') else 'UNAVAILABLE',
                      'events': 'AVAILABLE' if extras.get('economic_events') else 'UNAVAILABLE'})}

def capture_research_context(macro_dir):
    """Freeze validated research bytes once, before paid synthesis starts."""
    import json, hashlib
    from pathlib import Path
    from contracts.macro_feed_delivery import validate_feed
    result={}
    for feed,name in {'news':'avshunter_macro_enrichment_delta.json','events':'economic_events_latest.json'}.items():
        path=Path(macro_dir)/name
        if not path.is_file():
            result[feed]={'status':'MISSING'}
            continue
        try:
            raw=path.read_bytes();packet=json.loads(raw.decode('utf-8-sig'))
            validate_feed(feed,packet)
            result[feed]={'status':'AVAILABLE','packet':packet,'sha256':hashlib.sha256(raw).hexdigest(),'source_path':str(path)}
            if feed=='events' and packet.get('delivery_source_manifest'):
                result[feed]['accepted_source_sha256']=packet['delivery_source_manifest']['current_export_sha256']
        except (ValueError,OSError) as error:
            result[feed]={'status':'INVALID_UNAVAILABLE','error':str(error)}
    return result

def attach_research_context(macro, macro_dir, *, bound=None):
    """Attach validated News and event view without replacing any core fact."""
    import json
    from pathlib import Path
    from contracts.macro_enrichment_delta import load_macro_enrichment_delta, merge_macro_enrichment_delta
    if bound is not None:
        for feed,entry in bound.items():
            if entry['status']!='AVAILABLE':
                macro.setdefault('extras',{})[feed+'_status']={k:v for k,v in entry.items() if k!='packet'}
                continue
            if feed=='news': macro=merge_macro_enrichment_delta(macro,entry['packet'])
            else: macro.setdefault('extras',{})['economic_events']=entry['packet']
            macro['extras'].setdefault('research_source_manifest',{})[feed]={
                'sha256':entry['sha256'],'source_path':entry['source_path'],
                'as_of_utc':entry['packet'].get('as_of_utc'),
                'generated_from_report_date':entry['packet'].get('generated_from_report_date')}
            if entry.get('accepted_source_sha256'):
                macro['extras']['research_source_manifest'][feed]['accepted_source_sha256']=entry['accepted_source_sha256']
        return macro
    result = macro
    import hashlib
    root = Path(macro_dir)
    receipts = result.setdefault('extras', {}).setdefault('research_source_manifest', {})
    news = root / 'avshunter_macro_enrichment_delta.json'
    if news.is_file():
        try:
            raw = news.read_bytes()
            result = merge_macro_enrichment_delta(result, json.loads(raw.decode('utf-8-sig')))
            receipts = result['extras'].setdefault('research_source_manifest', {})
            receipts['news'] = {'sha256': hashlib.sha256(raw).hexdigest(), 'source_path': str(news),
                                'as_of_utc': result['extras']['macro_enrichment_delta'].get('as_of_utc')}
        except (ValueError, OSError) as error:
            result.setdefault('extras', {})['news_status'] = {'status': 'INVALID_UNAVAILABLE', 'error': str(error)}
    events = root / 'economic_events_latest.json'
    if events.is_file():
        try:
            from contracts.macro_feed_delivery import validate_event_packet
            raw = events.read_bytes()
            packet = json.loads(raw.decode('utf-8-sig'))
            validate_event_packet(packet)
            result.setdefault('extras', {})['economic_events'] = packet
            receipts['events'] = {'sha256': hashlib.sha256(raw).hexdigest(), 'source_path': str(events),
                                  'generated_from_report_date': packet.get('generated_from_report_date')}
            if packet.get('delivery_source_manifest'):
                receipts['events']['accepted_source_sha256']=packet['delivery_source_manifest']['current_export_sha256']
        except (ValueError, OSError) as error:
            result.setdefault('extras', {})['event_status'] = {'status': 'INVALID_UNAVAILABLE', 'error': str(error)}
    return result
