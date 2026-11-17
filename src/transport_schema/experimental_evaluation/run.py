"""Run a frozen offline benchmark; outputs are observations, not a validated task."""
from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from backbone_contracts import __file__ as backbone_location

from .common.cases import FAMILIES, ROOT, dataset_digest, load_cases
from .common.metrics import summarize
from .common.runner import evaluate_case


def _progress(family: str, done: int, total: int, case_id: str = '',
              status: str = '', *, tty: bool = False) -> None:
    """Show progress without introducing dependencies or affecting evaluation outcomes."""
    width = 24
    filled = width * done // total
    bar = '#' * filled + '-' * (width - filled)
    message = f'[{bar}] {done:>2}/{total} ({done * 100 // total:>3}%) {family}'
    if case_id:
        message += f' | {case_id}: {status}'
    if tty:
        print('\r' + message + '\033[K', end='', flush=True)
    elif done == 0 or done == total or done % 5 == 0:
        print(message, flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Offline E1–E4 Backbone evaluation')
    aliases = {name[:2]: name for name in FAMILIES}
    parser.add_argument('--experiment', choices=(*FAMILIES, *aliases, 'all'), default='all')
    parser.add_argument('--output', type=Path, default=ROOT / 'results' / 'offline')
    parser.add_argument('--strict', action='store_true',
                        help='Return nonzero if any expected outcome is missed or an API errors')
    parser.add_argument('--no-progress', action='store_true',
                        help='Disable terminal progress output')
    args = parser.parse_args(argv)
    output = args.output.expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)
    families = FAMILIES if args.experiment == 'all' else (aliases.get(args.experiment, args.experiment),)
    family_cases = {family: load_cases(family) for family in families}
    total = sum(len(cases) for cases in family_cases.values())
    completed = 0
    tty = sys.stdout.isatty()
    show_progress = not args.no_progress
    if show_progress:
        _progress('all' if args.experiment == 'all' else families[0],
                  0, total, tty=tty)
    summaries = {}
    for family in families:
        rows = []
        for case, expected in family_cases[family]:
            row = evaluate_case(family, case, expected)
            rows.append(row)
            completed += 1
            if show_progress:
                status = ('ERROR' if 'evaluator_error' in row else
                          'OK' if row['baseline_match'] and row['proposed_match'] else 'MISMATCH')
                label = ('all' if args.experiment == 'all' else family)
                if args.experiment == 'all':
                    label += f' | {family} {len(rows)}/{len(family_cases[family])}'
                _progress(label, completed, total, case['case_id'], status, tty=tty)
        if show_progress and tty:
            print()
        summary = summarize(rows)
        summaries[family] = summary
        report = {
            'experiment': family,
            'dataset_sha256': dataset_digest(family),
            'generated_at_utc': datetime.now(timezone.utc).isoformat(),
            'backbone_module': str(Path(backbone_location).resolve()),
            'runtime_admission': 'NOT_ASSESSED',
            'summary': summary,
            'cases': rows,
        }
        (output / (family + '.json')).write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        with (output / (family + '.csv')).open('w', newline='', encoding='utf-8') as handle:
            fields = ('case_id', 'baseline', 'proposed', 'expected_baseline',
                      'expected_proposed', 'baseline_match', 'proposed_match', 'elapsed_ms')
            if family == 'E1_structural_local':
                fields = ('case_id', 'kind', 'category', 'scenario', *fields[1:])
            elif family == 'E2_cross_contract':
                fields = ('case_id', 'baseline', 'l3_projection', 'proposed',
                          'expected_baseline', 'expected_proposed', 'baseline_match',
                          'proposed_match', 'elapsed_ms')
            elif family == 'E3_resolution':
                fields = ('case_id', 'document_type', 'mode', 'category', *fields[1:])
            elif family == 'E4_verification':
                fields = ('case_id', 'pathway', *fields[1:])
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows({key: row.get(key, '') for key in writer.fieldnames} for row in rows)
        print(f"{family}: {summary['proposed_expected_match']}/{summary['cases']} "+
              f"matched, {len(summary['evaluation_errors'])} evaluator errors")
    (output / 'summary.json').write_text(json.dumps(summaries, indent=2) + '\n', encoding='utf-8')
    return int(args.strict and any(summary['disagreements'] for summary in summaries.values()))


if __name__ == '__main__':
    raise SystemExit(main())
