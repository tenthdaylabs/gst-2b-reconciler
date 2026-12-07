# GSTR-2B reconciler

The monthly GSTR-2B reconciliation, done in your browser on your own computer. It matches the purchase invoices in
your books against GSTR-2B (what your suppliers reported), shows which ones agree, which ones nearly agree, and
which ones are missing on either side, and gives you one Excel workbook for the month.

For an Indian GST-registered business, its accountant, or a CA firm that does this every month for many clients.
Today this is hours of Excel work, mostly because invoice numbers, dates and amounts rarely match exactly.

Everything stays on your computer. The app reads the files you give it, writes a workbook and an audit log in its
own data folder, and sends nothing anywhere. **A person approves every probable match.** It never files anything.

**What has been tested:** the 2B readers follow the published structure of the GSTR-2B JSON and Excel downloads and
have been run on files generated from that structure and on public sample files from other open source projects
(list in [docs/FORMATS.md](docs/FORMATS.md)). **They have not yet been run on a real 2B downloaded from the
portal.** If your file is refused, the message says what was expected and what was seen; please open an issue.

Last verified: 2026-12-07

## Demo

https://github.com/user-attachments/assets/bfd65ed5-0dd8-4949-8a71-b1aee30187bd

The full demo, 67 seconds, sample data only. Also on YouTube: https://youtube.com/shorts/0sgk5T7J9Kg

## Start it

