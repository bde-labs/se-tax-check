import json
from typing import Any, Callable, Dict, List, TextIO
from .checks import Report, check_person
from .person import InputError, MAX_BYTES, load_person

USAGE = 'usage: python3 -B -m se_tax_check [--json] FILE.json...'
FOOTER = '2026 Schedule SE only, each line rounded half-up to cents; not tax advice; not checked: community income, partnership guaranteed payments and limited-partner rules, ministers (Form 4361), statutory employees, fiscal-year filers, Form 1040-SS filers, Form 8959, state taxes, the income-tax effect of line 13'


def read_file(path: str) -> bytes:
    with open(path, 'rb') as stream:
        return stream.read(MAX_BYTES + 1)


def render(name: str, report: Report) -> str:
    return ''.join(f'{name} {f.check_id} {f.severity}: {f.message}\n' for f in report.findings)


def to_json(name: str, report: Report) -> Dict[str, Any]:
    return {'file': name, 'findings': [{'check': f.check_id, 'severity': f.severity, 'message': f.message} for f in report.findings],
            'lines': {k: str(v) for k, v in report.lines.values.items()} if report.lines else {},
            'stopped': report.lines.stopped if report.lines else False}


def main(argv: List[str], stdout: TextIO, stderr: TextIO, reader: Callable[[str], bytes] = read_file) -> int:
    json_mode = False
    files = []
    for arg in argv:
        if arg == '--json' and not json_mode:
            json_mode = True
        elif arg.startswith('-'):
            stderr.write(USAGE + '\n')
            return 2
        else:
            files.append(arg)
    if not files:
        stderr.write(USAGE + '\n')
        return 2
    results = []
    code = 0
    for name in files:
        try:
            report = check_person(load_person(reader(name)))
        except OSError:
            stderr.write(f'{name}: input error: cannot read file\n')
            code = 2
            continue
        except InputError as exc:
            stderr.write(f'{name}: input error: {exc.message}\n')
            code = 2
            continue
        if report.has_error and code == 0:
            code = 1
        if json_mode:
            results.append(to_json(name, report))
        else:
            stdout.write(render(name, report))
    if json_mode:
        stdout.write(json.dumps({'files': results, 'not_checked': FOOTER}, indent=2, sort_keys=True) + '\n')
    else:
        stdout.write(FOOTER + '\n')
    return code
