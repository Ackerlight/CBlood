"""Run a single Clang-built consumer under both Kalman implementations."""
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from run import artifacts, cases, checkout, here, observations, run


def main():
    name = 'libkalman.dylib'
    work = artifacts / 'kalman'
    with TemporaryDirectory() as tmp:
        client = Path(tmp) / 'streams'
        run('clang++', '-std=c++17', '-O3', '-I', checkout('kalman'),
            here / 'filter_streams.cpp', work / 'original' / name,
            '-Wl,-rpath,@loader_path', '-o', client)
        outputs = []
        link = Path(tmp) / name
        for variant in ('original', 'blood'):
            link.symlink_to(work / variant / name)
            outputs.append(observations(client))
            link.unlink()
    if any(len(values) != 32*4096*3 for values in outputs):
        raise RuntimeError('incomplete filter output')
    peak = errors = changed = 0
    for a,b in zip(*outputs):
        error = abs(a-b)
        changed += a != b
        peak = max(peak, error)
        errors += not math.isfinite(error) or error > cases['kalman'][2]*(1+abs(a))
    print(len(outputs[0]), 'observations,', changed, 'different, peak', peak,
          'outside tolerance', errors)
    return bool(errors)


if __name__ == '__main__':
    raise SystemExit(main())
