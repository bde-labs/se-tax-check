# se-tax-check

Catch Schedule SE self-employment tax mistakes (a multiplied loss, a missed wage base, a line after the $400 stop) in made-up 2026 worksheets.

[![Checks](https://github.com/bde-labs/se-tax-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/se-tax-check/actions/workflows/checks.yml) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue) ![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen) ![MIT License](https://img.shields.io/badge/license-MIT-green)

## Quickstart

Run directly with `uvx` or install with `pipx` (Python 3.9+, zero dependencies):

```sh
# Run without installing
uvx --from git+https://github.com/bde-labs/se-tax-check se-tax-check path/to/worksheet.json

# Or install as a CLI command
pipx install git+https://github.com/bde-labs/se-tax-check
se-tax-check path/to/worksheet.json

# Or clone the repository and run the module on the bundled synthetic samples
git clone https://github.com/bde-labs/se-tax-check.git && cd se-tax-check
python3 -B -m se_tax_check samples/loss-5000.json
python3 -B -m se_tax_check samples/plain-100k.json
bash check
```

Output of `python3 -B -m se_tax_check samples/loss-5000.json` (exit code 1):

```text
samples/loss-5000.json stop-below-400 info: line 4c is -5000.00, under 400.00, and there is no church employee income; no self-employment tax is owed
samples/loss-5000.json line-mismatch error: line 4a is stated as -4617.50 but recomputes to -5000.00 (likely wrong step loss-multiplied: a loss on line 3 is not multiplied by 92.35 percent)
2026 Schedule SE only, each line rounded half-up to cents; not tax advice; not checked: community income, partnership guaranteed payments and limited-partner rules, ministers (Form 4361), statutory employees, fiscal-year filers, Form 1040-SS filers, Form 8959, state taxes, the income-tax effect of line 13
```

An offline checker for made-up 2026 Schedule SE (Form 1040) worksheets. It recomputes self-employment tax line by line (Part I lines 3 to 13 and Part II lines 14 to 17) and lists every stated line that disagrees, with the most likely wrong step.

**Engineering demo on made-up numbers. 2026 form values only. Not tax advice.** The IRS form and its instructions win.

## Run

    python3 -B -m se_tax_check [--json] FILE.json...
    bash check

Python 3.9 or later, standard library only. No network, no file writes.

## Input

One JSON object per file, for one made-up person. Every amount is a string with at most two decimals (`"100000"`, `"-5000"`, `"433.13"`). Unknown keys are an input error.

| Key | Meaning |
|---|---|
| `tax_year` | Required. A whole number. Only 2026 is checked. |
| `filing_status` | Required. `single`, `mfj`, `mfs`, `hoh` or `qss`. |
| `line1a`, `line2` | Net farm and net nonfarm profit or loss. May be negative. Default `"0"`. |
| `line1b` | Conservation Reserve Program payments (subtracted on line 3). Default `"0"`. |
| `line5a` | Church employee income. Default `"0"`. |
| `ss_wages` | Social security wages and tips (line 8a). Default `"0"`. |
| `line8b`, `line8c` | Unreported tips and Form 8919 wages. Default `"0"`. |
| `optional` | The optional methods (see below). |
| `stated` | What the worksheet says on lines `3`, `4a`, `4b`, `4c`, `5b`, `6`, `7`, `9`, `10`, `11`, `12`, `13`. |

`optional` elects the farm method with `farm_gross_income` and `farm_net_profit`, and the nonfarm method with `nonfarm_gross_income`, `nonfarm_net_profit`, `prior_years_with_400` (0 to 3) and `nonfarm_optional_years_used` (0 to 99). The form says to skip lines 1a and 1b when the farm method is used, and line 2 when the nonfarm method is used, so those lines must be 0.

## What it checks

- **Lines 3 to 13.** Line 4a is line 3 times 92.35 percent, but a loss is not multiplied. Line 4c under $400 stops the form, unless there is church employee income. Line 5b is 0 when it is under $100. Line 10 is 12.4 percent of the smaller of line 6 and line 9, where line 9 is $184,500 less the wages on line 8d. Line 8a of $184,500 or more skips lines 8b to 10. Line 11 is 2.9 percent of line 6, line 12 is lines 10 and 11, and line 13 is half of line 12.
- **Optional methods.** Line 15 is two thirds of gross farm income, up to $7,560. Line 17 is two thirds of gross nonfarm income, up to line 16. The farm method needs gross farm income of $11,340 or less, or net farm profit under $8,186. The nonfarm method needs net nonfarm profit under $8,186 and under 72.189 percent of gross nonfarm income, $400 of net earnings in 2 of the 3 prior years, and fewer than five earlier uses. Lines 15 and 17 together may not be less than the actual nonfarm net earnings.
- **Stated lines.** More than one cent off is an error that names the likely wrong step (`loss-multiplied`, `church-exception`, `base-ignored-wages`, `after-stop`). Exactly one cent off is a warning, and it says when half-even rounding explains it.
- **Flags.** The $434 figure in the instructions, the $108.28 church figure, and the 0.9 percent Additional Medicare Tax (Form 8959, not computed).

Exit codes: 0 when no file has an error, 1 when a file has an error, 2 for an input or usage error.

## Choices this tool makes

- Money is `Decimal`. Each line is rounded half-up to cents. A profit of $1,000 gives line 13 of 70.65 (half-even would give 70.64).
- The Additional Medicare Tax flag lowers the threshold by line 8d. Form 8959 uses Medicare wages, which can be higher.
- A file that elects an optional method it does not qualify for is still computed as elected, with an error.
- When line 8a is $184,500 or more, lines 9 and 10 are shown as 0.00 (the form leaves them blank).

## Not checked

Community income, partnership guaranteed payments and limited-partner rules, ministers (Form 4361), statutory employees, fiscal-year filers, Form 1040-SS filers, Form 8959, state taxes, and the income-tax effect of line 13.

## Contributing

Bug reports, new made-up worksheets and rule corrections that cite the IRS form or instructions are welcome.
Open an issue at https://github.com/bde-labs/se-tax-check/issues or start a thread at https://github.com/bde-labs/se-tax-check/discussions.
Run `bash check` before you send a pull request; it must exit 0.
