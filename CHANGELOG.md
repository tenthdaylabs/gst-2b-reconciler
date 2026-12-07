# Changelog

## 0.2.0 - 2026-12-07

The whole monthly job in the browser, on your own computer.

- `gst2b app`: a local page (127.0.0.1 only) with a client list, New client (name, GSTIN with check character,
  register columns shown with their first rows and a dropdown per field), New month (drop the 2B and the register,
  checks of GSTIN, month, sections and rows before the run, plain messages when a file is not understood), the
  summary on screen, the review of probable matches, Write final workbook with downloads, the supplier follow-up
  notes with a Copy button, and each client's history of months, reopenable.
- Carry forward without typing: last month's "Only in books" documents come into the new month marked "carried",
  with a switch to leave them out.
- `run.bat` and `run.sh` start the app and open the browser; the first start sets up `.venv`.
- Docker image serves the app with a mounted data folder; `compose.yaml` added.
- `gst2b.yaml` now also holds the client's name and GSTIN. Files made by 0.1 still load.
- The sample generator also makes a December month in which November's late filers appear.
- The 2B Excel reader counts other sheets by their data rows (it counted header rows on empty sheets before).
- A 2B whose amounts sit only under GSTR-1 style `itms` / `itm_det` is refused with a message that says so.
- Matching and its measured results are unchanged.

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
