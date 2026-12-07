# File formats this tool reads

Written 2026-12-05, files tried section added 2026-12-07. This page lists every field the tool relies on, where I learned it, and what I could not confirm.

**Status: the readers have been run on files generated from the published structure and on public sample files from
other projects. They have NOT yet been run on a real GSTR-2B downloaded from the GST portal.** If you try one and the
tool refuses it, the message says which part it did not recognise. Please open an issue with that message (and,
if you can, the file with the numbers and names masked).

## Sources

| # | Source | What it gave | Opened |
|---|---|---|---|
| S1 | GST portal user manual, "Viewing Form GSTR-2B", https://tutorial.gst.gov.in/userguide/returns/Manual_gstr2b.htm | That 2B can be downloaded as Excel and as JSON ("GENERATE JSON FILE TO DOWNLOAD" makes the JSON for the offline matching tool); above 1000 documents the download page must be used | 2026-12-05 |
| S2 | Vayana GSP API docs, GSTR-2B response sample, https://docs.enriched-api.vayana.com/routes/basic/gstn/apis/returns/Gstr-Download-Lite-Api/gstr-2b/ | The JSON structure: `data.data.{gstin, rtnprd, version, gendt, itcsumm, cpsumm, docdata}`, the sections in `docdata`, and every key per document, with sample values (dates DD-MM-YYYY, `rtnprd` MMYYYY) | 2026-12-05 |
| S3 | resilient-tech/india-compliance (GPL-3.0, ERPNext app with a 2B reconciliation tool), commit 70a379c of 2026-12-04, files `gst_returns/fields/gstr2.py`, `gst_india/utils/gstr_2/sections/b2b.py`, `gst_india/utils/gstr_2/__init__.py`, `purchase_reconciliation_tool.py`, `data/test_gstr_2b_v4_0.json` | Field names as that project reads them (class `RawField2b`); that a file the user uploads is read as `{"data": {...}}` with the period at `data.rtnprd`; that invoice-level `txval`, `igst`, `cgst`, `sgst`, `cess` exist next to `items`; `docRejdata` for documents rejected on IMS; code meanings (`itcavl` Y/N/T, `rsn` P/C, note `typ` C/D); that big returns come in several files whose `docdata` lists are joined | 2026-12-05 |
| S4 | Same project, `data/gstr2b_excel_template_v1.1.xlsx` and `data/test_gstr2b_export_golden.xlsx` | The Excel layout: sheet names, the two-row merged headers and their exact wording, and how values look (dates DD/MM/YYYY as text, "Regular", "Yes"/"No", "Nov'19") | 2026-12-05 |
| S5 | ICAI AI use-case gallery, https://ai.icai.org/usecases_details.php?id=183 (via the research file) | That the portal's 2B Excel has nested headers and merged cells that break VLOOKUP | 2026-12-05 |

No code from S3 or S4 is in this repository (it is GPL-3.0; this one is MIT). I read them to learn the layout and
used their public sample files once, outside the repository, to check that my readers accept them: the JSON sample
(`test_gstr_2b_v4_0.json`) gave 4 documents in b2b, b2ba, cdnr and cdnra and counted the other sections; the
Excel golden file gave the same 4 documents.

## Files tried (none of them is a real portal download)

Every file below was downloaded to my machine as test input only. None of them is in this repository.

From resilient-tech/india-compliance at commit 70a379c (GPL-3.0), downloaded 2026-12-05, run again 2026-12-07:

