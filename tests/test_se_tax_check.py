import io
import json
import os
import unittest
from decimal import Decimal as D
from typing import Any, Dict, List, Optional

from se_tax_check.checks import Report, check_person
from se_tax_check.cli import FOOTER, USAGE, main, read_file
from se_tax_check.person import MAX_BYTES, InputError, load_person
from se_tax_check.rules import Inputs, compute

SAMPLES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "samples")
NONFARM = {"nonfarm_gross_income": "1200", "nonfarm_net_profit": "100", "prior_years_with_400": 2, "nonfarm_optional_years_used": 0}


def person(**fields: Any) -> Dict[str, Any]:
    out: Dict[str, Any] = {"tax_year": 2026, "filing_status": "single"}
    out.update(fields)
    return out


def data(raw: Dict[str, Any]) -> bytes:
    return json.dumps(raw).encode("utf-8")


def run(raw: Dict[str, Any]) -> Report:
    return check_person(load_person(data(raw)))


def ids(report: Report) -> List[str]:
    return [f.check_id for f in report.findings]


def messages(report: Report, check_id: str) -> List[str]:
    return [f.message for f in report.findings if f.check_id == check_id]


def lines(**inputs: Optional[str]) -> Dict[str, str]:
    args = {k: (D(v).quantize(D("0.01")) if v is not None else None) for k, v in inputs.items()}
    return {k: str(v) for k, v in compute(Inputs(**args)).values.items()}  # type: ignore[arg-type]


class Raises:
    def __enter__(self) -> "Raises":
        self.message = ""
        return self

    def __exit__(self, kind: Any, value: Any, tb: Any) -> bool:
        if kind is None:
            raise AssertionError("no InputError")
        if kind is InputError:
            self.message = value.message
            return True
        return False


def input_error(raw: bytes) -> str:
    with Raises() as box:
        load_person(raw)
    return box.message


def cli(argv: List[str], files: Dict[str, bytes]) -> Any:
    out, err = io.StringIO(), io.StringIO()

    def reader(name: str) -> bytes:
        if name not in files:
            raise OSError(name)
        return files[name]

    code = main(argv, out, err, reader)
    return code, out.getvalue(), err.getvalue()


