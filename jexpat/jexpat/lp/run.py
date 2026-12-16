"""3단계 연계 패턴 실행: 기본 단계 결과(fnd.duckdb)만으로 줄기·연계 패턴·작업 묶음·영향 범위를 만든다 (OUT/link/).

특정 프레임워크 지식은 쓰지 않는다. 재료는 기본 단계의 일반 표뿐이다.
  - calls.target_unit        : 소스 안 메서드를 부르는 호출
  - types.super_fqn/interfaces: 추상·인터페이스 메서드 → 같은 이름·파라미터를 가진 하위 클래스 메서드(구현 연결)
  - value_links              : 호출 인자 문자열이 XML 값과 같은 곳
  - class_xml_links          : XML 안에 클래스 이름이 적힌 곳(선언)

흐름
 1) 연결 만들기
    - 호출: 메서드 → 부르는 메서드. 부르는 것이 추상 메서드면 그 구현 메서드 전부로도 잇는다.
    - 값 연결: 한 호출 위치(문맥)에서 인자 값이 부를 때마다 대부분 다르면(값 종류 / 호출 위치 수 ≥ resource_diversity)
      '자원 지정'으로 보고 메서드 → XML 파일로 잇는다. 같은 값을 되풀이해 쓰면 '키 접근'(데이터 항목 이름)으로 보고 잇지 않는다.
    - 선언: 클래스 이름이 적힌 XML 파일 → 그 클래스.
 2) 진입점: 다른 메서드가 부르지 않는 업무(BIZ) 메서드 중 부르는 메서드나 자원 XML이 하나 이상 있는 것
    (클래스 이름이 XML에 적혀 있다는 것만으로는 진입점으로 보지 않는다).
 3) 줄기: 진입점에서 연결을 따라간 메서드·클래스·XML 전체. 공통(COM) 클래스 메서드는 줄기에 넣되 더 따라가지 않는다.
    선언 XML은 진입 클래스를 적은 것만 넣는다(줄기가 거쳐 가는 클래스 이름이 적힌 XML까지 넣으면, 데이터 클래스 이름을 적은
    XML 같은 것이 모든 줄기에 붙는다).
 4) 줄기 모양: 각 연결을 (깊이, 출발 쪽 표지, 도착 쪽 표지)로 적은 집합. 표지는 클래스 역할(기본 단계 role) 또는 XML 종류.
    모양이 같은 줄기가 min_members 이상이면 연계 패턴(LP-M 여러 영역 / LP-S 한 영역). ID는 모양의 해시라 실행마다 같다.
 5) 작업 묶음: 같은 클래스·XML을 쓰는 줄기끼리 잇는다. 단, 여러 업무영역의 진입점이 함께 쓰는 클래스·XML은
    '공유 자원'(진입 업무영역 share_min_areas개 이상)으로 보고 잇는 데 쓰지 않는다(공통 클래스처럼 모든 것을 하나로 붙이는 것을 막기 위해).
 6) 영향 범위: 클래스·XML마다 그것을 거치는 줄기 수·업무영역 수·작업 묶음 수.
 7) 진입점 근거(0.4.1): 진입점이 바깥에서 불리는 입구라고 볼 근거를 적는다. 근거가 없으면 '근거 없음'(쓰이지 않는 코드일 수 있음).
    - 선언: 진입 클래스 이름이 XML에 적혀 있음(어느 태그·속성인지 함께)
    - 애너테이션: 진입 메서드·클래스에 자바 기본(java.lang) 외의 애너테이션이 있음
    - 외부 재정의: @Override이고 진입 클래스의 상위 타입이 소스 밖(외부 라이브러리)에 있음
    - 화면: 화면 파일(JSP·HTML·JS 등)의 문자열이 진입 메서드의 애너테이션 값(클래스 값 + 메서드 값 포함)이나,
      진입 클래스 하나만 적힌 선언 XML의 식별 값과 같음(클래스 쪽 경로 값이 있으면 '클래스 값 + 메서드 값'으로만 대조)
    - 생성 코드: 기본 단계가 생성 코드로 본 파일이면 따로 표시
 8) 줄기마다 '구현 여럿'(추상 메서드 호출이 구현 2개 이상으로 갈린 수)과 '끊긴 호출'(수신자를 못 찾은 호출 수)을 센다.
 9) 표지(0.5.0): 클래스 역할(이름 끝 단어)과 소스 밖 상위 타입 중 **소스 안에서 더 많은 클래스가 함께 가진 쪽**을 쓴다
    ('상위:이름'). 역할이 OTHER면 상위 타입을 쓴다. 이름 끝 단어가 업무 이름이라 제각각인 코드에서 같은 구조의 줄기가
    이름 때문에 갈리는 것을 막는다. 역할로만 적은 모양은 '세부 모양'으로 따로 남긴다(link.label_by: role 이면 예전 방식).
10) 데이터 항목(0.5.0): 키 접근으로 판정해 잇지 않은 값(같은 항목 이름을 되풀이해 쓰는 인자)을 줄기별로 모은다.
    거래가 읽고 쓰는 항목 이름 목록(전환 후 입출력 항목 설계 자료). 어느 호출 문맥에서 쓰였는지 함께 적는다.
"""
import hashlib
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict

from .. import config as C
from ..tables import write_tables

