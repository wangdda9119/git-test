"""자바 파일 1개를 다시 읽어 추가 분석용 사실을 뽑는다(tree-sitter).

뽑는 것
  imports    : import 이름
  strings    : 문자열 식(리터럴, "a" + 변수 + "b" 결합, 같은 변수에 이어 붙인 것(+=, append)) → SQL 후보
  literals   : 낱개 문자열 리터럴(외부 주소·경로 찾기용)
  comments   : 주석(줄 범위, 글)
  decls      : 이름 선언(필드·지역변수·매개변수·메서드·클래스)과 줄
  complexity : 메서드별 순환 복잡도·인지 복잡도·최대 중첩
  refs       : 메서드 안에서 쓴 이름(상수 SQL을 어느 메서드가 쓰는지 잇기용)
특정 프레임워크 이름은 보지 않는다. append 는 자바 표준 StringBuilder/StringBuffer 의 이어 붙이기 메서드 이름이다.
"""
from ..java_facts import _txt, parser, string_value
from .sqlx import VAR

METHOD_NODES = ("method_declaration", "constructor_declaration", "compact_constructor_declaration")
CTRL = {"if_statement", "for_statement", "enhanced_for_statement", "while_statement", "do_statement",
        "catch_clause", "switch_expression", "switch_statement", "ternary_expression"}
NEST_ONLY = {"lambda_expression", "try_statement", "try_with_resources_statement", "synchronized_statement"}
LOOPS = {"for_statement", "enhanced_for_statement", "while_statement", "do_statement"}


def _is_plus(n):
    return n is not None and n.type == "binary_expression" and _txt(n.child_by_field_name("operator")) == "+"


def flatten(n):
    """문자열 식 → (글, 변수 섞임 여부, 리터럴 있음 여부). 리터럴 아닌 조각은 VAR 표지."""
    stack, parts, var, lit = [n], [], False, False
    while stack:
        x = stack.pop()
        if x.type == "string_literal":
            parts.append(string_value(x))
            lit = True
        elif x.type == "parenthesized_expression" and x.named_child_count == 1:
            stack.append(x.named_children[0])
        elif _is_plus(x):
            stack.append(x.child_by_field_name("right"))
            stack.append(x.child_by_field_name("left"))
        else:
            parts.append(" " + VAR + " ")
            var = True
    return "".join(parts), var, lit


def _left_ident(n):
    """a + b + c 의 맨 왼쪽이 식별자면 그 이름."""
    while _is_plus(n):
        n = n.child_by_field_name("left")
    return _txt(n) if n is not None and n.type == "identifier" else None


def _rest_after_left(n):
    """(v + x + y) → x + y 의 글. v 는 맨 왼쪽 식별자."""
    chain = []
    while _is_plus(n):
        chain.append(n.child_by_field_name("right"))
        n = n.child_by_field_name("left")
    txt, var, lit = "", False, False
    for r in reversed(chain):
        t, v, l = flatten(r)
        txt += t
        var |= v
        lit |= l
    return txt, var, lit


def _append_chain(n):
    """v.append(a).append(b) → (v, [a, b]) / new X(a).append(b) → (None, [a, b]). 아니면 None."""
    args = []
    x = n
    while x is not None and x.type == "method_invocation":
        if _txt(x.child_by_field_name("name")) != "append":
            return None
        al = x.child_by_field_name("arguments")
        a = [c for c in al.named_children] if al is not None else []
        if len(a) != 1:
            return None
        args.append(a[0])
        x = x.child_by_field_name("object")
    if x is None:
        return None
    args.reverse()
    if x.type == "identifier":
        return _txt(x), args
    if x.type == "object_creation_expression":
        al = x.child_by_field_name("arguments")
        a = [c for c in al.named_children] if al is not None else []
        if len(a) == 1 and a[0].type in ("string_literal", "binary_expression", "parenthesized_expression"):
            args.insert(0, a[0])
        return None, args
    return None