You need Python 3.10 or newer ([python.org](https://www.python.org/downloads/); on Windows tick "Add python.exe to PATH").

**Double-click way (Windows):** download this repository (Code, Download ZIP), unzip it, double-click `run.bat`.
The first start sets itself up (a minute or two), then your browser opens the app. Linux or macOS: `./run.sh`.

**One command:**

```
pipx install git+https://github.com/tenthdaylabs/gst-2b-reconciler
gst2b app
```

**Container:** `docker compose up` in the repository folder, or
`docker run --rm -p 127.0.0.1:8765:8765 -v "$PWD/gst2b-data:/data" gst2b` after `docker build -t gst2b .`,
then open http://127.0.0.1:8765.

The app opens at http://127.0.0.1:8765. Keep its window open while you work. Your clients and months are kept in
the folder `gst2b-data` in your home folder (`gst2b app --data <folder>` to use another one, for example a shared
drive that is backed up).

New to it? Click **Try the sample month** on the first page. It runs the whole job on an invented company
(40 invented suppliers, 623 documents in 2B, 626 rows in the books, with planted mistakes) so you can see the result
before you use your own files.

## The monthly job

**Once per client: New client.** Type the client's name and GSTIN (the check character is checked as you type) and
drop one purchase register exported from their accounting software (Excel or CSV, any layout). The app shows every
field it needs, the column of your file it found for it, and the first rows of that column. If one is wrong, pick
the right column from the list; the number of rows that read correctly updates at once. Nothing is guessed
silently. Saving writes the client's settings file, `gst2b.yaml`, the same file the command line uses.

**Every month: New month.** Drop the 2B file from the portal (the .json is best; the 2B Excel works too; a big 2B
in several .json files, drop them all) and that month's purchase register. Before anything runs, the app shows:

- the GSTIN and the month written inside the 2B, and whether that GSTIN is this client's (a 2B for another GSTIN is
  refused),
- how many documents it found per section, and how many rows of the register it read,
- what it could not understand, in plain words: what it expected, what it saw, and what to try (for example "Fix
  the columns" when the export layout has changed),
- last month's documents that are still "Only in books". They are brought into this month automatically and
  marked **carried**, because suppliers often file late. A switch leaves them out.

Then **Match**. You get:

1. **The summary on screen.** Documents, tax and taxable value per bucket for your books and for 2B, totals that
   tie out, and tax in books against tax in 2B. These are the numbers the workbook has.
2. **The review.** Each probable match side by side, with the differing values marked and the difference in words
   ("Date differs by 2 days (books 27-11-2026, 2B 29-11-2026)"). Tick it or reject it. A ticked one counts as
   Matched; a rejected one goes back to the two "Only in" lists.
3. **Write final workbook**, and a download button for it, the draft, the audit log and your decisions.
4. **Supplier follow-up.** One draft note per supplier for the documents to check, with a Copy button. You send it
   yourself if you want to. The app sends nothing.

**History.** Each client's page lists the months done, what is still to review, and the workbook, audit log and
decisions of each month. Any month can be reopened and its review continued. If you run a month again, the earlier
run is kept in a folder next to it.

**Columns.** If a client's software export changes, open Columns on the client's page and drop a new export.

## What you get

One Excel workbook per month:

| Sheet | What is in it |
|---|---|
| Summary | Counts, taxable value and tax per bucket for the books side and the 2B side, totals that tie out, tax by head in books against tax in 2B |
| Matched | Same document on both sides: number, date and amounts agree (plus the probable matches a person ticked) |
| Probable | Very likely the same document, written a little differently. Each one shows the differences in words |
| Mismatch | Same document, but value, tax head (IGST against CGST + SGST), date or GSTIN differ |
| Only in books | In your books, not in this 2B (for example the supplier has not filed yet) |
| Only in 2B | In 2B, not in your books |
| Supplier follow-up | One row per supplier with the documents to check and a draft note you can copy. Nothing is sent |

And a JSON audit log: every pair the tool considered, its score and the parts of the score, every document left
unpaired and why, the settings, a fingerprint (SHA-256) of each input file, and every tick or reject.

Where it is all kept: `gst2b-data/clients/<client>/gst2b.yaml` (settings) and
`gst2b-data/clients/<client>/months/<MMYYYY>/` (copies of that month's input files, the workbooks, the audit log,
the decisions). Your original files are never changed.

## How matching works

1. **Read.** 2B from the portal's JSON (preferred) or Excel; the purchase register from Excel or CSV. Invoice
   numbers are cleaned up for comparison (separators, case, leading zeros, financial year like `/26-27`), GSTINs are
   checked against their check character, amounts like `1,23,456.00` and dates like `5-Nov-26` are read.
2. **Score.** Only documents of the same kind (invoice, credit note, debit note) from the same supplier GSTIN are
   compared. Each possible pair gets a score: half from the invoice number, the rest from the date and the amounts.
3. **Assign one to one.** Pairs are chosen with the Hungarian method, so two invoices from one supplier for the same
   amount cannot both claim the same 2B line, and the overall best set of pairs wins, not the first one found.
4. **Second look at GSTINs.** A books document whose GSTIN fails its check character or is not in 2B is compared
   with 2B documents from a GSTIN one or two characters away, or with the same PAN. A hit goes to Mismatch (GSTIN).
5. **Bucket.** Tax head swapped: Mismatch. Amount difference above your tolerance: Mismatch. Date further off than
   your tolerance: Mismatch. Number written differently, date a few days off, or a rounding difference: Probable.
   Everything equal: Matched. Amendments (B2BA) always go to Probable, with the original number shown.

The tolerances are in the client's `gst2b.yaml` and on the Summary sheet: equal within Rs 0.50, probable up to
Rs 10 and 5 days, by default. Same files and same settings give the same result every time.

Last month's leftovers: `gst2b run ... --carry last_month_final.xlsx` adds the earlier "Only in books" rows back in,
so an invoice the supplier filed late gets paired when it shows up.

## What it never does

- It never says input tax credit is "eligible" or can be claimed. It says "matched" or "not matched". Whether credit
  can be claimed is a decision for you or your CA. The 2B's own "ITC availability" field is copied as it is.
- It gives no tax advice.
- It never logs in to the GST portal, and never files, accepts, rejects or keeps anything on the portal or on IMS.
- It never contacts suppliers. The follow-up notes are drafts for you to copy if you choose.
- It never changes the input files. It only writes new files in the output folder.
- It sends nothing anywhere. There is no language model in this version and no network use at all.

## Privacy

Everything stays on your computer. The app listens on 127.0.0.1 only, answers only requests addressed to
127.0.0.1 or localhost, refuses changes that do not come from its own page, makes no outside calls and has no
telemetry. Fonts are bundled. Purchase data and GSTINs are read from your files and kept in your data folder. In
the container it listens inside the container on all addresses so the port mapping works; the `127.0.0.1:` in the
port mapping keeps it reachable from your computer only. Do not commit client data to a public repository; the
`.gitignore` leaves out `gst2b-data/`, `clients/`, `gst2b-out/` and `gst2b-demo/`.

## Measured, and what still fails

`gst2b evaluate` generates the invented month again (seed 7), runs it, and compares with the known answer. On
2026-12-05 ([report](reports/2026-12-05-evaluation.md)); run again on 2026-12-07 with version 0.2, the same
numbers (the seconds vary by machine):

| Register layout | 2B file | Precision | Recall | Wrong pairs put in Matched | Rows for a person | Seconds |
|---|---|---|---|---|---|---|
| Tally-like Excel | JSON | 0.997 | 0.990 | 0 of 431 | 176 | 0.62 |
| Busy-like CSV | JSON | 0.997 | 0.990 | 0 of 431 | 176 | 0.30 |
| Plain Excel, merged headers, lakh commas | JSON | 0.997 | 0.980 | 0 of 425 | 176 | 0.74 |
| Tally-like Excel | Excel | 0.997 | 0.990 | 0 of 431 | 176 | 0.66 |

Precision is the share of suggested pairs that are right (605 of 607); recall is the share of true pairs found (605
of 611). Seconds are for reading both files and matching, on the machine that built it.

Every planted fault was caught except these, which are shown plainly:

- **Two invoices that look the same in the books (2 of 6 documents wrong).** Same supplier, same amount, same date,
  and the books have only the last two digits, which are the same ("62" twice, for VMS/0462 and VMS/0562). The tool
  cannot tell which is which and paired them crosswise. Both pairs go to Probable with the note "Another 2B
  document from this supplier fits just as well; check the number on the paper invoice", so a person sees it.
- **Number and value both wrong (4 of 4 missed).** When the books have a different number AND a different taxable
  value, the score falls below the line. The document shows once in Only in books and once in Only in 2B, instead of
  as one Mismatch.
- **Debit notes in a register with no document type column (6 of 6 missed in the plain layout).** They are read as
  invoices, so they never meet the 2B debit notes. On the Columns screen, choose the column that says "debit note"
  (here "Remarks") for document type and they pair: the sample client in the demo video does exactly that.

This is data I made, with faults I planted. Real books will have problems I did not think of, and the 176 rows for
review are high because a third of the sample has a planted fault. Treat the numbers as what it can do on known
cases, not as a promise.

Other limits:

- The container image is built in the automated checks on every change, and the app is started in it and asked
  for its home page. A full month has not been run inside the container, and `docker compose up` has not been
  tried. Python and the double-click start have been tested.
- The app has one person at a time in mind. Two people working on the same data folder at once is not handled.
- There is no login. Anyone who can use the computer can open the page while the app runs.
- Version 0.2 reconciles B2B invoices, B2BA amendments, and credit and debit notes (CDNR, CDNRA). ISD, imports
  (IMPG, IMPGSEZ) and e-commerce operator sections are counted on the Summary sheet but not reconciled. Documents
  rejected on IMS are counted only.
- One GSTIN and one return period per run. Several JSON files of the same 2B are joined.
- Old `.xls` files are refused; save as `.xlsx` or CSV. Scanned PDFs are not read.
- The "Tally-like" and "Busy-like" layouts are my imitations, not real exports. Real exports may need a heading
  added to the word lists in `gst2b/books.py`, or a line in `gst2b.yaml`.
- The GSTIN second look only finds typos of one or two characters or the same PAN.
- Reverse charge documents are matched like any other; the flag is kept in the audit log.

## Command line (for people who script it)

The app and the command line use the same settings file and give the same results.

| Command | What it does |
|---|---|
| `gst2b app [--data DIR] [--port N]` | The app in the browser (what run.bat and run.sh start) |
| `gst2b demo [--review]` | Sample month, reconcile, workbook, optional review page, no setup |
| `gst2b init <client> [--books FILE]` | Client folder with a commented `gst2b.yaml`, `inbox/` and `out/` |
| `gst2b run --gstr2b FILE... --books FILE [--client DIR] [--carry FILE] [--review]` | One month |
| `gst2b review <..._run.json>` | Review page for an earlier command line run |
| `gst2b watch <client> [--once]` | Run whenever a 2B file and a register appear in `<client>/inbox` (read only) |
| `gst2b evaluate` | Measure on generated data with known answers; dated report in `reports/` |
| `gst2b generate --out DIR` | Write the sample months (November and December; 2B JSON and Excel, three register layouts) |

A client folder made by the app (`gst2b-data/clients/<client>`) works with `--client` as it is.

Development: `pip install -e .[dev]`, `python -m pytest`. The demo video clips are recorded with
`python scripts/record_demo.py --out recordings` (needs `python -m playwright install chromium` and ffmpeg).

## Open source

This project is completely open source. Use it, change it, or build on it.

To request a feature or report a file it could not read, open an issue on this repository. Requests that make sense
for this tool get added.

## Licence

MIT. See `LICENSE`. Copyright (c) 2026 Tenth Day Labs. Fonts in `gst2b/static/fonts/` are under the SIL Open Font
License (files included).