V, I, D, B = "VARCHAR", "BIGINT", "DOUBLE", "BOOLEAN"
SCHEMA = {
    "lp_link_contexts": [("context", V), ("target", V), ("sites", I), ("values", I), ("diversity", D),
                         ("xml_files", I), ("verdict", V)],
    "lp_edges": [("src", V), ("dst", V), ("kind", V), ("count", I)],
    "lp_chains": [("entry_unit", V), ("entry_type", V), ("area", V), ("lp_pattern", V), ("work_unit", I),
                  ("n_methods", I), ("n_classes", I), ("n_xml", I), ("n_com", I), ("depth", I), ("truncated", B),
                  ("classes", V), ("xml_files", V), ("com_classes", V), ("shape", V), ("sp_patterns", V), ("bp_patterns", V),
                  ("evidence", V), ("screens", V), ("generated", B), ("multi_impl", I), ("cut_calls", I),
                  ("detail_shape", V), ("n_items", I)],
    "lp_patterns": [("pattern_id", V), ("scope", V), ("members", I), ("areas", I), ("shape_edges", I), ("shape", V),
                    ("roles", V), ("entry_sp", V), ("entry_bp", V), ("rep_entry", V), ("no_evidence", I),
                    ("detail_shapes", I), ("detail_top", V)],
    "lp_data_items": [("entry_unit", V), ("item", V), ("context", V), ("uses", I)],
    "lp_items": [("item", V), ("chains", I), ("areas", I), ("work_units", I), ("contexts", V)],
    "lp_screen_links": [("screen_file", V), ("value", V), ("entry_unit", V), ("how", V)],
    "lp_work_units": [("work_unit", I), ("chains", I), ("classes", I), ("xml_files", I), ("areas", I),
                      ("area_list", V), ("joined_by", V)],
    "lp_impact": [("node", V), ("node_kind", V), ("area", V), ("chains", I), ("areas", I), ("work_units", I), ("shared", B)],
    "lp_metrics": [("id", V), ("name", V), ("value", V), ("target", V), ("verdict", V)],
    "lp_run_info": [("key", V), ("value", V)],
}
NO_HASH = {"lp_metrics", "lp_run_info"}
JDK_ANN = {"Override", "Deprecated", "SuppressWarnings", "SafeVarargs", "FunctionalInterface"}  # java.lang
NONE = "근거 없음"
RESOURCE, KEY, FEW = "자원 지정", "키 접근(잇지 않음)", "판단 불가(호출 위치 부족, 잇지 않음)"


def _log(quiet):
    def f(s):
        if not quiet:
            print(s, file=sys.stderr, flush=True)
    return f


def _sig(unit_key):
    return unit_key.rsplit("#", 1)[-1]


def _short(fqn):
    return fqn.rsplit(".", 1)[-1]


class UF:
    def __init__(self):
        self.p = {}

    def find(self, x):
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        a, b = self.find(a), self.find(b)
        if a != b:
            self.p[max(a, b)] = min(a, b)


def _anns(s):
    return [x for x in (s or "").split(";") if x]


def _annv(s):
    try:
        return [tuple(x) for x in json.loads(s)] if s else []
    except (ValueError, TypeError):
        return []


WEB_EXTS = (".jsp", ".jspf", ".jspx", ".html", ".htm", ".js", ".jsx", ".ts", ".tsx", ".vue", ".xhtml", ".mjs")
_STR = re.compile(r'"([^"\n]{3,400})"|\'([^\'\n]{3,400})\'|`([^`\n]{3,400})`')
_EL = re.compile(r"\$\{[^}]*\}|<%=?[^%]*%>|\{\{[^}]*\}\}")


def scan_screens(root, lcfg):
    """화면 파일(JSP·HTML·JS 등)의 따옴표 안 문자열. 반환 {상대 경로: set(정리한 문자열)}, 읽은 파일 수."""
    out = {}
    if not root or not os.path.isdir(root):
        return out
    for d, dirs, files in os.walk(root):
        dirs[:] = sorted(x for x in dirs if not x.startswith(".") and x != "node_modules")
        for f in sorted(files):
            if not f.lower().endswith(WEB_EXTS):
                continue
            p = os.path.join(d, f)
            try:
                if os.path.getsize(p) > lcfg["screen_max_bytes"]:
                    continue
                with open(p, "rb") as fh:
                    raw = fh.read()
            except OSError:
                continue
            for enc in ("utf-8", "cp949", "latin-1"):
                try:
                    txt = raw.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue
            vals = set()
            for m in _STR.finditer(txt):
                v = _EL.sub("", m.group(1) or m.group(2) or m.group(3) or "").strip()
                v = v.split("?", 1)[0].split("#", 1)[0].strip()
                if len(v) >= lcfg["screen_min_len"]:
                    vals.add(v)
            if vals:
                out[os.path.relpath(p, root).replace(os.sep, "/")] = vals
    return out


