"""Conservative AST recognition for floating-point maps, reductions and scalar leaves."""
from clang_tree import walk


class Skip(Exception):
    """Use the ordinary lowering for any unrecognized shape."""


def need(ok):
    if not ok:
        raise Skip()


def kids(n):
    return n.get('inner', [])


def only(n):
    need(len(kids(n)) == 1)
    return kids(n)[0]


def bare(n):
    while n.get('kind') in ('ParenExpr', 'ImplicitCastExpr') and n.get('castKind') in (None, 'NoOp', 'LValueToRValue'):
        n = only(n)
    return n


def ref(n):
    ident = bare(n).get('referencedDecl', {}).get('id')
    need(ident is not None)
    return ident


def type_name(n):
    typ = n.get('type', {})
    return typ.get('desugaredQualType', typ.get('qualType', '')).removeprefix('const ')


def returned(fn):
    stmt = only(fn.body)
    need(stmt.get('kind') == 'ReturnStmt')
    return only(stmt)


def array(n, index):
    n = bare(n)
    need(n.get('kind') == 'ArraySubscriptExpr' and ref(kids(n)[1]) == index)
    return ref(kids(n)[0])


class Formula:
    """Inline a small tree of pure, homogeneous FP expressions. No reassociation."""
    def __init__(self, dtype, index=None):
        self.dtype = dtype
        self.index = index
        self.lanes = 4 if dtype == 'f32' else 2
        self.prefix = f'std.simd.{dtype}x{self.lanes}' if index else None
        self.inputs = []
        self.steps = {}
        self.cost = 0

    def operation(self, text):
        if self.prefix and 'LANE' in text:
            return self.steps.setdefault(text, f'op{len(self.steps)}xLANE')
        return text

    def broadcast(self, v):
        return f'{self.prefix}.splat({v})' if self.prefix else v

    def lower(self, fn, n, env):
        self.cost += 1
        need(self.cost < 90)
        n = bare(n)
        k = n.get('kind')
        op = n.get('opcode')
        args = kids(n)
        cmp = op in ('<', '>', '<=', '>=')
        if not cmp:
            need(type_name(n) == ('float' if self.dtype == 'f32' else 'double'))
        if k == 'DeclRefExpr':
            need(ref(n) in env)
            return env[ref(n)]
        if k == 'ArraySubscriptExpr' and self.index:
            ident = array(n, self.index)
            need(ident in fn.vars and fn.vars[ident] in fn.addresses)
            if ident not in self.inputs:
                self.inputs.append(ident)
            return f'chunk{self.inputs.index(ident)}[LANE]'
        if k == 'FloatingLiteral':
            return self.broadcast(fn.expr(n))
        if k in ('ImplicitCastExpr', 'CStyleCastExpr', 'CXXStaticCastExpr', 'CXXFunctionalCastExpr'):
            if n['castKind'] == 'IntegralToFloating' and only(n).get('kind') == 'IntegerLiteral':
                return self.broadcast(only(n)['value'] + '.0' + self.dtype)
            need(n['castKind'] == 'NoOp')
            return self.lower(fn, only(n), env)
        if k == 'BinaryOperator' and (cmp or op in ('+', '-', '*')):
            a,b = [self.lower(fn, x, env) for x in args]
            return self.operation(f'({a} {op} {b})')
        if k == 'ConditionalOperator':
            need(bare(args[0]).get('opcode') in ('<','>','<=','>='))
            c,a,b = [self.lower(fn, x, env) for x in args]
            if self.prefix:
                return self.operation(f'{self.prefix}.select({c}, {a}, {b})')
            return f'(if {c} {{ {a} }} else {{ {b} }})'
        if k == 'CallExpr':
            target = fn.optimized.get(fn.resolve_call(n))
            need(target and len(args) == 1 + len(target.params) and target.result == self.dtype)
            bound = {p['id']: self.lower(fn, v, env) for p,v in zip(target.params, args[1:])}
            result = self.lower(target, returned(target), bound)
            need(len(result) < 2048)
            return result
        raise Skip()


def scalar_leaf(fn):
    if not fn.optimized or fn.result not in ('f32', 'f64') or fn.node.get('owner'):
        return None
    try:
        dtype = 'float' if fn.result == 'f32' else 'double'
        need(all(type_name(p) == dtype for p in fn.params))
        return Formula(fn.result).lower(fn, returned(fn), {p['id']:f'a{i}' for i,p in enumerate(fn.params)})
    except Skip:
        return None