class Lines(unittest.TestCase):
    def test_plain_100000(self) -> None:
        v = lines(line2="100000")
        self.assertEqual([v[k] for k in ("3", "4a", "4c", "6", "9", "10", "11", "12", "13")],
                         ["100000.00", "92350.00", "92350.00", "92350.00", "184500.00", "11451.40", "2678.15", "14129.55", "7064.78"])

    def test_plain_250000_capped(self) -> None:
        v = lines(line2="250000")
        self.assertEqual([v[k] for k in ("4a", "9", "10", "11", "12", "13")],
                         ["230875.00", "184500.00", "22878.00", "6695.38", "29573.38", "14786.69"])

    def test_farm_and_nonfarm_profit(self) -> None:
        v = lines(line1a="30000", line2="20000")
        self.assertEqual([v[k] for k in ("3", "4a", "10", "11", "12", "13")],
                         ["50000.00", "46175.00", "5725.70", "1339.08", "7064.78", "3532.39"])

    def test_line1b_is_subtracted(self) -> None:
        v = lines(line1a="5000", line1b="1000", line2="1000")
        self.assertEqual((v["3"], v["4a"]), ("5000.00", "4617.50"))

    def test_wages_150000(self) -> None:
        v = lines(line2="100000", line8a="150000")
        self.assertEqual([v[k] for k in ("8d", "9", "10", "11", "12", "13")],
                         ["150000.00", "34500.00", "4278.00", "2678.15", "6956.15", "3478.08"])

    def test_wages_at_base_skip(self) -> None:
        result = compute(Inputs(line2=D("100000"), line8a=D("184500")))
        v = result.values
        self.assertTrue(result.skipped_8b_to_10)
        self.assertEqual([str(v[k]) for k in ("9", "10", "11", "12", "13")], ["0.00", "0.00", "2678.15", "2678.15", "1339.08"])

    def test_wages_one_cent_below_base(self) -> None:
        result = compute(Inputs(line2=D("100000"), line8a=D("184499.99")))
        self.assertFalse(result.skipped_8b_to_10)
        self.assertEqual((str(result.values["9"]), str(result.values["10"])), ("0.01", "0.00"))

    def test_floor_433_stops(self) -> None:
        for profit, line4a in (("433.00", "399.88"), ("433.12", "399.99")):
            result = compute(Inputs(line2=D(profit)))
            self.assertTrue(result.stopped)
            self.assertEqual(str(result.values["4a"]), line4a)
            self.assertEqual(str(result.values["12"]), "0.00")

    def test_floor_433_13_and_433_14(self) -> None:
        for profit in ("433.13", "433.14"):
            v = lines(line2=profit)
            self.assertEqual([v[k] for k in ("4a", "4c", "10", "11", "12", "13")],
                             ["400.00", "400.00", "49.60", "11.60", "61.20", "30.60"])

    def test_loss_not_multiplied(self) -> None:
        result = compute(Inputs(line2=D("-5000")))
        self.assertTrue(result.stopped)
        self.assertEqual((str(result.values["3"]), str(result.values["4a"])), ("-5000.00", "-5000.00"))

    def test_church_108_27(self) -> None:
        result = compute(Inputs(line5a=D("108.27")))
        self.assertFalse(result.stopped)
        self.assertEqual((str(result.values["5b"]), str(result.values["12"])), ("0.00", "0.00"))

    def test_church_108_28(self) -> None:
        v = lines(line5a="108.28")
        self.assertEqual([v[k] for k in ("4c", "5b", "6", "10", "11", "12", "13")],
                         ["0.00", "100.00", "100.00", "12.40", "2.90", "15.30", "7.65"])

    def test_church_108_29(self) -> None:
        self.assertEqual(lines(line5a="108.29")["5b"], "100.01")

    def test_church_with_small_profit(self) -> None:
        v = lines(line2="300", line5a="108.28")
        self.assertEqual([v[k] for k in ("4a", "4c", "6", "12")], ["277.05", "0.00", "100.00", "15.30"])

    def test_church_exception_hint(self) -> None:
        report = run(person(line2="300", line5a="108.28", stated={"4c": "277.05"}))
        self.assertEqual(messages(report, "line-mismatch"),
                         ["line 4c is stated as 277.05 but recomputes to 0.00 (likely wrong step church-exception: line 4c under 400.00 is entered as 0 when there is church employee income)"])

    def test_rounding_half_up_line_13(self) -> None:
        result = compute(Inputs(line2=D("1000")))
        self.assertEqual((str(result.values["12"]), str(result.values["13"])), ("141.29", "70.65"))
        self.assertEqual(str(result.exact["13"]), "70.645")

    def test_nonfarm_optional_lines(self) -> None:
        v = lines(nonfarm_gross="1200")
        self.assertEqual([v[k] for k in ("15", "16", "17", "4b", "4c", "10", "11", "12", "13")],
                         ["0.00", "7560.00", "800.00", "800.00", "800.00", "99.20", "23.20", "122.40", "61.20"])

    def test_farm_optional_lines(self) -> None:
        v = lines(farm_gross="10000")
        self.assertEqual([v[k] for k in ("15", "16", "4b", "4c", "10", "11", "12", "13")],
                         ["6666.67", "893.33", "6666.67", "6666.67", "826.67", "193.33", "1020.00", "510.00"])

    def test_optional_lines_skip_actual_profit(self) -> None:
        v = lines(line1a="3000", line1b="10", line2="500", farm_gross="10000", nonfarm_gross="300")
        self.assertEqual([v[k] for k in ("3", "4a", "15", "17", "4b", "4c")],
                         ["0.00", "0.00", "6666.67", "200.00", "6866.67", "6866.67"])