def load(out):
    import duckdb
    dbp = os.path.join(out, "fnd.duckdb")
    if not os.path.exists(dbp):
        raise SystemExit("기본 단계 결과가 없습니다: %s  (먼저 'jexpat fnd run 소스폴더 -o %s')" % (dbp, out))
    con = duckdb.connect(dbp, read_only=True)
    F = {}
    F["types"] = {r[0]: {"kind": r[1], "area": r[2], "origin": r[3], "role": r[4] or "OTHER", "super": r[5],
                         "ifaces": [x for x in (r[6] or "").split(";") if x]}
                  for r in con.execute("select fqn, kind, area, origin, role, super_fqn, interfaces from types").fetchall()}
    F["methods"] = {r[0]: {"type": r[1], "ctor": r[2], "abstract": r[3], "unit": r[4], "ann": _anns(r[5]),
                           "annv": _annv(r[6]), "path": r[7], "name": r[8]}
                    for r in con.execute("select unit_key, type_fqn, is_ctor, is_abstract, is_unit, annotations, ann_values, "
                                         "path, name from methods").fetchall()}
    for fqn, ann, annv in con.execute("select fqn, annotations, ann_values from types").fetchall():
        F["types"][fqn]["ann"] = _anns(ann)
        F["types"][fqn]["annv"] = _annv(annv)
    F["generated"] = {r[0] for r in con.execute("select path from files where generated").fetchall()}
    F["cut"] = Counter(dict(con.execute("select unit_key, count(*) from calls where target_unit is null "
                                        "and recv_origin = 'UNK' group by 1").fetchall()))
    F["calls"] = con.execute("select unit_key, target_unit from calls where target_unit is not null "
                             "order by unit_key, seq").fetchall()
    F["values"] = con.execute("select unit_key, seq, context, target, value, xml_path from value_links "
                              "where xml_path is not null order by unit_key, seq, xml_path").fetchall()
    F["decl"] = con.execute("select distinct type_fqn, xml_path from class_xml_links order by 1, 2").fetchall()
    F["decl_how"] = con.execute("select distinct type_fqn, xml_path, tag || '@' || attr, value from class_xml_links "
                                "order by 1, 2, 3, 4").fetchall()
    F["xml_root"] = dict(con.execute("select path, xml_root from files where kind = 'xml'").fetchall())
    F["pairs"], F["pair_vals"] = [], defaultdict(set)
    try:  # 0.7.0부터: 같은 이름 짝(클래스 ↔ XML 정의 파일)
        F["pairs"] = con.execute("select p.type_fqn, p.path from file_pairs p join files f on f.path = p.path "
                                 "and f.kind = 'xml' order by 1, 2").fetchall()
        for xp, v in con.execute("select distinct n.path, n.value from xml_nodes n join file_pairs p on p.path = n.path "
                                 "where n.attr <> '#text'").fetchall():
            F["pair_vals"][xp].add(v)
    except Exception:
        pass
    F["root"] = dict(con.execute("select key, value from run_info").fetchall()).get("root")
    con.close()
    return F


def _ext_super(t, types):
    """소스 밖 상위 타입(클래스 우선, 없으면 인터페이스) 이름. java.lang.Object는 빼고, 없으면 None."""
    if t.get("super") and t["super"] not in types and t["super"] != "java.lang.Object":
        return t["super"]
    for i in t.get("ifaces", ()):
        if i not in types:
            return i
    return None


def _patterns_of_units(out):
    """1·2단계 결과가 있으면 단위별 SP·BP 패턴 ID. 없으면 빈 값."""
    import duckdb
    sp, bp = {}, {}
    p = os.path.join(out, "behavior", "behavior.duckdb")
    q = os.path.join(out, "pattern", "pattern.duckdb")
    if os.path.exists(p):
        con = duckdb.connect(p, read_only=True)
        for u, s, b in con.execute("select unit_id, sp_pattern, bp_pattern from bp_units").fetchall():
            if s:
                sp[u] = s
            if b:
                bp[u] = b
        con.close()
    elif os.path.exists(q):
        con = duckdb.connect(q, read_only=True)
        sp = dict(con.execute("select unit_id, pattern_id from sp_units where pattern_id is not null").fetchall())
        con.close()
    return sp, bp


def build_edges(F, lcfg):
    types, methods = F["types"], F["methods"]
    # 하위 타입 목록(직접): 상위 → 하위
    kids = defaultdict(set)
    for fqn, t in types.items():
        for s in ([t["super"]] if t["super"] else []) + t["ifaces"]:
            if s in types:
                kids[s].add(fqn)
    by_type_sig = {}
    for uk, m in methods.items():
        by_type_sig[(m["type"], _sig(uk))] = uk

    def impls(uk):
        m = methods.get(uk)
        if not m:
            return []
        if not (m["abstract"] or types.get(m["type"], {}).get("kind") == "interface"):
            return []
        out, seen, todo = [], set(), sorted(kids.get(m["type"], ()))
        while todo:
            x = todo.pop(0)
            if x in seen:
                continue
            seen.add(x)
            k = by_type_sig.get((x, _sig(uk)))
            if k and not methods[k]["abstract"]:
                out.append(k)
            todo.extend(sorted(kids.get(x, ())))
        return sorted(set(out))

    call = defaultdict(Counter)
    multi = defaultdict(set)  # 메서드 → 구현이 2개 이상으로 갈린 추상 메서드 호출 대상
    disp_total = disp_ok = 0
    for src, dst in F["calls"]:
        if src == dst:
            continue
        call[src][dst] += 1
        im = impls(dst)
        m = methods.get(dst)
        if m and (m["abstract"] or types.get(m["type"], {}).get("kind") == "interface"):
            disp_total += 1
            disp_ok += bool(im)
            if len(im) >= 2:
                multi[src].add(dst)
        for k in im:
            if k != src:
                call[src][k] += 1
    # 값 연결 문맥 판정
    sites, vals, files = defaultdict(set), defaultdict(set), defaultdict(set)
    for uk, seq, ctx, tgt, val, xp in F["values"]:
        sites[(ctx, tgt)].add((uk, seq))
        vals[(ctx, tgt)].add(val)
        files[(ctx, tgt)].add(xp)
    verdict, ctx_rows = {}, []
    for k in sorted(sites):
        n, v = len(sites[k]), len(vals[k])
        div = v / n
        vd = FEW if n < lcfg["min_sites"] else RESOURCE if div >= lcfg["resource_diversity"] else KEY
        verdict[k] = vd
        ctx_rows.append((k[0], k[1], n, v, round(div, 4), len(files[k]), vd))
    ctx_rows.sort(key=lambda r: (-r[2], r[0], r[1]))
    xml = defaultdict(dict)  # unit → {xml_path: 표지}
    items = defaultdict(Counter)  # unit → {(항목 값, 문맥): 호출 위치 수} (키 접근)
    seen_site = set()
    for uk, seq, ctx, tgt, val, xp in F["values"]:
        if verdict[(ctx, tgt)] == RESOURCE:
            xml[uk].setdefault(xp, "XML:%s %s" % (F["xml_root"].get(xp) or "?", tgt))
        elif verdict[(ctx, tgt)] == KEY and (uk, seq, ctx, val) not in seen_site:
            seen_site.add((uk, seq, ctx, val))
            items[uk][(val, ctx)] += 1
    F["_items"] = items
    # 같은 이름 짝: 클래스와 이름이 같은 XML 정의 파일 안에 메서드 이름이 값으로 적혀 있으면 그 메서드 → XML
    by_type = defaultdict(list)
    for uk, m in F["methods"].items():
        if m["unit"] and not m["ctor"]:
            by_type[m["type"]].append(uk)
    for t, xp in F.get("pairs", ()):
        vs = F["pair_vals"].get(xp, set())
        for uk in by_type.get(t, ()):
            if F["methods"][uk].get("name") in vs:
                xml[uk].setdefault(xp, "XML:%s 같은 이름" % (F["xml_root"].get(xp) or "?"))
    decl = defaultdict(set)
    for t, xp in F["decl"]:
        decl[t].add(xp)
    return call, xml, decl, ctx_rows, (disp_ok, disp_total), multi


