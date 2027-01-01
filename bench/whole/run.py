"""Build pinned whole-library fixtures and swap each dyld image under the same client."""
from array import array
from pathlib import Path
import hashlib
import math
import os
import statistics
import subprocess
import sys

here = Path(__file__).resolve().parent
root = here.parents[1]
out = root / 'bin/whole'
artifacts = Path(os.environ.get('CBLOOD_ARTIFACTS', out / 'artifacts')).resolve()
out.mkdir(parents=True, exist_ok=True)
sources = {
    'ah': ('warrenm/AHEasing','82d85f7183e207bf4405d427a723a8a85406ddf4','AHEasing'),
    'kalman': ('denyssene/SimpleKalmanFilter','fc29b517874b40f9bd8f802f3cb2579ccc651855','src'),
    'wc': ('blender/blender','b7eecff4f6e3cec86c355b08c2606477440f3d35','extern/wcwidth'),
    'pen': ('jesusgollonet/ofpennereasing','f8100c29dc9ab7e91ad8c007a6f10edeaeadd082','PennerEasing'),
    'ease': ('nicolausYes/easing-functions','3649275f03fba58ef5ed63aa1db215c72a308b7c','src')
}
# Expected external symbols, observations, tolerance and repetitions per sample.
cases = {'ah':(31,31*4097,1e-12,12), 'kalman':(8,65536*3,1e-5,8),
         'wc':(4,2*0x110000+64*66*2,0,1),'pen':(34,34*4097*2,2e-6,6),
         'ease':(31,30*4097,1e-12,12)}


def run(*cmd, **opts):
    return subprocess.check_output(cmd, **opts)


def checkout(key):
    project, revision, folder = sources[key]
    checkout = out/key
    if key == 'wc':
        if not os.environ.get('BLENDER_SRC'):
            raise RuntimeError('Set BLENDER_SRC to the Blender checkout in bench/whole/README.md')
        checkout = Path(os.environ['BLENDER_SRC']).resolve()
    elif not checkout.exists():
        run('git','init','-q',checkout)
        run('git','-C',checkout,'fetch','-q','--depth=1',f'https://github.com/{project}.git',revision)
        run('git','-C',checkout,'checkout','-q','--detach','FETCH_HEAD')
    if run('git','-C',checkout,'rev-parse','HEAD').decode().strip()!=revision:
        raise RuntimeError(f'expected {checkout} at {revision}')
    if run('git','-C',checkout,'status','--porcelain','--',folder):
        raise RuntimeError(f'expected clean source tree under {checkout/folder}')
    return checkout/folder


def symbols(lib):
    return {line.split()[-1] for line in run('nm','-gU',lib).decode().splitlines() if line.strip()}


def observations(client):
    result = array('d')
    result.frombytes(run(client))
    return result