class Checks(unittest.TestCase):
    def test_se_tax_info_clean(self) -> None:
        report = run(person(line2="100000"))
        self.assertEqual(ids(report), ["se-tax"])
        self.assertEqual(messages(report, "se-tax"),
                         ["line 4c 92350.00, line 6 92350.00, line 10 11451.40, line 11 2678.15, line 12 14129.55, line 13 7064.78"])
        self.assertFalse(report.has_error)

    def test_stop_info(self) -> None:
        report = run(person(line2="433.00"))
        self.assertEqual(ids(report), ["stop-below-400"])
        self.assertEqual(messages(report, "stop-below-400"),
                         ["line 4c is 399.88, under 400.00, and there is no church employee income; no self-employment tax is owed"])

    def test_instruction_434(self) -> None:
        self.assertEqual(ids(run(person(line2="433.13"))), ["instruction-434", "se-tax"])
        self.assertEqual(ids(run(person(line1a="400", line2="33.99"))), ["instruction-434", "se-tax"])
        self.assertEqual(ids(run(person(line2="433.12"))), ["stop-below-400"])
        self.assertEqual(ids(run(person(line2="434.00"))), ["se-tax"])
        self.assertEqual(messages(run(person(line2="433.13")), "instruction-434"),
                         ["lines 1a and 2 total 433.13; the instructions' $434 filing figure (used when line 1b holds Conservation Reserve Program payments) is in whole dollars, but line 4a rounded to cents is already 400.00 from 433.13"])

    def test_church_under_100_info(self) -> None:
        report = run(person(line5a="108.27"))
        self.assertEqual(ids(report), ["church-under-100", "se-tax"])
        self.assertEqual(messages(report, "church-under-100"),
                         ["line 5a 108.27 times 92.35 percent rounds to 99.99, under 100.00, so line 5b is 0.00"])
        self.assertEqual(ids(run(person(line5a="108.28"))), ["se-tax"])

    def test_wage_base_reached_info(self) -> None:
        report = run(person(line2="100000", ss_wages="184500"))
        self.assertEqual(ids(report), ["wage-base-reached", "se-tax", "additional-medicare"])
        self.assertEqual(messages(report, "wage-base-reached"),
                         ["line 8a is 184500.00, at least 184500.00, so lines 8b to 10 are skipped and line 10 is 0.00"])
        self.assertEqual(ids(run(person(line2="100000", ss_wages="184499.99"))), ["se-tax", "additional-medicare"])
        self.assertEqual(ids(run(person(filing_status="mfj", line2="50000", ss_wages="184500"))), ["wage-base-reached", "se-tax"])

    def test_medicare_boundary_single(self) -> None:
        self.assertEqual(ids(run(person(line2="216567"))), ["se-tax"])
        report = run(person(line2="216568"))
        self.assertEqual(ids(report), ["se-tax", "additional-medicare"])
        self.assertEqual(messages(report, "additional-medicare"),
                         ["line 6 is 200000.55, more than 200000.00 (the single threshold 200000 less line 8d wages); the 0.9 percent Additional Medicare Tax may apply on Form 8959, which this tool does not compute"])

    def test_medicare_thresholds_by_status(self) -> None:
        self.assertEqual(ids(run(person(filing_status="hoh", line2="216568"))), ["se-tax", "additional-medicare"])
        self.assertEqual(ids(run(person(filing_status="qss", line2="216568"))), ["se-tax", "additional-medicare"])
        self.assertEqual(ids(run(person(filing_status="mfj", line2="270709"))), ["se-tax"])
        self.assertEqual(ids(run(person(filing_status="mfj", line2="270710"))), ["se-tax", "additional-medicare"])
        self.assertEqual(ids(run(person(filing_status="mfs", line2="135354"))), ["se-tax"])
        self.assertEqual(ids(run(person(filing_status="mfs", line2="135355"))), ["se-tax", "additional-medicare"])
        report = run(person(filing_status="mfs", line2="10000", ss_wages="130000"))
        self.assertEqual(ids(report), ["se-tax", "additional-medicare"])
        self.assertIn("more than 0.00 (the mfs threshold 125000 less line 8d wages)", messages(report, "additional-medicare")[0])

    def test_line_mismatch_plain(self) -> None:
        report = run(person(line2="100000", stated={"10": "11451.41", "12": "14000.00"}))
        self.assertEqual(ids(report), ["se-tax", "line-cent-difference", "line-mismatch"])
        self.assertEqual(messages(report, "line-mismatch"), ["line 12 is stated as 14000.00 but recomputes to 14129.55"])
        self.assertTrue(report.has_error)

    def test_loss_multiplied_hint(self) -> None:
        report = run(person(line2="-5000", stated={"4a": "-4617.50"}))
        self.assertEqual(ids(report), ["stop-below-400", "line-mismatch"])
        self.assertEqual(messages(report, "line-mismatch"),
                         ["line 4a is stated as -4617.50 but recomputes to -5000.00 (likely wrong step loss-multiplied: a loss on line 3 is not multiplied by 92.35 percent)"])
        other = run(person(line2="-5000", stated={"4a": "-4000.00"}))
        self.assertEqual(messages(other, "line-mismatch"), ["line 4a is stated as -4000.00 but recomputes to -5000.00"])

    def test_base_ignored_wages_hint(self) -> None:
        report = run(person(line2="100000", ss_wages="150000", stated={"9": "184500.00"}))
        self.assertEqual(messages(report, "line-mismatch"),
                         ["line 9 is stated as 184500.00 but recomputes to 34500.00 (likely wrong step base-ignored-wages: line 9 is line 7 less the wages on line 8d)"])
        clean = run(person(line2="100000", stated={"9": "184500.00"}))
        self.assertEqual(ids(clean), ["se-tax"])

    def test_after_stop_hint(self) -> None:
        report = run(person(line2="433.00", stated={"4c": "399.88", "12": "61.18"}))
        self.assertEqual(ids(report), ["stop-below-400", "line-mismatch"])
        self.assertEqual(messages(report, "line-mismatch"),
                         ["line 12 is stated as 61.18 but recomputes to 0.00 (likely wrong step after-stop: the form stops at line 4c)"])

    def test_half_even_cent_warning(self) -> None:
        report = run(person(line2="1000", stated={"13": "70.64"}))
        self.assertEqual(ids(report), ["se-tax", "line-cent-difference"])
        self.assertEqual(messages(report, "line-cent-difference"),
                         ["line 13 is stated as 70.64 but recomputes to 70.65 (half-even rounding gives 70.64; this tool rounds half-up)"])
        self.assertFalse(report.has_error)

    def test_cent_difference_rounding_order(self) -> None:
        report = run(person(line2="100000", stated={"12": "14129.56"}))
        self.assertEqual(messages(report, "line-cent-difference"),
                         ["line 12 is stated as 14129.56 but recomputes to 14129.55 (carried from an earlier line)"])
        report = run(person(line2="100000", stated={"10": "11451.41"}))
        self.assertEqual(messages(report, "line-cent-difference"),
                         ["line 10 is stated as 11451.41 but recomputes to 11451.40 (rounding order)"])

    def test_stated_line_7(self) -> None:
        self.assertEqual(ids(run(person(line2="100000", stated={"7": "184500"}))), ["se-tax"])
        report = run(person(line2="100000", stated={"7": "176100"}))
        self.assertEqual(ids(report), ["se-tax", "year-unknown"])
        self.assertEqual(messages(report, "year-unknown"),
                         ["line 7 is stated as 176100.00; the 2026 form prints 184500.00; re-read line 7, line 14, the two optional-method tests and 72.189 percent for the year used"])

    def test_year_unknown(self) -> None:
        report = run(person(tax_year=2025, line2="100000", stated={"12": "1.00"}))
        self.assertEqual(ids(report), ["year-unknown"])
        self.assertEqual(messages(report, "year-unknown"),
                         ["tax year 2025: this tool has only the 2026 figures; re-read line 7, line 14, the two optional-method tests and 72.189 percent for that year"])
        self.assertIsNone(report.lines)
        self.assertEqual(ids(run(person(tax_year=2027))), ["year-unknown"])

    def test_nonfarm_optional_eligible(self) -> None:
        report = run(person(optional=NONFARM))
        self.assertEqual(ids(report), ["se-tax"])
        self.assertEqual(messages(report, "se-tax"),
                         ["line 4c 800.00, line 6 800.00, line 10 99.20, line 11 23.20, line 12 122.40, line 13 61.20"])

    def test_nonfarm_double_count(self) -> None:
        report = run(person(line2="100", optional=NONFARM))
        self.assertEqual(ids(report), ["optional-double-count", "se-tax"])
        self.assertEqual(messages(report, "optional-double-count"),
                         ["line 2 must be skipped when the nonfarm optional method is used; line 17 replaces the actual nonfarm earnings"])

    def test_nonfarm_ineligible_each_test(self) -> None:
        cases = [
            ({"nonfarm_gross_income": "20000", "nonfarm_net_profit": "8186"},
             "nonfarm optional method: net nonfarm profit 8186.00 is not under 8186.00"),
            ({"nonfarm_net_profit": "866.27"},
             "nonfarm optional method: net nonfarm profit 866.27 is not under 72.189 percent of gross nonfarm income (866.268)"),
            ({"prior_years_with_400": 1},
             "nonfarm optional method: net earnings of 400 or more in 1 of the 3 prior years; 2 are needed"),
            ({"nonfarm_optional_years_used": 5},
             "nonfarm optional method: already used in 5 years; it may be used no more than five times"),
        ]
        for change, message in cases:
            optional = dict(NONFARM)
            optional.update(change)
            report = run(person(optional=optional))
            self.assertEqual(messages(report, "optional-ineligible"), [message])
            self.assertTrue(report.has_error)
        self.assertEqual(ids(run(person(optional=dict(NONFARM, nonfarm_net_profit="866.26")))), ["se-tax"])
        self.assertEqual(ids(run(person(optional=dict(NONFARM, nonfarm_optional_years_used=4)))), ["se-tax"])

    def test_farm_optional_10000(self) -> None:
        report = run(person(optional={"farm_gross_income": "10000", "farm_net_profit": "3000"}))
        self.assertEqual(ids(report), ["se-tax"])
        self.assertEqual(messages(report, "se-tax"),
                         ["line 4c 6666.67, line 6 6666.67, line 10 826.67, line 11 193.33, line 12 1020.00, line 13 510.00"])

    def test_farm_optional_540_stops(self) -> None:
        report = run(person(optional={"farm_gross_income": "540", "farm_net_profit": "460"}))
        self.assertEqual(ids(report), ["stop-below-400"])
        self.assertEqual(str(report.lines.values["15"]) if report.lines else "", "360.00")

    def test_farm_ineligible(self) -> None:
        report = run(person(line1a="3000", optional={"farm_gross_income": "11341", "farm_net_profit": "9000"}))
        self.assertEqual(ids(report), ["optional-double-count", "optional-ineligible", "se-tax"])
        self.assertEqual(messages(report, "optional-ineligible"),
                         ["farm optional method: gross farm income 11341.00 is more than 11340.00 and net farm profit 9000.00 is not under 8186.00"])
        self.assertEqual(messages(report, "optional-double-count"),
                         ["lines 1a and 1b must be skipped when the farm optional method is used; line 15 replaces the actual farm earnings"])

    def test_farm_eligible_by_either_test(self) -> None:
        by_net = run(person(optional={"farm_gross_income": "20000", "farm_net_profit": "8185.99"}))
        self.assertEqual(ids(by_net), ["se-tax"])
        self.assertEqual(str(by_net.lines.values["15"]) if by_net.lines else "", "7560.00")
        by_gross = run(person(optional={"farm_gross_income": "11340", "farm_net_profit": "9000"}))
        self.assertEqual(ids(by_gross), ["se-tax"])

    def test_both_methods_share_7560(self) -> None:
        optional = {"farm_gross_income": "10000", "farm_net_profit": "3000", "nonfarm_gross_income": "3000",
                    "nonfarm_net_profit": "900", "prior_years_with_400": 3, "nonfarm_optional_years_used": 1}
        report = run(person(optional=optional))
        self.assertEqual(ids(report), ["se-tax"])
        v = report.lines.values if report.lines else {}
        self.assertEqual([str(v[k]) for k in ("15", "16", "17", "4b", "4c")],
                         ["6666.67", "893.33", "893.33", "7560.00", "7560.00"])

    def test_optional_below_actual(self) -> None:
        optional = {"farm_gross_income": "10000", "farm_net_profit": "3000", "nonfarm_gross_income": "3000",
                    "nonfarm_net_profit": "2000", "prior_years_with_400": 2, "nonfarm_optional_years_used": 0}
        self.assertEqual(ids(run(person(optional=optional))), ["se-tax"])
        report = run(person(optional=dict(NONFARM, nonfarm_net_profit="1000")))
        self.assertEqual(ids(report), ["optional-ineligible", "optional-below-actual", "se-tax"])
        self.assertEqual(messages(report, "optional-below-actual"),
                         ["lines 15 and 17 total 800.00, less than the actual nonfarm net earnings 923.50; the optional methods may not report less"])


