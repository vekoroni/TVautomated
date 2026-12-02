"""Market-wide discovery over an explicit options listing reference.

No pipeline membership dependency, no IV-rank veto, no stock-watchlist selector,
no expiry/strike truncation. Assessments are research context, not trade approval.
All artifacts and the credit ledger belong to this standalone run only.
"""
from __future__ import annotations
from collections import Counter
import csv
from datetime import datetime, timezone
import gzip
import hashlib
import heapq
import json
import math
import os
from pathlib import Path
import re
import shutil
import time

import pandas as pd
from canonical_data.option_identity import parse_occ_symbol
from canonical_data.session_clock import session_snapshot, session_bounds, is_xnys_session, NEW_YORK
from canonical_data.market_options_transport import chain_request, quote_request, request_key
from contracts.scanner_credit_ledger import CreditLedger, BudgetBlocked, DuplicateRequest, BillingMismatch
from contracts.scanner_publication import clean, json_bytes, publish_capture, sha256
from contracts.scanner_shortlist import _clock, build_shortlist, write_shortlist
from domain.scanner_evidence import quote_state

VERSION = 'market_options_scanner_v1'


def number(value):
    try:
        n = float(value) if value is not None and not isinstance(value, bool) and value != '' else None
        return n if n is not None and math.isfinite(n) else None
    except (ValueError, TypeError):
        return None


def prepare_reference(raw_path, profile, output):
    """Normalize a saved directory export with an explicit reviewed field map.

    Never invent provider aliases or infer optionability from a stock universe.
    Unknown product codes remain visible as UNKNOWN rows for later disposition.
    """
    columns=profile['column_map']
    if not {'underlying','option_root','product_type'}<=set(columns) or not profile.get('source'):
        raise ValueError('explicit options-directory source and field map required')
    rows=[]
    with Path(raw_path).open(encoding='utf-8-sig',newline='') as stream:
        reader=csv.DictReader(stream)
        if not set(columns.values())<=set(reader.fieldnames or []):
            raise ValueError('saved export does not match the declared directory profile')
        for raw in reader:
            underlying=raw[columns['underlying']].strip()
            root=raw[columns['option_root']].strip()
            product=profile['product_type_map'].get(raw[columns['product_type']].strip(),'UNKNOWN')
            mapping=profile.get('verified_provider_mappings',{}).get(underlying)
            direct=profile.get('allow_exact_reference_symbol_requests') is True
            rows.append({'underlying':underlying,'option_root':root,
                'provider_symbol':mapping if mapping else underlying if direct else '',
                'product_type':product,'mapping_status':'VERIFIED' if mapping else 'EXACT_REFERENCE' if direct else 'UNMAPPED'})
    folder=Path(output)
    folder.mkdir(parents=True,exist_ok=False)
    path=folder/'options_reference.csv'
    with path.open('x',encoding='utf8',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=['underlying','option_root','provider_symbol','product_type','mapping_status'])
        writer.writeheader(); writer.writerows(rows)
    metadata={'source':profile['source'],'as_of':profile['as_of'],
        'directory_kind':'OPTIONS_LISTING_REFERENCE','full_market':profile.get('full_market') is True,
        'source_file':str(Path(raw_path).resolve()),'source_sha256':sha256(raw_path),
        'profile_sha256':hashlib.sha256(json_bytes(profile)).hexdigest(),
        'normalizer_version':VERSION,'row_count':len(rows),
        'provider_access_state':'UNVERIFIED_UNTIL_APPROVED_PILOT'}
    with (folder/'reference_metadata.json').open('xb') as stream:
        stream.write(json_bytes(metadata))
    return path,metadata