| File | Result |
|---|---|
| `india_compliance/gst_india/data/test_gstr_2b_v4_0.json` (that project's test copy of a 2B JSON) | Read: GSTIN 01AABCE2207R1Z5, period 032020, 4 documents (B2B 1, B2BA 1, CDNR 1, CDNRA 1); counted and not matched: ISD 6, ISDA 1, IMPG 1, IMPGSEZ 1, ECOM 2, ECOMA 2, ITCREV 1; 13 documents rejected on IMS |
| `india_compliance/gst_india/data/test_gstr2b_export_golden.xlsx` (that project's Excel export of the same data in the portal's 2B Excel layout) | Read: same GSTIN and period, the same 4 documents with the same amounts; counted: ECO 2, ECOA 2, ISD 6, ISDA 1, IMPG 1, IMPGSEZ 1; 10 rejected rows (the JSON count of 13 counts differently, by supplier block) |
| `india_compliance/gst_india/data/gstr2b_excel_template_v1.1.xlsx` (the empty 2B Excel template) | Read: 0 documents, no GSTIN and no period. The app refuses to run a month on it because it cannot tell the GSTIN and month. On 2026-12-05 the counts of other sheets were wrongly above zero on this empty file (the reader counted header rows); fixed 2026-12-07 |

Sample 2B JSON files from other public projects on GitHub, found by a code search for files with `rtnprd` and
`docdata`, downloaded 2026-12-07. These are their authors' own made-up samples, so they test how other people read
the published structure, not the portal itself. The repositories showed no licence; I used them only as input.

| Repository and file (commit) | Result |
|---|---|
| vkWeb/gstr-reconciliation `samples/2b.json` (0d89edd) | Read: 4 B2B documents, period 012022 |
| aiinicai/AICA-Level-2-Projects `.../sample-uploads/gstr2b-sample.json` (dde480c) | Read: 4 B2B documents, period 102026 |
| merainvoices/oss `examples/data/gstr2b-oct-2026.json` (2449939) | Read: 4 B2B documents, period 102026 |
| jnanottamgy/j-tax `samples/gstr2b-sample.json` (9cbd7f3) | Read: 4 B2B and 1 CDNR, period 062026 |
| selvakumarperumal/GST_Input_Tax_Credit_Recovery_Agent `examples/gstr2b_2026-11.json` (8a2ef67) | Read: 2 B2B and 1 B2BA, period 112026 |
| dhairya-pandya/gst-2b-recon-agent `apps/web/public/samples/gstr2b_small.json` (1095c80) | Read: 3 B2B documents, period 112026 |
| KedarJ10-design/itc-lock `fixtures/gstr2b_month1.json` (305f610) | Read: 3 B2B documents, period 112026 |
| Ayush24katiyar/gst-agent `sample-data/gstr2b_nov2025.json` (8cb07a3) | Refused, on purpose: its invoices carry amounts only under `itms` / `itm_det`, the GSTR-1 and 2A layout, with no `txval` or `items`. The message names the keys it saw and says this |

## GSTR-2B JSON (preferred input)

Top level: either `{"data": {...}}` (S2 shows a further `status`/`data`/`chksum` wrapper for the API response; S3
reads uploaded files as `{"data": {...}}`) or the inner object directly. The reader accepts both and stops if it
cannot find `docdata`, listing the keys it saw. A GSTR-2A file (top-level `fp` and `b2b`) is recognised and refused
with that reason.

| Field | Where | Used for | Source |
|---|---|---|---|
| `gstin` | top | your GSTIN, shown in the summary; two files with different GSTINs are refused | S2, S3 |
| `rtnprd` | top | return period MMYYYY; two files with different periods are refused | S2, S3 |
| `gendt` | top | generation date, shown only | S2 |
| `docdata` | top | the documents, by section | S2, S3 |
| `docRejdata` | top | documents rejected on IMS: counted and mentioned, not reconciled | S3 |
| `docdata.b2b[]` | section | invoices from registered suppliers | S2, S3 |
| `docdata.b2ba[]` | section | amended invoices; `oinum`, `oidt` are the original number and date | S2, S3 |
| `docdata.cdnr[]` | section | credit and debit notes; list key `nt` instead of `inv` | S2, S3 |
| `docdata.cdnra[]` | section | amended notes; `ontnum`, `ontdt`, `onttyp` are the originals | S2, S3 |
| `ctin` | supplier | supplier GSTIN (required) | S2, S3 |
| `trdnm` | supplier | supplier name | S2, S3 |
| `supprd`, `supfildt` | supplier | supplier's GSTR-1/IFF period and filing date, shown only | S2, S3 |
| `inv[]` / `nt[]` | supplier | the documents | S2, S3 |
| `inum` / `ntnum` | document | number (required) | S2, S3 |
| `dt` | document | date, DD-MM-YYYY (required) | S2 |
| `typ` | document | invoice: R and others (not used); note: C credit, D debit (required for notes) | S2, S3 |
| `txval`, `igst`, `cgst`, `sgst`, `cess` | document | amounts; if `txval` is missing the `items[]` are added up; if both are missing the reader stops | S3 (document level), S2 (items) |
| `val` | document | invoice value, shown only | S2 |
| `itcavl`, `rsn` | document | copied into the workbook as "ITC availability as shown in 2B"; the tool does not judge it | S2, S3 |
| `rev` | document | reverse charge flag, kept in the audit log | S2 |

Sections read but **not reconciled in 0.1**: `isd`, `isda`, `impg`, `impgsez`, `ecom`, `ecoma` (and `itcrev`). Their
document counts are shown in the summary so nothing disappears silently.

## GSTR-2B Excel

Sheets used: `Read me` (GSTIN at the "GSTIN" row, period from "Financial Year" and "Tax Period"), `B2B`, `B2BA`,
`B2B-CDNR`, `B2B-CDNRA`. The header block is found by its first cell ("GSTIN of supplier", or "Original Details" on
the amendment sheets), merged cells are filled, and the two rows are joined, e.g. "Invoice Details | Invoice number".

| Column (joined header) | Sheet | Used for |
|---|---|---|
| GSTIN of supplier | all four | supplier GSTIN |
| Trade/Legal name | all four | supplier name |
| Invoice Details \| Invoice number / Invoice type / Invoice Date / Invoice Value(₹) | B2B, B2BA (revised part) | number, date, value |
| Credit note/Debit note details \| Note number / Note type / Note date / Note Value (₹) | B2B-CDNR, B2B-CDNRA | number, credit or debit, date, value |
| Taxable Value (₹) | all four | taxable value |
| Tax Amount \| Integrated Tax(₹) / Central Tax(₹) / State/UT Tax(₹) / Cess(₹) | all four | tax heads |
| Original Details \| Invoice number / Invoice Date (or Note ...) | B2BA, B2B-CDNRA | original number and date |
| GSTR-1/IFF/GSTR-5 Period, Filing Date, ITC Availability, Reason, Supply Attract Reverse Charge | where present | shown or kept, not judged |

If a needed column is missing the reader stops and prints the header it saw, column by column. Other document
sheets (ECO, ISD, IMPG, IMPGSEZ and their amendments) are counted from their row numbers (approximate) and not
reconciled. Sheets named "...(Rejected)" are counted as IMS rejected documents.

## Purchase register (your books)

There is no standard. The tool looks for a header row (the row with most cells that look like column names, in the
first 30 rows), joins a merged group row above it, and matches headings against word lists in `gst2b/books.py`
(for example "Supplier Invoice No.", "Party Bill No", "Bill No", "Invoice | No."). Needed: supplier GSTIN, invoice
number, invoice date, taxable value, and at least one of IGST, CGST, SGST. Optional: cess, invoice value, document
type, supplier name. The mapping found is printed, and saved per client in `gst2b.yaml`, where it can be corrected.

Amounts may be numbers or text with Indian grouping (1,23,456.00), Rs/₹, brackets or a minus for negatives, and
Cr/Dr suffixes. Dates may be real Excel dates, Excel day numbers, or text (05-11-2026, 05/11/2026, 5-Nov-26,
2026-11-05). Day-first is assumed unless the mapping says `month-first`. Rows with no GSTIN are left out and listed
(unregistered suppliers and imports are not in 2B). Rows starting with "Total" or "Grand Total" are skipped.

The three register layouts used in the tests are invented imitations ("Tally-like", "Busy-like", plain Excel). I have
not seen a real Tally or Busy export while building this; the word lists are a guess at common headings and will
need additions. `.xls` (old Excel) is refused with advice to save as `.xlsx` or CSV.

## What I could not confirm

- Whether the JSON file downloaded from the portal page carries extra keys or a different wrapper than the API
  sample (S2) and the uploaded-file handling in S3. The reader accepts the two shapes seen and refuses others.
- Whether the portal's Excel download today matches template v1.1 (S4) word for word. Headings are matched after
  lower-casing and removing ₹ and punctuation, so small wording changes pass; a renamed column stops the reader.
- Whether Excel dates in the real download are text or real dates. Both are read.
- How the portal splits a very large 2B into several files. The tool joins several JSON files of one GSTIN and
  period when they are all passed to `--gstr2b`.
- The meaning of every `rsn` code beyond P and C (S3).
- Whether newer 2B versions add fields such as an IMS status per document. Unknown keys are ignored.
