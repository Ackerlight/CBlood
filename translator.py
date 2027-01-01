"""Lower Clang's typed AST to a single native Blood package (64-bit hosts)."""
import json
import platform
from pathlib import Path
import re
import sys

from clang_tree import Dump, walk
import optimize
import registry
from cpp import exception_type, exceptions, unwrapped, vector_element


class Unsupported(ValueError):
    pass


SCALARS = {
    'void': '', 'bool': 'bool', '_Bool': 'bool', 'float': 'f32', 'double': 'f64',
    'char': 'i8', 'signed char': 'i8', 'unsigned char': 'u8', 'char32_t': 'u32',
    'short': 'i16', 'unsigned short': 'u16', 'int': 'i32', 'unsigned int': 'u32',
    'long': 'i64', 'unsigned long': 'u64', 'long long': 'i64',
    'unsigned long long': 'u64', 'size_t': 'u64', 'ptrdiff_t': 'i64',
}
if sys.platform == 'win32':  # LLP64, pointers and long long remain 64-bit.
    SCALARS.update({'long': 'i32', 'unsigned long': 'u32'})
for bits in (8, 16, 32, 64):
    SCALARS[f'int{bits}_t'] = f'i{bits}'
    SCALARS[f'uint{bits}_t'] = f'u{bits}'


def kind(node):
    return node.get('kind', '')


def children(node):
    return node.get('inner', [])


def spelling(node):
    t = node['type']
    return t.get('desugaredQualType', t['qualType'])


def blood_type(name):
    name = ' '.join(re.sub(r'\b(const|restrict|__restrict)\b', '', name).split())
    if name in SCALARS:
        return SCALARS[name]
    if name.endswith('*') and name.count('*') == 1:
        base = blood_type(name[:-1])
        if base:
            return f'Option<std.ffi.MutPtr<{base}>>'
    raise Unsupported(f'unsupported type {name!r}')


def typ(node):
    return blood_type(spelling(node))


def truth(value, t):
    if t == 'bool':
        return value
    if t.startswith('Option'):
        return f'present({value})'
    zero = '0.0' if t.startswith('f') else '0'
    return f'({value} != {zero}{t})'


def convert(value, src, dst):
    if src == dst:
        return value
    if dst == 'bool':
        return truth(value, src)
    if 'Option' in src + dst or not dst or not src:
        raise Unsupported(f'conversion from {src} to {dst}')
    if src == 'bool':
        return f'(if {value} {{ 1{dst} }} else {{ 0{dst} }})'
    return f'({value}).to_{dst}()'


def symbol(node):
    name = node.get('mangledName', '')
    if sys.platform == 'darwin':
        name = name.removeprefix('_')
    # The generated command entry is internal and never exported by name.
    if sys.platform == 'win32' and name.startswith('?cblood_eval@@') and node.get('command_entry'):
        return 'cblood_eval'
    if not re.fullmatch('[A-Za-z_][A-Za-z_0-9]*', name):
        raise Unsupported(f'unsupported linker symbol {name!r}')
    return name


def has_body(node):
    return any(kind(x) == 'CompoundStmt' for x in children(node))


def receiver_mode(decl):
    return '' if re.search(r'\) const\b', spelling(decl)) else 'mut '


def record_key(n):
    args = [spelling(x) for x in children(n) if kind(x) == 'TemplateArgument' and 'type' in x]
    return n['name'] + ('<' + ', '.join(args) + '>' if args else '')


class Unit:
    def __init__(self, path, cpp, flags):
        self.path = path
        command = ['clang++' if cpp else 'clang', '-x', 'c++' if cpp else 'c',
                   '-std=c++17' if cpp else '-std=c11', *flags,
                   '-fsyntax-only', '-Xclang', '-ast-dump=json', str(path.resolve())]
        self.names, self.aliases, self.locals = {}, {}, {}
        self.records, self.owners, self.functions = {}, {}, []
        self.enums, self.registries = {}, {}
        self.lines = path.read_bytes()
        self.dump = Dump(command)
        try:
            for item in self.dump.roots():
                self.declare(item)
            for node, local in self.functions[:]:
                if local:
                    continue
                pairs = registry.recognize(self, node)
                if pairs:
                    self.registries[symbol(node)] = {k:symbol(v) for k,v in pairs.items()}
                    self.functions.remove((node,local))
            # Resolve only functions reachable from the source, including
            # instantiated inline templates in third-party headers.
            for node, _ in self.functions:
                for call in walk(node):
                    ref = call.get('referencedDecl', {})
                    if (ref.get('kind') != 'FunctionDecl' or ref['id'] in self.names
                            or ref.get('name', '').startswith('operator')):
                        continue
                    decl = self.dump.lookup(ref['id'])
                    if not decl:
                        raise Unsupported(f"unresolved declaration {ref.get('name')}")
                    self.names[ref['id']] = decl
                    if has_body(decl) and not intrinsic(decl) and not typ_math(decl):
                        self.functions.append((decl, True))
        finally:
            self.dump.data.close()

    def declare(self, item, local=False, owner=None):
        k = kind(item)
        if item.get('isImplicit'):
            return
        if k == 'EnumDecl' and item.get('name') and not item.get('fixedUnderlyingType'):
            if all(kind(x)=='EnumConstantDecl' and not children(x) for x in children(item)):
                self.enums[item['name']] = {x['id']:i for i,x in enumerate(children(item))}
        elif k in ('TypedefDecl', 'TypeAliasDecl') and item.get('name'):
            self.aliases.setdefault(item['name'], set()).add(spelling(item))
        elif k in ('NamespaceDecl', 'LinkageSpecDecl', 'ExternCContextDecl'):
            for child in children(item):
                self.declare(child, local or (k == 'NamespaceDecl' and not item.get('name')))
        elif k in ('FunctionTemplateDecl', 'ClassTemplateDecl'):
            for child in children(item):
                if kind(child) == 'ClassTemplateSpecializationDecl' or 'mangledName' in child:
                    self.declare(child, local, owner)
        elif k in ('RecordDecl', 'CXXRecordDecl', 'ClassTemplateSpecializationDecl') and item.get('completeDefinition'):
            if not item.get('name') or item.get('bases') or item.get('tagUsed') == 'union':
                raise Unsupported('anonymous class, union or inheritance')
            key = record_key(item)
            if key in self.records:
                raise Unsupported('ambiguous class ' + key)
            fields = [f for f in children(item) if kind(f) == 'FieldDecl']
            if any(f.get('isBitfield') or f.get('mutable') or typ(f).startswith('Option') or typ(f) == 'bool'
                   or any(kind(attr).endswith('Attr') for attr in children(f)) for f in fields):
                raise Unsupported('expected plain numeric fields in ' + key)
            if any(kind(x).endswith('Attr') for x in children(item)):
                raise Unsupported('class layout attributes')
            self.owners[item['id']] = item
            self.records[key] = item
            item['fields'] = fields
            item['ctors'] = {}
            for child in children(item):
                self.declare(child, local, item)
        elif k in ('FunctionDecl', 'CXXMethodDecl', 'CXXConstructorDecl'):
            if item.get('virtual'):
                raise Unsupported('virtual dispatch')
            self.names[item['id']] = item
            if not has_body(item):
                return
            if k != 'FunctionDecl' and item.get('storageClass') != 'static':
                context = item.get('parentDeclContextId')
                if owner is None and context:
                    if context not in self.owners:
                        decl = self.dump.lookup(context)
                        if decl:
                            self.declare(decl)
                    owner = self.owners.get(context)
                previous = self.names.get(item.get('previousDecl'), {})
                if previous.get('storageClass') == 'static':
                    self.functions.append((item, local))
                    return
                if not owner or not owner['fields']:
                    raise Unsupported('class members require a nonempty numeric record')
                item['owner'] = record_key(owner)
                if k == 'CXXConstructorDecl':
                    owner['ctors'][spelling(item)] = symbol(item)
            self.functions.append((item, local or (k == 'FunctionDecl' and item.get('storageClass') == 'static')))
        elif (k == 'VarDecl' and item.get('storageClass') != 'extern') or k in ('CXXDestructorDecl', 'CXXConversionDecl'):
            raise Unsupported(f"{k} {item.get('name', '')}")