def load_directory(path, metadata, policy):
    path = Path(path)
    if not set(policy['allowed_product_types']) <= {'STOCK','ETF'}:
        raise PermissionError('index/other product assessment requires a separately reviewed policy')
    if type(policy['max_detailed_contracts']) is not int or policy['max_detailed_contracts']<0:
        raise ValueError('invalid detailed quote queue cap')
    if not 0<=policy['uncached_exploration_fraction']<=1:
        raise ValueError('invalid uncached exploration allocation')
    if metadata.get('directory_kind') != 'OPTIONS_LISTING_REFERENCE' or not metadata.get('source'):
        raise ValueError('a sourced options listing directory is required, not a pipeline universe')
    datetime.fromisoformat(metadata['as_of'][:10])
    with path.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream)
        required = {'underlying','option_root','provider_symbol','product_type','mapping_status'}
        if not required <= set(reader.fieldnames or []):
            raise ValueError('options reference fields missing; no ticker-list fallback')
        rows = list(reader)
    eligible, exclusions, root_owners = {}, [], {}
    for original in rows:
        row = {k: str(original.get(k, '')).strip() for k in required}
        if row['product_type'] not in policy['allowed_product_types']:
            reason = 'OUT_OF_APPROVED_PRODUCT_SCOPE'
        elif row['mapping_status'] not in {'VERIFIED','EXACT_REFERENCE'} or not row['provider_symbol'] or not row['option_root']:
            reason = 'MAPPING_UNRESOLVED_NO_ALIAS_GUESSED'
        else:
            reason = None
        if reason:
            exclusions.append({**row, 'reason':reason})
            continue
        symbol = row['provider_symbol']
        owner=root_owners.setdefault(row['option_root'],row['underlying'])
        if owner!=row['underlying']:
            raise ValueError('option root has conflicting underlying ownership')
        if symbol in eligible and eligible[symbol]['underlying'] != row['underlying']:
            raise ValueError('conflicting provider underlying mapping; directory must be corrected')
        entry = eligible.setdefault(symbol, {**row, 'option_roots':[]})
        if row['option_root'] not in entry['option_roots']:
            entry['option_roots'].append(row['option_root'])
    return {'schema':'market_options_directory_v1', 'path':str(path.resolve()),
            'sha256':sha256(path), 'metadata':dict(metadata), 'row_count':len(rows),
            'eligible':dict(sorted(eligible.items())), 'exclusions':exclusions,
            'full_market_reference':metadata.get('full_market') is True}


