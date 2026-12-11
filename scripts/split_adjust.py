"""
Shared helper: keep a stored entry_price correct across stock splits.

entry_price is captured once (at entry) and then held static while
current_price keeps getting refreshed live. If the ticker splits in
between, entry_price is still on the old share basis while current_price
is already on the new one — direct comparison produces a fake return
(e.g. SNDK's Nov 2026 8-for-1 split showed as a ~-70% loss instead of
the real ~+140% gain). Call this once per ticker before computing
return_pct so entry_price is rebased onto the current share count.
"""


def split_adjusted_entry(yf_ticker, entry_date, entry_price):
    import pandas as pd

    if not entry_price or not entry_date:
        return entry_price
    try:
        splits = yf_ticker.splits
        if len(splits) == 0:
            return entry_price
        cutoff = pd.Timestamp(entry_date)
        idx = splits.index
        if idx.tz is not None and cutoff.tz is None:
            cutoff = cutoff.tz_localize(idx.tz)
        ratio = splits[idx > cutoff].prod()
        return entry_price / ratio if ratio else entry_price
    except Exception:
        return entry_price