def intrinsic(node):
    if node.get('name') in ('min', 'max', 'clamp', 'sort', 'accumulate') and symbol(node).startswith(('_ZSt', '_ZNSt')):
        return node['name']
    return None


class Function:
    def __init__(self, unit, node, name, public, symbols):
        self.unit, self.node, self.name = unit, node, name
        self.public, self.symbols = public, symbols
        self.params = [p for p in children(node) if kind(p) == 'ParmVarDecl']
        self.body = next(p for p in children(node) if kind(p) == 'CompoundStmt')
        if node.get('variadic') or any(kind(p).endswith('Attr') for p in children(node)):
            raise Unsupported(f"attributes or variadic definition on {node['name']}")
        if node['name'] == 'cblood_eval' and spelling(node).startswith('typeof ('):
            self.result = typ(children(children(self.body)[0])[0])
        else:
            result = spelling(node).split('(', 1)[0].strip()
            aliases = unit.aliases.get(result, set())
            self.result = blood_type(next(iter(aliases)) if len(aliases) == 1 else result)
        self.vars = {}
        self.addresses = {}
        self.pending = {}
        self.tables = {}
        self.interval_tables = {}
        self.indexed = set()
        self.index_calls = set()
        self.classifier = False
        self.constants = []
        self.lines = []
        self.depth = 1
        self.loop = []
        self.main = symbol(node) == 'main'
        self.output = 0

    def emit(self, line):
        self.lines.append('    ' * self.depth + line)

    def bind(self, node):
        hint = re.sub('[^A-Za-z0-9_]', '_', node.get('name', ''))
        name = f'v{len(self.vars)}_{hint}'
        self.vars[node['id']] = name
        return name

    def condition(self, node):
        if kind(node) == 'BinaryOperator' and node['opcode'] in ('&&', '||'):
            a, b = children(node)
            if any(mutating(x) for x in walk(b)):
                raise Unsupported('mutation in short-circuited operand')
            return f"({self.condition(a)} {node['opcode']} {self.condition(b)})"
        if kind(node) == 'UnaryOperator' and node['opcode'] == '!':
            return f'(!{self.condition(children(node)[0])})'
        if kind(node) == 'BinaryOperator' and node['opcode'] in ('==', '!=', '<', '<=', '>', '>='):
            return self.expr(node, comparison=True)
        return truth(self.expr(node), typ(node))

    def param_type(self, p):
        m = re.fullmatch(r'const struct (\w+) \*', spelling(p))
        if m and self.node.get('storageClass') == 'static':
            record = self.unit.records.get(m[1])
            if record:
                return '[' + record['native'] + ']'
        return typ(p)

    def constant_table(self, n):
        match = re.fullmatch(r'const struct (\w+)\[(\d+)\]', spelling(n))
        if not match or n.get('storageClass') != 'static' or len(children(n)) != 1:
            return False
        key, size = match.groups()
        record = self.unit.records.get(key)
        if not record or kind(children(n)[0]) != 'InitListExpr':
            return False
        rows = []
        for row in children(children(n)[0]):
            if kind(row) != 'InitListExpr' or len(children(row)) != len(record['fields']):
                raise Unsupported('expected fully initialized struct array')
            fields = [f"m_{f['name']}: {self.expr(v)}" for f,v in zip(record['fields'],children(row))]
            rows.append(record['native'] + ' { ' + ', '.join(fields) + ' }')
        if len(rows) != int(size):
            raise Unsupported('partial struct array')
        name = f'TABLE_{self.name}_{len(self.constants)}'
        self.vars[n['id']] = name
        if self.optimized:
            self.interval_tables[name] = (record, children(children(n)[0]))
        self.tables[n['id']] = ('struct ' + key, size)
        self.constants.append(f"priv const {name}: [{record['native']}; {size}] = [\n    " +
                              ',\n    '.join(rows) + '\n]')
        return True

    def loop_test(self, n):
        # Preserve evaluation order for short-circuited postfix loop tests.
        if n.get('opcode') == '&&':
            for part in children(n):
                self.loop_test(part)
            return
        if n.get('opcode') in ('<','>','<=','>=','==','!='):
            lhs,rhs = children(n)
            if (lhs.get('isPostfix') and lhs.get('opcode') in ('++','--')
                    and kind(children(lhs)[0]) == 'DeclRefExpr' and
                    not any(kind(x) == 'DeclRefExpr' for x in walk(rhs))):
                name = self.expr(children(lhs)[0])
                self.emit(f'let before_{name} = {name}')
                self.assign(lhs)
                self.emit(f"if !(before_{name} {n['opcode']} {self.expr(rhs)}) {{ break }}")
                return
        self.emit('if !(' + self.condition(n) + ') { break }')

    def access(self, node):
        args = children(node)
        if kind(node) == 'ArraySubscriptExpr':
            index = convert(self.expr(args[1]), typ(args[1]), 'u64')
        elif kind(node) == 'UnaryOperator' and node['opcode'] == '*':
            index = '0u64'
        else:
            raise Unsupported(f'assignment target {kind(node)}')
        base = self.expr(args[0])
        return self.addresses.get(base, f'address({base})'), index

    def callee(self, node):
        while kind(node) in ('ImplicitCastExpr', 'ParenExpr'):
            node = children(node)[0]
        ref = node.get('referencedDecl', {})
        if ref.get('kind') not in ('FunctionDecl', 'CXXMethodDecl'):
            raise Unsupported('indirect call')
        return ref

    def resolve_call(self, node):
        n = children(node)[0]
        if kind(node) == 'CXXMemberCallExpr':
            ident = n.get('referencedMemberDecl')
        else:
            ident = self.callee(n)['id']
        decl = self.unit.names.get(ident)
        if decl is None:
            return None
        key = symbol(decl)
        return self.unit.locals.get(key) or self.symbols.get(key)

    def call(self, node):
        callee, *params = children(node)
        if kind(node) == 'CXXMemberCallExpr':
            obj = unwrapped(children(callee)[0])
            name = callee['name']
            if vector_element(spelling(obj)):
                receiver = self.expr(obj)
                if name in ('size', 'empty') and not params:
                    return receiver + ('.len()' if name == 'size' else '.is_empty()')
                if name == 'push_back' and len(params) == 1:
                    return f'{receiver}.push({self.expr(params[0])})'
                raise Unsupported('vector method ' + name)
            member = self.unit.names.get(callee.get('referencedMemberDecl'))
            if member is None:
                raise Unsupported('unknown member ' + name)
            args = [receiver_mode(member) + self.expr(obj)]
        else:
            ref = self.callee(callee)
            decl = self.unit.names.get(ref['id'])
            if decl and not self.resolve_call(node) and (op := typ_math(decl)):
                if len(params) != (2 if op == 'pow' else 1):
                    raise Unsupported('invalid math builtin')
                target = typ(node)
                values = [convert(self.expr(p), typ(p), target) for p in params]
                if op == 'pow' and self.optimized and unwrapped(params[0]).get('value') == '2':
                    op, values = 'exp2', values[1:]
                if self.native_math and op in ('exp2','sin','cos','pow'):
                    if self.fast_math and target == 'f64':
                        if op == 'exp2':
                            return f'fast_exp2({values[0]})'
                        if op in ('sin','cos'):
                            phase = 128 if op == 'cos' else 0
                            return f'fast_trig({values[0]}, {phase}u64)'
                    suffix = 'f' if target == 'f32' else ''
                    return f"NativeMath.{op}{suffix}(" + ', '.join(values) + ')'
                return f"std.{target}.{op}(" + ', '.join(values) + ')'
            builtin = decl and intrinsic(decl)
            if builtin in ('sort', 'accumulate'):
                if len(params) != (2 if builtin == 'sort' else 3):
                    raise Unsupported('custom STL comparator or reduction')
                receivers = []
                for param, method in zip(params, ('begin', 'end')):
                    iterator = unwrapped(param)
                    if kind(iterator) != 'CXXMemberCallExpr' or children(iterator)[0]['name'] != method:
                        raise Unsupported('expected a full vector range')
                    obj = unwrapped(children(children(iterator)[0])[0])
                    if kind(obj) != 'DeclRefExpr' or not vector_element(spelling(obj)):
                        raise Unsupported('expected a local numeric vector')
                    receivers.append(self.expr(obj))
                if receivers[0] != receivers[1]:
                    raise Unsupported('mixed vector range')
                if builtin == 'sort':
                    return receivers[0] + '.sort()'
                if blood_type(vector_element(spelling(obj))) != typ(params[2]) or typ(params[2]) != 'i32':
                    raise Unsupported('accumulate requires int vector and int seed')
                return f'cpp_sum({receivers[0]}, {self.expr(params[2])})'
            if builtin:
                if len(params) != (3 if builtin == 'clamp' else 2):
                    raise Unsupported('STL comparator or initializer list')
                return 'cpp_' + builtin + '(' + ', '.join(map(self.expr, params)) + ')'
            name = ref['name']
            args = []
        fn = self.resolve_call(node)
        if not fn:
            raise Unsupported('missing function body for ' + name)
        args.extend(map(self.expr, params))
        if len(args) == 3 and args[1] in self.interval_tables and fn in self.optimized:
            record, rows = self.interval_tables[args[1]]
            if (args[2] == f'(({len(rows)}u64 - (1i32).to_u64())).to_i32()' and
                    optimize.interval_search(self.optimized[fn], record)):
                table = args[1]
                if table not in self.indexed:
                    index = optimize.interval_index(table, rows)
                    if index:
                        self.constants.append(index)
                        self.indexed.add(table)
                if table in self.indexed:
                    self.index_calls.add(node['id'])
                    return f'lookup_{table}({args[0]})'
        return fn + '(' + ', '.join(args) + ')' + ('?' if self.errors.get(fn) else '')

    def variable(self, n):
        init = children(n)[0]
        element = vector_element(spelling(n))
        if element:
            elem = blood_type(element)
            ctor = unwrapped(init)
            if kind(ctor) != 'CXXConstructExpr' or elem == 'bool' or elem.startswith('Option'):
                raise Unsupported('expected numeric vector construction')
            values = []
            if children(ctor):
                first = children(ctor)[0]
                if kind(first) != 'CXXStdInitializerListExpr':
                    raise Unsupported('expected vector initializer list')
                values = [self.expr(x) for x in children(unwrapped(children(first)[0]))]
            value = '[' + ', '.join(values) + ']' if values else 'Vec.new()'
            self.emit(f'let {self.bind(n)}: Vec<{elem}> = {value}')
            return
        record = self.unit.records.get(spelling(n).removeprefix('const '))
        if record:
            if kind(init) == 'InitListExpr' and len(children(init)) == len(record['fields']):
                fields = [f"m_{p['name']}: {self.expr(x)}" for p,x in zip(record['fields'],children(init))]
                value = record['native'] + ' { ' + ', '.join(fields) + ' }'
            else:
                key = record['ctors'].get(init.get('ctorType', {}).get('qualType'))
                fn = self.unit.locals.get(key) or self.symbols.get(key)
                if not fn or self.errors.get(fn):
                    raise Unsupported('unsupported constructor for ' + spelling(n))
                value = fn + '(' + ', '.join(map(self.expr, children(init))) + ')'
            self.emit(f'let {self.bind(n)} = {value}')
            return
        value = self.expr(init)
        self.emit(f'let {self.bind(n)}: {typ(n)} = {value}')

    def handler(self, items):
        self.emit('try {')
        self.block(items[0])
        self.emit('} catch {')
        self.depth += 1
        for catch in items[1:]:
            param, body = children(catch)
            pattern = '_'
            if param:
                tag = exception_type(param['type']['qualType'])
                pattern = tag + ' { value }'
                if param.get('isUsed') and tag != 'ThrownInt':
                    raise Unsupported('reading standard exception contents')
            self.emit(pattern + ' => {')
            self.depth += 1
            if param and param.get('isUsed'):
                self.emit(f'let {self.bind(param)} = value')
            self.stmt(body)
            self.depth -= 1
            self.emit('},')
        self.depth -= 1
        self.emit('}')

    def expr(self, n, comparison=False):
        k, a, op = kind(n), children(n), n.get('opcode')
        if mutating(n) and kind(a[0]) == 'DeclRefExpr':
            if n.get('isPostfix'):
                raise Unsupported('postfix value outside a loop test')
            self.assign(n)
            return self.expr(a[0])
        if k in ('IntegerLiteral', 'CharacterLiteral', 'FloatingLiteral'):
            value = str(n['value'])
            if k == 'FloatingLiteral' and value.isdigit():
                value += '.0'
            return value + typ(n)
        if k == 'CXXBoolLiteralExpr':
            return str(n['value']).lower()
        if k == 'DeclRefExpr':
            ref = n['referencedDecl']
            if ref['id'] not in self.vars:
                raise Unsupported(f"nonlocal reference {ref.get('name')}")
            return self.vars[ref['id']]
        if k in ('ParenExpr', 'ConstantExpr', 'CXXDefaultInitExpr') and len(a) == 1:
            return self.expr(a[0])
        if k in ('ImplicitCastExpr', 'CStyleCastExpr', 'CXXStaticCastExpr', 'CXXFunctionalCastExpr'):
            if n['castKind'] == 'ArrayToPointerDecay' and a[0].get('referencedDecl', {}).get('id') in self.tables:
                return self.expr(a[0])
            if n['castKind'] == 'LValueToRValue' and spelling(n).startswith('const struct '):
                return self.expr(a[0])
            if n['castKind'] == 'NullToPointer':
                return typ(n) + '.None'
            return convert(self.expr(a[0]), typ(a[0]), typ(n))
        if k in ('CallExpr', 'CXXMemberCallExpr'):
            return self.call(n)
        if k == 'CXXThisExpr':
            return 'obj'
        if k == 'MemberExpr' and (not n.get('isArrow') or kind(a[0]) == 'CXXThisExpr'):
            return self.expr(unwrapped(a[0])) + '.m_' + n['name']
        if k == 'CXXOperatorCallExpr' and len(a) == 3:
            if self.callee(a[0])['name'] == 'operator[]' and vector_element(spelling(a[1])):
                return f'{self.expr(unwrapped(a[1]))}[{self.expr(a[2])}]'
        if k in ('ExprWithCleanups', 'MaterializeTemporaryExpr', 'CXXBindTemporaryExpr'):
            return self.expr(a[0])
        if k == 'ArraySubscriptExpr' or (k == 'UnaryOperator' and op == '*'):
            if k == 'ArraySubscriptExpr' and spelling(n).startswith('const struct '):
                index = convert(self.expr(a[1]), typ(a[1]), 'u64')
                return f'{self.expr(a[0])}[{index}]'
            ptr, idx = self.access(n)
            return f'{ptr}.read_at({idx})'
        if k == 'UnaryOperator':
            if op == '!':
                return convert(f'(!{self.condition(a[0])})', 'bool', typ(n))
            if op in ('-', '~', '+'):
                return '(' + ('' if op == '+' else op) + self.expr(a[0]) + ')'
        if k == 'ConditionalOperator':
            if any(mutating(x) for branch in a[1:] for x in walk(branch)):
                raise Unsupported('mutation in conditional branch')
            return f'(if {self.condition(a[0])} {{ {self.expr(a[1])} }} else {{ {self.expr(a[2])} }})'
        if k == 'BinaryOperator':
            if (self.contract and op in ('+','-') and typ(n) in ('f32','f64')
                    and not any(mutating(x) for x in walk(n))):
                order = (0, 1)
                if self.fast_math and op == '+' and self.node.get('owner'):
                    order = optimize.contraction_order(self, a, typ_math)
                for side in order:
                    product = optimize.bare(a[side])
                    if product.get('opcode') != '*':
                        continue
                    x,y = map(self.expr, children(product))
                    z = self.expr(a[1-side])
                    if op == '-':
                        if side:
                            x = f'(-{x})'
                        else:
                            z = f'(-{z})'
                    return f'std.{typ(n)}.fma({x}, {y}, {z})'
            # The ratio is independent of record padding and target layout.
            if op == '/' and all(x.get('name') == 'sizeof' for x in a) and children(a[0]):
                ident = unwrapped(children(a[0])[0]).get('referencedDecl', {}).get('id')
                if ident in self.tables:
                    record, size = self.tables[ident]
                    if a[1].get('argType', {}).get('qualType') == record:
                        return size + 'u64'
            if op in ('&&', '||'):
                if any(mutating(x) for x in walk(a[1])):
                    raise Unsupported('mutation in short-circuited operand')
                result = f'({self.condition(a[0])} {op} {self.condition(a[1])})'
                return convert(result, 'bool', typ(n))
            if op in ('==', '!=', '<', '>', '<=', '>=', '+', '-', '*', '/', '%',
                      '&', '|', '^', '<<', '>>'):
                left = self.expr(a[0])
                if any(mutating(x) for x in walk(a[1])):
                    # Snapshot the earlier operand before emitting the update.
                    temp = f'saved{len(self.lines)}'
                    self.emit(f'let {temp} = {left}')
                    left = temp
                right = self.expr(a[1])
                if typ(a[0]).startswith('Option'):
                    if op not in ('==', '!=') or a[1].get('castKind') != 'NullToPointer':
                        raise Unsupported('pointer arithmetic or comparison')
                    result = truth(left, typ(a[0]))
                    result = f'(!{result})' if op == '==' else result
                    return result if comparison else convert(result, 'bool', typ(n))
                if op in ('<<', '>>'):
                    right = convert(right, typ(a[1]), typ(a[0]))
                result = f'({left} {op} {right})'
                if op in ('==', '!=', '<', '>', '<=', '>='):
                    return result if comparison else convert(result, 'bool', typ(n))
                return result
        raise Unsupported(f'expression {k} {op or ""}')

    def assign(self, n):
        a, op = children(n), n['opcode']
        dest = a[0]
        while kind(dest) == 'ParenExpr':
            dest = children(dest)[0]
        t = typ(dest)
        if op in ('++', '--'):
            if op == '++' and t.startswith('Option') and kind(dest) == 'DeclRefExpr':
                var = self.expr(dest)
                self.emit(f'{var} = .Some(address({var}).add(1u64))')
                return
            if t.startswith('Option') or t == 'bool':
                raise Unsupported('pointer/bool increment')
            rhs = ('1.0' if t.startswith('f') else '1') + t
            op = op[0] + '='
        else:
            rhs = self.expr(a[1])
        if op != '=':
            calc = blood_type(n['computeResultType']['qualType']) if 'computeResultType' in n else t
            left = convert(self.expr(dest), t, calc)
            if op in ('<<=', '>>='):
                rhs = convert(rhs, typ(a[1]), calc)
            rhs = convert(f'({left} {op[:-1]} {rhs})', calc, t)
        ident = dest.get('referencedDecl', {}).get('id')
        if ident in self.pending and op == '=':
            self.emit(f'let {self.bind(self.pending.pop(ident))}: {t} = {rhs}')
        elif kind(dest) in ('DeclRefExpr', 'MemberExpr', 'CXXOperatorCallExpr'):
            self.emit(f'{self.expr(dest)} = {rhs}')
        else:
            if op != '=' and contains(dest, 'CallExpr'):
                raise Unsupported('side effects in compound assignment address')
            ptr, index = self.access(dest)
            self.emit(f'{ptr}.write_at({index}, {rhs})')

    def block(self, n):
        pending = self.pending.copy()
        self.depth += 1
        self.stmt(n)
        self.depth -= 1
        # A first assignment in a nested block introduces a block-local
        # Blood binding. A sibling branch needs a fresh binding of its own.
        for ident in pending.keys() - self.pending.keys():
            self.vars.pop(ident, None)
        self.pending = pending

    def print_call(self, name, args):
        literal = args[0]
        while kind(literal) in ('ImplicitCastExpr', 'ParenExpr'):
            literal = children(literal)[0]
        if kind(literal) != 'StringLiteral':
            raise Unsupported('output requires a literal format string')
        fmt = json.loads(literal['value'])
        if not fmt.isascii() or '\0' in fmt:
            raise Unsupported('expected ASCII output without embedded NUL')
        pieces = re.split(r'(%(?:%|d|i|u|ld|lu|lld|llu|zu))', fmt) if name == 'printf' else [fmt + '\n']
        values = iter(args[1:])
        text = ''
        for i, part in enumerate(pieces):
            if i % 2 == 0:
                if name == 'printf' and '%' in part:
                    raise Unsupported('unsupported printf format')
                text += json.dumps(part)[1:-1].replace('$', r'\$')
            elif part == '%%':
                text += '%'
            else:
                value = next(values, None)
                if not value or typ(value) not in ('i32', 'u32', 'i64', 'u64'):
                    raise Unsupported('expected integer printf argument')
                var = f'printed{self.output}'
                self.output += 1
                self.emit(f'let {var} = {self.expr(value)}')
                text += '${' + var + '}'
        if next(values, None):
            raise Unsupported('extra print argument')
        self.output += 1
        self.emit(f'std.sys.Stdio.write_out("{text}")?')

    def stmt(self, n):
        k, a, op = kind(n), children(n), n.get('opcode')
        if k in ('', 'NullStmt'):
            return
        if k in ('CompoundStmt', 'DeclStmt'):
            for i, child in enumerate(a):
                if i + 2 == len(a) and optimize.rank_return(self, child, a[i+1]):
                    return
                # C89-style loop variable declared immediately before use.
                if kind(child) == 'DeclStmt' and len(children(child)) == 1 and i+1 < len(a):
                    var = children(child)[0]
                    loop = a[i+1]
                    if (kind(var) == 'VarDecl' and not children(var) and not var.get('storageClass')
                            and kind(loop) == 'ForStmt'):
                        init = children(loop)[0]
                        if (init.get('opcode') == '=' and children(init)[0].get('referencedDecl', {}).get('id') == var['id']
                                and not any(x.get('referencedDecl', {}).get('id') == var['id'] for x in walk(children(init)[1]))):
                            self.emit(f'let {self.bind(var)}: {typ(var)} = {self.expr(children(init)[1])}')
                            loop["lifted"] = children(init)[1]
                            children(loop)[0] = {}
                            continue
                self.stmt(child)
        elif k == 'VarDecl':
            if self.constant_table(n):
                return
            if not a and not n.get('storageClass') and not n.get('tls') and typ(n):
                self.pending[n['id']] = n
                return
            if n.get('storageClass') or len(a) != 1 or n.get('tls'):
                raise Unsupported('expected initialized automatic local ' + n['name'])
            self.variable(n)
        elif k == 'ExprWithCleanups':
            self.stmt(a[0])
        elif k == 'CXXMemberCallExpr':
            self.emit(('let _ = ' if typ(n) else '') + self.expr(n))
        elif k == 'CXXForRangeStmt':
            init, source, _, _, _, _, binding, body = a
            obj = unwrapped(children(children(source)[0])[0])
            var = children(binding)[0]
            if init or not vector_element(spelling(obj)) or '&' in spelling(var):
                raise Unsupported('expected by-value vector iteration')
            self.emit(f'for {self.bind(var)} in {self.expr(obj)} {{')
            self.loop.append({})
            self.block(body)
            self.loop.pop()
            self.emit('}')
        elif k == 'CXXTryStmt':
            self.handler(a)
        elif k == 'CXXThrowExpr':
            tag = exception_type(a[0]['type']['qualType'])
            if tag != 'ThrownInt' and not (contains(a[0], 'StringLiteral') and not contains(a[0], 'CallExpr')):
                raise Unsupported('expected literal exception message')
            value = self.expr(a[0]) if tag == 'ThrownInt' else '0i32'
            self.emit(f'fail {tag} {{ value: {value} }}')
        elif k == 'ReturnStmt':
            if a and kind(a[0]) == 'ConditionalOperator' and any(mutating(x) for x in walk(a[0])):
                test, yes, no = children(a[0])
                self.emit('if ' + self.condition(test) + ' {')
                self.block({'kind':'ReturnStmt','inner':[yes]})
                self.emit('} else {')
                self.block({'kind':'ReturnStmt','inner':[no]})
                self.emit('}')
                return
            self.emit('return ' + self.expr(a[0]) if a else 'return')
        elif k == 'IfStmt' and len(a) == 2 + int(n.get('hasElse', False)):
            if a[0].get('opcode') in ('==','!=','<','>','<=','>=','||','&&'):
                lhs = unwrapped(children(a[0])[0])
                if (lhs.get('opcode') == '=' and kind(children(lhs)[0]) == 'DeclRefExpr'
                        and typ(lhs) == typ(children(a[0])[0])):
                    self.assign(lhs)
                    children(a[0])[0] = children(lhs)[0]
            self.emit('if ' + self.condition(a[0]) + ' {')
            self.block(a[1])
            if len(a) == 3:
                self.emit('} else {')
                self.block(a[2])
            self.emit('}')
        elif k in ('WhileStmt', 'ForStmt'):
            if k == 'ForStmt':
                init, var, cond, step, body = a
                if var:
                    raise Unsupported('loop condition declaration')
                self.stmt(init)
                optimize.vector_loop(self, n)
            else:
                cond, body = a
                step = {}
            update_test = any(mutating(x) for x in walk(cond))
            self.emit('while ' + (self.condition(cond) if cond and not update_test else 'true') + ' {')
            if update_test:
                self.depth += 1
                self.loop_test(cond)
                self.depth -= 1
            self.loop.append(step)
            self.block(body)
            self.block(step)
            self.loop.pop()
            self.emit('}')
        elif k == 'ContinueStmt':
            self.stmt(self.loop[-1])
            self.emit('continue')
        elif k == 'BreakStmt':
            self.emit('break')
        elif k == 'CompoundAssignOperator' or op in ('=', '++', '--'):
            self.assign(n)
        elif k == 'CallExpr':
            ref = self.callee(a[0])
            if self.main and ref['name'] in ('puts', 'printf') and ref['name'] not in self.symbols:
                self.print_call(ref['name'], a[1:])
            else:
                self.emit(('let _ = ' if typ(n) else '') + self.expr(n))
        else:
            raise Unsupported(f'statement {k} {op or ""}')

    def render(self, unsafe):
        args = [f'a{i}: {self.param_type(p)}' for i, p in enumerate(self.params)]
        values = [f'a{i}' for i in range(len(args))]
        record = self.unit.records.get(self.node.get('owner'))
        ctor = kind(self.node) == 'CXXConstructorDecl'
        if record:
            native = record['native']
            if ctor:
                self.result = native
            else:
                receiver = receiver_mode(self.node) + 'obj'
                args.insert(0, receiver + ': ' + native)
                values.insert(0, receiver)
        signature = '(' + ', '.join(args) + ')' + (' -> ' + self.result if self.result else '')
        self.lines += ['// ' + symbol(self.node), '@overflow(wrap)', '']
        assigned = {unwrapped(children(n)[0]).get('referencedDecl', {}).get('id')
                    for n in walk(self.body) if n.get('opcode') in ('=', '++', '--')}
        for i, p in enumerate(self.params):
            var = self.bind(p)
            self.emit(f'let {var} = a{i}')
            if self.param_type(p).startswith('Option') and p['id'] not in assigned:
                self.addresses[var] = 'ptr' + str(i)
                self.emit(f'let ptr{i} = address({var})')
        if ctor:
            initial = {}
            for item in children(self.node):
                if kind(item) == 'CXXCtorInitializer':
                    if 'anyInit' not in item or contains(item, 'CXXThisExpr'):
                        raise Unsupported('delegating or dependent field initializer')
                    initial[item['anyInit']['name']] = self.expr(children(item)[0])
            # Use a zero placeholder only for scalar fields overwritten at the
            # beginning of the body, before any possible use of the object.
            written = set()
            for stmt in children(self.body):
                if stmt.get('opcode') != '=':
                    break
                lhs, rhs = children(stmt)
                if (kind(lhs) != 'MemberExpr' or kind(children(lhs)[0]) != 'CXXThisExpr'
                        or contains(rhs, 'CXXThisExpr')):
                    break
                written.add(lhs['name'])
            members = []
            for field in record['fields']:
                key = field['name']
                if key not in initial and key in written:
                    t = typ(field)
                    initial[key] = ('0.0' if t.startswith('f') else '0') + t
                if key not in initial:
                    raise Unsupported('missing member initializer for ' + key)
                members.append('m_' + key + ': ' + initial[key])
            self.emit('let obj = ' + native + ' { ' + ', '.join(members) + ' }')
        self.stmt(self.body)
        if ctor:
            self.emit('return obj')
        self.classifier = optimize.classifier(self)
        if self.classifier:
            unsafe = False
        needs = ['std.Unsafe'] if unsafe else []
        math_effect = ' needs { NativeMath }' if self.native_math else ''
        if self.native_math:
            needs.append('NativeMath')
        fails = sorted(self.errors.get(self.name, ()))
        if self.output:
            needs.append('std.sys.Stdio')
            fails.append('std.sys.IoError')
        effects = (' needs { ' + ', '.join(needs) + ' }' if needs else '')
        effects += (' fails { ' + ', '.join(fails) + ' }' if fails else '')
        self.lines[2] = f'priv fn {self.name}{signature}{effects} {{'
        if self.main and (not children(self.body) or kind(children(self.body)[-1]) != 'ReturnStmt'):
            self.emit('return 0i32')
        self.lines.append('}')
        if self.errors.get(self.name) and (self.public or self.main or self.node['name'] == 'cblood_eval'):
            raise Unsupported('exception can escape ABI, catch it inside the translated code')
        if self.public and not self.main:
            call = self.name + '(' + ', '.join(values) + ')'
            if ctor:
                # AArch64 Darwin returns this for complete-object constructors.
                ptr = f'std.ffi.MutPtr<{native}>'
                args.insert(0, 'target: ' + ptr)
                returns_this = sys.platform == 'darwin' and platform.machine() == 'arm64'
                signature = '(' + ', '.join(args) + ')' + (' -> ' + ptr if returns_this else '')
                call = 'target.write(' + call + ')' + ('; return target' if returns_this else '')
            leaf = None if self.contract else optimize.scalar_leaf(self)
            if (not leaf and not ctor and not unsafe and self.aliases is not None and
                    self.optimized and (self.classifier or numeric_body(self))):
                leaf = call
            export = symbol(self.node)
            if leaf and self.aliases is not None:
                # Only proved scalar paths can skip the runtime trap boundary.
                # The retained export roots the callback for Darwin linking.
                target = 'cblood_leaf_' + self.name
                self.aliases[export] = target
                self.lines += [f'@c_fn("{target}", signal_safe: true)',
                               f'priv fn fast_{self.name}{signature}{math_effect} {{', '    ' + leaf, '}']
                export = 'cblood_root_' + self.name
                leaf = f'fast_{self.name}(' + ', '.join(values) + ')'
            self.lines += [f'@export("{export}")', f'pub fn api_{self.name}{signature}{math_effect} {{']
            if leaf:
                self.emit(leaf)
            elif unsafe or ctor:
                self.emit('provide { std.Unsafe } { ' + ('return ' if self.result and not ctor else '') + call + ' }')
            else:
                self.emit(call)
            self.lines.append('}')
            if ctor and 'C1E' in export:
                # Non-inheriting Itanium classes have identical base-object
                # and complete-object constructor bodies.
                base = export.replace('C1E', 'C2E', 1)
                self.lines += [f'@export("{base}")', f'pub fn base_{self.name}{signature}{math_effect} {{',
                               '    provide { std.Unsafe } { ' + call + ' }', '}']
        return '\n'.join(self.constants + self.lines)


