# Anomaly detection

Every check is a plain function in `analysis/detectors.py`, and every threshold is in
`analysis/config.py`. The thresholds are illustrative defaults, not financial advice.

## Transactions

Only the last 90 days are flagged. Older transactions still form the baseline.

| Check | Flags | Severity |
|---|---|---|
| Unusual amount | Robust z-score of at least 3.5 **and** at least 2x the category median | High from 5x, otherwise medium |
| Large, little history | Fewer than 6 comparable transactions, at least 5% of the portfolio, and at least 2x the largest similar one | High |
| Possible duplicate | Same payee and amount within one day, under different ids | Medium |
| Unfamiliar country | First spending of 100 or more in a country that is neither home nor seen before | Medium |

### Why the median

An unusual amount is measured as:

```
score = (amount - median) / max(1.4826 * MAD, 5% of median)
```

MAD is the median absolute deviation. A large outlier inflates a mean and standard deviation, which
can hide it; the median and MAD barely move. The transaction being tested is left out of its own
baseline. The 5% floor handles fixed payments such as rent, whose deviation is zero.

Transactions are compared only with the same category and direction, so salaries are never compared
with expenses.

## Trends

| Check | Flags | Severity |
|---|---|---|
| Spending trend | Last complete month at least 30% above the median of the three before it | Medium |
| Cash flow | Average spending above average income over up to three complete months | Medium |

Only complete calendar months count. A 30-day window can contain two rent payments, or none.
Transfers and investments are not treated as income or spending.

## Portfolio risk

| Check | Flags | Severity |
|---|---|---|
| Allocation | Equities plus alternatives outside the band for the risk profile | High from 15 points outside, otherwise medium |
| Concentration | One security above 25%; broad funds and cash are exempt | High from 40%, otherwise medium |
| Liquidity | Cash below three months of spending | High below one month, otherwise medium |
| Client contact | No contact for more than 180 days | Low |

Bands: conservative 15-40%, moderate 40-65%, aggressive 65-95%.

## When there is not enough data

A check that cannot reach a conclusion is listed under `skipped_checks` with the reason. This keeps
"nothing wrong" separate from "could not tell".

## Known limits

- Fewer than six comparable transactions means only large amounts are noticed.
- Categories are trusted as given; a miscategorised transaction may be flagged or missed.
- A seasonal cost, such as annual insurance, can look like a trend.
- Skipped transaction rows can make spending totals slightly low. They are listed in `data_issues`.
- Thresholds have been tried only on the mock data. Real use needs tuning on labelled history.
