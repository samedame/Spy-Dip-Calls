"""State (state/state.json) and ledger (state/ledger.csv), committed back to the repo by the workflow."""
import json, os, csv
from .engine import new_state

DIR = os.environ.get('DIPCALL_STATE_DIR', 'state')
STATE = os.path.join(DIR, 'state.json')
LEDGER = os.path.join(DIR, 'ledger.csv')
COLS = ['entry', 'exit', 'symbol', 'qty', 'ask', 'bid', 'exit_bid', 'delta', 'target', 'dte', 'cost_per_contract', 'total_cost',
        'reason', 'valid_exit', 'sessions', 'pnl', 'ret', 'v0_pnl', 'equity_before', 'equity_after', 'signal_date', 'r3', 'threshold', 'ibs']


def load():
    if os.path.exists(STATE):
        return json.load(open(STATE))
    start = float(os.environ.get('START_EQUITY') or 1500)
    st = new_state(start); st['start_equity'] = start; st['runs'] = {}
    return st


def save(st):
    os.makedirs(DIR, exist_ok=True)
    tmp = STATE + '.tmp'
    json.dump(st, open(tmp, 'w'), indent=1, default=str); os.replace(tmp, STATE)


def append_trade(tr):
    os.makedirs(DIR, exist_ok=True)
    new = not os.path.exists(LEDGER)
    with open(LEDGER, 'a', newline='') as f:
        w = csv.DictWriter(f, fieldnames=COLS, extrasaction='ignore')
        if new: w.writeheader()
        w.writerow(tr)
