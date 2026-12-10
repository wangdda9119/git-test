"""SP 1단계: 분석 단위(메서드·긴 메서드의 블록)를 만들고 정규화된 '문장 줄'로 바꾼다.

정규화 3단계(코드 지식 없이 문법 노드 종류만 사용):
- L1: 지역변수·파라미터 → v1, v2…(처음 나온 순서), 리터럴 → STR/NUM/BOOL/NULL/CHR
- L2: L1 + 이 소스에 선언된 타입·메서드·필드 이름 → IT1/IM1/f1…(처음 나온 순서). 외부 이름은 그대로 둔다.
- L3: L2에서 바로 이어서 똑같이 반복되는 줄을 1줄로 접는다.
각 토큰은 (lh, l1, l2) 세 값을 가진다. lh는 '빈칸 비교용'으로 변수만 v{n}으로 바꾸고 나머지는 원문 그대로다.
"""
import hashlib
import re
from collections import defaultdict

from .. import scan
from ..java_facts import TYPE_DECLS, parser

COMPOUND = {"if_statement", "for_statement", "enhanced_for_statement", "while_statement", "do_statement",
            "try_statement", "try_with_resources_statement", "synchronized_statement", "labeled_statement",
            "switch_expression", "block"}
STMTS = COMPOUND | {"expression_statement", "local_variable_declaration", "return_statement", "throw_statement",
                    "break_statement", "continue_statement", "yield_statement", "assert_statement",
                    "explicit_constructor_invocation", "empty_statement", "local_class_declaration"} | set(TYPE_DECLS)
LIT = {"string_literal": "STR", "text_block": "STR", "character_literal": "CHR", "null_literal": "NULL",
       "true": "BOOL", "false": "BOOL", "decimal_integer_literal": "NUM", "hex_integer_literal": "NUM",
       "octal_integer_literal": "NUM", "binary_integer_literal": "NUM", "decimal_floating_point_literal": "NUM",
       "hex_floating_point_literal": "NUM"}
SKIP = {"line_comment", "block_comment", "type_arguments"}
DECL_PARENTS = {"variable_declarator", "formal_parameter", "catch_formal_parameter", "enhanced_for_statement",
                "resource", "inferred_parameters", "lambda_expression", "spread_parameter", "type_pattern",
                "record_pattern_component"}


def _t(n):
    return n.text.decode("utf-8", "replace")


def h(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]


class Ctx:
    """단위 하나를 정규화할 때 필요한 이름 정보."""

    def __init__(self, internal_types, own_fields, internal_calls, ext_imports):
        self.internal_types = internal_types      # 내부 타입 짧은 이름 집합
        self.own_fields = own_fields              # 이 클래스(바깥·상위 포함) 필드 이름
        self.internal_calls = internal_calls      # {(line, name)}: FND가 내부로 해석한 호출
        self.ext_imports = ext_imports            # 이 파일이 외부 타입으로 import 한 짧은 이름
        self.locals = set()
        self.num = defaultdict(dict)

    def _n(self, kind, name):
        d = self.num[kind]
        if name not in d:
            d[name] = "%s%d" % (kind, len(d) + 1)
        return d[name]

    def is_int_type(self, name):
        return name in self.internal_types and name not in self.ext_imports


def collect_locals(node):
    out = set()
    st = [node]
    while st:
        n = st.pop()
        if n.type == "class_body":
            continue
        if n.type == "identifier" and n.parent is not None and n.parent.type in DECL_PARENTS:
            p = n.parent
            if p.type == "variable_declarator" and p.child_by_field_name("name") != n:
                pass
            elif p.type == "lambda_expression" and p.child_by_field_name("parameters") != n:
                pass
            else:
                out.add(_t(n))
        st.extend(n.children)
    return out


def K(w):
    """키워드 토큰(원문 위치 없음)."""
    return (w, w, w, w, None)