def counted_loop(loop):
    init, _, cond, step, body = kids(loop)
    need(cond.get('opcode') == '<' and step.get('opcode') == '++')
    idx = ref(only(step))
    need(ref(kids(cond)[0]) == idx)
    bound = ref(kids(cond)[1])
    need(type_name(only(step)) == type_name(kids(cond)[1]) and
         type_name(only(step)) in ('int', 'unsigned long', 'unsigned long long'))
    if init:
        decl = only(init)
        need(decl.get('id') == idx and decl.get('kind') == 'VarDecl')
        start = only(decl)
    else:
        start = loop.get('lifted', {})
    while start.get('kind') == 'ImplicitCastExpr':
        start = only(start)
    need(start.get('kind') == 'IntegerLiteral' and start.get('value') == '0')
    if body.get('kind') == 'CompoundStmt':
        body = only(body)
    return idx, bound, body


def vector_loop(fn, loop):
    """Emit a prefix of full, aligned, independent blocks. Original loop handles the rest."""
    if not fn.optimized or fn.contract:
        return
    try:
        idx, bound, body = counted_loop(loop)
        need(idx in fn.vars and bound in fn.vars)
        op = body.get('opcode')
        need(op in ('=', '+='))
        dest, expr = kids(body)
        dtype = {'float':'f32', 'double':'f64'}.get(type_name(dest))
        need(dtype and type_name(dest) == type_name(expr))
        formula = Formula(dtype, idx)
        text = formula.lower(fn, expr, {})
        ids = list(formula.inputs)
        need(0 < len(ids) <= 3)
        if op == '=':
            output = array(dest, idx)
            if output not in ids:
                ids.append(output)
        else:
            need(ref(dest) in fn.vars)
        need(all(x in fn.vars and fn.vars[x] in fn.addresses for x in ids))
        ptr = {x:fn.addresses[fn.vars[x]] for x in ids}
    except Skip:
        return
    size = 4 if len(formula.steps) > 3 or op == '+=' else 8
    width = formula.lanes * size
    count = fn.vars[bound]
    index = fn.vars[idx]
    signed = type_name(only(kids(loop)[3])) == 'int'
    # Lower-half nonzero pointers plus fewer than 2^60 elements guarantee
    # the byte offset cannot overflow a u64. Use checked indexing otherwise.
    guards = [f'{count} >= {width}']
    if not signed:
        guards.append(f'{count} < 1152921504606846976u64')
    guards.extend(p + '.raw() != 0u64' for p in ptr.values())
    guards.append('((' + ' | '.join(p+'.raw()' for p in ptr.values()) + ') & 9223372036854775823u64) == 0u64')
    if op == '=':
        dst = ptr[output]
        for src in formula.inputs:
            if src != output:
                # Forward writes may read earlier stores. Preserve those dependencies.
                guards.append(f'({dst}.raw() <= {ptr[src]}.raw() || {dst}.raw() - {ptr[src]}.raw() >= {16*size}u64)')
    fn.emit('if ' + ' && '.join(guards) + ' {')
    fn.depth += 1
    fn.emit(f'let whole = {count}.to_u64() / {width}u64' if signed
            else f'let whole = {count} / {width}u64')
    fn.emit('for block in 0..whole {')
    fn.depth += 1
    for i,x in enumerate(ids):
        fn.emit(f'let blocks{i}: std.ffi.MutPtr<[simd<{dtype}, {formula.lanes}>; {size}]> = std.ffi.MutPtr.from_raw({ptr[x]}.raw() + block * {size*16}u64)')
    for i in range(len(formula.inputs)):
        fn.emit(f'let chunk{i} = blocks{i}.read()')
    for expression, name in formula.steps.items():
        for i in range(size):
            fn.emit(f'let {name} = {expression}'.replace('LANE', str(i)))
    values = [text.replace('LANE', str(i)) for i in range(size)]
    if op == '=':
        fn.emit(f'blocks{ids.index(output)}.write([' + ', '.join(values) + '])')
    else:
        # Keep the source's exact order of additions, including roundoff.
        for i,value in enumerate(values):
            for lane in range(formula.lanes):
                fn.emit(f'let term{i}x{lane} = {formula.prefix}.lane({value}, {lane})')
        for i in range(size):
            for lane in range(formula.lanes):
                fn.emit(f'{fn.vars[ref(dest)]} += term{i}x{lane}')
    fn.depth -= 1
    fn.emit('}')
    end = f'(whole * {width}u64)'
    fn.emit(index + ' = ' + (end + '.to_i32()' if signed else end))
    fn.depth -= 1
    fn.emit('}')


