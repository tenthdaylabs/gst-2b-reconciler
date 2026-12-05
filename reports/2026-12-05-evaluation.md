# Evaluation, 2026-12-05

Generated data: an invented company, 40 invented suppliers, one month. The right answer is known because the
generator wrote it (seed 7). Not a real company's data.

## Headline (Tally-like register, 2B JSON)

- Pairs proposed: 607, correct: 605, true pairs in the data: 611
- Precision 0.997, recall 0.990
- Put straight into Matched: 431, of which wrong: 0
- Rows left for a person (Probable + Mismatch): 176
- Time for 626 books rows against 623 2B documents (read both files, match): 0.62 s

## Every layout

| Register | 2B file | Precision | Recall | Matched wrong | For review | Seconds |
|---|---|---|---|---|---|---|
| Tally-like Excel | json | 0.997 | 0.990 | 0 | 176 | 0.62 |
| Busy-like CSV | json | 0.997 | 0.990 | 0 | 176 | 0.3 |
| plain Excel, merged headers, lakh commas | json | 0.997 | 0.980 | 0 | 176 | 0.74 |
| Tally-like Excel | xlsx | 0.997 | 0.990 | 0 | 176 | 0.66 |

## Each planted fault (Tally-like register, 2B JSON)

| Fault | What it is | Expected | Caught | Where the misses went |
|---|---|---|---|---|
| clean | same in both | Matched | 330 of 330 | - |
| format | number written with other separators or case (INV/0012 vs inv-0012) | Matched | 60 of 60 | - |
| year | financial year left out of the number in books | Probable | 25 of 25 | - |
| zeros | leading zeros left out in books | Probable | 20 of 20 | - |
| prefix | letters in front of the number left out in books | Probable | 20 of 20 | - |
| tail | only the last digits of the number typed in books | Probable | 15 of 15 | - |
| twin | two invoices, same supplier, same amount and date, numbers one apart | Matched | 20 of 20 | - |
| tail_clash | two invoices, same supplier, amount and date, books has only the last 2 digits and they are the same | Probable | 4 of 6 | wrong pair: 2 |
| date_off | date in books off by 1 to 4 days | Probable | 20 of 20 | - |
| rounding | taxable value or tax off by up to Rs 1 | Probable | 20 of 20 | - |
| tax_head | IGST in books, CGST+SGST in 2B (or the other way), same total | Mismatch | 10 of 10 | - |
| value | taxable value differs by 8 to 30 percent | Mismatch | 10 of 10 | - |
| date_far | books date is the date goods arrived, 12 to 25 days after the invoice | Mismatch | 8 of 8 | - |
| gstin_typo | one character of the supplier GSTIN typed wrong in books | Mismatch | 8 of 8 | - |
| typo_digit | two digits of the number swapped in books, amounts the same | Probable | 8 of 8 | - |
| late_filing | supplier has not filed it yet, so it is not in this 2B | Only in books | 15 of 15 | - |
| not_booked | in 2B but not yet entered in books | Only in 2B | 12 of 12 | - |
| credit_note | credit note from a supplier | Matched | 15 of 15 | - |
| debit_note | debit note from a supplier | Matched | 6 of 6 | - |
| amendment | supplier amended the invoice number (B2BA); books has the original number | Probable | 6 of 6 | - |
| hard | number typed wrong AND taxable value wrong: the same invoice, hard to see | Mismatch | 0 of 4 | not paired: 4 |

## What it gets wrong

- T0491 (tail_clash): expected Probable, got wrong pair
- T0492 (tail_clash): expected Probable, got wrong pair
- T0635 (hard): expected Mismatch, got not paired
- T0636 (hard): expected Mismatch, got not paired
- T0637 (hard): expected Mismatch, got not paired
- T0638 (hard): expected Mismatch, got not paired

Reproduce: `gst2b evaluate` (same seed, same numbers; the seconds depend on the machine).