def tokens(node, cx):
    """노드 아래 잎 토큰을 (lh, l1, l2, 원문, (시작바이트, 끝바이트))로. 익명 클래스 몸체는 {ANON} 한 토큰."""
    out = []
    st = [node]

    def add(n, trip, raw=None):
        out.append(tuple(trip) + (raw if raw is not None else _t(n), (n.start_byte, n.end_byte)))

    while st:
        n = st.pop()
        ty = n.type
        if ty == "type_arguments" and out and out[-1][4] is not None:
            # 비교에서는 빼지만 원문 표시에는 붙여 둔다(List<String>)
            last = out[-1]
            out[-1] = last[:3] + (last[3] + _t(n), (last[4][0], n.end_byte))
            continue
        if ty in SKIP:
            continue
        if ty == "class_body":
            add(n, ("{ANON}", "{ANON}", "{ANON}"), "{ ... }")
            continue
        if ty in TYPE_DECLS:
            add(n, ("{LOCAL}", "{LOCAL}", "{LOCAL}"), "class { ... }")
            continue
        if ty in LIT:
            raw = _t(n)
            add(n, (raw, LIT[ty], LIT[ty]))
            continue
        if n.child_count == 0:
            raw = _t(n)
            if ty == "identifier":
                add(n, _ident(n, raw, cx))
            elif ty == "type_identifier":
                if cx.is_int_type(raw):
                    add(n, (raw, raw, cx._n("IT", raw)))
                else:
                    add(n, (raw, raw, raw))
            else:
                add(n, (raw, raw, raw))
            continue
        st.extend(reversed(n.children))
    return out


def raw_text(toks, mark=None):
    """토큰을 원문 띄어쓰기대로 다시 잇는다. mark: {위치: (앞, 뒤)} 강조 표시."""
    parts = []
    prev = None
    for i, t in enumerate(toks):
        pos = t[4]
        if i:
            if pos is None or prev is None or pos[0] > prev[1]:
                parts.append(" ")
        txt = t[3]
        if mark and i in mark:
            txt = mark[i][0] + txt + mark[i][1]
        parts.append(txt)
        prev = pos
    return "".join(parts)


def _ident(n, raw, cx):
    p = n.parent
    pt = p.type if p is not None else ""
    if pt == "method_invocation" and p.child_by_field_name("name") == n:
        if (n.start_point[0] + 1, raw) in cx.internal_calls:
            return (raw, raw, cx._n("IM", raw))
        return (raw, raw, raw)
    if pt == "method_reference" and n.prev_sibling is not None and n.prev_sibling.type == "::":
        if (n.start_point[0] + 1, raw) in cx.internal_calls:
            return (raw, raw, cx._n("IM", raw))
        return (raw, raw, raw)
    if pt == "field_access" and p.child_by_field_name("field") == n:
        obj = p.child_by_field_name("object")
        if obj is not None and (obj.type == "this" or (obj.type == "identifier" and cx.is_int_type(_t(obj)))):
            return (raw, raw, cx._n("f", raw))
        return (raw, raw, raw)
    if raw in cx.locals:
        v = cx._n("v", raw)
        return (v, v, v)
    if raw in cx.own_fields:
        return (raw, raw, cx._n("f", raw))
    if cx.is_int_type(raw):
        return (raw, raw, cx._n("IT", raw))
    return (raw, raw, raw)


def _header(node, cx, stop_fields):
    """복합문 머리: 몸체 필드를 뺀 자식들의 토큰."""
    toks = []
    stops = {(x.start_byte, x.end_byte) for x in (node.child_by_field_name(f) for f in stop_fields) if x is not None}
    for c in node.children:
        if (c.start_byte, c.end_byte) in stops:
            break
        toks.extend(tokens(c, cx))
    return toks