def mutating(node):
    return kind(node) == 'CompoundAssignOperator' or node.get('opcode') in ('=', '++', '--')


def numeric_body(fn, visiting=()):
    """Allow bare numeric methods only with scalar data and nontrapping operations."""
    if fn.name in visiting or len(visiting) > 16:
        return False
    if fn.result not in ('f32','f64','') or any(typ(p) not in ('f32','f64') for p in fn.params):
        return False
    for node in walk(fn.body):
        k = kind(node)
        if k in ('DeclStmt','CompoundStmt','IfStmt','ReturnStmt','ConditionalOperator',
                 'DeclRefExpr','CXXThisExpr','MemberExpr','IntegerLiteral','FloatingLiteral','ParenExpr'):
            continue
        if k == 'ImplicitCastExpr' and node['castKind'] in (
                'NoOp','FunctionToPointerDecay','LValueToRValue','FloatingCast','IntegralToFloating'):
            continue
        if k == 'UnaryOperator' and node.get('opcode') == '-' and kind(children(node)[0]) == 'IntegerLiteral':
            continue
        if k in ('CallExpr','CXXMemberCallExpr'):
            target = fn.optimized.get(fn.resolve_call(node))
            if target and (target.proven_numeric or numeric_body(target, visiting + (fn.name,))):
                continue
            if k != 'CallExpr' or target:
                return False
            decl = fn.unit.names.get(fn.callee(children(node)[0])['id'])
            if decl and (typ_math(decl) in ('sqrt','abs') or
                         fn.native_math and typ_math(decl) in ('sin','cos','pow')):
                continue
        if k == 'BinaryOperator' and node.get('opcode') in ('==','!=','<','>','<=','>=','||','&&'):
            continue
        if k in ('VarDecl','UnaryOperator','BinaryOperator','CompoundAssignOperator') and typ(node) in ('f32','f64'):
            continue
        return False
    fn.proven_numeric = True
    return True