def measure(key):
    expected,count,tolerance,reps = cases[key]
    src = checkout(key)
    work = artifacts/key
    work.mkdir(parents=True,exist_ok=True)
    cpp = key in ('pen','kalman','ease')
    ext = '.cpp' if cpp else '.c'
    inputs = sorted(src.glob('*'+ext))
    if len(inputs) != (11 if key=='pen' else 1):
        raise RuntimeError(f'unexpected translation unit list: {inputs}')
    name = 'lib'+key+'.dylib'
    lib = work/name
    old, new = work/'original'/name, work/'blood'/name
    for d in [old.parent,new.parent]: d.mkdir(exist_ok=True)
    client = work/'client'
    cc = ['clang++','-std=c++17'] if cpp else ['clang','-std=c11']
    include = []
    if key == 'kalman':
        (work/'Arduino.h').write_text('// No Arduino APIs referenced on this host.\n')
        include = ['-I',work]
    with (work/'build.log').open('w') as log:
        run(*cc,'-O3','-dynamiclib',*include,*inputs,'-Wl,-install_name,@rpath/'+name,'-o',old,stderr=log)
        run(*cc,'-O3','-I',src,here/(key+ext),old,'-Wl,-rpath,@loader_path','-o',client,stderr=log)
        math_flags = ['--fast-math'] if os.environ.get('CBLOOD_FAST_MATH') == '1' else []
        run(root/'cblood',*math_flags,'--fp-contract','on','--shared','--save-blood',work/'native.blood',*include,*inputs,'-o',new,stderr=log)
    original, replacement = symbols(old),symbols(new)
    (work/'original.nm').write_text('\n'.join(sorted(original))+'\n')
    (work/'blood.nm').write_text('\n'.join(sorted(replacement))+'\n')
    if len(original)!=expected or original-replacement:
        raise RuntimeError(f'{key}: {len(original)} originals, missing {original-replacement}')
    imported = {line.split()[-1] for line in run('nm','-u',client).decode().splitlines() if line.strip()}
    if original - imported:
        raise RuntimeError(f'client missing imports {original-imported}')
    if any(not x.startswith('_blood_') for x in replacement-original):
        raise RuntimeError(f'unexpected exports: {replacement-original}')
    for path in (old,new):
        if run('otool','-D',path).decode().splitlines()[1] != '@rpath/'+name:
            raise RuntimeError('install name mismatch')
    if '@rpath/'+name not in run('otool','-L',client).decode():
        raise RuntimeError('client did not link to fixture library')
    dependencies = run('otool','-L',new).decode()
    (work/'dependencies.txt').write_text(dependencies)
    if any(not x.strip().startswith('/usr/lib/libSystem.') for x in dependencies.splitlines()[2:]):
        raise RuntimeError('unexpected dependency in replacement')
    digest = hashlib.sha256(client.read_bytes()).digest()
    def swap(path):
        tmp = work/'next'
        tmp.unlink(missing_ok=True)
        tmp.symlink_to(path.relative_to(work))
        tmp.replace(lib)
    swap(old)
    reference = observations(client)
    swap(new)
    actual = observations(client)
    if len(reference)!=count or len(actual)!=count:
        raise RuntimeError('unexpected number of observations')
    peak, mismatch, changed = 0,0,0
    for a,b in zip(reference,actual):
        err = abs(a-b)
        peak = max(peak,err)
        changed += a!=b
        mismatch += not math.isfinite(err) or err>tolerance*(1+abs(a))
    print(key, len(inputs),'units,',len(original),'symbols,',count,'observations,',
          changed,'different, peak',peak,'outside tolerance',mismatch,flush=True)
    if mismatch:
        for i,(a,b) in enumerate(zip(reference,actual)):
            if not math.isfinite(a-b) or abs(a-b)>tolerance*(1+abs(a)):
                print('first mismatch',i,a,b,flush=True)
                break
        return False
    times = {old:[],new:[]}
    pairs = int(os.environ.get('CBLOOD_PAIRS', '12'))
    if pairs < 2 or pairs % 2:
        raise ValueError('CBLOOD_PAIRS must be positive and even')
    for trial in range(pairs):
        for path in ((new,old) if trial%2 else (old,new)):
            swap(path)
            times[path].append(float(run(client,str(reps))))
    swap(new)
    if hashlib.sha256(client.read_bytes()).digest()!=digest:
        raise RuntimeError('client changed')
    (work/'times.csv').write_text('clang_ns,blood_ns\n'+''.join(f'{a},{b}\n' for a,b in zip(times[old],times[new])))
    c,b = (statistics.median(times[p]) for p in (old,new))
    print(f'{key} Clang {c:.3f} ns/call Blood {b:.3f} ns/call ratio {b/c:.3f}',flush=True)
    return True


if __name__=='__main__':
    if sys.platform!='darwin':
        sys.exit('This loader and symbol check requires macOS.')
    if sys.argv[1:] == ['--prepare']:
        for key in sources:
            print(key, checkout(key))
        sys.exit(0)
    for key in sys.argv[1:]:
        if key not in sources:
            sys.exit('Expected --prepare or library names: ' + ', '.join(sources))
    results = [measure(key) for key in (sys.argv[1:] or sources)]
    sys.exit(0 if all(results) else 1)
