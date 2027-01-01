"""Paired uncertainty estimates for whole-library CSV samples."""
import csv
from pathlib import Path
import random
from statistics import median
import sys


def compare(path):
    with path.open() as f:
        rows = [(float(r['clang_ns']), float(r['blood_ns'])) for r in csv.DictReader(f)]
    def ratio(pairs):
        clang, blood = zip(*pairs)
        return median(blood) / median(clang)
    # Resample adjacent AB/BA pairs as a unit to preserve order balance.
    if not rows or len(rows) % 2:
        raise ValueError('expected complete alternating pairs')
    blocks = list(zip(rows[::2], rows[1::2]))
    rng = random.Random(42)
    estimates = sorted(ratio([pair for block in rng.choices(blocks, k=len(blocks))
                              for pair in block]) for _ in range(10000))
    label = path.parent.name if path.stem == 'times' else path.stem
    if len(rows) % 6 == 0:
        size = len(rows) // 3
        ratios = [ratio(rows[i:i+size]) for i in range(0, len(rows), size)]
        wins = sum(b < c for c,b in rows)
        print(f'{label}: consecutive groups of {size}: ' +
              ', '.join(f'{r:.3f}' for r in ratios) + f', {wins}/{len(rows)} faster pairs')
    print(f'{label}: {len(rows)} pairs, ratio {ratio(rows):.3f}, '
          f'95% block bootstrap interval [{estimates[249]:.3f}, {estimates[9749]:.3f}]')


if __name__ == '__main__':
    for path in sys.argv[1:]:
        compare(Path(path))