def assess_contract(raw, decision_clock, policy, saved_context):
    clock = _clock(decision_clock)
    if clock is None:
        raise ValueError('timezone-aware decision clock required')
    row = dict(raw)
    symbol = row.get('option_symbol') or row.get('symbol')
    reasons, disclosures = [], ['RESEARCH_ONLY_NOT_ENTRY_READY', 'HIGH_IV_IS_NOT_AN_AUTOMATIC_REJECTION']
    try:
        identity = parse_occ_symbol(symbol)
        row.update(option_symbol=identity.symbol, type=identity.side.lower(), strike=identity.strike,
                   expiry=identity.expiry.isoformat())
        dte = (identity.expiry - clock.astimezone(NEW_YORK).date()).days
    except (ValueError, TypeError):
        identity, dte = None, None
        reasons.append('EXACT_CONTRACT_IDENTITY_UNAVAILABLE')
    b, a = number(row.get('bid')), number(row.get('ask'))
    qstate = quote_state(row.get('bid'), row.get('ask'), row.get('indicative_mid'))
    if qstate=='OBSERVED_TWO_SIDED' and (b is None or a is None):
        qstate='INVALID'
    spread = (a-b)/((a+b)/2)*100 if qstate == 'OBSERVED_TWO_SIDED' else None
    quote_time = _clock(row.get('provider_quote_time') or row.get('quote_timestamp_utc'))
    age = (clock-quote_time).total_seconds() if quote_time else None
    if age is None:
        freshness = 'QUOTE_TIME_UNKNOWN'
    elif age < 0:
        freshness = 'FUTURE_QUOTE_INVALID'
    elif age > policy['discovery_max_age_seconds']:
        freshness = 'STALE_SAVED_QUOTE'
    else:
        freshness = 'WITHIN_DISCOVERY_AGE_NOT_ENTRY_VALIDATION'
    if qstate != 'OBSERVED_TWO_SIDED':
        reasons.append(qstate)
    if freshness != 'WITHIN_DISCOVERY_AGE_NOT_ENTRY_VALIDATION':
        reasons.append(freshness)
    expiry_close = session_bounds(identity.expiry)[1] if identity and is_xnys_session(identity.expiry) else None
    expired = dte is not None and (dte < 0 or dte == 0 and expiry_close and clock >= expiry_close)
    if expired:
        reasons.append('EXPIRED_AT_DECISION_CLOCK')
    oi, volume = number(row.get('open_interest')), number(row.get('volume'))
    if oi is None:
        disclosures.append('OI_UNAVAILABLE')
    elif oi < policy['oi_review_threshold']:
        disclosures.append('LOW_OI_REVIEW_NOT_DISCOVERY_EXCLUSION')
    if spread is not None and spread > policy['spread_review_pct']:
        disclosures.append('WIDE_SPREAD_REVIEW_NOT_HIDDEN')
    ticker = row.get('underlying') or row.get('ticker')
    saved = saved_context.get(str(ticker).upper(), [])
    matched = [s for s in saved if s.get('contract_symbol') == row.get('option_symbol')
               or s.get('option_symbol') == row.get('option_symbol')]
    exact = matched[0] if len(matched) == 1 else None
    directions={str(s.get('direction','')).upper() for s in saved}
    directional_sides={'CALL' for d in directions if d in {'BULL','BULLISH','CALL'}} | {'PUT' for d in directions if d in {'BEAR','BEARISH','PUT'}}
    alignment=('UNASSESSED' if not directional_sides or not identity else 'CONFLICTING_SAVED_THESES'
               if len(directional_sides)>1 else 'ALIGNED_SAVED_THESIS' if identity.side in directional_sides else 'COUNTER_SIDE_CONTEXT_NOT_A_VETO')
    # Historical analysis is attached, never rerun. No unrelated contract payoff.
    state = ('IDENTITY_UNASSESSED' if identity is None else 'EXPIRED' if expired else
             'QUOTE_UNUSABLE' if qstate != 'OBSERVED_TWO_SIDED' else
             'NEEDS_REFRESH' if freshness != 'WITHIN_DISCOVERY_AGE_NOT_ENTRY_VALIDATION' else 'RESEARCH_CANDIDATE')
    spot = number(row.get('underlying_price'))
    breakeven = (identity.strike+a if identity.side=='CALL' else identity.strike-a) if identity and a is not None and qstate=='OBSERVED_TWO_SIDED' else None
    plan = exact.get('planned_hold_sessions') if exact else None
    multiplier=number(row.get('multiplier'))
    evidence_routes=['CONTRACT_AND_LIQUIDITY_RESEARCH']
    if alignment=='ALIGNED_SAVED_THESIS':
        evidence_routes.append('DIRECTIONAL_SAVED_THESIS_CONTEXT')
    if number(row.get('iv')) is not None:
        evidence_routes.append('OBSERVED_IV_CONTEXT_NOT_A_CHEAP_VOL_OR_PROFIT_CLAIM')
    if exact:
        evidence_routes.append('EXACT_CONTRACT_SAVED_SCENARIOS_NOT_REPRICED')
    row.update(ticker=ticker, calendar_dte=dte, planned_hold_sessions=plan,
        assessment_clock=decision_clock,
        standard_expiry_session_close=expiry_close.isoformat() if expiry_close else None,
        quote_state=qstate, spread_pct_mid=spread, quote_age_seconds=age,
        freshness=freshness, opportunity_state=state, reasons=reasons, disclosures=disclosures,
        iv_history_state='UNASSESSED_NO_HISTORY_ACQUISITION',
        monetisation_state='SAVED_EXACT_CONTRACT_CONTEXT' if exact else 'UNASSESSED',
        saved_contract_context=exact, saved_ticker_context_count=len(saved),
        entry_ask_per_share=a if qstate=='OBSERVED_TWO_SIDED' else None,
        entry_premium_contract_units=a*multiplier if qstate=='OBSERVED_TWO_SIDED' and multiplier and multiplier>0 else None,
        premium_pct_underlying=a/spot*100 if qstate=='OBSERVED_TWO_SIDED' and spot and spot>0 else None,
        round_trip_spread_drag_pct=(a-b)/a*100 if qstate=='OBSERVED_TWO_SIDED' else None,
        costs_basis='OBSERVED_ASK_ENTRY_TO_BID_EXIT_SPREAD_ONLY_FEES_SLIPPAGE_UNASSESSED',
        opportunity_evidence_routes=evidence_routes, saved_thesis_alignment=alignment,
        catalyst_context='AS_SAVED_ONLY_NO_NEW_EVENT_PROVIDER',
        expected_option_return_state='UNASSESSED_UNLESS_IN_EXACT_SAVED_SCENARIO_CONTEXT',
        expiry_breakeven_reference=breakeven,
        expiry_breakeven_move_pct=(breakeven/spot-1)*100 if breakeven is not None and spot and spot>0 else None,
        breakeven_basis='EXPIRY_REFERENCE_NOT_20_OR_30_PERCENT_MONETISATION_FORECAST',
        horizon_scope='1_TO_20_SESSIONS_AND_LONGER_PLANNED_HOLD_WHEN_EVIDENCED',
        authority='ADVISORY_ONLY', execution_allowed=False, selection_disposition='UNASSESSED',
        oi_clock='SETTLED_PREVIOUS_XNYS_SESSION_NOT_SAME_DAY')
    return clean(row)