def label_counts(types):
    """표지 고르기용: 역할별·소스 밖 상위 타입별 클래스 수(소스 안 전체)."""
    rc, sc = Counter(), Counter()
    for fqn, t in types.items():
        if t.get("role", "OTHER") != "OTHER":
            rc[t["role"]] += 1
        es = _ext_super(t, types)
        if es:
            sc[es] += 1
    return rc, sc


def node_label(fqn, types, counts=None):
    """counts가 있으면 역할과 상위 타입 중 클래스가 더 많은 쪽(같으면 역할). 없으면 역할(OTHER일 때만 상위 타입)."""
    t = types.get(fqn, {})
    r = t.get("role", "OTHER")
    es = _ext_super(t, types)
    if es and (r == "OTHER" or (counts is not None and counts[1][es] > counts[0][r])):
        r = "상위:" + _short(es)
    return ("COM:" if t.get("origin") == "COM" else "") + r


def chain_of(entry, F, call, xml, decl, lcfg, counts=None):
    """진입점에서 너비 우선으로 따라간다. 반환: 메서드 집합, XML {경로: 표지}, 모양 연결 집합, 깊이, 잘림 여부, 세부 모양."""
    types, methods = F["types"], F["methods"]
    cache = {}

    def label(uk, detail=False):
        k = (methods[uk]["type"], detail)
        if k not in cache:
            cache[k] = node_label(k[0], types, None if detail else counts)
        return cache[k]

    seen = {entry: 0}
    todo = [entry]
    xmls, shape, dshape = {}, set(), set()
    maxd, trunc = 0, False
    et = methods[entry]["type"]
    for xp in sorted(decl.get(et, ())):
        lb = "XML선언:%s" % (F["xml_root"].get(xp) or "?")
        xmls.setdefault(xp, lb)
        shape.add((0, lb, label(entry)))
        dshape.add((0, lb, label(entry, True)))
    while todo:
        u = todo.pop(0)
        d = seen[u]
        maxd = max(maxd, d)
        for xp, lb in sorted(xml.get(u, {}).items()):
            xmls.setdefault(xp, lb)
            shape.add((d + 1, label(u), lb))
            dshape.add((d + 1, label(u, True), lb))
        if types.get(methods[u]["type"], {}).get("origin") == "COM" and u != entry:
            continue  # 공통 클래스는 넣되 더 따라가지 않는다
        for v in sorted(call.get(u, ())):
            if v not in methods:
                continue
            shape.add((d + 1, label(u), label(v)))
            dshape.add((d + 1, label(u, True), label(v, True)))
            if v in seen:
                continue
            if d + 1 > lcfg["max_depth"] or len(seen) >= lcfg["max_methods"]:
                trunc = True
                continue
            seen[v] = d + 1
            todo.append(v)
    return set(seen), xmls, shape, maxd, trunc, dshape


def shape_text(shape):
    return "; ".join("%d %s → %s" % s for s in sorted(shape))