def render(body, cx, depth=0):
    """문장 노드 목록 → [(depth, tokens, start_line, end_line)]"""
    lines = []

    def emit(d, toks, n):
        if toks:
            lines.append((d, toks, n.start_point[0] + 1, n.end_point[0] + 1))

    def stmt(n, d):
        ty = n.type
        if ty in ("line_comment", "block_comment", ";", "{", "}"):
            return
        if ty == "block":
            for c in n.named_children:
                stmt(c, d)
            return
        if ty == "if_statement":
            emit(d, [K("if")] + tokens(n.child_by_field_name("condition"), cx), n)
            body_of(n.child_by_field_name("consequence"), d + 1)
            alt = n.child_by_field_name("alternative")
            if alt is not None:
                if alt.type == "if_statement":
                    lines.append((d, [K("else")], alt.start_point[0] + 1, alt.start_point[0] + 1))
                    stmt(alt, d)
                else:
                    lines.append((d, [K("else")], alt.start_point[0] + 1, alt.start_point[0] + 1))
                    body_of(alt, d + 1)
            return
        if ty in ("for_statement", "enhanced_for_statement", "while_statement", "synchronized_statement"):
            emit(d, _header(n, cx, ["body"]), n)
            body_of(n.child_by_field_name("body") or n.named_children[-1], d + 1)
            return
        if ty == "do_statement":
            emit(d, [K("do")], n)
            body_of(n.child_by_field_name("body"), d + 1)
            emit(d, [K("while")] + tokens(n.child_by_field_name("condition"), cx), n)
            return
        if ty in ("try_statement", "try_with_resources_statement"):
            hd = [K("try")]
            res = n.child_by_field_name("resources")
            if res is not None:
                hd += tokens(res, cx)
            emit(d, hd, n)
            body_of(n.child_by_field_name("body"), d + 1)
            for c in n.named_children:
                if c.type == "catch_clause":
                    par = next((x for x in c.named_children if x.type == "catch_formal_parameter"), None)
                    emit(d, [K("catch")] + (tokens(par, cx) if par is not None else []), c)
                    body_of(c.child_by_field_name("body"), d + 1)
                elif c.type == "finally_clause":
                    emit(d, [K("finally")], c)
                    body_of(next((x for x in c.named_children if x.type == "block"), None), d + 1)
            return
        if ty == "labeled_statement":
            lab = n.named_children[0]
            emit(d, [(_t(lab), "LABEL", "LABEL", _t(lab), None), K(":")], n)
            for c in n.named_children[1:]:
                stmt(c, d)
            return
        if ty == "expression_statement" and n.named_children and n.named_children[0].type == "switch_expression":
            n = n.named_children[0]
            ty = n.type
        if ty == "switch_expression":
            emit(d, [K("switch")] + tokens(n.child_by_field_name("condition"), cx), n)
            sb = n.child_by_field_name("body")
            for g in (sb.named_children if sb is not None else []):
                if g.type in ("switch_block_statement_group", "switch_rule"):
                    lab = [c for c in g.named_children if c.type == "switch_label"]
                    rest = [c for c in g.named_children if c.type != "switch_label"]
                    toks = []
                    for lb in lab:
                        toks += tokens(lb, cx)
                    emit(d + 1, toks or [K("case")], g)
                    for c in rest:
                        if c.type in STMTS:
                            stmt(c, d + 2)
                        else:
                            emit(d + 2, tokens(c, cx), c)
            return
        emit(d, tokens(n, cx), n)

    def body_of(n, d):
        if n is None:
            return
        if n.type == "block":
            for c in n.named_children:
                stmt(c, d)
        else:
            stmt(n, d)

    for n in body:
        stmt(n, depth)
    return lines


def line_text(toks, k):
    return " ".join(t[k] for t in toks)


_VNUM = re.compile(r"\bv\d+\b")


def anon(line):
    """비교용 줄: 변수 번호(v1, v2…)를 모두 v로. 선언 하나가 더 있어 뒤 번호가 밀려도 같은 줄로 본다."""
    return _VNUM.sub("v", line)


def finalize(raw_lines):
    """[(depth,toks,s,e)] → 단위 표현: L1·L2·L3 줄과 해시."""
    l1 = ["%d|%s" % (d, line_text(t, 1)) for d, t, _, _ in raw_lines]
    l2 = ["%d|%s" % (d, line_text(t, 2)) for d, t, _, _ in raw_lines]
    keep = []
    for i, s in enumerate(l2):
        if keep and l2[keep[-1]] == s:
            continue
        keep.append(i)
    l3 = [l2[i] for i in keep]
    c3 = [anon(x) for x in l3]
    return {"lines": raw_lines, "l1": l1, "l2": l2, "l3_idx": keep, "l3": l3, "c3": c3,
            "h1": h("\n".join(l1)), "h2": h("\n".join(l2)), "h3": h("\n".join(l3)),
            "hc2": h("\n".join(anon(x) for x in l2)), "hc3": h("\n".join(c3))}


def _count_stmts(n):
    c = 0
    st = [n]
    while st:
        x = st.pop()
        if x.type == "class_body" or x.type == "lambda_expression":
            continue
        if x.type in STMTS and x.type != "block":
            c += 1
        st.extend(x.children)
    return c