def typ_math(decl):
    if (decl.get('name') in ('sin', 'cos', 'sqrt', 'pow', 'fabs','abs') and
            re.match(r'_ZNSt\d+__\w+6__math', symbol(decl))):
        return 'abs' if decl['name'] == 'fabs' else decl['name']
    if not any(kind(p) == 'BuiltinAttr' for p in children(decl)):
        return None
    name = symbol(decl).removeprefix('__builtin_')
    for op in ('sin', 'cos', 'sqrt', 'pow', 'fabs'):
        if name in (op, op+'f'):
            return 'abs' if op == 'fabs' else op
    return None


def contains(node, k):
    return kind(node) == k or any(contains(child, k) for child in children(node))


def translate(units, evaluate=False, library=False, optimize_code=True, aliases=None, contract=False, fast_math=False):
    symbols, functions = {}, []
    for unit in units:
        for node, local in unit.functions:
            if evaluate and node['name'] == 'cblood_eval':
                node['command_entry'] = True
            table = unit.locals if local else symbols
            key = symbol(node)
            if key in table:
                raise Unsupported('duplicate definition ' + key)
            name = 'cb' + str(len(functions)) + '_' + re.sub('[^a-zA-Z0-9_]', '_', node['name'])
            table[key] = name
            functions.append(Function(unit, node, name, not local and not evaluate, symbols))
    if not functions:
        raise Unsupported('no function definitions in input')
    unsafe = any('Option' in f.result or any('*' in spelling(p) for p in f.params)
                 or contains(f.body, 'ArraySubscriptExpr') for f in functions)
    mapping = {f.name:f for f in functions} if optimize_code else {}
    # The service is an effect on the entire package's internal call graph,
    # including constructors. Merely including math.h must not enable it.
    native_math = bool(mapping and aliases is not None and library and any(
        typ_math(f.unit.names.get(f.callee(children(n)[0])['id'], {})) in ('sin','cos','pow')
        for f in functions for n in walk(f.node) if kind(n) == 'CallExpr' and not f.resolve_call(n)))
    for f in functions:
        f.proven_numeric = False
        f.fast_math = fast_math
        f.native_math = native_math
        f.optimized = mapping
        f.aliases = aliases
        f.contract = contract
    parts = ['namespace translated', *exceptions(functions)]
    if native_math:
        parts.append(Path(__file__).with_name('math.blood').read_text().strip())
        if fast_math:
            parts.append(optimize.math_tables())
            parts.append(Path(__file__).with_name('fast_math.blood').read_text().strip())
    if any(intrinsic(n) for u in units for n in u.names.values()):
        parts.append(Path(__file__).with_name('cpp.blood').read_text().strip())
    for i, unit in enumerate(units):
        for j, record in enumerate(unit.records.values()):
            if not record['fields']:
                continue
            record['native'] = f'Record{i}x{j}'
            fields = ', '.join(f"m_{f['name']}: {typ(f)}" for f in record['fields'])
            parts.append('@repr(C) @derive(Copy)\npub struct ' + record['native'] + ' { ' + fields + ' }')
    if unsafe:
        parts.append(Path(__file__).with_name('runtime.blood').read_text().strip())
    entry = None
    for f in functions:
        try:
            parts.append(f.render(unsafe))
        except Unsupported as error:
            loc = f.node['loc']
            line = loc.get('line') or 1 + f.unit.lines[:loc.get('offset', 0)].count(b'\n')
            raise Unsupported(f"{f.unit.path}:{line}: {f.node['name']}: {error}") from error
        if (evaluate and f.node['name'] == 'cblood_eval') or (not evaluate and f.main):
            entry = f
    for unit in units:
        for name, pairs in unit.registries.items():
            if not set(pairs.values()) <= symbols.keys() or evaluate or entry:
                raise Unsupported('callback registry needs all target definitions in library mode')
            parts.append(registry.render(name, pairs, aliases))
    if entry:
        if library or entry.params or not entry.result or 'Option' in entry.result:
            raise Unsupported('expected a zero-argument scalar entry point in executable mode')
        effects = ['std.sys.Host'] if evaluate or entry.output else []
        if unsafe:
            effects.append('std.Unsafe')
        body = [f'let result = {entry.name}()' + ('?' if entry.output else '')]
        if evaluate:
            body += [r'std.sys.Stdio.write_out("$result\n")?', 'return 0']
        else:
            body.append('return result.to_u8()')
        if effects:
            body = ['provide { ' + ', '.join(effects) + ' } {', *['    ' + s for s in body], '}']
        fails = ' fails { std.sys.IoError }' if evaluate or entry.output else ''
        parts.append('pub fn main() -> u8' + fails + ' {\n    ' + '\n    '.join(body) + '\n}')
    elif not any(f.public for f in functions):
        raise Unsupported('no public functions')
    return '\n\n'.join(parts) + '\n', bool(entry)