def decode_payload(payload, reference, source_hash, response):
    """Retain all returned rows. Missing arrays never become invented values."""
    records = payload.get('records')
    if records is None:
        symbols = payload.get('optionSymbol')
        if not isinstance(symbols, list):
            raise ValueError('optionSymbol array missing; chain completeness unassessed')
        mapping = {'option_symbol':'optionSymbol', 'underlying':'underlying', 'bid':'bid','ask':'ask',
            'indicative_mid':'mid','iv':'iv','delta':'delta','gamma':'gamma','vega':'vega','theta':'theta',
            'open_interest':'openInterest','volume':'volume','provider_quote_time':'updated',
            'underlying_price':'underlyingPrice','currency':'currency','multiplier':'multiplier','deliverable':'deliverable'}
        for key in mapping.values():
            if key in payload and not isinstance(payload[key],list):
                raise ValueError('invalid column array: '+key)
        records = [{field:(payload[key][i] if i<len(payload.get(key,[])) else None)
                    for field,key in mapping.items()} for i in range(len(symbols))]
    if not isinstance(records, list):
        raise ValueError('invalid saved contract records')
    result = []
    for raw in records:
        row = dict(raw)
        row.setdefault('option_symbol', row.get('symbol'))
        row['provider_underlying'] = row.get('underlying')
        if not row.get('underlying'):
            row['underlying'] = reference['underlying']
            row['underlying_identity_basis'] = 'VERIFIED_REQUEST_MAPPING_NOT_PROVIDER_FIELD'
        row.setdefault('provider_quote_time', row.get('quote_timestamp_utc'))
        row.update(raw_evidence_hash=source_hash, source_provenance=response.provenance,
                   source_observed_at=response.observed_at, provider_chain_completeness=response.completeness)
        try:
            identity = parse_occ_symbol(row['option_symbol'])
            if row['underlying'] != reference['underlying']:
                row['identity_reference_state'] = 'PROVIDER_UNDERLYING_CONFLICT'
            elif identity.root not in reference['option_roots']:
                row['identity_reference_state'] = 'ROOT_NOT_IN_REFERENCE_UNASSESSED'
            else:
                row['identity_reference_state'] = 'OBSERVED_REFERENCE_ROOT'
        except (ValueError, TypeError):
            row['identity_reference_state'] = 'INVALID_OR_MISSING_OCC'
        result.append(row)
    return result


def queue_priority(row):
    """Research queue only; does not replace trading or contract selection."""
    available = row['opportunity_state']=='RESEARCH_CANDIDATE'
    spread = number(row.get('spread_pct_mid'))
    oi, volume = number(row.get('open_interest')), number(row.get('volume'))
    return (int(available), -(spread if spread is not None else float('inf')),
            oi if oi is not None else -1, volume if volume is not None else -1,
            str(row.get('option_symbol') or ''))


