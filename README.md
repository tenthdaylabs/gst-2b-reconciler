# GSTR-2B reconciler

Matches the purchase invoices in your books against GSTR-2B, the statement of what your suppliers reported, and
tells you which ones agree, which ones nearly agree, and which ones are missing on either side.

For an Indian GST-registered business, its accountant, or a CA firm doing this every month for many clients.
Today this is hours of Excel work, mostly because invoice numbers, dates and amounts rarely match exactly.

It runs on your own computer. It reads two files, writes one Excel workbook and an audit log, and sends nothing
anywhere. **A person approves every probable match.**

**What has been tested:** the readers follow the published structure of the GSTR-2B JSON and Excel downloads
(sources in [docs/FORMATS.md](docs/FORMATS.md)) and have been run on files generated from that structure and on
public sample files from another open source project. **They have not yet been run on a real 2B downloaded from the
portal.** If your file is refused, the message says what was not recognised; please open an issue.

Last verified: 2026-12-05

## Two minute quick start

You need Python 3.10 or newer.

```
pipx install git+https://github.com/<owner>/gst-2b-reconciler     # or: pip install .  inside a download of this repository
gst2b demo --review
```

`demo` makes an invented company's month (40 invented suppliers, 623 documents in 2B, 626 rows in the books, with
planted mistakes), reconciles it, writes the workbook, prints where it is, and opens the review page in your browser.

On Windows without pipx: download the repository, double-click `run.bat`. On Linux or macOS: `./run.sh`. Both make a
`.venv` folder the first time and then run the demo. With a container: `docker build -t gst2b .` then
`docker run --rm -v "$PWD:/data" gst2b run --gstr2b /data/2B.json --books /data/purchases.xlsx --out /data/out --yes`.

Your own data, first month:

```
gst2b init clients/acme --books purchase_register_nov.xlsx     # finds your columns, shows them, saves them
gst2b run --client clients/acme --gstr2b returns_112026_R2B_36XXXXX.json --books purchase_register_nov.xlsx --review
```

Next month it is one command, because the column mapping is saved in `clients/acme/gst2b.yaml`. Or put the two
files in `clients/acme/inbox/` and leave `gst2b watch clients/acme` running: it makes the workbook whenever both
files are there. It only reads the inbox.

## What you get

One Excel workbook:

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
unpaired and why, the settings, a fingerprint (SHA-256) of each input file, and every tick or reject a person made.

The review page shows each probable match side by side with the differing values marked and the differences in
words ("Date differs by 2 days (books 03-11-2026, 2B 05-11-2026)"). Tick or reject each one, then "Write final
workbook". Probable matches nobody reviewed stay in the Probable sheet. The page listens on 127.0.0.1 only.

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

## Map your own purchase register

Every accounting program exports different columns. `gst2b init <client> --books <export>` finds the header row,
joins two-row merged headings ("Invoice | No."), matches the headings against word lists, prints what it found and
writes a commented `gst2b.yaml`:

```yaml
books:
  columns:
    gstin:     GSTIN/UIN                 # supplier GSTIN (needed)
    number:    Supplier Invoice No.      # supplier's invoice number (needed)
    date:      Supplier Invoice Date     # supplier's invoice date (needed)
    taxable:   Value                     # taxable value (needed)
    igst:      Input IGST
    ...
```

Fix any line by typing the heading as it appears in your file. If a column is not found, the tool stops and prints
the headings it saw, column by column. It does not guess. Rows with no GSTIN (unregistered suppliers, imports) are
left out and listed. Negative amounts, or a document type containing "credit", mean a credit note; you can change
the words (some software records a purchase return as your own "Debit Note", which matches the supplier's credit
note; the file explains this).

## What the tool never does

- It never says input tax credit is "eligible" or can be claimed. It says "matched" or "not matched". Whether credit
  can be claimed is a decision for you or your CA. The 2B's own "ITC availability" field is copied as it is.
- It gives no tax advice.
- It never logs in to the GST portal, and never files, accepts, rejects or keeps anything on the portal or on IMS.
- It never contacts suppliers. The follow-up notes are drafts for you to copy if you choose.
- It never changes the input files. It only writes new files in the output folder.
- It sends nothing anywhere. There is no language model in this version and no network use at all.

## Privacy

Everything stays on your computer. Purchase data and GSTINs are read from your files and written to your output
folder. The review page is served on 127.0.0.1 and is not reachable from other machines unless you start it with
`--host 0.0.0.0` yourself (for example inside a container). Do not commit client files to a public repository; the
`.gitignore` already leaves out `clients/`, `gst2b-out/` and `gst2b-demo/`.

## Measured, and what still fails

`gst2b evaluate` generates the invented month again (seed 7), runs it, and compares with the known answer. On
2026-12-05 ([report](reports/2026-12-05-evaluation.md)):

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
  invoices, so they never meet the 2B debit notes. Map the column that says "debit note" (here "Remarks") as the
  document type in `gst2b.yaml` and they pair.

This is data I made, with faults I planted. Real books will have problems I did not think of, and the 176 rows for
review are high because a third of the sample has a planted fault. Treat the numbers as what it can do on known
cases, not as a promise.

Other limits:

- Version 0.1 reconciles B2B invoices, B2BA amendments, and credit and debit notes (CDNR, CDNRA). ISD, imports
  (IMPG, IMPGSEZ) and e-commerce operator sections are counted on the Summary sheet but not reconciled. Documents
  rejected on IMS are counted only.
- One GSTIN and one return period per run. Several JSON files of the same 2B are joined.
- Old `.xls` files are refused; save as `.xlsx` or CSV. Scanned PDFs are not read.
- The "Tally-like" and "Busy-like" layouts are my imitations, not real exports. Real exports may need a heading
  added to the word lists in `gst2b/books.py`, or a line in `gst2b.yaml`.
- The GSTIN second look only finds typos of one or two characters or the same PAN.
- Reverse charge documents are matched like any other; the flag is kept in the audit log.

## Commands

| Command | What it does |
|---|---|
| `gst2b demo [--review]` | Sample month, reconcile, workbook, optional review page |
| `gst2b init <client> [--books FILE]` | Client folder with a commented `gst2b.yaml`, `inbox/` and `out/` |
| `gst2b run --gstr2b FILE... --books FILE [--client DIR] [--carry FILE] [--review]` | The real job |
| `gst2b review <..._run.json>` | Open the review page for an earlier run (ticks are kept in `..._decisions.json`) |
| `gst2b watch <client> [--once]` | Run when a 2B file and a register appear in the inbox |
| `gst2b evaluate` | Measure on generated data with known answers; dated report in `reports/` |
| `gst2b generate --out DIR` | Write the sample month (2B JSON and Excel, three register layouts, ground truth) |

Development: `pip install -e .[dev]`, `python -m pytest`. The demo video clips are recorded with
`python scripts/record_demo.py --out recordings` (needs `python -m playwright install chromium` and ffmpeg).

## Open source

This project is completely open source. Use it, change it, or build on it.

To request a feature or report a file it could not read, open an issue on this repository. Requests that make sense
for this tool get added.

## Licence

MIT. See `LICENSE`. Copyright (c) 2026 Tenth Day Labs. Fonts in `gst2b/static/fonts/` are under the SIL Open Font
License (files included).