class Reader(unittest.TestCase):
    def test_missing_tax_year(self) -> None:
        self.assertEqual(input_error(b'{"filing_status": "single"}'), "missing key tax_year")

    def test_missing_filing_status(self) -> None:
        self.assertEqual(input_error(b'{"tax_year": 2026}'), "missing key filing_status")

    def test_non_numeric_line2(self) -> None:
        for value in ('"abc"', "100", "100.5", '"1e3"', '""', '" 100"', "null", "true"):
            raw = ('{"tax_year": 2026, "filing_status": "single", "line2": %s}' % value).encode()
            self.assertEqual(input_error(raw), "line2 is not a money string")

    def test_amount_format_limits(self) -> None:
        for value in ("1.234", "01", "12345678901", "-0", "-0.00", "+5", "1.", ".5", "1,000"):
            self.assertEqual(input_error(data(person(line1a=value))), "line1a is not a money string")
        self.assertEqual(str(load_person(data(person(line1a="9999999999.99"))).inputs.line1a), "9999999999.99")
        self.assertEqual(str(load_person(data(person(line1a="-12.5"))).inputs.line1a), "-12.50")

    def test_unsigned_amounts_reject_minus(self) -> None:
        for key in ("line1b", "line5a", "line8b", "line8c", "ss_wages"):
            self.assertEqual(input_error(data(person(**{key: "-1"}))), key + " is not a money string of 0 or more")

    def test_unknown_key(self) -> None:
        self.assertEqual(input_error(data(person(line3="1", line_2="1"))), "unknown key line3")

    def test_bad_filing_status(self) -> None:
        for value in ("Single", "joint", 1, None):
            self.assertEqual(input_error(data(person(filing_status=value))),
                             "filing_status must be one of hoh, mfj, mfs, qss, single")

    def test_tax_year_type(self) -> None:
        for value in (True, "2026", 2026.0, 999, 10000):
            self.assertEqual(input_error(data(person(tax_year=value))), "tax_year is not a whole number from 1000 to 9999")

    def test_duplicate_key(self) -> None:
        raw = b'{"tax_year": 2026, "filing_status": "single", "line2": "1", "line2": "2"}'
        self.assertEqual(input_error(raw), "duplicate key line2")

    def test_not_json_utf8_size_toplevel(self) -> None:
        self.assertEqual(input_error(b"{"), "not valid JSON")
        self.assertEqual(input_error(b'{"tax_year": NaN}'), "not valid JSON")
        self.assertEqual(input_error(b"[" * 100000 + b"]" * 100000), "not valid JSON")
        self.assertEqual(input_error(b"[" * 992 + b"]" * 992), "the top level is not an object")
        self.assertEqual(input_error(b"[" * 993 + b"]" * 993), "not valid JSON")
        self.assertEqual(input_error(b"[" * 992 + b"0" + b"]" * 992), "the top level is not an object")
        quoted = b'{"tax_year": 2026, "filing_status": "single", "line2": "' + (b"[" * 2000) + b'\\"[]\\"' + b'"}'
        self.assertEqual(input_error(quoted), "line2 is not a money string")
        self.assertEqual(input_error(b'{"a": "\xff"}'), "not UTF-8")
        self.assertEqual(input_error(b" " * (MAX_BYTES + 1)), "larger than 1000000 bytes")
        self.assertEqual(input_error(b"[]"), "the top level is not an object")

    def test_optional_shape(self) -> None:
        cases = [
            ([], "optional is not an object"),
            ({}, "optional names neither farm_gross_income nor nonfarm_gross_income"),
            ({"farm_net_profit": "1"}, "optional names neither farm_gross_income nor nonfarm_gross_income"),
            ({"farm_gross_income": "1"}, "missing key optional.farm_net_profit"),
            ({"farm_gross_income": "1", "farm_net_profit": "1", "prior_years_with_400": 2},
             "optional.prior_years_with_400 needs optional.nonfarm_gross_income"),
            ({"nonfarm_gross_income": "1", "nonfarm_net_profit": "1", "prior_years_with_400": 2},
             "missing key optional.nonfarm_optional_years_used"),
            (dict(NONFARM, prior_years_with_400=4), "optional.prior_years_with_400 is not a whole number from 0 to 3"),
            (dict(NONFARM, nonfarm_optional_years_used=-1),
             "optional.nonfarm_optional_years_used is not a whole number from 0 to 99"),
            (dict(NONFARM, nonfarm_gross_income="-1"), "optional.nonfarm_gross_income is not a money string of 0 or more"),
            (dict(NONFARM, extra="1"), "unknown key optional.extra"),
            ({"nonfarm_gross_income": "1", "nonfarm_optional_years_used": 0, "prior_years_with_400": 2},
             "missing key optional.nonfarm_net_profit"),
            ({"nonfarm_gross_income": "1", "nonfarm_net_profit": "1", "nonfarm_optional_years_used": 0},
             "missing key optional.prior_years_with_400"),
            ({"farm_gross_income": "-1", "farm_net_profit": "1"}, "optional.farm_gross_income is not a money string of 0 or more"),
            ({"farm_gross_income": "1", "farm_net_profit": "-0"}, "optional.farm_net_profit is not a money string"),
            (dict(NONFARM, nonfarm_net_profit=100), "optional.nonfarm_net_profit is not a money string"),
        ]
        for value, message in cases:
            self.assertEqual(input_error(data(person(optional=value))), message)

    def test_stated_shape(self) -> None:
        self.assertEqual(input_error(data(person(stated={}))), "stated is not an object with at least one line")
        self.assertEqual(input_error(data(person(stated=["12"]))), "stated is not an object with at least one line")
        self.assertEqual(input_error(data(person(stated={"8d": "1"}))), "unknown stated line 8d")
        self.assertEqual(input_error(data(person(stated={"12": 1}))), "stated.12 is not a money string")


