"""Durable, run-scoped scanner credit reservations, not a market-data database.

The CDS RequestLedger records observability, not credit reservations. This ledger
owns only the standalone run's cap; it never writes CDS, the IV cache or Phantom.
Reservations survive uncertain responses/restarts. No automatic retry/release.
"""
from __future__ import annotations
import json
from pathlib import Path
import sqlite3
from contextlib import contextmanager


class BudgetBlocked(RuntimeError):
    pass


class DuplicateRequest(RuntimeError):
    pass


class BillingMismatch(RuntimeError):
    pass


class CreditLedger:
    def __init__(self, path, run_id, cap, *, mode):
        if type(cap) is not int or cap < 0 or mode not in {'SIMULATION', 'PAID'}:
            raise ValueError('explicit nonnegative integer cap and execution mode required')
        self.path, self.run_id = Path(path), run_id
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as c:
            c.executescript('''
              CREATE TABLE IF NOT EXISTS runs(run_id TEXT PRIMARY KEY, cap INTEGER, mode TEXT, blocked TEXT);
              CREATE TABLE IF NOT EXISTS reservations(run_id TEXT, key TEXT, reserved INTEGER,
                consumed INTEGER, state TEXT, PRIMARY KEY(run_id,key));
              CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, run_id TEXT, key TEXT,
                event TEXT, evidence TEXT, recorded_at TEXT DEFAULT CURRENT_TIMESTAMP);
            ''')
            c.execute('INSERT OR IGNORE INTO runs VALUES(?,?,?,NULL)', (run_id, cap, mode))
            row = c.execute('SELECT cap,mode FROM runs WHERE run_id=?', (run_id,)).fetchone()
            if tuple(row) != (cap, mode):
                raise ValueError('cannot change an existing run credit cap or mode')

    @contextmanager
    def connect(self):
        c = sqlite3.connect(self.path, timeout=10)
        c.row_factory = sqlite3.Row
        try:
            with c:
                yield c
        finally:
            c.close()

    def reserve(self, key, amount):
        if type(amount) is not int or amount < 1:
            raise ValueError('positive integer worst-case reservation required')
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            run = c.execute('SELECT * FROM runs WHERE run_id=?', (self.run_id,)).fetchone()
            if run['blocked']:
                raise BudgetBlocked(run['blocked'])
            if c.execute('SELECT 1 FROM reservations WHERE run_id=? AND key=?', (self.run_id,key)).fetchone():
                raise DuplicateRequest(key)
            held = c.execute('SELECT COALESCE(SUM(COALESCE(consumed,reserved)),0) FROM reservations WHERE run_id=?',
                             (self.run_id,)).fetchone()[0]
            if held + amount > run['cap']:
                raise BudgetBlocked('CREDIT_CAP_REMAINDER')
            c.execute('INSERT INTO reservations VALUES(?,?,?,NULL,?)', (self.run_id,key,amount,'RESERVED'))
            c.execute('INSERT INTO events(run_id,key,event,evidence) VALUES(?,?,?,?)',
                      (self.run_id,key,'RESERVED',json.dumps({'maximum_credits':amount})))

    def uncertain(self, key, reason):
        with self.connect() as c:
            cur = c.execute("UPDATE reservations SET state='UNCERTAIN' WHERE run_id=? AND key=? AND consumed IS NULL",
                            (self.run_id,key))
            if cur.rowcount != 1:
                raise ValueError('unknown or already settled reservation')
            c.execute('INSERT INTO events(run_id,key,event,evidence) VALUES(?,?,?,?)',
                      (self.run_id,key,'UNCERTAIN',json.dumps({'reason':reason})))

    def settle(self, key, consumed, evidence):
        if type(consumed) is not int or consumed < 0:
            self.uncertain(key, 'BILLING_HEADER_UNAVAILABLE')
            raise BillingMismatch('credit consumption must be observed, not guessed')
        exceeded = False
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            row = c.execute('SELECT * FROM reservations WHERE run_id=? AND key=?', (self.run_id,key)).fetchone()
            if row is None or row['state'] != 'RESERVED':
                raise ValueError('reservation cannot be settled twice or after uncertainty without reconciliation')
            exceeded = consumed > row['reserved']
            c.execute('UPDATE reservations SET consumed=?,state=? WHERE run_id=? AND key=?',
                      (consumed,'BILLING_MISMATCH' if exceeded else 'SETTLED',self.run_id,key))
            c.execute('INSERT INTO events(run_id,key,event,evidence) VALUES(?,?,?,?)',
                      (self.run_id,key,'SETTLED',json.dumps({'consumed':consumed, 'receipt':evidence},sort_keys=True)))
            if exceeded:
                c.execute('UPDATE runs SET blocked=? WHERE run_id=?', ('PROVIDER_BILLING_EXCEEDED_RESERVATION',self.run_id))
        if exceeded:
            raise BillingMismatch('provider billing exceeded reservation; run stopped')

    def summary(self):
        with self.connect() as c:
            run = dict(c.execute('SELECT * FROM runs WHERE run_id=?', (self.run_id,)).fetchone())
            rows = [dict(r) for r in c.execute('SELECT * FROM reservations WHERE run_id=? ORDER BY key', (self.run_id,))]
        run.update(held_credits=sum(r['consumed'] if r['consumed'] is not None else r['reserved'] for r in rows),
                   observed_consumed_credits=sum(r['consumed'] or 0 for r in rows),
                   uncertain_requests=[r['key'] for r in rows if r['state'] in {'UNCERTAIN','RESERVED'}],
                   requests=rows, actual_provider_credits=0 if run['mode']=='SIMULATION' else None)
        return run
