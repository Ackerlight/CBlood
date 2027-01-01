"""Run the native CLI and swap a C ABI library under an unchanged client."""
from pathlib import Path
import ctypes
import platform
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
windows = sys.platform == 'win32'
mac = sys.platform == 'darwin'
exe = '.exe' if windows else ''
ext = '.dll' if windows else '.dylib' if mac else '.so'
cb = [sys.executable, str(root/'cblood')]


def run(*cmd):
    print(*cmd, flush=True)
    return subprocess.check_output(cmd, cwd=tmp, text=True).strip()


with tempfile.TemporaryDirectory(prefix='cblood portable ') as tmp:
    print(sys.platform, platform.machine(), flush=True)
    assert ctypes.sizeof(ctypes.c_void_p) == 8
    assert run(*cb, '--version') == 'CBlood ' + (root/'VERSION').read_text().strip()
    assert run(*cb, '-c', '6 * 7') == '42'
    Path(tmp, 'demo.c').write_text('int main(void) { return 0; }\n')
    run(*cb, '--build', 'demo.c', '-o', 'demo' + exe)
    run(str(Path(tmp)/('demo' + exe)))
    Path(tmp, 'value.c').write_text('long adjust(long x) { return x - 7; }\n')
    Path(tmp, 'value.cpp').write_text('extern "C" int blend(int x, int y) { return x*2 + y; }\n')
    source = run(*cb, '--emit-blood', 'value.c', 'value.cpp')
    assert ('a0: i32' if windows else 'a0: i64') in run(*cb, '--emit-blood', 'value.c')
    assert '@export("blend")' in source
    Path(tmp, 'client.c').write_text("""
long adjust(long);
int blend(int, int);
int main(void) {
    for (int i=-1000; i<=1000; ++i) {
        if (adjust(i) != i-7 || blend(i, 4) != i*2+4) return 1;
    }
    return 0;
}
""")
    lib = 'libvalue' + ext
    run('clang', '-O3', *([] if windows else ['-fPIC']), '-c', 'value.c', '-o', 'value.o')
    if windows:
        flags = ['-shared', '-Wl,/export:adjust,/export:blend,/implib:value.lib']
        link = ['value.lib']
    elif mac:
        flags = ['-dynamiclib', '-Wl,-install_name,@rpath/' + lib]
        link = [lib, '-Wl,-rpath,@loader_path']
    else:
        flags = ['-shared', '-fPIC', '-Wl,-soname,' + lib]
        link = [lib, '-Wl,-rpath,$ORIGIN']
    run('clang++', '-O3', *flags, 'value.o', 'value.cpp', '-o', lib)
    client = Path(tmp)/('client' + exe)
    run('clang', 'client.c', *link, '-o', client)
    original = client.read_bytes()
    run(client)
    Path(tmp, lib).rename(Path(tmp, 'original' + ext))
    run(*cb, '--shared', 'value.c', 'value.cpp', '-o', lib)
    run(client)
    assert original == client.read_bytes()
    print('Native C/C++ library swap passed')
