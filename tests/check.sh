#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# --save-blood must not overwrite source through an alias.
cp examples/demo.c "$tmp/input.c"
ln "$tmp/input.c" "$tmp/alias"
if ./cblood --build "$tmp/input.c" --save-blood "$tmp/alias" -o "$tmp/program" 2>"$tmp/error"; then exit 1; fi
grep -q 'separate destination' "$tmp/error"
cmp examples/demo.c "$tmp/input.c"

# Link once against the original library, then replace it without relinking.
clang -std=c11 -fPIC -c examples/buffer.c -o "$tmp/buffer.o"
clang++ -std=c++17 -fPIC -c examples/ops.cpp -o "$tmp/ops.o"
case $(uname -s) in
    Darwin)
        lib=libops.dylib
        flags="-dynamiclib -Wl,-install_name,@rpath/$lib"
        rpath=@loader_path ;;
    Linux)
        lib=libops.so
        flags="-shared -Wl,-soname,$lib"
        rpath='$ORIGIN' ;;
    *) echo 'This test requires macOS or Linux' >&2; exit 1 ;;
esac
clang++ -std=c++17 $flags "$tmp/buffer.o" "$tmp/ops.o" examples/features.cpp -o "$tmp/$lib"
clang++ -std=c++17 -Iexamples tests/client.cpp -L"$tmp" -lops "-Wl,-rpath,$rpath" -o "$tmp/client"
clang++ -std=c++17 -Iexamples tests/features.cpp -L"$tmp" -lops "-Wl,-rpath,$rpath" -o "$tmp/features"
"$tmp/client"
"$tmp/features"
mv "$tmp/$lib" "$tmp/original"
./cblood --shared examples/ops.cpp examples/buffer.c examples/features.cpp -o "$tmp/$lib"
"$tmp/client"
"$tmp/features"
./cblood --static examples/ops.cpp examples/buffer.c -o "$tmp/libops.a"
clang++ -std=c++17 -Iexamples tests/client.cpp "$tmp/libops.a" -o "$tmp/static"
"$tmp/static"

./cblood --emit-blood examples/ops.cpp examples/buffer.c -o "$tmp/source.blood"
grep -q '@export("sum")' "$tmp/source.blood"
if grep -q '@export("plus")' "$tmp/source.blood"; then exit 1; fi
./cblood --build examples/demo.c -o "$tmp/demo"
test "$("$tmp/demo")" = "6! = 720"
test "$(./cblood -c 'factorial(5)' examples/demo.c)" = 120
test "$(printf 'ops::scale(7, 3)\n:quit\n' | ./cblood -i examples/ops.cpp)" = 21
echo 'struct Box { int x; virtual int get() { return x; } };' > "$tmp/bad.cpp"
if ./cblood --emit-blood "$tmp/bad.cpp" > "$tmp/out" 2> "$tmp/log"; then exit 1; fi
test ! -s "$tmp/out"
grep -q 'virtual dispatch' "$tmp/log"
echo 'int throws(int n) { if (n < 0) throw n; return n; }' > "$tmp/bad.cpp"
if ./cblood --emit-blood "$tmp/bad.cpp" > "$tmp/out" 2> "$tmp/log"; then exit 1; fi
grep -q 'exception can escape ABI' "$tmp/log"
./tests/lowering.sh
echo 'CBlood checks passed'
