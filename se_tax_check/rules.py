from dataclasses import dataclass, field
from decimal import Context, Decimal, ROUND_HALF_UP, ROUND_HALF_EVEN
from typing import Dict, Optional

CTX = Context(prec=40, rounding=ROUND_HALF_UP)
CENT = Decimal('0.01')
ZERO = Decimal('0.00')
YEAR = 2026
NET_RATE = Decimal('0.9235')
SS_RATE = Decimal('0.124')
MEDICARE_RATE = Decimal('0.029')
HALF = Decimal('0.5')
FLOOR = Decimal('400')
CHURCH_FLOOR = Decimal('100')
WAGE_BASE = Decimal('184500.00')
OPTIONAL_MAX = Decimal('7560.00')
FARM_GROSS_LIMIT = Decimal('11340')
NET_PROFIT_LIMIT = Decimal('8186')
NONFARM_RATIO = Decimal('0.72189')
INSTRUCTION_434_LOW = Decimal('433.13')
INSTRUCTION_434_HIGH = Decimal('433.99')
MEDICARE_THRESHOLDS = {k: Decimal(v) for k, v in [('single', '200000'), ('hoh', '200000'), ('qss', '200000'), ('mfj', '250000'), ('mfs', '125000')]}
LINE_ORDER = ('3', '4a', '4b', '4c', '5b', '6', '7', '9', '10', '11', '12', '13')
AFTER_STOP = ('5b', '6', '9', '10', '11', '12', '13')


def round2(v: Decimal) -> Decimal:
    return v.quantize(CENT, rounding=ROUND_HALF_UP, context=CTX)


def round2_even(v: Decimal) -> Decimal:
    return v.quantize(CENT, rounding=ROUND_HALF_EVEN, context=CTX)


def times(v: Decimal, rate: Decimal) -> Decimal:
    return CTX.multiply(v, rate)


def two_thirds(v: Decimal) -> Decimal:
    return CTX.divide(CTX.multiply(v, 2), 3)


@dataclass(frozen=True)
class Inputs:
    line1a: Decimal = ZERO
    line1b: Decimal = ZERO
    line2: Decimal = ZERO
    line5a: Decimal = ZERO
    line8a: Decimal = ZERO
    line8b: Decimal = ZERO
    line8c: Decimal = ZERO
    farm_gross: Optional[Decimal] = None
    nonfarm_gross: Optional[Decimal] = None


@dataclass
class Lines:
    values: Dict[str, Decimal] = field(default_factory=dict)
    exact: Dict[str, Decimal] = field(default_factory=dict)
    stopped: bool = False
    skipped_8b_to_10: bool = False


def compute(p: Inputs) -> Lines:
    result = Lines()
    v, e = result.values, result.exact
    v['14'] = OPTIONAL_MAX
    v['15'] = ZERO
    if p.farm_gross is not None:
        e['15'] = min(max(two_thirds(p.farm_gross), ZERO), OPTIONAL_MAX)
        v['15'] = round2(e['15'])
    v['16'] = CTX.subtract(OPTIONAL_MAX, v['15'])
    v['17'] = ZERO
    if p.nonfarm_gross is not None:
        e['17'] = min(max(two_thirds(p.nonfarm_gross), ZERO), v['16'])
        v['17'] = round2(e['17'])
    farm = CTX.subtract(p.line1a, p.line1b) if p.farm_gross is None else ZERO
    v['3'] = CTX.add(farm, p.line2 if p.nonfarm_gross is None else ZERO)
    v['4a'] = v['3']
    if v['3'] > 0:
        e['4a'] = times(v['3'], NET_RATE)
        v['4a'] = round2(e['4a'])
    v['4b'] = CTX.add(v['15'], v['17'])
    v['4c'] = CTX.add(v['4a'], v['4b'])
    v['7'] = WAGE_BASE
    v['8d'] = CTX.add(CTX.add(p.line8a, p.line8b), p.line8c)
    for line in AFTER_STOP:
        v[line] = ZERO
    if v['4c'] < FLOOR:
        if p.line5a > 0:
            v['4c'] = ZERO
        else:
            result.stopped = True
            return result
    e['5b'] = times(p.line5a, NET_RATE)
    church = round2(e['5b'])
    v['5b'] = church if church >= CHURCH_FLOOR else ZERO
    v['6'] = CTX.add(v['4c'], v['5b'])
    if p.line8a >= WAGE_BASE:
        result.skipped_8b_to_10 = True
    else:
        v['9'] = max(CTX.subtract(WAGE_BASE, v['8d']), ZERO)
        e['10'] = times(min(v['6'], v['9']), SS_RATE)
        v['10'] = round2(e['10'])
    e['11'] = times(v['6'], MEDICARE_RATE)
    v['11'] = round2(e['11'])
    v['12'] = CTX.add(v['10'], v['11'])
    e['13'] = times(v['12'], HALF)
    v['13'] = round2(e['13'])
    return result
