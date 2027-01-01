#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
out=bin/real
mkdir -p "$out"
ff=${FFMPEG_SRC:?Set FFMPEG_SRC to your FFmpeg checkout}
inc=${IMATH_INCLUDE:-}
if [ -z "$inc" ] && command -v brew >/dev/null 2>&1; then
    if prefix=$(brew --prefix imath 2>/dev/null); then inc="$prefix/include"; fi
fi
if [ ! -f "$inc/Imath/ImathFun.h" ] || [ -z "$inc" ]; then
    echo 'Set IMATH_INCLUDE to the directory containing Imath/ImathFun.h' >&2
    exit 1
fi
git -C "$ff" rev-parse HEAD || true
grep IMATH_VERSION_STRING "$inc/Imath/ImathConfig.h"
# Copy complete, self-contained upstream function definitions. Change only
# internal linkage so the same dynamic benchmark harness can call both builds.
python3 - "$ff/libavutil/float_dsp.c" "$out/dsp.c" <<'PY'
import re, sys
from pathlib import Path
src = Path(sys.argv[1]).read_text()
chunks = [src[:src.index('*/')+2], '#include <stddef.h>']
for name in ('vector_fmul_c', 'vector_dmul_c', 'ff_scalarproduct_double_c'):
    match = re.search(r'^(?:static )?(?:void|double) '+name+r'\(.*?^\}', src, re.M|re.S)
    if not match:
        sys.exit('missing upstream function '+name)
    chunks.append(match.group().removeprefix('static '))
Path(sys.argv[2]).write_text('\n\n'.join(chunks)+'\n')
PY
clang -std=c11 -O3 -ffp-contract=off -fPIC -c "$out/dsp.c" -o "$out/dsp.o"
clang++ -std=c++17 -O3 -ffp-contract=off -I"$inc" -fPIC -shared bench/imath.cpp bench/stl.cpp "$out/dsp.o" -o "$out/original.dylib"
./cblood -I"$inc" --shared --save-blood "$out/native.blood" "$out/dsp.c" bench/imath.cpp bench/stl.cpp -o "$out/native.dylib"
clang++ -O3 -std=c++17 bench/compare.cpp -ldl -o "$out/compare"
./cblood --no-optimize -I"$inc" --shared "$out/dsp.c" bench/imath.cpp bench/stl.cpp -o "$out/before.dylib"
"$out/compare" "$out/native.dylib" "$out/before.dylib"