class Cli(unittest.TestCase):
    def test_usage_errors(self) -> None:
        for argv in ([], ["--json"], ["--json", "--json", "a"], ["-x", "a"], ["--help"]):
            self.assertEqual(cli(argv, {}), (2, "", USAGE + "\n"))

    def test_text_output_and_footer(self) -> None:
        code, out, err = cli(["a.json"], {"a.json": data(person(line2="1000", stated={"13": "70.64"}))})
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.splitlines(), [
            "a.json se-tax info: line 4c 923.50, line 6 923.50, line 10 114.51, line 11 26.78, line 12 141.29, line 13 70.65",
            "a.json line-cent-difference warning: line 13 is stated as 70.64 but recomputes to 70.65 (half-even rounding gives 70.64; this tool rounds half-up)",
            FOOTER,
        ])
        self.assertTrue(FOOTER.startswith("2026 Schedule SE only, each line rounded half-up to cents; not tax advice"))

    def test_json_output(self) -> None:
        files = {"a.json": data(person(line2="433.00")), "b.json": b"{", "c.json": data(person(line2="100000"))}
        code, out, err = cli(["--json", "a.json", "b.json", "c.json"], files)
        self.assertEqual(code, 2)
        self.assertEqual(err, "b.json: input error: not valid JSON\n")
        doc = json.loads(out)
        self.assertEqual(doc["not_checked"], FOOTER)
        self.assertEqual([f["file"] for f in doc["files"]], ["a.json", "c.json"])
        first = doc["files"][0]
        self.assertTrue(first["stopped"])
        self.assertEqual(first["findings"][0]["check"], "stop-below-400")
        self.assertEqual(sorted(first["findings"][0]), ["check", "message", "severity"])
        self.assertEqual(first["lines"]["4a"], "399.88")
        self.assertEqual(doc["files"][1]["lines"]["13"], "7064.78")
        self.assertEqual(sorted(doc["files"][1]["lines"]),
                         sorted(["3", "4a", "4b", "4c", "5b", "6", "7", "8d", "9", "10", "11", "12", "13", "14", "15", "16", "17"]))
        year = cli(["--json", "y.json"], {"y.json": data(person(tax_year=2025))})
        self.assertEqual(json.loads(year[1])["files"][0]["lines"], {})

    def test_exit_codes(self) -> None:
        clean = data(person(line2="100000"))
        bad = data(person(line2="-5000", stated={"4a": "-4617.50"}))
        self.assertEqual(cli(["a"], {"a": clean})[0], 0)
        self.assertEqual(cli(["a", "b"], {"a": clean, "b": bad})[0], 1)
        self.assertEqual(cli(["a", "b"], {"a": bad, "b": b'{"tax_year": 2026}'})[0], 2)
        code, out, err = cli(["b"], {"b": b'{"tax_year": 2026}'})
        self.assertEqual((code, out, err), (2, FOOTER + "\n", "b: input error: missing key filing_status\n"))

    def test_cannot_read(self) -> None:
        code, out, err = cli(["missing.json"], {})
        self.assertEqual((code, out, err), (2, FOOTER + "\n", "missing.json: input error: cannot read file\n"))

    def test_samples_match_table(self) -> None:
        expected = {
            "church-108.json": (["se-tax"], 0),
            "farm-ineligible.json": (["optional-double-count", "optional-ineligible", "se-tax"], 1),
            "floor-433.json": (["instruction-434", "se-tax"], 0),
            "half-even-13.json": (["se-tax", "line-cent-difference"], 0),
            "loss-5000.json": (["stop-below-400", "line-mismatch"], 1),
            "nonfarm-optional.json": (["se-tax"], 0),
            "plain-100k.json": (["se-tax"], 0),
            "wages-150k.json": (["se-tax", "line-mismatch", "line-mismatch", "line-mismatch", "line-mismatch"], 1),
        }
        self.assertEqual(sorted(n for n in os.listdir(SAMPLES) if n.endswith(".json")), sorted(expected))
        for name, (check_ids, exit_code) in expected.items():
            report = check_person(load_person(read_file(os.path.join(SAMPLES, name))))
            self.assertEqual(ids(report), check_ids, name)
            self.assertEqual(1 if report.has_error else 0, exit_code, name)


if __name__ == "__main__":
    unittest.main()
