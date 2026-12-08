from dataclasses import dataclass, field
from typing import List, Optional
from .person import Person
from .rules import (CTX, ZERO, CENT, YEAR, NET_RATE, WAGE_BASE, FARM_GROSS_LIMIT,
                    NET_PROFIT_LIMIT, NONFARM_RATIO, INSTRUCTION_434_LOW,
                    INSTRUCTION_434_HIGH, MEDICARE_THRESHOLDS, AFTER_STOP,
                    Lines, compute, round2, round2_even, times)


@dataclass(frozen=True)
class Finding:
    check_id: str
    severity: str
    message: str


@dataclass
class Report:
    findings: List[Finding] = field(default_factory=list)
    lines: Optional[Lines] = None

    @property
    def has_error(self) -> bool:
        return any(f.severity == 'error' for f in self.findings)

    def add(self, check_id: str, severity: str, message: str) -> None:
        self.findings.append(Finding(check_id, severity, message))


def check_person(person: Person) -> Report:
    report = Report()
    add = report.add
    reminder = 're-read line 7, line 14, the two optional-method tests and 72.189 percent for'
    if person.tax_year != YEAR:
        add('year-unknown', 'error', f'tax year {person.tax_year}: this tool has only the 2026 figures; {reminder} that year')
        return report
    p = person.inputs
    lines = compute(p)
    report.lines = lines
    v, e = lines.values, lines.exact
    if p.farm_gross is not None:
        if p.line1a != 0 or p.line1b != 0:
            add('optional-double-count', 'error', 'lines 1a and 1b must be skipped when the farm optional method is used; line 15 replaces the actual farm earnings')
        if p.farm_gross > FARM_GROSS_LIMIT and person.farm_net_profit >= NET_PROFIT_LIMIT:
            add('optional-ineligible', 'error', f'farm optional method: gross farm income {p.farm_gross} is more than 11340.00 and net farm profit {person.farm_net_profit} is not under 8186.00')
    if p.nonfarm_gross is not None:
        net = person.nonfarm_net_profit
        if p.line2 != 0:
            add('optional-double-count', 'error', 'line 2 must be skipped when the nonfarm optional method is used; line 17 replaces the actual nonfarm earnings')
        if net >= NET_PROFIT_LIMIT:
            add('optional-ineligible', 'error', f'nonfarm optional method: net nonfarm profit {net} is not under 8186.00')
        limit = times(p.nonfarm_gross, NONFARM_RATIO)
        if net >= limit:
            add('optional-ineligible', 'error', f'nonfarm optional method: net nonfarm profit {net} is not under 72.189 percent of gross nonfarm income ({format(limit.normalize(), "f")})')
        if person.prior_years_with_400 < 2:
            add('optional-ineligible', 'error', f'nonfarm optional method: net earnings of 400 or more in {person.prior_years_with_400} of the 3 prior years; 2 are needed')
        if person.nonfarm_optional_years_used >= 5:
            add('optional-ineligible', 'error', f'nonfarm optional method: already used in {person.nonfarm_optional_years_used} years; it may be used no more than five times')
        actual = round2(times(net, NET_RATE)) if net > 0 else ZERO
        if v['4b'] < actual:
            add('optional-below-actual', 'error', f'lines 15 and 17 total {v["4b"]}, less than the actual nonfarm net earnings {actual}; the optional methods may not report less')
    total = CTX.add(p.line1a, p.line2)
    if INSTRUCTION_434_LOW <= total <= INSTRUCTION_434_HIGH:
        add('instruction-434', 'info', f"lines 1a and 2 total {total}; the instructions' $434 filing figure (used when line 1b holds Conservation Reserve Program payments) is in whole dollars, but line 4a rounded to cents is already 400.00 from 433.13")
    if lines.stopped:
        add('stop-below-400', 'info', f'line 4c is {v["4c"]}, under 400.00, and there is no church employee income; no self-employment tax is owed')
    else:
        if p.line5a > 0 and v['5b'] == 0:
            add('church-under-100', 'info', f'line 5a {p.line5a} times 92.35 percent rounds to {round2(e["5b"])}, under 100.00, so line 5b is 0.00')
        if lines.skipped_8b_to_10:
            add('wage-base-reached', 'info', f'line 8a is {p.line8a}, at least 184500.00, so lines 8b to 10 are skipped and line 10 is 0.00')
        add('se-tax', 'info', f'line 4c {v["4c"]}, line 6 {v["6"]}, line 10 {v["10"]}, line 11 {v["11"]}, line 12 {v["12"]}, line 13 {v["13"]}')
        threshold = MEDICARE_THRESHOLDS[person.filing_status]
        reduced = max(CTX.subtract(threshold, v['8d']), ZERO)
        if v['6'] > reduced:
            add('additional-medicare', 'warning', f'line 6 is {v["6"]}, more than {reduced} (the {person.filing_status} threshold {threshold} less line 8d wages); the 0.9 percent Additional Medicare Tax may apply on Form 8959, which this tool does not compute')
    for line, stated in person.stated:
        if line == '7':
            if stated != WAGE_BASE:
                add('year-unknown', 'error', f'line 7 is stated as {stated}; the 2026 form prints 184500.00; {reminder} the year used')
            continue
        diff = abs(CTX.subtract(stated, v[line]))
        if diff == 0:
            continue
        message = f'line {line} is stated as {stated} but recomputes to {v[line]}'
        if diff == CENT:
            if line in e and round2_even(e[line]) == stated:
                why = f'half-even rounding gives {stated}; this tool rounds half-up'
            elif line in e:
                why = 'rounding order'
            else:
                why = 'carried from an earlier line'
            add('line-cent-difference', 'warning', f'{message} ({why})')
            continue
        hint = None
        if lines.stopped and line in AFTER_STOP:
            hint = 'after-stop: the form stops at line 4c'
        elif line == '4a' and v['3'] < 0 and stated == round2(times(v['3'], NET_RATE)):
            hint = 'loss-multiplied: a loss on line 3 is not multiplied by 92.35 percent'
        elif line == '4c' and p.line5a > 0 and v['4c'] == 0 and stated == CTX.add(v['4a'], v['4b']):
            hint = 'church-exception: line 4c under 400.00 is entered as 0 when there is church employee income'
        elif line == '9' and v['8d'] > 0 and stated == WAGE_BASE:
            hint = 'base-ignored-wages: line 9 is line 7 less the wages on line 8d'
        if hint:
            message += f' (likely wrong step {hint})'
        add('line-mismatch', 'error', message)
    return report
