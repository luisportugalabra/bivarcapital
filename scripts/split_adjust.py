"""
Shared helper: keep a stored entry_price correct across stock splits.

entry_price is captured once (at entry) and then held static while
current_price keeps getting refreshed live. If the ticker splits in
between, entry_price is still on the old share basis while current_price
is already on the new one — direct comparison produces a fake return
(e.g. SNDK's Nov 2026 8-for-1 split showed as a ~-70% loss instead of
the real ~+140% gain).

Call this once per ticker, every run, before computing return_pct. It
mutates holding['entry_price'] in place and is idempotent: it tracks
the date it last checked for splits in holding['entry_price_split_checked']
(seeded from entry_date on first run) and only folds in splits that
happened *after* that date, so re-running it never re-applies the same
split twice.
"""


def split_adjusted_entry(yf_ticker, holding):
    import pandas as pd

    entry_price = holding.get('entry_price')
    checked_from = holding.get('entry_price_split_checked') or holding.get('entry_date')
    if not entry_price or not checked_from:
        return entry_price
    today_str = str(pd.Timestamp.today().date())
    try:
        splits = yf_ticker.splits
        if len(splits):
            cutoff = pd.Timestamp(checked_from)
            idx = splits.index
            if idx.tz is not None and cutoff.tz is None:
                cutoff = cutoff.tz_localize(idx.tz)
            new_splits = splits[idx > cutoff]
            ratio = new_splits.prod() if len(new_splits) else 1.0
            if ratio and ratio != 1.0:
                entry_price = entry_price / ratio
                holding['entry_price'] = entry_price
        holding['entry_price_split_checked'] = today_str
    except Exception:
        pass
    return entry_price
