"""Additional untimed ABI checks on the dylibs produced by run.py."""
from ctypes import CDLL, c_double, c_float, c_int, c_uint32, c_void_p, cast
from pathlib import Path
from random import Random
import math

from run import cases, artifacts


def check(key, restype, args, inputs, allowed, expected):
    work = artifacts / key
    images = [CDLL(str(work / d / f'lib{key}.dylib')) for d in ('original', 'blood')]
    names = [n[1:] for n in (work / 'original.nm').read_text().splitlines() if allowed(n)]
    if len(names) != expected:
        raise RuntimeError(f'unexpected {key} symbol list')
    peak = changed = errors = 0
    for name in names:
        original, replacement = [getattr(img, name) for img in images]
        if cast(original, c_void_p).value == cast(replacement, c_void_p).value:
            raise RuntimeError('loader reused original')
        for fn in original, replacement:
            fn.restype, fn.argtypes = restype, args
        for values in inputs:
            a, b = original(*values), replacement(*values)
            err = abs(a-b)
            peak = max(peak, err)
            changed += a != b
            if not math.isfinite(err) or err > cases[key][2]*(1+abs(a)):
                if not errors:
                    print('first mismatch', name, values, a, b)
                errors += 1
    print(key, len(names)*len(inputs), 'observations,', changed, 'different, peak', peak,
          'outside tolerance', errors)
    return errors


if __name__ == '__main__':
    rng = Random(2026)
    times = [(rng.random(),) for _ in range(4096)]
    widths = [(rng.randrange(0x110000, 2**32),) for _ in range(4096)]
    widths.extend([(0x110000,), (2**31,), (2**32-1,)])
    pen = []
    for _ in range(4096):
        d = rng.uniform(0.25, 8)
        pen.append((rng.random()*d, rng.uniform(-2, 2), rng.uniform(-3, 3), d))
    errors = check('wc', c_int, [c_uint32], widths, lambda n: n.startswith('_mk_wcwidth'), 2)
    errors += check('ah', c_double, [c_double], times, lambda n: True, 31)
    errors += check('pen', c_float, [c_float]*4, pen, lambda n: True, 34)
    errors += check('ease', c_double, [c_double], times, lambda n: 'getEasingFunction' not in n, 30)
    raise SystemExit(bool(errors))
