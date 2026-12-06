"""State (state/state.json) and ledger (state/ledger.csv), committed back to the repo by the workflow."""
import json, os, csv
from .engine import new_state

DIR = os.environ.get('DIPCALL_STATE_DIR', 'state')
STATE = os.path.join(DIR, 'state.json')
LEDGER = os.path.join(DIR, 'ledger.csv')
SHADOW = os.path.join(DIR, 'shadow.json')
SHADOW_LOG = os.path.join(DIR, 'shadow_log.csv')
FILLS = os.path.join(DIR, 'fills_intended.csv')
FILL_COLS = ['date', 'time_et', 'side', 'reason', 'symbol', 'qty', 'bid', 'ask', 'mid', 'suggested_limit', 'step_limit', 'fallback_price', 'model_price']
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


def _append(path, cols, row):
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    new = not os.path.exists(path)
    with open(path, 'a', newline='') as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction='ignore')
        if new: w.writeheader()
        w.writerow(row)


def append_fill(row):
    _append(FILLS, FILL_COLS, row)


def load_shadow(start_equity):
    from .shadow import new_books, VARIANTS
    sh = json.load(open(SHADOW)) if os.path.exists(SHADOW) else dict(books=new_books(start_equity), iv21={}, started=None)
    for k, b in new_books(start_equity).items():   # a variant added later starts fresh, with its own start date
        if k not in sh['books']:
            b['started'] = None; sh['books'][k] = b
        else:
            sh['books'][k].setdefault('started', sh.get('started'))
    return sh


def save_shadow(sh):
    os.makedirs(DIR, exist_ok=True)
    tmp = SHADOW + '.tmp'
    json.dump(sh, open(tmp, 'w'), indent=1, default=str); os.replace(tmp, SHADOW)


def append_shadow_log(rows):
    for r in rows:
        _append(SHADOW_LOG, ['date', 'variant', 'event', 'detail', 'equity'], r)