def _complexity(body):
    cyc, cog, maxn = 1, 0, 0
    stack = [(body, 0)]
    while stack:
        n, nest = stack.pop()
        t = n.type
        if t == "class_body":  # 메서드 안의 익명·지역 클래스는 따로 센다
            continue
        child_nest = nest
        if t in CTRL:
            if t == "if_statement":
                cyc += 1
                par = n.parent
                is_elif = par is not None and par.type == "if_statement" and par.child_by_field_name("alternative") == n
                cog += 1 if is_elif else 1 + nest
                alt = n.child_by_field_name("alternative")
                if alt is not None and alt.type != "if_statement":
                    cog += 1  # else
                if is_elif:
                    child_nest = nest  # else-if 사슬은 같은 깊이
                    nest_here = nest
                else:
                    nest_here = nest + 1
                child_nest = nest_here
                maxn = max(maxn, nest_here)
            elif t in ("switch_expression", "switch_statement"):
                cog += 1 + nest
                child_nest = nest + 1
                maxn = max(maxn, child_nest)
            else:
                cyc += 1
                cog += 1 + nest
                child_nest = nest + 1
                maxn = max(maxn, child_nest)
        elif t in NEST_ONLY:
            child_nest = nest + 1 if t == "lambda_expression" else nest
        elif t == "switch_label":
            if not _txt(n).lstrip().startswith("default"):
                cyc += 1
        elif t == "binary_expression":
            op = _txt(n.child_by_field_name("operator"))
            if op in ("&&", "||"):
                cyc += 1
                par = n.parent
                if not (par is not None and par.type == "binary_expression"
                        and _txt(par.child_by_field_name("operator")) == op):
                    cog += 1
        elif t in ("break_statement", "continue_statement") and n.named_child_count:
            cog += 1  # 이름표로 건너뛰기
        for c in reversed(n.named_children):
            if t == "if_statement" and c == n.child_by_field_name("alternative") and c.type == "if_statement":
                stack.append((c, nest))
            else:
                stack.append((c, child_nest))
    return cyc, cog, maxn


class _Acc:
    """메서드 1개 안에서 변수별로 이어 붙인 문자열."""

    def __init__(self):
        self.cur = {}  # 이름 → [글, 변수 섞임, 리터럴 있음, 시작 줄]
        self.done = []

    def set(self, name, txt, var, lit, line):
        self.flush(name)
        self.cur[name] = [txt, var, lit, line]

    def add(self, name, txt, var, lit, line):
        if name not in self.cur:
            self.cur[name] = [" " + VAR + " ", True, False, line]
        c = self.cur[name]
        c[0] += txt
        c[1] |= var
        c[2] |= lit

    def flush(self, name=None):
        for k in ([name] if name else list(self.cur)):
            c = self.cur.pop(k, None)
            if c and c[2]:
                self.done.append((c[3], c[0], c[1], True))