def rank_return(fn, sort, ret):
    """Fuse a terminal std::sort(v.begin(),v.end()); return v[k]; on local int vectors."""
    if not fn.optimized or fn.result != 'i32' or sort.get('kind') != 'CallExpr' or ret.get('kind') != 'ReturnStmt':
        return False
    try:
        need(len(kids(sort)) == 3 and fn.callee(kids(sort)[0])['name'] == 'sort')
        get = bare(only(ret))
        need(get.get('kind') == 'CXXOperatorCallExpr' and len(kids(get)) == 3)
        operator, obj, rank = kids(get)
        need(fn.callee(operator)['name'] == 'operator[]')
        need(type_name(obj) in ('std::vector<int>', 'std::__1::vector<int>'))
        var = fn.vars.get(ref(obj))
        need(var and fn.call(sort) == var + '.sort()')
        # The index must be independent of the sorted contents.
        for n in walk(rank):
            need(n.get('kind') in ('IntegerLiteral','BinaryOperator','DeclRefExpr','ImplicitCastExpr','ParenExpr'))
            if n.get('kind') == 'DeclRefExpr':
                need(type_name(n) in ('int','unsigned int','unsigned long','unsigned long long'))
    except Skip:
        return False
    fn.emit(f'return cpp_rank({var}, {fn.expr(rank)})')
    return True


def interval_search(fn, record):
    """Match the entire lowered helper, modulo local and field names.

    Only specialize an already lowered private function. A different control
    flow, comparison, conversion or side effect must keep the original call.
    """
    import re
    if fn.public or not fn.lines or fn.result != 'i32' or len(record['fields']) != 2:
        return False
    if [fn.param_type(p) for p in fn.params] != ['u32', '[' + record['native'] + ']', 'i32']:
        return False
    if any(type_name(field) != 'int' for field in record['fields']):
        return False
    first, last = ('m_' + f['name'] for f in record['fields'])
    body = re.sub(r'\bv([0-4])_\w+', r'v\1', '\n'.join(fn.lines[3:]))
    expected = f"""
    let v0 = a0
    let v1 = a1
    let v2 = a2
    let v3: i32 = 0i32
    if ((v0 < (v1[(0i32).to_u64()].{first}).to_u32()) || (v0 > (v1[(v2).to_u64()].{last}).to_u32())) {{
        return 0i32
    }}
    while (v2 >= v3) {{
        let v4: i32 = ((v3 + v2) / 2i32)
        if (v0 > (v1[(v4).to_u64()].{last}).to_u32()) {{
            v3 = (v4 + 1i32)
        }} else {{
            if (v0 < (v1[(v4).to_u64()].{first}).to_u32()) {{
                v2 = (v4 - 1i32)
            }} else {{
                return 1i32
            }}
        }}
    }}
    return 0i32
}}"""
    return body.split() == expected.split()


def interval_index(name, rows):
    """Build a bounded two-level bitmap with shared identical 256-bit pages."""
    ranges = []
    for row in rows:
        if len(kids(row)) != 2 or any(v['kind'] != 'IntegerLiteral' for v in kids(row)):
            return None
        lo, hi = (int(v['value']) for v in kids(row))
        if not 0 <= lo <= hi < 2**21 or (ranges and lo <= ranges[-1][1]):
            return None
        ranges.append((lo, hi))
    if len(ranges) < 16:
        return None
    limit = ranges[-1][1]
    pages = [0] * (1 + (limit >> 8))
    for lo, hi in ranges:
        while lo <= hi:
            end = min(hi, lo | 255)
            pages[lo >> 8] |= ((1 << (end - lo + 1)) - 1) << (lo & 255)
            lo = end + 1
    unique = {}
    indices = [unique.setdefault(page, len(unique)) for page in pages]
    if len(unique) > 256:
        return None
    words = [(page >> shift) & (2**64 - 1) for page in unique for shift in range(0,256,64)]
    def array(label, values, typ):
        lines = [', '.join(str(v)+typ for v in values[i:i+12]) for i in range(0,len(values),12)]
        return f'priv const {label}_{name}: [{typ}; {len(values)}] = [\n    ' + ',\n    '.join(lines) + '\n]'
    return f"""{array('PAGES', indices, 'u8')}
{array('BITS', words, 'u64')}
priv fn lookup_{name}(x: u32) -> i32 {{
    if x > {limit}u32 {{ return 0i32 }}
    let page = PAGES_{name}[(x >> 8u32).to_u64()].to_u64()
    let word = BITS_{name}[page * 4u64 + ((x >> 6u32) & 3u32).to_u64()]
    return ((word >> (x & 63u32).to_u64()) & 1u64).to_i32()
}}"""


