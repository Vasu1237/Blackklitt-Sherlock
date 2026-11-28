# Calibration packs

**All companies, people, customers, auditors and figures in these packs are fictional.** The data is synthetic and was generated for this case. Any resemblance to a real entity is coincidental.

## What this is

45 fictional companies in three peer groups of fifteen: **Realty**, **Auto** and **Capital Goods**. For each company you receive one PDF containing its five annual report extracts, FY2022 to FY2026, one after another, in the same form as real filings.

Some companies have accounting issues, some have benign events that can look like issues, and some are clean. You are not told which, or how many.

Run the same system you use on the real companies. For each pack, report in `calibration_output_template.csv` whether you would flag it, which type of issue it is, what is wrong and where you saw it.

## What is in each pack

| File | Contents |
|---|---|
| `annual_reports_FY2022_to_FY2026.pdf` | Five annual report extracts, in order: corporate information, board's report (directors and their other directorships), auditor's report summary, balance sheet, profit and loss, cash flow (each with prior-year comparatives), accounting policies and selected notes |
| `external/registrations_monthly.csv` | Auto makers only: monthly new-vehicle registrations from a public-portal-style source. Coverage is incomplete and some months are missing |

`manifest.csv` lists every pack with its sector.

## Things to know

- Each report shows the previous year as a comparative. Comparatives can differ from what the previous year's report showed.
- The same entity can be written differently in different parts of a report.
- Each sector contains different kinds of business. Work out sensible peer groups before you compare.
- Figures are in INR crore.

## How it is assessed

- Correctly flagging a company with an issue, and correctly leaving a benign or clean company alone, both count in your favour. Flagging a benign company counts against you.
- A flag only counts with a correct description of what is wrong and where you saw it (file and page).
- The type you give (peer_deviation or practice_change) is also checked.
- The answers will be shared after submissions close.

## Notes

- A method that only works on these packs will not do well on the real companies, which are the main part of the case.
- Do not try to reverse-engineer how the packs were made. That earns nothing on the real companies.
