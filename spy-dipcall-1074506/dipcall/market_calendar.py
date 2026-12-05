"""NYSE trading sessions. Tradier calendar first; built-in rules as fallback."""
import datetime as dt

ET_OFFSET_NOTE = 'America/New_York'


def _easter(y):
    a = y % 19; b = y // 100; c = y % 100; d = b // 4; e = b % 4; f = (b + 8) // 25; g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30; i = c // 4; k = c % 4; l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451; month = (h + l - 7 * m + 114) // 31; day = ((h + l - 7 * m + 114) % 31) + 1
    return dt.date(y, month, day)


def _nth(y, m, wd, n):
    d = dt.date(y, m, 1); c = 0
    while True:
        if d.weekday() == wd:
            c += 1
            if c == n: return d
        d += dt.timedelta(1)


def _last(y, m, wd):
    d = dt.date(y, m + 1, 1) - dt.timedelta(1) if m < 12 else dt.date(y, 12, 31)
    while d.weekday() != wd: d -= dt.timedelta(1)
    return d


def _observed(d):
    if d.weekday() == 5: return d - dt.timedelta(1)
    if d.weekday() == 6: return d + dt.timedelta(1)
    return d


def holidays(y):
    h = {_observed(dt.date(y, 1, 1)), _nth(y, 1, 0, 3), _nth(y, 2, 0, 3), _easter(y) - dt.timedelta(2), _last(y, 5, 0),
         _observed(dt.date(y, 6, 19)), _observed(dt.date(y, 7, 4)), _nth(y, 9, 0, 1), _nth(y, 11, 3, 4), _observed(dt.date(y, 12, 25))}
    # A Saturday New Year's Day is not observed on the prior Friday (filtered by the year check below).
    return {d for d in h if d.year == y}


def early_closes(y):
    e = {_nth(y, 11, 3, 4) + dt.timedelta(1)}
    for md in ((7, 3), (12, 24)):
        d = dt.date(y, *md)
        if d.weekday() < 5 and d not in holidays(y): e.add(d)
    return e


def builtin_sessions(start, end):
    out = {}
    d = start
    while d <= end:
        if d.weekday() < 5 and d not in holidays(d.year):
            out[d] = '13:00' if d in early_closes(d.year) else '16:00'
        d += dt.timedelta(1)
    return out


class Calendar:
    """sessions: dict date -> close 'HH:MM'."""
    def __init__(self, sessions, source):
        self.s = dict(sorted(sessions.items())); self.days = list(self.s); self.source = source

    @classmethod
    def load(cls, tradier, today, months_ahead=3):
        start = dt.date(today.year, today.month, 1) - dt.timedelta(days=62)
        end = today + dt.timedelta(days=31 * months_ahead)
        try:
            ses = {}
            y, m = start.year, start.month
            while (y, m) <= (end.year, end.month):
                ses.update(tradier.calendar(y, m))
                y, m = (y + 1, 1) if m == 12 else (y, m + 1)
            if len(ses) < 40: raise RuntimeError('calendar too short')
            return cls(ses, 'tradier')
        except Exception:  # noqa: BLE001
            return cls(builtin_sessions(start, end + dt.timedelta(days=31)), 'builtin')

    def is_session(self, d): return d in self.s
    def close_time(self, d): return self.s.get(d, '16:00')
    def minutes_to_close(self, d, hh=10, mm=0):
        h, m = map(int, self.close_time(d).split(':')); return (h * 60 + m) - (hh * 60 + mm)
    def prev(self, d): return max(x for x in self.days if x < d)
    def next(self, d): return min(x for x in self.days if x > d)
    def count_after_through(self, a, b): return sum(1 for x in self.days if a < x <= b)
    def nth_after(self, a, n):
        xs = [x for x in self.days if x > a]; return xs[n - 1] if len(xs) >= n else None