def screen_index(F, lcfg):
    """진입 후보 메서드별 화면 대조 값. 반환 (경로형 값 → {메서드}, 식별 값 → {메서드})."""
    types, methods = F["types"], F["methods"]
    route, ident = defaultdict(set), defaultdict(set)
    per_file = defaultdict(set)
    for t, xp, how, val in F["decl_how"]:
        per_file[xp].add(t)
    one_decl = defaultdict(set)  # 클래스 → 그 클래스 하나만 적힌 선언 XML의 식별 값
    for t, xp, how, val in F["decl_how"]:
        if len(per_file[xp]) == 1:
            stem = os.path.splitext(os.path.basename(xp))[0]
            for v in (val, stem, stem.rsplit(".", 1)[-1]):
                if v and len(v) >= lcfg["screen_min_len"]:
                    one_decl[t].add(v)
    for uk, m in methods.items():
        if not m["unit"] or m["ctor"]:
            continue
        t = types.get(m["type"], {})
        mv = [v for n, v in m["annv"] if n not in JDK_ANN and v]
        cv = [v for n, v in t.get("annv", []) if n not in JDK_ANN and v]
        cvp = [c for c in cv if "/" in c or "." in c]
        # 클래스 쪽 경로 값이 있으면 메서드 값만으로는 주소 전체가 아니므로 합친 값으로만 대조한다
        for v in ([c.rstrip("/") + "/" + x.lstrip("/") for c in cvp for x in mv] if cvp else mv):
            if len(v) >= lcfg["screen_min_len"] and ("/" in v or "." in v):
                route[v].add(uk)
        for v in one_decl.get(m["type"], ()):
            ident[v].add(uk)
    return route, ident


def match_screens(screens, route, ident, entries, lcfg):
    """반환 {진입 메서드: [(화면 파일, 값, 방법)]}. 값 하나가 진입점 screen_max_entries개 넘게 맞으면 버린다."""
    hits = defaultdict(list)
    for f in sorted(screens):
        for v in sorted(screens[f]):
            got = {}
            if v in route:
                got[v] = "경로"
            for i, ch in enumerate(v):
                if ch == "/":
                    for suf in (v[i:], v[i + 1:]):
                        if suf in route and suf not in got:
                            got[suf] = "경로"
            seg = v.rsplit("/", 1)[-1]
            for k in (seg, seg.split(".", 1)[0]):
                if k in ident and k not in got:
                    got[k] = "식별 값"
            for k, how in got.items():
                es = (route.get(k) if how == "경로" else ident.get(k)) or set()
                es = es & entries
                if 0 < len(es) <= lcfg["screen_max_entries"]:
                    for e in sorted(es):
                        hits[e].append((f, v, how))
    return hits


def compute(F, cfg, screens=None, sp_of=None, bp_of=None, log=lambda s: None):
    lcfg = cfg["link"]
    types, methods = F["types"], F["methods"]
    sp_of, bp_of = sp_of or {}, bp_of or {}
    call, xml, decl, ctx_rows, disp, multi = build_edges(F, lcfg)
    items = F.pop("_items", {})
    counts = label_counts(types) if lcfg.get("label_by", "common") == "common" else None
    called = {v for u in call for v in call[u]}
    log("  호출 연결 %d, XML 값 연결 메서드 %d, 선언 클래스 %d" % (sum(len(v) for v in call.values()), len(xml), len(decl)))
    chains = []
    lone = 0
    for uk in sorted(uk for uk, m in methods.items() if m["unit"] and not m["ctor"]
                     and types.get(m["type"], {}).get("origin") == "BIZ"):
        if uk in called:
            continue
        if not call.get(uk) and not xml.get(uk):
            lone += 1
            continue
        ms, xs, shape, depth, trunc, dshape = chain_of(uk, F, call, xml, decl, lcfg, counts)
        if len(ms) < 2 and not any(not lb.startswith("XML선언") for lb in xs.values()):
            lone += 1
            continue
        cls = sorted({methods[m]["type"] for m in ms})
        chains.append({"entry": uk, "type": methods[uk]["type"], "area": types[methods[uk]["type"]]["area"],
                       "methods": ms, "xml": xs, "shape": frozenset(shape), "depth": depth, "trunc": trunc,
                       "dshape": frozenset(dshape), "dlabel": node_label(methods[uk]["type"], types),
                       "items": sum((items.get(m, Counter()) for m in sorted(ms)), Counter()),
                       "classes": [c for c in cls if types.get(c, {}).get("origin") != "COM"],
                       "com": [c for c in cls if types.get(c, {}).get("origin") == "COM"],
                       "multi": sum(len(multi.get(m, ())) for m in ms),
                       "cut": sum(F["cut"].get(m, 0) for m in ms)})
    # 진입점 근거
    route, ident = screen_index(F, lcfg)
    hits = match_screens(screens or {}, route, ident, {c["entry"] for c in chains}, lcfg)
    dhow = defaultdict(set)
    for t, xp, how, val in F["decl_how"]:
        dhow[t].add(how)
    for c in chains:
        m, t = methods[c["entry"]], types[c["type"]]
        ev = []
        if dhow.get(c["type"]):
            ev.append("선언(%s)" % ", ".join(sorted(dhow[c["type"]])))
        ma = sorted({a for a in m["ann"] if a not in JDK_ANN})
        if ma:
            ev.append("애너테이션(%s)" % ", ".join("@" + a for a in ma))
        ca = sorted({a for a in t.get("ann", []) if a not in JDK_ANN})
        if ca:
            ev.append("클래스 애너테이션(%s)" % ", ".join("@" + a for a in ca))
        es = _ext_super(t, types)
        if "Override" in m["ann"] and es:
            ev.append("외부 재정의(%s)" % _short(es))
        sc = sorted({h[0] for h in hits.get(c["entry"], [])})
        if sc:
            ev.append("화면(%d)" % len(sc))
        c["evidence"] = ev
        c["screens"] = sc
        c["screen_hits"] = hits.get(c["entry"], [])
        c["generated"] = m["path"] in F["generated"]
    log("  진입점 %d (연결 없는 메서드 %d 제외), 근거 없음 %d, 화면 연결 %d" % (
        len(chains), lone, sum(1 for c in chains if not c["evidence"]), sum(1 for c in chains if c["screens"])))
    by_shape = defaultdict(list)
    for c in chains:
        by_shape[c["shape"]].append(c)
    pats = []
    for shp, cs in by_shape.items():
        if len(cs) < lcfg["min_members"]:
            continue
        areas = sorted({c["area"] or "" for c in cs})
        scope = "M" if len(areas) >= cfg["pattern"]["min_areas"] else "S"
        txt = shape_text(shp)
        pid = "LP-%s-%s" % (scope, hashlib.sha256(txt.encode("utf-8")).hexdigest()[:12])
        pats.append({"id": pid, "scope": scope, "chains": sorted(cs, key=lambda c: c["entry"]), "areas": areas,
                     "shape": shp, "text": txt})
        for c in cs:
            c["lp"] = pid
    pats.sort(key=lambda p: (-len(p["chains"]), p["id"]))
    use = defaultdict(list)
    for i, c in enumerate(chains):
        for n in c["classes"]:
            use[("class", n)].append(i)
        for n in c["xml"]:
            use[("xml", n)].append(i)
    shared = {k for k, ix in use.items() if len({chains[i]["area"] for i in ix}) >= lcfg["share_min_areas"]}
    uf = UF()
    for i in range(len(chains)):
        uf.find(i)
    for k in sorted(use):
        ix = use[k]
        if k in shared or len(ix) < 2:
            continue
        for i in ix[1:]:
            uf.union(ix[0], i)
    comp = defaultdict(list)
    for i in range(len(chains)):
        comp[uf.find(i)].append(i)
    order = sorted(comp.values(), key=lambda ix: (-len(ix), chains[ix[0]]["entry"]))
    for no, ix in enumerate(order, 1):
        for i in ix:
            chains[i]["wu"] = no
    glue = defaultdict(Counter)
    for k in sorted(use):
        ix = use[k]
        if k not in shared and len(ix) >= 2:
            glue[chains[ix[0]]["wu"]][k] = len(ix)
    log("  연계 패턴 %d, 작업 묶음 %d, 공유 자원 %d" % (len(pats), len(order), len(shared)))
    return {"call": call, "xml": xml, "decl": decl, "ctx_rows": ctx_rows, "disp": disp, "chains": chains, "pats": pats,
            "counts": counts,
            "order": order, "use": use, "shared": shared, "glue": glue, "lone": lone}


