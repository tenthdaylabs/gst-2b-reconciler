# Changelog

## 0.1.0 - 2026-12-05

First version.

- Reads GSTR-2B as JSON (one or several files) or as the portal's Excel download: B2B, B2BA, CDNR, CDNRA. Other
  sections are counted, not reconciled. Unknown layouts are refused with what was seen.
- Reads a purchase register from Excel or CSV in any layout: header row found by rules, merged two-row headings
  joined, Indian number formats and common date formats read, mapping shown and saved per client as YAML.
- Matching: invoice number clean-up, GSTIN check character, scores within the same supplier GSTIN, one-to-one
  assignment (Hungarian method), a second look for mistyped GSTINs. Buckets: Matched, Probable, Mismatch with a
  reason, Only in books, Only in 2B.
- Workbook with Summary (totals that tie out), one sheet per bucket, and supplier follow-up drafts; JSON audit log.
- Local review page to tick or reject each probable match, then write the final workbook.
- Commands: demo, init, run, review, watch, evaluate, generate. Carry-forward of last month's "Only in books".
- Generated sample month with 21 kinds of planted faults, and an evaluation command with a dated report.