def run_scan(directory, transport, policy, *, output, run_id, decision_clock, credit_cap, intelligence=None, progress=None):
    started=time.perf_counter()
    clock = _clock(decision_clock)
    if clock is None or directory['metadata']['as_of'][:10] > clock.astimezone(NEW_YORK).date().isoformat():
        raise ValueError('invalid/future listing reference clock')
    if not re.fullmatch(r'[A-Za-z0-9_-]+', run_id):
        raise ValueError('invalid market run identifier')
    if policy.get('historical_acquisition_enabled'):
        raise PermissionError('history acquisition not part of the market scanner')
    if transport.mode=='PAID' and (not policy.get('paid_execution_enabled') or credit_cap != transport.approval['credit_cap']):
        raise PermissionError('paid cap/policy not approved')
    root = Path(output).resolve()
    ancestor = root
    while not ancestor.exists():
        ancestor = ancestor.parent
    if shutil.disk_usage(ancestor).free < policy['minimum_free_gib']*1024**3:
        raise OSError('minimum free disk guard failed')
    root.mkdir(parents=True, exist_ok=True)
    lock = root / '.market_scanner.lock'
    with lock.open('x') as stream:
        stream.write(json.dumps({'run_id':run_id,'pid':os.getpid()}))
    folder = root / run_id
    try:
        folder.mkdir()  # a prior failed/completed run is evidence, never overwritten
        raw_dir = folder / 'responses'
        raw_dir.mkdir()
        ledger = CreditLedger(folder/'credits.sqlite', run_id, credit_cap, mode=transport.mode)
        receipts, coverage, heap, exploration = [], [], [], []
        states = Counter()
        stopped = None
        sequence = 0
        refinement_eligible = 0
        saved = {}
        intelligence = intelligence or {'rows':[]}
        for s in intelligence.get('rows',[]):
            saved.setdefault(str(s.get('ticker','')).upper(),[]).append(s)

        def fetch(request):
            key = request_key(request)
            ledger.reserve(key,1)  # every allowed request has bounded cost 1
            try:
                response = transport.fetch(request)
            except FileNotFoundError:
                if transport.mode!='SIMULATION':
                    ledger.uncertain(key,'TRANSPORT_MISSING_RESPONSE')
                    raise
                ledger.settle(key,0,{'state':'NO_SAVED_RESPONSE_NO_PROVIDER_CALL'})
                return None, None
            except Exception as exc:
                ledger.uncertain(key,type(exc).__name__)
                raise
            envelope = {k:v for k,v in response.__dict__.items() if k!='payload'}
            envelope.update(request=request,
                            raw_payload_json=json.dumps(response.payload,sort_keys=True,default=str))
            raw_path = raw_dir / (key+'.json.gz')
            content=json_bytes(envelope)
            if shutil.disk_usage(folder).free-len(content)<policy['minimum_free_gib']*1024**3:
                ledger.uncertain(key,'DISK_GUARD_BEFORE_RESPONSE_PERSISTENCE')
                raise PermissionError('DISK_FREE_GUARD_RESPONSE_NOT_PUBLISHED')
            with gzip.open(raw_path,'xb',compresslevel=policy['compression_level']) as stream:
                stream.write(content)
            digest = sha256(raw_path)
            receipts.append({'request_key':key,'path':str(raw_path),'sha256':digest,
                             'status':response.status,'observed_at':response.observed_at})
            headers = {k.lower():v for k,v in response.headers.items()}
            consumed = headers.get('x-api-ratelimit-consumed')
            if consumed is None and (response.status==204 and request['kind']=='CACHED_CHAIN' or response.status>=400):
                consumed = 0
            try:
                consumed = int(consumed) if str(consumed).isdigit() else None
                ledger.settle(key,consumed,{'response_hash':digest,'headers':headers,'http_status':response.status})
            except BillingMismatch:
                raise
            if response.status in {401,402,403,429}:
                raise PermissionError('SYSTEMIC_PROVIDER_ACCESS_OR_CREDIT_FAILURE')
            return response, digest

        assessment_path = folder/'assessments.jsonl.gz'
        failures = 0
        if progress:
            progress({'stage':'BROAD_CAPTURE_AND_ASSESSMENT','roots_total':len(directory['eligible'])})
        with gzip.open(assessment_path,'xt',encoding='utf8',compresslevel=policy['compression_level']) as stream:
            for symbol, reference in directory['eligible'].items():
                if shutil.disk_usage(folder).free<policy['minimum_free_gib']*1024**3:
                    stopped='DISK_FREE_GUARD'
                if progress and coverage and len(coverage)%policy['progress_interval_roots']==0:
                    progress({'stage':'BROAD_CAPTURE_AND_ASSESSMENT','roots_processed':len(coverage),
                        'roots_total':len(directory['eligible']),'contract_observations':sequence,
                        'elapsed_seconds':round(time.perf_counter()-started,2)})
                if stopped:
                    coverage.append({'provider_symbol':symbol,'state':'UNASSESSED_AFTER_STOP','reason':stopped})
                    continue
                try:
                    response, digest = fetch(chain_request(symbol))
                    source = 'CACHED_CHAIN'
                    if response is None or response.status==204:
                        response, digest = fetch(chain_request(symbol,metadata=True))
                        source = 'PRICE_FREE_INVENTORY'
                    if response is None:
                        coverage.append({'provider_symbol':symbol,'state':'SAVED_RESPONSE_UNAVAILABLE'})
                        continue
                    if response.status==404 or response.payload.get('s')=='no_data':
                        state='PROVIDER_MAPPING_UNRESOLVED_NO_ALIAS' if response.status==404 and reference['mapping_status']=='EXACT_REFERENCE' else 'REQUEST_SCOPED_NO_DATA'
                        coverage.append({'provider_symbol':symbol,'state':state})
                        continue
                    if response.status not in {200,203}:
                        raise ValueError('unexpected provider response')
                    if source=='PRICE_FREE_INVENTORY' and any(response.payload.get(k) for k in ('bid','ask','mid','last')):
                        raise PermissionError('PRICE_FREE_RESPONSE_RETURNED_QUOTE_COLUMNS')
                    records = decode_payload(response.payload,reference,digest,response)
                    pagination_incomplete = bool(response.payload.get('next') or response.payload.get('next_url')
                        or response.payload.get('truncated') or response.payload.get('has_more')
                        or response.payload.get('next_offset') is not None)
                    if isinstance(response.payload.get('total'),int) and response.payload['total']>len(records):
                        pagination_incomplete = True
                    seen_offsets = {0}
                    page = response
                    while pagination_incomplete and type(page.payload.get('next_offset')) is int:
                        offset = page.payload['next_offset']
                        if offset in seen_offsets or offset < 0:
                            raise ValueError('nonadvancing pagination; remainder unassessed')
                        seen_offsets.add(offset)
                        request = chain_request(symbol,metadata=source=='PRICE_FREE_INVENTORY')
                        request['params']['offset'] = offset
                        page, page_hash = fetch(request)
                        if page is None or page.status not in {200,203}:
                            break
                        records.extend(decode_payload(page.payload,reference,page_hash,page))
                        pagination_incomplete = bool(page.payload.get('next') or page.payload.get('next_url')
                            or page.payload.get('truncated') or page.payload.get('has_more')
                            or page.payload.get('next_offset') is not None)
                        total = page.payload.get('total')
                        if isinstance(total,int) and total>len(records):
                            pagination_incomplete = True
                    variants={}
                    for raw in records:
                        identity_key=raw.get('option_symbol')
                        snapshot=json.dumps(clean({k:raw.get(k) for k in ('bid','ask','provider_quote_time','iv',
                            'underlying_price','currency','multiplier','deliverable')}),sort_keys=True)
                        variants.setdefault(identity_key,set()).add(snapshot)
                    conflicts={s for s,values in variants.items() if s and len(values)>1}
                    queued_symbols=set()
                    for raw in records:
                        if raw.get('option_symbol') in conflicts:
                            raw['identity_reference_state']='CONFLICTING_CONTRACT_OBSERVATIONS_NO_BLEND'
                        evaluation_clock=(max(clock,_clock(raw['source_observed_at']) or clock).isoformat()
                                          if transport.mode=='PAID' else decision_clock)
                        row = assess_contract(raw,evaluation_clock,policy,saved)
                        if row.get('identity_reference_state')!='OBSERVED_REFERENCE_ROOT':
                            row['opportunity_state']='IDENTITY_UNASSESSED'
                            row['reasons'].append(row.get('identity_reference_state'))
                        if source=='PRICE_FREE_INVENTORY':
                            row['quote_origin']='PRICE_FREE_INVENTORY'
                            if row.get('bid') is None and row.get('ask') is None:
                                row['opportunity_state']='INVENTORY_REQUIRES_QUOTE'
                                row['reasons']=[r for r in row['reasons'] if r!='MISSING']+['PRICE_COLUMNS_NOT_REQUESTED']
                        else:
                            row['quote_origin']='SAVED_OR_PROVIDER_CHAIN'
                        stream.write(json.dumps(row,allow_nan=False,sort_keys=True)+'\n')
                        states[row['opportunity_state']]+=1
                        sequence+=1
                        if row['opportunity_state'] not in {'IDENTITY_UNASSESSED','EXPIRED'} and row.get('option_symbol') not in queued_symbols:
                            queued_symbols.add(row.get('option_symbol'))
                            refinement_eligible+=1
                            item=(queue_priority(row),sequence,row)
                            if len(heap)<policy['max_detailed_contracts']:
                                heapq.heappush(heap,item)
                            elif item[:2]>heap[0][:2]:
                                heapq.heapreplace(heap,item)
                            if source=='PRICE_FREE_INVENTORY':
                                if len(exploration)<policy['max_detailed_contracts']:
                                    heapq.heappush(exploration,item)
                                elif item[:2]>exploration[0][:2]:
                                    heapq.heapreplace(exploration,item)
                    coverage.append({'provider_symbol':symbol,'state':'PARTIAL_PAGINATION_REMAINDER' if pagination_incomplete else 'ASSESSED_RETURNED_CHAIN',
                        'contracts':len(records),'source':source,'provider_completeness':response.completeness,
                        'conflicted_contracts':sorted(conflicts),
                        'response_sha256':digest})
                    failures=0
                except (BudgetBlocked,BillingMismatch,PermissionError,DuplicateRequest) as exc:
                    stopped=str(exc)
                    coverage.append({'provider_symbol':symbol,'state':'BUDGET_OR_GUARD_DEFERRED','reason':stopped})
                except Exception as exc:
                    coverage.append({'provider_symbol':symbol,'state':'ISOLATED_SOURCE_ERROR','reason':type(exc).__name__})
                    failures+=1
                    if failures>=policy['max_consecutive_systemic_failures']:
                        stopped='REPEATED_SOURCE_FAILURES'

        discovery_seconds=time.perf_counter()-started
        refine_started=time.perf_counter()
        if progress:
            progress({'stage':'BOUNDED_EXACT_CONTRACT_REFINEMENT','discovery_seconds':round(discovery_seconds,2)})
        # Snapshot of bounded research queue, not a hidden limit on market discovery.
        exploration_slots=int(policy['max_detailed_contracts']*policy['uncached_exploration_fraction'])
        chosen=sorted(exploration,reverse=True)[:exploration_slots]
        chosen_sequences={x[1] for x in chosen}
        remaining=sorted({x[1]:x for x in heap+exploration if x[1] not in chosen_sequences}.values(),reverse=True)
        chosen.extend(remaining[:policy['max_detailed_contracts']-len(chosen)])
        candidates=[x[2] for x in chosen]
        refined=[]
        for row in candidates:
            if row['quote_state']=='OBSERVED_TWO_SIDED' and row['freshness']=='WITHIN_DISCOVERY_AGE_NOT_ENTRY_VALIDATION':
                row['refinement_state']='SAVED_DISCOVERY_QUOTE_NOT_ENTRY_APPROVAL'
                refined.append(row)
                continue
            if stopped:
                row['refinement_state']='UNASSESSED_AFTER_STOP'
                refined.append(row)
                continue
            try:
                request=quote_request(row['option_symbol'])
                response,digest=fetch(request)
                if response is not None and response.status in {200,203}:
                    ref=directory['eligible'][next(s for s,r in directory['eligible'].items() if r['underlying']==row['ticker'])]
                    quotes=decode_payload(response.payload,ref,digest,response)
                    matching=[q for q in quotes if q.get('option_symbol')==row['option_symbol']]
                    if len(matching)!=1:
                        raise ValueError('exact quote identity mismatch')
                    evaluation_clock=(max(clock,_clock(response.observed_at) or clock).isoformat()
                                      if transport.mode=='PAID' else decision_clock)
                    row=assess_contract(matching[0],evaluation_clock,policy,saved)
                    if row.get('identity_reference_state')!='OBSERVED_REFERENCE_ROOT':
                        row['opportunity_state']='IDENTITY_UNASSESSED'
                        row['reasons'].append(row.get('identity_reference_state'))
                    row['quote_origin']='EXACT_QUOTE_REFINEMENT'
                    row['refinement_state']='EXACT_QUOTE_OBSERVED_STILL_REQUIRES_LANE_B'
                else:
                    row['refinement_state']='EXACT_QUOTE_UNAVAILABLE'
            except (BudgetBlocked,BillingMismatch,PermissionError,DuplicateRequest) as exc:
                stopped=str(exc)
                row['refinement_state']='BUDGET_OR_GUARD_DEFERRED'
            except Exception as exc:
                row['refinement_state']='EXACT_QUOTE_UNCERTAIN_NO_RETRY'
                row['refinement_error']=type(exc).__name__
            refined.append(row)

        count_states=Counter(c['state'] for c in coverage)
        session=session_snapshot(clock)
        expected_session=session.last_completed_session.isoformat()
        expected_reference=(session.session_date or session.last_completed_session).isoformat()
        reference_freshness=('REFERENCE_DATE_CURRENT' if directory['metadata']['as_of'][:10]>=expected_reference
                             else 'STALE_REFERENCE_NEW_LISTINGS_UNASSESSED')
        report={'schema':VERSION,'calc_version':VERSION,'run_id':run_id,'decision_clock':decision_clock,
            'execution_mode':transport.mode,'actual_provider_calls':len(transport.calls) if transport.mode=='PAID' else 0,
            'simulated_request_count':len(transport.calls) if transport.mode=='SIMULATION' else 0,
            'authority':'ADVISORY_ONLY','execution_allowed':False,
            'directory':directory,'config_sha256':hashlib.sha256(json_bytes(policy)).hexdigest(),
            'expected_completed_xnys_session':expected_session,
            'reference_freshness':reference_freshness,
            'coverage':coverage,'coverage_counts':dict(count_states),'returned_contracts_assessed':sequence,
            'assessment_states':dict(states),'retained_research_queue':len(refined),
            'assessment_count_basis':'RETURNED_CONTRACT_OBSERVATIONS_NOT_PROVEN_UNIQUE_MARKET_POPULATION',
            'refinement_eligible_observations':refinement_eligible,
            'assessment_remainder_not_deep_quoted':max(0,refinement_eligible-len(refined)),
            'source_receipts':receipts,'assessment_file':str(assessment_path),
            'assessment_sha256':sha256(assessment_path),'credit_ledger':ledger.summary(),
            'stop_reason':stopped,'full_market_scan_claimed':False,
            'stage_timings_seconds':{'broad_capture_and_assessment':round(discovery_seconds,3),
                                    'bounded_quote_refinement':round(time.perf_counter()-refine_started,3)},
            'coverage_status':'PARTIAL_OR_UNASSESSED' if stopped or not directory['full_market_reference'] or directory['exclusions']
                 or reference_freshness!='REFERENCE_DATE_CURRENT'
                 or any(c['state']!='ASSESSED_RETURNED_CHAIN' for c in coverage)
                 or any(c.get('provider_completeness') not in {'PROVIDER_FULL_CHAIN','REFERENCE_RECONCILED'} for c in coverage)
                 else 'REFERENCE_AND_PROVIDER_CAPTURE_COMPLETE_NOT_FULL_QUOTE_OR_MODEL_COVERAGE',
            'lane_b_receiver':'AWAITING_CLAUDE','history_provider_requests':0}
        report_path=folder/'market_scan_report.json'
        with report_path.open('xb') as stream:
            stream.write(json_bytes(report))
        publication_started=time.perf_counter()
        if progress:
            progress({'stage':'PUBLISH_IMMUTABLE_HANDOFF','research_queue_rows':len(refined)})
        # Reuse the existing capture and four-family handoff owners.
        acquisition=[{'ticker':symbol,'status':'SUCCESS','reason':'RESEARCH_QUEUE_CAPTURE_ONLY'} for symbol in sorted({r['ticker'] for r in refined})]
        board=pd.DataFrame([{'ticker':a['ticker'],'decision':'RESEARCH_ONLY'} for a in acquisition])
        capture=publish_capture(folder/'capture',{'run_id':run_id,'run_kind':'SAVED_REPLAY' if transport.mode=='SIMULATION' else 'PRODUCTION',
            'scanner_manifest_at':decision_clock,'market_scan_report':str(report_path),'market_scan_report_sha256':sha256(report_path),
            'max_age_hours':policy['discovery_max_age_seconds']/3600},pd.DataFrame(refined),board,
            acquisition=acquisition,captures=[{'source_receipt':r} for r in receipts])
        handoff_clock=(max([clock]+[_clock(r['assessment_clock']) for r in refined]).isoformat()
                       if transport.mode=='PAID' else decision_clock)
        handoff=build_shortlist(capture,intelligence,decision_clock=handoff_clock)
        market_rows={r['option_symbol']:r for r in refined}
        for row in handoff['rows']:
            observed=market_rows[row['option_symbol']]
            row['option_risk'].update(observed)
            row['context']['market_opportunity_state']=observed['opportunity_state']
            row['context']['market_assessment_clock']=observed['assessment_clock']
            row['context']['market_reasons']=observed['reasons']
            row['context']['market_disclosures']=observed['disclosures']
        handoff['market_scan_report']=str(report_path)
        handoff['market_scan_report_sha256']=sha256(report_path)
        handoff['market_coverage_status']=report['coverage_status']
        handoff['acquisition_census']='RESEARCH_QUEUE_ONLY_SEE_MARKET_COVERAGE_REPORT'
        handoff['market_acquisition_counts']=report['coverage_counts']
        handoff['research_order_basis']=policy['rules']['rank_basis']
        handoff['no_pipeline_or_lane_b_code_executed']=True
        receipt=write_shortlist(folder/'handoffs',handoff)
        receipt.update(market_report=str(report_path),market_report_sha256=sha256(report_path),
                       run_status='STOPPED_WITH_REMAINDER' if stopped else
                       'PARTIAL_SOURCE_CAPTURE' if report['coverage_status']=='PARTIAL_OR_UNASSESSED' else
                       'DECLARED_SCOPE_CAPTURED_NOT_EXECUTION_VALIDATED')
        receipt['stage_timings_seconds']={**report['stage_timings_seconds'],
            'publication':round(time.perf_counter()-publication_started,3),
            'total':round(time.perf_counter()-started,3)}
        with (folder/'completion.json').open('xb') as stream:
            stream.write(json_bytes(receipt))
        return report,receipt
    finally:
        lock.unlink()