def run(out, cfg, quiet=False):
    log = _log(quiet)
    t0 = time.time()
    lcfg = cfg["link"]
    F = load(out)
    types, methods = F["types"], F["methods"]
    ldir = os.path.join(out, "link")
    os.makedirs(ldir, exist_ok=True)
    log("[link 1/4] 화면 파일 읽기")
    screens = scan_screens(F["root"], lcfg)
    log("  화면 파일 %d (소스 폴더: %s)" % (len(screens), F["root"] if F["root"] and os.path.isdir(F["root"]) else "없음"))
    log("[link 2/4] 연결·진입점·줄기")
    sp_of, bp_of = _patterns_of_units(out)
    R = compute(F, cfg, screens, sp_of, bp_of, log)
    call, xml, decl, ctx_rows = R["call"], R["xml"], R["decl"], R["ctx_rows"]
    disp_ok, disp_total = R["disp"]
    chains, pats, order, use, shared, glue = R["chains"], R["pats"], R["order"], R["use"], R["shared"], R["glue"]
    log("[link 3/4] 표")
    T = {k: [] for k in SCHEMA}
    T["lp_link_contexts"] = ctx_rows
    for u in sorted(call):
        for v, n in sorted(call[u].items()):
            T["lp_edges"].append((u, v, "호출", n))
    for u in sorted(xml):
        for xp in sorted(xml[u]):
            T["lp_edges"].append((u, xp, "값", 1))
    for t in sorted(decl):
        for xp in sorted(decl[t]):
            T["lp_edges"].append((xp, t, "선언", 1))

    def cnt(ids):
        c = Counter(x for x in ids if x)
        return "; ".join("%s %d" % kv for kv in sorted(c.items(), key=lambda x: (-x[1], x[0])))
    for c in sorted(chains, key=lambda c: c["entry"]):
        ms = sorted(c["methods"])
        T["lp_chains"].append((c["entry"], c["type"], c["area"], c.get("lp"), c["wu"], len(ms), len(c["classes"]),
                               len(c["xml"]), len(c["com"]), c["depth"], c["trunc"], "; ".join(c["classes"]),
                               "; ".join(sorted(c["xml"])), "; ".join(c["com"]), shape_text(c["shape"]),
                               cnt(sp_of.get(m) for m in ms), cnt(bp_of.get(m) for m in ms),
                               "; ".join(c["evidence"]) or NONE, "; ".join(c["screens"]), c["generated"],
                               c["multi"], c["cut"], shape_text(c["dshape"]), len({v for v, _ in c["items"]})))
        for (v, ctx), n in sorted(c["items"].items()):
            T["lp_data_items"].append((c["entry"], v, ctx, n))
        for f, v, how in sorted(set(c["screen_hits"])):
            T["lp_screen_links"].append((f, v, c["entry"], how))
    T["lp_screen_links"].sort()
    for p in pats:
        T["lp_patterns"].append((p["id"], p["scope"], len(p["chains"]), len(p["areas"]), len(p["shape"]), p["text"],
                                 cnt(node_label(methods[m]["type"], types) for c in p["chains"] for m in c["methods"]),
                                 cnt(sp_of.get(c["entry"]) for c in p["chains"]),
                                 cnt(bp_of.get(c["entry"]) for c in p["chains"]), p["chains"][0]["entry"],
                                 sum(1 for c in p["chains"] if not c["evidence"]),
                                 len({c["dshape"] for c in p["chains"]}), _detail_top(p["chains"])))
    iu = defaultdict(list)
    for c in chains:
        for v, ctx in c["items"]:
            iu[v].append((c, ctx))
    for v in sorted(iu, key=lambda v: (-len({id(c) for c, _ in iu[v]}), v)):
        cs = {id(c): c for c, _ in iu[v]}.values()
        T["lp_items"].append((v, len(cs), len({c["area"] for c in cs}), len({c["wu"] for c in cs}),
                              "; ".join(sorted({ctx for _, ctx in iu[v]}))))
    for no, ix in enumerate(order, 1):
        cs = [chains[i] for i in ix]
        ar = sorted({c["area"] or "" for c in cs})
        g = glue.get(no, Counter())
        T["lp_work_units"].append((no, len(cs), len({x for c in cs for x in c["classes"]}),
                                   len({x for c in cs for x in c["xml"]}), len(ar), "; ".join(ar),
                                   "; ".join("%s(%d)" % (_short(k[1]) if k[0] == "class" else os.path.basename(k[1]), n)
                                             for k, n in sorted(g.items(), key=lambda x: (-x[1], x[0]))[:10])))
    for k in sorted(use, key=lambda k: (-len(use[k]), k)):
        ix = use[k]
        T["lp_impact"].append((k[1], "클래스" if k[0] == "class" else "XML",
                               types.get(k[1], {}).get("area") if k[0] == "class" else None, len(ix),
                               len({chains[i]["area"] for i in ix}), len({chains[i]["wu"] for i in ix}), k in shared))
    n_unit = sum(1 for m in methods.values() if m["unit"])
    in_chain = len({m for c in chains for m in c["methods"] if methods[m]["unit"]})
    n_res = sum(1 for r in ctx_rows if r[6] == RESOURCE)
    wsz = sorted((len(ix) for ix in order), reverse=True)
    nc = max(len(chains), 1)
    evk = Counter(e.split("(", 1)[0] for c in chains for e in c["evidence"])
    M = [
        ("LP-0", "진입점(줄기) 수 / 줄기에 든 메서드 비율", "%d / %.1f%% (%d/%d)" % (
            len(chains), 100 * in_chain / max(n_unit, 1), in_chain, n_unit), "보고", "INFO"),
        ("LP-a", "추상·인터페이스 메서드 호출 중 구현 메서드를 찾은 비율",
         "%.1f%% (%d/%d)" % (100 * disp_ok / disp_total, disp_ok, disp_total) if disp_total else "해당 없음", "보고", "INFO"),
        ("LP-b", "값 연결 문맥: 자원 지정 / 키 접근 / 판단 불가", "%d / %d / %d" % (
            n_res, sum(1 for r in ctx_rows if r[6] == KEY), sum(1 for r in ctx_rows if r[6] == FEW)), "보고", "INFO"),
        ("LP-c", "XML이 붙은 줄기 비율", "%.1f%%" % (100 * sum(1 for c in chains if c["xml"]) / nc), "보고", "INFO"),
        ("LP-d", "연계 패턴 수 / 패턴에 든 줄기 비율", "%d / %.1f%%" % (
            len(pats), 100 * sum(len(p["chains"]) for p in pats) / nc), "보고", "INFO"),
        ("LP-e", "작업 묶음 수 / 가장 큰 묶음의 줄기 수 / 줄기 1개짜리 묶음 수", "%d / %d / %d" % (
            len(order), wsz[0] if wsz else 0, sum(1 for x in wsz if x == 1)), "보고", "INFO"),
        ("LP-f", "잘린 줄기(깊이 %d 또는 메서드 %d 초과)" % (lcfg["max_depth"], lcfg["max_methods"]),
         "%d" % sum(1 for c in chains if c["trunc"]), "보고", "INFO"),
        ("LP-g", "진입점 근거 없음 / 근거 종류별 진입점 수", "%d (%.1f%%) / %s" % (
            sum(1 for c in chains if not c["evidence"]), 100 * sum(1 for c in chains if not c["evidence"]) / nc,
            ", ".join("%s %d" % kv for kv in sorted(evk.items(), key=lambda x: (-x[1], x[0]))) or "-"), "보고", "INFO"),
        ("LP-h", "화면 파일 수 / 화면과 이어진 진입점 수", "%d / %d" % (
            len(screens), sum(1 for c in chains if c["screens"])), "보고", "INFO"),
        ("LP-i", "구현 여럿으로 갈린 호출이 있는 줄기 / 끊긴 호출이 있는 줄기 / 생성 코드 진입점", "%d / %d / %d" % (
            sum(1 for c in chains if c["multi"]), sum(1 for c in chains if c["cut"]),
            sum(1 for c in chains if c["generated"])), "보고", "INFO"),
        ("LP-j", "표지 방식 / 세부 모양 수 → 연계 모양 수", "%s / %d → %d" % (
            "역할·상위 타입 중 많은 쪽" if R["counts"] is not None else "역할", len({c["dshape"] for c in chains}),
            len({c["shape"] for c in chains})), "보고", "INFO"),
        ("LP-k", "데이터 항목: 항목 종류 / 항목이 있는 줄기 / 줄기당 항목 수(중앙값)", "%d / %d / %s" % (
            len(T["lp_items"]), sum(1 for c in chains if c["items"]), _median([len({v for v, _ in c["items"]})
                                                                              for c in chains if c["items"]])), "보고", "INFO"),
        ("LP-1~4,6,7", "합성 정답 대조(줄기·키 접근 배제·패턴·작업 묶음·진입점 근거와 화면·데이터 항목)", "jexpat link selftest", "별도", "-"),
        ("LP-5", "사람 판정(상위 연계 패턴·작업 묶음이 실제 전환 단위로 쓸 만한가)", "link/review_lp5.csv", "PENDING", "PENDING"),
    ]
    T["lp_metrics"] = M
    T["lp_run_info"] = [("tool_version", C.TOOL_VERSION), ("out", os.path.abspath(out)), ("root", F["root"] or ""),
                        ("config", json.dumps(lcfg, ensure_ascii=False, sort_keys=True)),
                        ("sp_bp_joined", "behavior" if bp_of else "pattern" if sp_of else "없음"),
                        ("screens_scanned", str(len(screens)))]
    hashes = write_tables(T, SCHEMA, ldir, "link.duckdb", NO_HASH)
    with open(os.path.join(ldir, "table_hashes.json"), "w", encoding="utf-8") as fh:
        json.dump(hashes, fh, indent=1, sort_keys=True)
    log("[link 4/4] 보고서·검수표")
    from .report import write_report
    from ..review import write_lp5
    rp = write_report(ldir, T, pats, chains, lcfg, bool(sp_of))
    write_lp5(ldir, pats, chains, T, lcfg)
    log("완료: %.1fs  보고서: %s" % (time.time() - t0, rp))
    return T, M


