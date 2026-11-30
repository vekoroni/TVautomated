"""Publish already observed call/put quotes after Options. Never fetch or select."""
from datetime import date,datetime,timezone
from pathlib import Path
from uuid import uuid4
import csv,json,re


def publish_evening_quote_inventory(run_root, *, session):
    """Explicit delivery result; no alteration of genuine Options output.

    Inventory gaps are scoped evidence limitations, not NO_DATA. Every attempt
    has a create-only status receipt. Existing quote exports are never replaced.
    """
    from scripts.publish_saved_contract_comparison import publish_saved_inventory,sha
    from contracts.contract_comparison_inventory import SCHEMA
    root=Path(run_root).resolve();rid=root.name
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',rid):raise ValueError('INVALID_RUN_ID')
    session=date.fromisoformat(str(session)).isoformat()
    options=root/'options';source=options/f'contracts_tested_{rid}.jsonl'
    population=options/f'options_intelligence_{rid}.csv'
    output=root/'intelligence_lab'/f'contract_comparison_inventory_{rid}.jsonl.gz'
    receipt=Path(str(output)+'.receipt.json')
    try:
        before=sha(population);tickers=[];seen=set();limit=csv.field_size_limit()
        try:
            csv.field_size_limit(max(limit,64*1024*1024))
            with population.open(encoding='utf-8-sig',newline='') as stream:
                for row in csv.DictReader(stream):
                    ticker=str(row.get('ticker') or '').strip().upper()
                    if not ticker or ticker in seen:raise ValueError('BLANK_OR_DUPLICATE_OPTIONS_TICKER')
                    seen.add(ticker);tickers.append(ticker)
        finally:csv.field_size_limit(limit)
        if not tickers:raise ValueError('EMPTY_OPTIONS_POPULATION')
        def validate_context():
            if sha(population)!=before:raise ValueError('OPTIONS_POPULATION_CHANGED_DURING_INVENTORY_PUBLICATION')
        if output.exists() or receipt.exists():
            if not (output.is_file() and receipt.is_file()):raise ValueError('INVENTORY_PUBLICATION_INCOMPLETE_REQUIRES_RECONCILIATION')
            saved=json.loads(receipt.read_text(encoding='utf-8'))
            if (saved.get('schema')!=SCHEMA or saved.get('run_id')!=rid or saved.get('session')!=session
                or saved.get('expected_tickers')!=sorted(tickers)
                or saved.get('state') not in {'COMPLETE','COMPLETE_WITH_EXCLUSIONS'}
                or saved.get('source_sha256')!=sha(source) or saved.get('output_sha256')!=sha(output)):
                raise ValueError('INVENTORY_RESUME_RECEIPT_OR_SOURCE_MISMATCH')
            result={**saved,'reused':True}
        else:
            result={**publish_saved_inventory(source,output,run_id=rid,session=session,expected_tickers=tickers,validate_context=validate_context),'reused':False}
        if sha(population)!=before:raise ValueError('OPTIONS_POPULATION_CHANGED_DURING_INVENTORY_PUBLICATION')
        result.update(options_population_sha256=before,options_population_rows=len(tickers))
    except Exception as error:
        result={'schema':SCHEMA,'state':'FAILED','run_id':rid,'session':session,
            'error_type':type(error).__name__,'reason':str(error),
            'inventory_available':False,'provider_calls':0,'database_writes':0,
            'limitation':'Alternative contracts were not verified by this publication; do not infer no liquid alternative exists.'}
    result['recorded_at_utc']=datetime.now(timezone.utc).isoformat()
    options.mkdir(parents=True,exist_ok=True)
    status=options/f'quote_inventory_publication_{rid}_{uuid4().hex}.json'
    with status.open('x',encoding='utf-8') as stream:json.dump(result,stream,indent=2)
    return {**result,'publication_status_receipt':str(status)}
