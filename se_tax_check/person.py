import json
import re
import sys
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Optional, Tuple
from .rules import CENT, ZERO, LINE_ORDER, MEDICARE_THRESHOLDS, Inputs

MAX_BYTES = 1_000_000
# Python 3.9 and 3.11 raise RecursionError at 993 nested arrays.
# The frame budget makes that depth stable from a script and from unittest.
# Python 3.12 parses in C. The depth cap below covers that runtime.
# 992 arrays still parse. 993 is the first rejected depth.
PY39_RECURSION_BUDGET = 995
MAX_JSON_DEPTH = 992


class InputError(Exception):
    def __init__(self, message: str):
        self.message = message
        super().__init__(message)


@dataclass(frozen=True)
class Person:
    tax_year: int
    filing_status: str
    inputs: Inputs
    farm_net_profit: Optional[Decimal] = None
    nonfarm_net_profit: Optional[Decimal] = None
    prior_years_with_400: Optional[int] = None
    nonfarm_optional_years_used: Optional[int] = None
    stated: Tuple[Tuple[str, Decimal], ...] = ()


def _container_depth(text: str) -> int:
    depth = 0
    max_depth = 0
    quoted = False
    escaped = False
    for char in text:
        if quoted:
            if escaped:
                escaped = False
            elif char == '\\':
                escaped = True
            elif char == '"':
                quoted = False
            continue
        if char == '"':
            quoted = True
        elif char in '[{':
            depth += 1
            if depth > max_depth:
                max_depth = depth
        elif char in ']}' and depth:
            depth -= 1
    return max_depth


def _used_frames() -> int:
    # Lowest recursion limit this stack accepts. This does not recurse.
    old = sys.getrecursionlimit()
    lo = 1
    hi = old
    try:
        while lo < hi:
            mid = (lo + hi) // 2
            try:
                sys.setrecursionlimit(mid)
            except RecursionError:
                lo = mid + 1
                continue
            hi = mid
        return lo
    finally:
        sys.setrecursionlimit(old)


def _loads(text: str, pairs: Any, bad_constant: Any) -> Any:
    old = sys.getrecursionlimit()
    try:
        sys.setrecursionlimit(_used_frames() + PY39_RECURSION_BUDGET - 1)
        return json.loads(text, object_pairs_hook=pairs, parse_float=Decimal, parse_constant=bad_constant)
    finally:
        sys.setrecursionlimit(old)


def decode(data: bytes) -> Dict[str, Any]:
    if len(data) > MAX_BYTES:
        raise InputError('larger than 1000000 bytes')
    try:
        text = data.decode('utf-8')
    except UnicodeDecodeError:
        raise InputError('not UTF-8')
    if _container_depth(text) > MAX_JSON_DEPTH:
        raise InputError('not valid JSON')
    def pairs(items: Any) -> Dict[str, Any]:
        result = {}
        for key, value in items:
            if key in result:
                raise InputError('duplicate key ' + key)
            result[key] = value
        return result
    def bad_constant(value: str) -> None:
        raise ValueError(value)
    try:
        obj = _loads(text, pairs, bad_constant)
    except (ValueError, RecursionError, InvalidOperation):
        raise InputError('not valid JSON')
    if not isinstance(obj, dict):
        raise InputError('the top level is not an object')
    return obj


def money(value: Any, name: str, signed: bool) -> Decimal:
    pattern = r'-?(0|[1-9][0-9]{0,9})(\.[0-9]{1,2})?' if signed else r'(0|[1-9][0-9]{0,9})(\.[0-9]{1,2})?'
    if not isinstance(value, str) or not re.fullmatch(pattern, value) or (value.startswith('-') and Decimal(value) == 0):
        raise InputError(name + (' is not a money string' if signed else ' is not a money string of 0 or more'))
    return Decimal(value).quantize(CENT)


def whole(value: Any, name: str, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        raise InputError('%s is not a whole number from %s to %s' % (name, low, high))
    return value


def load_person(data: bytes) -> Person:
    obj = decode(data)
    for key in ('tax_year', 'filing_status'):
        if key not in obj:
            raise InputError('missing key ' + key)
    allowed = {'tax_year', 'filing_status', 'line1a', 'line2', 'line1b', 'line5a', 'line8b', 'line8c', 'ss_wages', 'optional', 'stated'}
    for key in sorted(obj):
        if key not in allowed:
            raise InputError('unknown key ' + key)
    year = whole(obj['tax_year'], 'tax_year', 1000, 9999)
    status = obj['filing_status']
    if not isinstance(status, str) or status not in MEDICARE_THRESHOLDS:
        raise InputError('filing_status must be one of hoh, mfj, mfs, qss, single')
    amounts = {}
    for key in ('line1a', 'line2', 'line1b', 'line5a', 'line8b', 'line8c', 'ss_wages'):
        amounts[key] = money(obj[key], key, key in ('line1a', 'line2')) if key in obj else ZERO
    opt = obj.get('optional')
    farm_gross = farm_net = nonfarm_gross = nonfarm_net = prior = used = None
    if 'optional' in obj:
        if not isinstance(opt, dict):
            raise InputError('optional is not an object')
        farm = ('farm_gross_income', 'farm_net_profit')
        nonfarm = ('nonfarm_gross_income', 'nonfarm_net_profit', 'nonfarm_optional_years_used', 'prior_years_with_400')
        for key in sorted(opt):
            if key not in farm + nonfarm:
                raise InputError('unknown key optional.' + key)
        if farm[0] not in opt and nonfarm[0] not in opt:
            raise InputError('optional names neither farm_gross_income nor nonfarm_gross_income')
        for group in (farm, nonfarm):
            elected = group[0] in opt
            for key in sorted(group):
                if elected and key not in opt:
                    raise InputError('missing key optional.' + key)
                if not elected and key in opt:
                    raise InputError('optional.%s needs optional.%s' % (key, group[0]))
        if farm[0] in opt:
            farm_gross = money(opt[farm[0]], 'optional.' + farm[0], False)
            farm_net = money(opt[farm[1]], 'optional.' + farm[1], True)
        if nonfarm[0] in opt:
            nonfarm_gross = money(opt[nonfarm[0]], 'optional.' + nonfarm[0], False)
            nonfarm_net = money(opt[nonfarm[1]], 'optional.' + nonfarm[1], True)
            prior = whole(opt['prior_years_with_400'], 'optional.prior_years_with_400', 0, 3)
            used = whole(opt['nonfarm_optional_years_used'], 'optional.nonfarm_optional_years_used', 0, 99)
    stated = []
    if 'stated' in obj:
        raw = obj['stated']
        if not isinstance(raw, dict) or not raw:
            raise InputError('stated is not an object with at least one line')
        for key in sorted(raw):
            if key not in LINE_ORDER:
                raise InputError('unknown stated line ' + key)
        for key in LINE_ORDER:
            if key in raw:
                stated.append((key, money(raw[key], 'stated.' + key, True)))
    inputs = Inputs(line1a=amounts['line1a'], line1b=amounts['line1b'], line2=amounts['line2'], line5a=amounts['line5a'], line8a=amounts['ss_wages'], line8b=amounts['line8b'], line8c=amounts['line8c'], farm_gross=farm_gross, nonfarm_gross=nonfarm_gross)
    return Person(year, status, inputs, farm_net, nonfarm_net, prior, used, tuple(stated))