def _median(xs):
    xs = sorted(xs)
    if not xs:
        return "-"
    m = len(xs) // 2
    return str(xs[m]) if len(xs) % 2 else "%g" % ((xs[m - 1] + xs[m]) / 2)


def _detail_top(cs, k=3):
    """패턴 안 진입 클래스의 역할 표지(세부 모양 기준) 상위 k개."""
    c = Counter(ch["dlabel"] for ch in cs)
    return "; ".join("%s %d" % kv for kv in sorted(c.items(), key=lambda x: (-x[1], x[0]))[:k]) + (
        "; 외 %d종" % (len(c) - k) if len(c) > k else "")


SENS = [("label_by", ("role",)), ("resource_diversity", (0.3, 0.7)), ("min_sites", (2, 5)), ("share_min_areas", (3, 4)), ("max_depth", (4, 12)),
        ("min_members", (3, 10))]


def sensitivity(out, cfg, quiet=False):
    """기준값을 하나씩 바꿔 다시 계산하고, 기본값 결과와 얼마나 달라지는지 적는다(파일은 link/sensitivity.md만 씀)."""
    import copy
    log = _log(quiet)
    F = load(out)
    screens = scan_screens(F["root"], cfg["link"])
    base = compute(F, cfg, screens)

    def summary(R):
        ch = R["chains"]
        lp = {c["entry"]: c.get("lp") for c in ch}
        wu = {c["entry"]: c["wu"] for c in ch}
        return lp, wu, len(ch), len(R["pats"]), sum(1 for c in ch if c.get("lp")), sum(1 for ix in R["order"] if len(ix) >= 2), \
            max((len(ix) for ix in R["order"]), default=0)

    def pairs(wu):
        g = defaultdict(list)
        for e, w in wu.items():
            g[w].append(e)
        return {(a, b) for es in g.values() for i, a in enumerate(sorted(es)) for b in sorted(es)[i + 1:]}
    b_lp, b_wu, *b_n = summary(base)
    b_pairs = pairs(b_wu)
    rows = [("(기본값)", "-") + tuple(b_n) + ("-", "-", "-")]
    for key, vals in SENS:
        for v in vals:
            c2 = copy.deepcopy(cfg)
            c2["link"][key] = v
            log("  %s = %s" % (key, v))
            lp, wu, *n = summary(compute(F, c2, screens))
            common = [e for e in b_lp if e in lp]
            same_lp = sum(1 for e in common if lp[e] == b_lp[e]) / max(len(common), 1)
            pp = pairs(wu)
            kept = len(b_pairs & pp) / max(len(b_pairs), 1)
            rows.append((key, v) + tuple(n) + ("%.1f%%" % (100 * same_lp), "%.1f%%" % (100 * kept), len(pp - b_pairs)))
    head = ["바꾼 기준", "값", "진입점", "연계 패턴", "패턴에 든 줄기", "작업 묶음(2개 이상)", "가장 큰 묶음",
            "기본값과 같은 패턴인 진입점", "기본값의 같은 묶음 짝 유지", "새로 같은 묶음이 된 짝"]
    L = ["# 3단계 기준값 흔들림\n", "기준값을 하나씩 바꿔 다시 계산한 결과. 기본값: " + ", ".join(
        "%s=%s" % (k, cfg["link"][k]) for k, _ in SENS) + "\n",
         "| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    L += ["| " + " | ".join(str(x) for x in r) + " |" for r in rows]
    p = os.path.join(out, "link", "sensitivity.md")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    return p, "\n".join(L)