def build_units(root, fnd, pcfg, fcfg, log=print):
    """fnd: FND 결과 묶음(methods, types, fields, calls, imports). 반환: 단위 목록."""
    by_path = defaultdict(list)
    for m in fnd["methods"]:
        by_path[m["path"]].append(m)
    out = []
    for path in sorted(by_path):
        full = root + "/" + path
        try:
            with open(full, "rb") as fh:
                text, _ = scan.decode(fh.read(), fcfg["fallback_encoding"])
        except OSError:
            continue
        tree = parser().parse(text.encode("utf-8"))
        src_lines = text.split("\n")
        nodes = {}
        st = [tree.root_node]
        while st:
            n = st.pop()
            if n.type in ("method_declaration", "constructor_declaration", "compact_constructor_declaration"):
                nodes[(n.start_point[0] + 1, n.end_point[0] + 1)] = n
            st.extend(n.children)
        ext_imp = set()
        for c in tree.root_node.named_children:
            if c.type == "import_declaration" and not any(x.type == "asterisk" for x in c.named_children):
                nm = next((_t(x) for x in c.named_children if x.type in ("scoped_identifier", "identifier")), "")
                nm = nm.replace(" ", "")
                if nm and nm not in fnd["internal_fqns"]:
                    ext_imp.add(nm.rsplit(".", 1)[-1])
        for m in sorted(by_path[path], key=lambda r: (r["line"], r["unit_key"])):
            n = nodes.get((m["line"], m["end_line"]))
            if n is None:
                continue
            body = n.child_by_field_name("body")
            if body is None:
                continue
            cx = Ctx(fnd["internal_simple"], fnd["fields_of"](m["type_fqn"]), fnd["int_calls"].get(m["unit_key"], set()),
                     ext_imp)
            cx.locals = collect_locals(n)
            ps = n.child_by_field_name("parameters")
            for prm in (ps.named_children if ps is not None else []):
                nm = prm.child_by_field_name("name")
                if nm is None:
                    vd = next((x for x in prm.named_children if x.type == "variable_declarator"), None)
                    nm = vd.child_by_field_name("name") if vd is not None else None
                if nm is not None:
                    cx._n("v", _t(nm))  # 파라미터는 선언 순서로 먼저 번호를 준다(쓰인 순서 영향 제거)
            base = {"unit_key": m["unit_key"], "type_fqn": m["type_fqn"], "path": path, "area": m["area"],
                    "src": src_lines}
            stmts = m["stmts"]
            if stmts < pcfg["trivial_min_stmts"]:
                out.append(dict(base, unit_id=m["unit_key"], kind="method", line=m["line"], end=m["end_line"],
                                stmts=stmts, status="TRIVIAL", rep=None))
                continue
            if stmts <= fcfg["long_method_stmts"]:
                rep = finalize(render(body.named_children, cx))
                out.append(dict(base, unit_id=m["unit_key"], kind="method", line=m["line"], end=m["end_line"],
                                stmts=stmts, status="UNIT", rep=rep))
                continue
            # 긴 메서드: 최상위 복합문은 각자 블록, 그 사이 단순문 묶음도 블록
            out.append(dict(base, unit_id=m["unit_key"], kind="method", line=m["line"], end=m["end_line"],
                            stmts=stmts, status="LONG", rep=None))
            groups, cur = [], []
            for c in body.named_children:
                if c.type in COMPOUND and c.type != "block":
                    if cur:
                        groups.append(cur)
                        cur = []
                    groups.append([c])
                elif c.type not in ("line_comment", "block_comment"):
                    cur.append(c)
            if cur:
                groups.append(cur)
            bi = 0
            for g in groups:
                ns = sum(_count_stmts(x) for x in g)
                if ns < pcfg["trivial_min_stmts"]:
                    continue
                bi += 1
                cx2 = Ctx(cx.internal_types, cx.own_fields, cx.internal_calls, ext_imp)
                cx2.locals = cx.locals
                cx2.num["v"] = dict(cx.num["v"])
                rep = finalize(render(g, cx2))
                out.append(dict(base, unit_id="%s#b%d" % (m["unit_key"], bi), kind="block",
                                line=g[0].start_point[0] + 1, end=g[-1].end_point[0] + 1, stmts=ns,
                                status="UNIT", rep=rep))
    return out
