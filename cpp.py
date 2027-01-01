"""C++-specific lowering helpers. The generated code has no C++ runtime dependency."""
import re
from clang_tree import walk


def unwrapped(n):
    while n['kind'] in ('ExprWithCleanups', 'CXXBindTemporaryExpr', 'MaterializeTemporaryExpr',
                        'ImplicitCastExpr', 'ParenExpr'):
        n = n['inner'][0]
    return n


def vector_element(t):
    m = re.fullmatch(r'(?:const )?std::(?:__\w+::)?vector<([^,<>]+)>', t)
    return m.group(1) if m else None


def exception_type(t):
    name = re.sub(r'^(?:const )?|[ &]+$', '', t).replace('std::__1::', 'std::')
    supported = {'int': 'ThrownInt', 'std::invalid_argument': 'InvalidArgument',
                 'std::out_of_range': 'OutOfRange', 'std::runtime_error': 'RuntimeError',
                 'std::logic_error': 'LogicError'}
    if name not in supported:
        raise ValueError('unsupported exception type ' + name)
    return supported[name]


def effects(node, resolve, errors):
    """Compute exceptions that can escape a statement, respecting handlers."""
    k, items = node.get('kind'), node.get('inner', [])
    if k == 'CXXTryStmt':
        escaping = effects(items[0], resolve, errors)
        handlers = set()
        for catch in items[1:]:
            param, body = catch['inner']
            if param:
                escaping.discard(exception_type(param['type']['qualType']))
            else:
                escaping.clear()
            handlers |= effects(body, resolve, errors)
        return escaping | handlers
    result = set()
    if k == 'CXXThrowExpr':
        if not items:
            raise ValueError('rethrow is unsupported')
        result.add(exception_type(items[0]['type']['qualType']))
    if k in ('CallExpr', 'CXXMemberCallExpr'):
        result.update(errors.get(resolve(node), ()))
    for child in items:
        result |= effects(child, resolve, errors)
    return result


def exceptions(functions):
    errors = {}
    while True:
        changed = False
        for fn in functions:
            found = effects(fn.body, fn.resolve_call, errors)
            if found != errors.get(fn.name, set()):
                errors[fn.name] = found
                changed = True
        if not changed:
            break
    tags = set()
    for fn in functions:
        fn.errors = errors
        for n in walk(fn.body):
            if n.get('kind') == 'CXXThrowExpr':
                tags.add(exception_type(n['inner'][0]['type']['qualType']))
    return [f'priv struct {tag} {{ value: i32 }}' for tag in sorted(tags)]