def scan(path, data):
    tree = parser().parse(data)
    root = tree.root_node
    R = {"path": path, "imports": [], "strings": [], "literals": [], "comments": [], "decls": [],
         "complexity": [], "refs": []}
    for c in root.named_children:
        if c.type == "import_declaration":
            txt = _txt(c)
            static = txt.split()[1:2] == ["static"]
            name = next((_txt(cc) for cc in c.named_children if cc.type in ("scoped_identifier", "identifier")), "")
            wild = any(cc.type == "asterisk" for cc in c.named_children)
            R["imports"].append((name.replace(" ", ""), static, wild))
    # 메서드 단위로 따로 걸으며, 바깥(필드 초기값 등)은 한 번에
    stack = [(root, None)]
    accs = {}
    while stack:
        n, meth = stack.pop()
        t = n.type
        line = n.start_point[0] + 1
        if t in METHOD_NODES:
            body = n.child_by_field_name("body")
            name = "<init>" if t != "method_declaration" else _txt(n.child_by_field_name("name"))
            R["decls"].append(("method", name, line))
            if body is not None:
                cyc, cog, mx = _complexity(body)
                R["complexity"].append((line, n.end_point[0] + 1, name, cyc, cog, mx))
            meth = (line, n.end_point[0] + 1)
            accs[meth] = _Acc()
        elif t in ("class_declaration", "interface_declaration", "enum_declaration", "record_declaration"):
            nm = n.child_by_field_name("name")
            if nm is not None:
                R["decls"].append(("class", _txt(nm), line))
            if meth is not None:
                meth = None  # 지역 클래스: 바깥 메서드 누적과 분리
        elif t == "class_body" and n.parent is not None and n.parent.type == "object_creation_expression":
            meth = None
        elif t in ("line_comment", "block_comment"):
            R["comments"].append((line, n.end_point[0] + 1, n.start_point[1], _txt(n)))
            continue
        elif t == "formal_parameter":
            nm = n.child_by_field_name("name")
            if nm is not None:
                R["decls"].append(("param", _txt(nm), line))
        elif t == "variable_declarator":
            nm = n.child_by_field_name("name")
            kind = "field" if n.parent is not None and n.parent.type in ("field_declaration", "constant_declaration") \
                else "local"
            if nm is not None:
                R["decls"].append((kind, _txt(nm), line))
            val = n.child_by_field_name("value")
            if val is not None and meth is not None and nm is not None:
                acc = accs[meth]
                ch = _append_chain(val) if val.type == "method_invocation" else None
                if val.type in ("string_literal",) or _is_plus(val) or val.type == "parenthesized_expression":
                    txt, var, lit = flatten(val)
                    if lit:
                        acc.set(_txt(nm), txt, var, lit, line)
                elif val.type == "object_creation_expression":
                    al = val.child_by_field_name("arguments")
                    a = list(al.named_children) if al is not None else []
                    if len(a) == 1 and (a[0].type == "string_literal" or _is_plus(a[0])):
                        txt, var, lit = flatten(a[0])
                        acc.set(_txt(nm), txt, var, lit, line)
                    else:
                        acc.set(_txt(nm), "", False, False, line)
                elif ch is not None and ch[0] is None:
                    txt, var, lit = "", False, False
                    for a in ch[1]:
                        x, v, l = flatten(a)
                        txt, var, lit = txt + x, var or v, lit or l
                    if lit:
                        acc.set(_txt(nm), txt, var, lit, line)
        elif t == "assignment_expression" and meth is not None:
            left = n.child_by_field_name("left")
            right = n.child_by_field_name("right")
            op = _txt(n.child_by_field_name("operator"))
            if left is not None and left.type == "identifier" and right is not None:
                acc = accs[meth]
                nm = _txt(left)
                if op == "+=":
                    txt, var, lit = flatten(right)
                    if lit or nm in acc.cur:
                        acc.add(nm, txt, var, lit, line)
                elif op == "=":
                    if _is_plus(right) and _left_ident(right) == nm:
                        txt, var, lit = _rest_after_left(right)
                        acc.add(nm, txt, var, lit, line)
                    elif right.type == "string_literal" or _is_plus(right):
                        txt, var, lit = flatten(right)
                        if lit:
                            acc.set(nm, txt, var, lit, line)
        elif t == "method_invocation" and meth is not None:
            par = n.parent
            if not (par is not None and par.type == "method_invocation" and par.child_by_field_name("object") == n):
                ch = _append_chain(n)
                if ch is not None and ch[0] is not None:
                    acc = accs[meth]
                    txt, var, lit = "", False, False
                    for a in ch[1]:
                        x, v, l = flatten(a)
                        txt, var, lit = txt + x, var or v, lit or l
                    if lit or ch[0] in acc.cur:
                        acc.add(ch[0], txt, var, lit, line)
        elif t == "identifier" and meth is not None:
            R["refs"].append((meth[0], _txt(n), line))
        elif t == "field_access" and meth is not None:
            R["refs"].append((meth[0], _txt(n).replace(" ", ""), line))
        if t == "string_literal":
            R["literals"].append((line, string_value(n)))
        # 문자열 식(맨 바깥 + 결합 또는 낱개 리터럴)
        if t == "string_literal" or _is_plus(n):
            par = n.parent
            inner = par is not None and (_is_plus(par) or (par.type == "parenthesized_expression"
                                                           and par.parent is not None and _is_plus(par.parent)))
            if not inner:
                txt, var, lit = flatten(n)
                if lit:
                    R["strings"].append((line, txt, var, False))
                if t == "string_literal" or _is_plus(n):
                    # 하위 노드는 리터럴만 모으고 문자열 식으로는 다시 세지 않는다
                    for x in _literals_under(n):
                        R["literals"].append(x)
                    if _is_plus(n):
                        for c in n.named_children:
                            _push_non_string(c, meth, stack)
                    continue
        for c in reversed(n.named_children):
            stack.append((c, meth))
        if t in METHOD_NODES:
            pass
    for m, acc in accs.items():
        acc.flush()
        for line, txt, var, accd in acc.done:
            R["strings"].append((line, txt, var, accd))
    R["strings"].sort(key=lambda r: (r[0], r[1]))
    R["literals"] = sorted(set(R["literals"]))
    return R


def _literals_under(n):
    out, st = [], [n]
    while st:
        x = st.pop()
        if x.type == "string_literal":
            out.append((x.start_point[0] + 1, string_value(x)))
            continue
        if x is not n and x.type == "string_literal":
            continue
        if x is n and x.type == "string_literal":
            continue
        st.extend(x.named_children)
    return out


def _push_non_string(c, meth, stack):
    """결합 식 안의 리터럴 아닌 조각(메서드 호출 등)은 계속 걷는다."""
    if c.type == "string_literal" or _is_plus(c):
        if _is_plus(c):
            for cc in c.named_children:
                _push_non_string(cc, meth, stack)
        return
    stack.append((c, meth))
