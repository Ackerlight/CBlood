"""Recognize a static enum -> function map initialized exclusively with literal pairs."""
from cpp import unwrapped


def kids(n):
    return n.get('inner', [])


def require(condition):
    if not condition:
        raise ValueError('unsupported callback registry shape')


def child(n):
    require(len(kids(n)) == 1)
    return kids(n)[0]


def ref(n):
    r = unwrapped(n).get('referencedDecl')
    require(r)
    return r


def method(n, table, name, arity):
    n = unwrapped(n)
    require(n.get('kind') == 'CXXMemberCallExpr' and len(kids(n)) == arity+1)
    member = kids(n)[0]
    require(member.get('name') == name and ref(child(member))['id'] == table)
    return kids(n)[1:]


def recognize(unit, node):
    signature = node['type']['qualType'].split('(',1)[0].strip()
    if unit.aliases.get(signature) != {'double (*)(double)'}:
        return None
    params = [x for x in kids(node) if x['kind']=='ParmVarDecl']
    require(len(params)==1)
    enum = params[0]['type']['qualType']
    require(enum in unit.enums)
    values = unit.enums[enum]
    body = next(x for x in kids(node) if x['kind']=='CompoundStmt')
    require(len(kids(body))==4)
    decl, guard, find, ret = kids(body)
    table = child(decl)
    require(table.get('storageClass')=='static' and table['type']['qualType']==f'std::map<{enum}, {signature}>')
    require(child(table)['kind']=='CXXConstructExpr' and not kids(child(table)))
    ident = table['id']
    require(guard['kind']=='IfStmt' and len(kids(guard))==2)
    method(kids(guard)[0],ident,'empty',0)
    pairs = {}
    for stmt in kids(kids(guard)[1]):
        pair = unwrapped(method(stmt,ident,'insert',1)[0])
        require(pair['kind']=='CallExpr' and len(kids(pair))==3)
        make, key, fn = kids(pair)
        require(ref(make)['name']=='make_pair')
        key,fn = ref(key),ref(fn)
        require(key['id'] in values and fn['type']['qualType']=='double (double)')
        require(fn['id'] in unit.names)
        pairs.setdefault(values[key['id']],unit.names[fn['id']])
    iterator = child(find)
    query = method(child(iterator),ident,'find',1)[0]
    require(ref(query)['id']==params[0]['id'])
    require(ret['kind']=='ReturnStmt')
    ternary = unwrapped(child(ret))
    require(ternary['kind']=='ConditionalOperator')
    condition, miss, hit = kids(ternary)
    require(unwrapped(miss)['kind']=='CXXNullPtrLiteralExpr' and unwrapped(hit).get('name')=='second')
    require(condition['kind']=='CXXOperatorCallExpr' and len(kids(condition))==3)
    eq, it, end = kids(condition)
    require(ref(eq)['name']=='operator==' and ref(it)['id']==iterator['id'])
    method(end,ident,'end',0)
    arrow = child(unwrapped(hit))
    require(arrow['kind']=='CXXOperatorCallExpr' and len(kids(arrow))==2)
    require(ref(kids(arrow)[0])['name']=='operator->' and ref(kids(arrow)[1])['id']==iterator['id'])
    require(pairs)
    return pairs


def render(name, pairs, aliases):
    service = 'Addresses_' + name
    typ = 'std.ffi.CFn<fn(f64) -> f64>'
    lines = ['extern service ' + service + ' {']
    for value,target in pairs.items():
        actual = (aliases or {}).get(target,target)
        lines.append(f'    @c_symbol("{actual}") fn slot{value}() -> {typ}')
    lines += ['}', f'@export("{name}")',
              f'pub fn lookup_{name}(key: i32) -> Option<{typ}> needs {{ {service} }} {{',
              '    match key {']
    for value in pairs:
        lines.append(f'        {value} => .Some({service}.slot{value}()),')
    lines += ['        _ => .None,','    }','}']
    return '\n'.join(lines)
