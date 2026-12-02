"""Explicit market scanner transport boundary; no network at import or replay.

Only cached full chains, price-free inventories, or one exact live option are
allowed. Never import the legacy scanner's automatic live-chain fallback.
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import gzip
import json
import re
from pathlib import Path

from canonical_data.option_identity import normalise_occ_symbol
from contracts.scanner_publication import clean, json_bytes, sha256

PRICE_COLUMNS = {'bid', 'ask', 'mid', 'last'}
INVENTORY_COLUMNS = 'optionSymbol,underlying,side,strike,expiration,iv,delta,gamma,theta,vega,openInterest,volume,updated'


def request_key(request):
    return hashlib.sha256(json_bytes(request)).hexdigest()


def chain_request(symbol, *, metadata=False):
    if not symbol or '/' in symbol or '?' in symbol:
        raise ValueError('invalid provider underlying mapping')
    params = {'expiration': 'all'}
    if metadata:
        params['columns'] = INVENTORY_COLUMNS
    else:
        params['mode'] = 'cached'
    return {'kind': 'INVENTORY' if metadata else 'CACHED_CHAIN', 'symbol': symbol, 'params': params}


def quote_request(symbol):
    return {'kind': 'EXACT_QUOTE', 'symbol': normalise_occ_symbol(symbol), 'params': {'mode':'live'}}


def validate_request(request):
    kind, params = request['kind'], request['params']
    if kind in {'INVENTORY', 'CACHED_CHAIN'}:
        if params.get('expiration') != 'all' or set(params)-{'expiration','mode','columns','offset','limit'}:
            raise ValueError('discovery cannot restrict strikes, side, expiry, DTE or liquidity')
        if kind == 'CACHED_CHAIN' and params.get('mode') != 'cached':
            raise ValueError('full-chain live quote request forbidden')
        if kind == 'INVENTORY':
            cols = set(params.get('columns','').split(','))
            if not cols or PRICE_COLUMNS & cols or not cols <= set(INVENTORY_COLUMNS.split(',')):
                raise ValueError('inventory must omit every quote price column')
    elif kind == 'EXACT_QUOTE':
        normalise_occ_symbol(request['symbol'])
        if params != {'mode':'live'}:
            raise ValueError('exact quote must be explicit')
    else:
        raise ValueError('unsupported scanner request kind')


@dataclass
class Response:
    status: int
    payload: dict
    headers: dict
    observed_at: str
    provenance: str = 'SAVED_PROVIDER_RESPONSE'
    completeness: str = 'UNASSESSED'


class SavedTransport:
    mode = 'SIMULATION'
    def __init__(self, responses):
        self.responses, self.calls = responses, []

    @classmethod
    def from_manifest(cls, path):
        path = Path(path)
        manifest = json.loads(path.read_text(encoding='utf8'))
        if manifest.get('schema') != 'market_options_saved_responses_v1':
            raise ValueError('explicit saved response manifest required')
        responses = {}
        for entry in manifest['responses']:
            file = (path.parent / entry['file']).resolve()
            if not file.is_relative_to(path.parent.resolve()) or not file.is_file():
                raise ValueError('saved response path/hash mismatch')
            request = entry['request']
            validate_request(request)
            key = request_key(request)
            if key in responses:
                raise ValueError('duplicate saved request identity')
            responses[key] = (file,entry['sha256'])  # lazy: never load the whole options market into memory
        return cls(responses)

    def fetch(self, request):
        validate_request(request)
        self.calls.append(request)
        response = self.responses.get(request_key(request))
        if response is None:
            raise FileNotFoundError('SAVED_RESPONSE_UNAVAILABLE; no provider fallback')
        if isinstance(response, Exception):
            raise response
        if isinstance(response,tuple):
            file,digest=response
            data=file.read_bytes()
            if hashlib.sha256(data).hexdigest()!=digest:
                raise ValueError('saved response hash mismatch')
            if file.name.endswith('.gz'):
                data=gzip.decompress(data)
            envelope=json.loads(data)
            if envelope.get('raw_payload_json'):
                envelope['payload']=json.loads(envelope['raw_payload_json'])
            response=Response(**{k:envelope[k] for k in Response.__dataclass_fields__ if k in envelope})
        return response


class MarketDataTransport:
    mode = 'PAID'
    def __init__(self, token, policy, approval, *, run_id, directory_hash, now=None):
        from contracts.scanner_shortlist import _clock
        now = now or datetime.now(timezone.utc)
        expires = _clock(approval.get('expires_at'))
        if (not policy.get('paid_execution_enabled') or approval.get('approved_by') != 'ACK'
            or approval.get('run_id') != run_id or approval.get('directory_sha256') != directory_hash
            or expires is None or expires <= now or type(approval.get('credit_cap')) is not int
            or approval['credit_cap'] <= 0 or not token):
            raise PermissionError('paid scanner execution/pilot is not approved and enabled')
        kind=approval.get('approval_kind')
        if kind=='PILOT':
            if approval['credit_cap']>policy['max_pilot_credit_cap']:
                raise PermissionError('pilot cannot exceed the separately proposed 500-credit boundary')
        elif kind=='MARKET_SWEEP':
            if (not re.fullmatch(r'[0-9a-fA-F]{64}',approval.get('billing_receipt_sha256',''))
                or approval.get('account_access_verified') is not True
                or approval.get('source_profile_verified') is not True):
                raise PermissionError('market sweep requires verified access, billing and directory profile')
        else:
            raise PermissionError('explicit PILOT or MARKET_SWEEP approval required')
        if policy.get('paid_credit_cap') != approval['credit_cap']:
            raise PermissionError('enabled policy cap must match this one-run approval')
        self.token, self.policy, self.approval = token, policy, approval
        self.calls = []

    def fetch(self, request):
        validate_request(request)
        from contracts.scanner_shortlist import _clock
        if _clock(self.approval['expires_at']) <= datetime.now(timezone.utc):
            raise PermissionError('scanner paid approval expired')
        # The caller must reserve the request in CreditLedger before calling us.
        import requests
        from urllib.parse import quote
        family = 'quotes' if request['kind'] == 'EXACT_QUOTE' else 'chain'
        url = f"https://api.marketdata.app/v1/options/{family}/{quote(request['symbol'],safe='')}/"
        self.calls.append(request)
        with requests.get(url, params=request['params'],
            headers={'Authorization': 'Bearer ' + self.token},
            timeout=self.policy['request_timeout_seconds'], stream=True) as response:
            data = bytearray()
            for chunk in response.iter_content(65536):
                data.extend(chunk)
                if len(data) > self.policy['maximum_response_bytes']:
                    raise ValueError('response size limit: coverage incomplete, no automatic retry')
            headers = {k:v for k,v in response.headers.items() if k.lower().startswith('x-api-ratelimit-')}
            payload = json.loads(data) if data else {}
            return Response(response.status_code, payload, headers,
                datetime.now(timezone.utc).isoformat(), 'MARKETDATA_PROVIDER_RESPONSE', 'PROVIDER_DECLARED_UNVERIFIED')