def classifier(fn):
    """Prove an integer classifier only tests scalar inputs and validated bitmaps."""
    if (not fn.indexed or fn.node.get('owner') or fn.result != 'i32' or
            [fn.param_type(p) for p in fn.params] != ['u32']):
        return False

    def safe(n):
        k = n.get('kind')
        if k == 'VarDecl':
            return fn.vars.get(n['id']) in fn.indexed
        if k == 'CallExpr':
            if n['id'] in fn.index_calls:
                return safe(kids(n)[1])
            target = fn.optimized.get(fn.resolve_call(n))
            return bool(target and target.classifier and safe(kids(n)[1]))
        if k == 'DeclRefExpr':
            return n['referencedDecl']['id'] == fn.params[0]['id']
        if k == 'ImplicitCastExpr':
            if n['castKind'] not in ('IntegralCast','LValueToRValue','NoOp','IntegralToBoolean'):
                return False
        elif k in ('UnaryOperator','BinaryOperator'):
            if n.get('opcode') not in ('+', '-', '==', '!=', '<', '>', '<=', '>=', '&&', '||'):
                return False
        elif k not in ('DeclStmt','CompoundStmt','IntegerLiteral','IfStmt','ReturnStmt','ParenExpr'):
            return False
        return all(safe(c) for c in kids(n))
    return safe(fn.body)


def math_tables():
    """Build values for the native Blood range reductions at translation time."""
    import math
    import struct

    def bits(value):
        return struct.unpack('>Q', struct.pack('>d', value))[0]

    def table(name, typ, values):
        entries = [str(v) + typ for v in values]
        lines = [', '.join(entries[i:i+4]) for i in range(0, len(entries), 4)]
        return f'priv const {name}: [{typ}; {len(entries)}] = [\n    ' + ',\n    '.join(lines) + '\n]'

    # Reflect the first quadrant to keep exact zeros and symmetry.
    quarter = [math.sin(i * math.pi / 256) for i in range(129)]
    half = quarter + quarter[-2:0:-1]
    wave = half + [-v for v in half] + quarter[:-1]
    # Pre-subtract fractional index bits. One wrapping add then applies
    # the signed integer exponent directly to the IEEE-754 encoding.
    powers = (bits(2**(i/512)) - (i << 43) for i in range(512))
    return (table('POWERS', 'u64', powers) + '\n' +
            table('SINES', 'f64', wave))


def contraction_order(fn, operands, math_builtin):
    """Prefer fusing the deeper product in a pure scalar sum of products.

    In a*b + abs(x-y)*q the first multiply can overlap the difference.
    Contracting a*b instead would put both multiplies after the difference.
    Only use this under explicit fast math since it changes rounding.
    """
    default = (0, 1)
    left, right = map(bare, operands)
    if left.get('opcode') != '*' or right.get('opcode') != '*':
        return default

    def depth(node):
        need('volatile' not in type_name(node))
        k = node['kind']
        if k == 'BinaryOperator':
            need(node['opcode'] in ('+', '-', '*', '/'))
            return 1 + max(map(depth, kids(node)))
        if k == 'CallExpr':
            need(not fn.resolve_call(node))
            ref = fn.callee(kids(node)[0])
            need(math_builtin(fn.unit.names.get(ref['id'], {})) == 'abs')
            return 1 + depth(kids(node)[1])
        if k in ('ParenExpr', 'ImplicitCastExpr'):
            return depth(only(node))
        if k == 'MemberExpr':
            need(only(node)['kind'] == 'CXXThisExpr')
        else:
            need(k in ('DeclRefExpr', 'FloatingLiteral', 'IntegerLiteral'))
        return 0

    try:
        return (1, 0) if depth(right) > depth(left) else default
    except Skip:
        return default
