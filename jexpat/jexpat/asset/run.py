"""추가 분석(asset): SQL·테이블 CRUD, 라이브러리, 복잡도, 닿지 않는 코드, 외부 연동, 약어 사전.

입력: OUT/fnd.duckdb(기본 단계)와 소스 폴더(run_info.root). 1·2·3단계 결과가 있으면 함께 쓴다.
출력: OUT/asset/asset.duckdb, csv/, report.md, table_hashes.json
"""
import bisect
import json
import os
import re
import time
from collections import Counter, defaultdict

from .. import config as C
from ..scan import decode
from ..tables import write_tables
from . import libs, resources as RS, sqlx
from .javascan import scan as jscan

V, I, D, B = "VARCHAR", "BIGINT", "DOUBLE", "BOOLEAN"
SCHEMA = {
    "asset_sql": [("sql_id", V), ("src_kind", V), ("path", V), ("line", I), ("unit_key", V), ("owner", V),
                  ("kind", V), ("tables", V), ("n_tables", I), ("dynamic", V), ("vendor", V), ("linked_by", V),
                  ("text", V)],
    "asset_sql_units": [("sql_id", V), ("unit_key", V), ("how", V)],
    "asset_sql_tables": [("sql_id", V), ("table_name", V), ("op", V)],
    "asset_table_usage": [("table_name", V), ("c", I), ("r", I), ("u", I), ("d", I), ("statements", I), ("units", I),
                          ("entries", I), ("areas", I), ("area_list", V), ("written_as", V)],
    "asset_crud": [("entry_unit", V), ("area", V), ("table_name", V), ("ops", V), ("units", I)],
    "asset_vendor": [("feature", V), ("family", V), ("statements", I), ("units", I)],
    "lib_declared": [("source", V), ("path", V), ("group_id", V), ("artifact_id", V), ("version", V), ("scope", V)],
    "lib_jars": [("path", V), ("file", V), ("title", V), ("version", V), ("classes", I), ("packages", I),
                 ("files_using", I), ("error", V)],
    "lib_usage": [("package", V), ("matched_by", V), ("library", V), ("files", I), ("areas", I)],
    "asset_complexity": [("unit_key", V), ("type_fqn", V), ("area", V), ("stmts", I), ("cyclomatic", I),
                         ("cognitive", I), ("max_nesting", I), ("grade", V), ("in_pattern", B)],
    "asset_unreached": [("unit_key", V), ("type_fqn", V), ("area", V), ("stmts", I), ("reason", V),
                        ("whole_class", B)],
    "asset_external": [("category", V), ("how", V), ("detail", V), ("path", V), ("line", I), ("unit_key", V),
                       ("type_fqn", V)],
    "asset_external_owners": [("type_fqn", V), ("area", V), ("categories", V), ("sites", I), ("callers", I)],
    "asset_id_comments": [("identifier", V), ("korean", V), ("uses", I), ("variants", I), ("kinds", V),
                          ("sample", V)],
    "asset_terms": [("token", V), ("korean", V), ("support", I), ("identifiers", I), ("share", D),
                    ("examples", V)],
    "asset_metrics": [("id", V), ("name", V), ("value", V), ("target", V), ("verdict", V)],
    "asset_run_info": [("key", V), ("value", V)],
}
SCHEMA.update(RS.SCHEMA)
NO_HASH = {"asset_metrics", "asset_run_info"}

# 외부 연동: 자바 표준(JDK) 클래스 이름 앞부분 → 분류
EXT_API = [  # 끝이 '.'이면 패키지 전체, 아니면 그 클래스 이름과 정확히 같을 때
    ("네트워크", ("java.net.", "javax.net.")),
    ("파일", ("java.io.File", "java.io.FileInputStream", "java.io.FileOutputStream", "java.io.FileReader",
            "java.io.FileWriter", "java.io.RandomAccessFile", "java.nio.file.", "java.nio.channels.FileChannel")),
    ("DB 직접 연결(JDBC)", ("java.sql.DriverManager", "java.sql.Connection", "java.sql.Statement",
                         "java.sql.PreparedStatement", "java.sql.CallableStatement")),
    ("외부 프로그램 실행", ("java.lang.Runtime", "java.lang.ProcessBuilder")),
    ("원격 호출(RMI)", ("java.rmi.",)),
]


def ext_category(rt):
    for cat, pres in EXT_API:
        for p in pres:
            if (p.endswith(".") and rt.startswith(p)) or rt == p:
                return cat
    return None
_IP = re.compile(r"(?<![\w.])((?:25[0-5]|2[0-4]\d|1?\d?\d)(?:\.(?:25[0-5]|2[0-4]\d|1?\d?\d)){3})(?::\d{2,5})?(?![\w.])")
_URL = re.compile(r"\b(?:https?|ftp|sftp|ftps|ldaps?|tcp|smtp|rmi|iiop)://[^\s\"'<>]+", re.I)
_JDBC = re.compile(r"\bjdbc:[a-z0-9]+:[^\s\"'<>]+", re.I)
_WINPATH = re.compile(r"^[A-Za-z]:[\\/][^\s]*$")
_UNIXPATH = re.compile(r"^/(?:home|usr|var|tmp|data|app|apps|opt|etc|mnt|log|logs|svc|batch|nas|share|backup)"
                       r"(?:/[^\s]*)?$")
_HANGUL = re.compile(r"[가-힣][가-힣0-9]*(?:[ \t]+[가-힣0-9]+)*")
_SPLIT = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")
# 한글 낱말 끝이 이것이면 이름(명사)보다 서술어·조사일 가능성이 커서 뺀다
_ENDINGS = ("다", "를", "을", "는", "한", "할", "된", "될", "하는", "하고", "하여", "에서", "으로", "의")
_LABEL = re.compile(r"^[가-힣A-Za-z ]{1,12}?\s*[:：]\s*(.*)$")
_ACCESSOR = re.compile(r"^(get|set|is|has)[A-Z_]")


def _log(quiet):
    def f(s):
        if not quiet:
            print(s, flush=True)
    return f


class _Ranges:
    """파일별 메서드 줄 범위 → 줄이 속한 가장 안쪽 메서드."""

    def __init__(self, rows):
        self.by = defaultdict(list)
        for uk, path, line, end in rows:
            self.by[path].append((line, end, uk))
        for p in self.by:
            self.by[p].sort()

    def find(self, path, line):
        best = None
        for s, e, uk in self.by.get(path, ()):
            if s > line:
                break
            if s <= line <= e and (best is None or (e - s) < (best[1] - best[0])):
                best = (s, e, uk)
        return best[2] if best else None

    def at(self, path, line):
        for s, e, uk in self.by.get(path, ()):
            if s == line:
                return uk
        return None


def load_fnd(out):
    import duckdb
    dbp = os.path.join(out, "fnd.duckdb")
    if not os.path.exists(dbp):
        raise SystemExit("기본 단계 결과가 없습니다: %s  (먼저 'jexpat fnd run 소스폴더 -o %s')" % (dbp, out))
    con = duckdb.connect(dbp, read_only=True)
    F = {}
    ri = dict(con.execute("select key, value from run_info").fetchall())
    F["root"] = ri.get("root")
    try:
        F["fnd_cfg"] = json.loads(ri.get("config") or "{}")
    except ValueError:
        F["fnd_cfg"] = {}
    F["java"] = [r[0] for r in con.execute("select path from files where kind='java' order by path").fetchall()]
    F["xml"] = [r[0] for r in con.execute("select path from files where kind='xml' order by path").fetchall()]
    F["generated"] = {r[0] for r in con.execute("select path from files where generated").fetchall()}
    F["types"] = {r[0]: {"area": r[1], "origin": r[2], "ann": [a for a in (r[3] or "").split(";") if a],
                         "path": r[4], "line": r[5], "end": r[6], "pkg": r[7]}
                  for r in con.execute("select fqn, area, origin, annotations, path, line, end_line, package "
                                       "from types").fetchall()}
    F["methods"] = {r[0]: {"type": r[1], "path": r[2], "name": r[3], "params": r[4], "line": r[5], "end": r[6],
                           "stmts": r[7], "unit": r[8], "ctor": r[9], "static": r[10],
                           "ann": [a for a in (r[11] or "").split(";") if a], "abstract": r[12]}
                    for r in con.execute("select unit_key, type_fqn, path, name, params, line, end_line, stmts, is_unit, "
                                         "is_ctor, is_static, annotations, is_abstract from methods").fetchall()}
    F["calls"] = con.execute("select unit_key, line, kind, method, recv_type, recv_origin, target_unit from calls "
                             "order by unit_key, seq").fetchall()
    F["vlinks"] = con.execute("select distinct unit_key, xml_path, coalesce(xml_line, 0), value, coalesce(tag, ''), "
                              "coalesce(attr, '') from value_links where xml_path is not null "
                              "order by 1, 2, 3, 4, 5, 6").fetchall()
    F["cxlinks"] = con.execute("select distinct type_fqn, xml_path from class_xml_links order by 1, 2").fetchall()
    try:
        F["pairs"] = con.execute("select distinct p.type_fqn, p.path from file_pairs p join files f on f.path = p.path "
                                 "and f.kind = 'xml' order by 1, 2").fetchall()
    except Exception:
        F["pairs"] = []
    F["xml_nodes"] = con.execute("select path, line, tag, attr, value from xml_nodes order by path, line").fetchall()
    try:  # 0.7.0부터
        F["pairs_all"] = con.execute("select type_fqn, path from file_pairs order by 1, 2").fetchall()
        F["xml_kinds"] = con.execute("select kind, files, partial_files, common_paths, example from xml_kinds").fetchall()
    except Exception:
        F["pairs_all"], F["xml_kinds"] = [], []
    sv = set()
    for uk, sa in con.execute("select unit_key, str_args from calls where str_args <> ''").fetchall():
        try:
            for it in json.loads(sa):
                if len(it) > 1 and isinstance(it[1], str):
                    sv.add((uk, it[1]))
        except ValueError:
            pass
    F["str_vals"] = sorted(sv)
    con.close()
    return F


# ---------------------------------------------------------------- SQL
def _blank(t):
    return not (t or "").strip()


def _direct_text(el):
    """요소에 직접 적힌 글(자기 text + 자식 뒤 tail). 자식 요소 안의 글은 뺀다."""
    return (el.text or "") + "".join((c.tail or "") for c in el)


def _includes_like(el):
    """글도 자식 요소도 없이 속성만 있는 요소(다른 곳의 SQL 조각을 끼워 넣는 표시일 수 있음)."""
    return isinstance(el.tag, str) and _blank(el.text) and not any(isinstance(c.tag, str) for c in el) and len(el.attrib) > 0


class _XmlSql:
    """XML 안의 SQL 찾기(특정 태그 이름은 보지 않는다).
    - 요소에 직접 적힌 글이 있고, 자식 글까지 이은 전체가 SQL이면 그 요소를 SQL 하나로 본다(맨 앞 주석·맨 앞 자식 요소 허용).
    - SQL 요소 안에 따로 완결된 SQL 요소(예: 키 생성용 조회)가 있으면 따로 센다(부모 글에서 뺀다).
    - 글 없이 속성만 있는 요소의 속성값이, 같은 파일(없으면 다른 파일)에서 하나뿐인 요소의 속성값과 같으면
      그 요소의 글을 끼워 넣는다('조각 끼워 넣기'. 다른 파일은 '루트 속성값.값' 형태도 본다). 깊이 5까지.
    - 같은 부모 아래 같은 태그 형제가 3개 이상 SQL이고 80% 이상이면, 나머지 형제도 앞부분 300자 안의 SQL 시작 단어부터 다시 본다."""

    def __init__(self, roots):
        self.roots = roots  # {rel: root}
        self.by_val = defaultdict(list)  # 값 → [(rel, el)]
        self.root_vals = {}
        for rel, r in roots.items():
            self.root_vals[rel] = {v for v in r.attrib.values() if v}
            for el in r.iter():
                if not isinstance(el.tag, str) or _includes_like(el):
                    continue
                for v in el.attrib.values():
                    if v and " " not in v:
                        self.by_val[v].append((rel, el))
        self.used_frag = 0

    def fragment(self, rel, el):
        for v in el.attrib.values():
            c = [e for r2, e in self.by_val.get(v, ()) if r2 == rel and e is not el]
            if len(c) == 1:
                return rel, c[0]
            if not c and "." in v:
                ns, idv = v.rsplit(".", 1)
                c = [(r2, e) for r2, e in self.by_val.get(idv, ()) if ns in self.root_vals.get(r2, ())]
                if len(c) == 1:
                    return c[0]
            if not c:
                c = self.by_val.get(v, [])
                if len(c) == 1:
                    return c[0]
        return None

    def own_sql(self, rel, el):
        return sqlx.looks_like((el.text or "").strip()) and sqlx.parse(self.full(rel, el).strip()) is not None

    def full(self, rel, el, depth=0, seen=None):
        seen = seen or set()
        parts = [el.text or ""]
        for c in el:
            if isinstance(c.tag, str):
                if depth < 5 and self.own_sql(rel, c):
                    pass  # 따로 완결된 SQL 요소: 부모 글에서 뺀다(따로 센다)
                elif _includes_like(c) and depth < 5:
                    f = self.fragment(rel, c)
                    if f is not None and id(f[1]) not in seen:
                        self.used_frag += 1
                        parts.append(" " + self.full(f[0], f[1], depth + 1, seen | {id(f[1])}) + " ")
                else:
                    parts.append(self.full(rel, c, depth + 1, seen))
            parts.append(c.tail or "")
        return "".join(parts)


def _xml_sql(root, xml_paths, log, fallback="cp949"):
    """XML 안의 SQL. 반환 ([(path, line, owner, text, has_children, attr_values, xpath)], {path: 요소 목록}, 통계)."""
    from ..xml_facts import parse as xparse
    roots = {}
    for rel in xml_paths:
        try:
            with open(os.path.join(root, rel), "rb") as fh:
                data = fh.read()
        except OSError:
            continue
        r, _ = xparse(data, fallback)
        if r is not None:
            roots[rel] = r
    X = _XmlSql(roots)
    out, nodes = [], {}
    st = Counter()
    for rel in sorted(roots):
        r = roots[rel]
        tree = r.getroottree()
        acc = []
        accepted = set()

        def take(el, text, how):
            accepted.add(el)
            tag = el.tag.split("}", 1)[-1]
            attrs = " ".join('%s="%s"' % (k.split("}", 1)[-1], v) for k, v in sorted(el.attrib.items()))
            kids = any(isinstance(c.tag, str) and not _includes_like(c) for c in el)
            acc.append((rel, el.sourceline or 0, ("<%s %s>" % (tag, attrs)).replace(" >", ">"), text.strip(),
                        kids, {v for v in el.attrib.values()}, _xpath(tree, el)))
            st[how] += 1

        for el in r.iter():
            if not isinstance(el.tag, str):
                continue
            inside = any(a in accepted for a in el.iterancestors())
            if inside and not X.own_sql(rel, el):
                continue
            if _blank(_direct_text(el)):
                continue
            full = X.full(rel, el)
            if sqlx.parse(full.strip()) is None:
                continue
            take(el, full, "중첩 문장" if inside else "기본")
        # 같은 부모·같은 태그 형제의 대부분이 SQL이면 나머지도 다시 본다
        groups = defaultdict(list)
        for el in r.iter():
            if isinstance(el.tag, str) and el.getparent() is not None:
                groups[(el.getparent(), el.tag)].append(el)
        for (_par, _tg), els in groups.items():
            n_ok = sum(1 for e in els if e in accepted)
            if n_ok < 3 or n_ok == len(els) or n_ok / len(els) < 0.8:
                continue
            for e in els:
                if e in accepted or _blank(_direct_text(e)):
                    continue
                t = sqlx.from_first_keyword(X.full(rel, e).strip())
                if t and sqlx.parse(t) is not None:
                    take(e, t, "형제 구조")
        if acc:
            out += acc
            els = []
            for el in r.iter():
                if isinstance(el.tag, str):
                    els.append((el.sourceline or 0, _xpath(tree, el), el.tag.split("}", 1)[-1],
                                frozenset(k.split("}", 1)[-1] for k in el.attrib)))
            nodes[rel] = els
    st["조각 끼워 넣기"] = X.used_frag
    return out, nodes, st


def _xpath(tree, el):
    return tuple(tree.getpath(el).split("/")[1:])


def _common(a, b):
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def _scope_hits(sqls_in_file, els, xl, tag, attr):
    """값 연결이 SQL 요소 밖(이웃 요소)을 가리킬 때: 그 요소와 가장 가까운(공통 조상이 가장 깊은) SQL.
    그 범위 안에 같은 종류 요소가 하나뿐일 때만(여러 개면 열·항목 정의 같은 것이라 이름표로 보지 않는다)."""
    at = [e for e in els if e[0] == xl and e[2] == tag and (attr == "#text" or attr in e[3])]
    if not at:
        return []
    sql_paths = [s["xpath"] for s in sqls_in_file]
    out = []
    for e in at:
        if any(e[1][:len(p)] == p for p in sql_paths):
            continue  # SQL 요소 안쪽은 앞 단계에서 다룬다
        depth = {id(s): _common(e[1], s["xpath"]) for s in sqls_in_file}
        best = max(depth.values())
        hits = [s for s in sqls_in_file if depth[id(s)] == best]
        scope = e[1][:best]
        same = [x for x in els if x[1][:best] == scope and x[2] == tag and (attr == "#text" or attr in x[3])
                and not any(x[1][:len(p)] == p for p in sql_paths)]
        if len(same) == 1:
            out += hits
    return out


def _sql_id(src, path, line, n):
    return "SQL-%s-%s:%d#%d" % (src, path, line, n)


# ---------------------------------------------------------------- 약어 사전
def _korean(comment):
    t = comment
    t = re.sub(r"^\s*/\*+|\*+/\s*$", "", t)
    t = re.sub(r"^\s*//+", "", t)
    for line in t.splitlines():
        s = line.strip().lstrip("*").strip()
        if not s or s.startswith("@"):
            continue
        lab = _LABEL.match(s)
        if lab:  # '항목명 : 값' 꼴이면 앞의 항목명이 아니라 값을 쓴다. 값에 한글이 없으면 이 줄은 건너뛴다
            s = lab.group(1)
        m = _HANGUL.search(s)
        if m:
            return m.group(0).strip()[:30]
    return None


def _params_doc(comment):
    out = {}
    for m in re.finditer(r"@param\s+(\w+)\s+([^\n]*)", comment):
        k = _HANGUL.search(m.group(2))
        if k:
            out[m.group(1)] = k.group(0).strip()[:30]
    return out


def split_ident(name):
    return [t.lower() for t in _SPLIT.findall(name) if len(t) >= 2 and not t.isdigit()]


def infer_terms(id_phrase, acfg):
    """식별자 → 한글 구절에서 조각 단어 → 한글 낱말 추정.
    조건: 2글자 이상, 그 조각이 든 식별자의 term_min_share 이상에 나옴, 전체 구절보다 term_min_lift 배 이상 자주 나옴.
    조건을 넘는 것 중 가장 긴 것."""
    def subs(ph):
        out = set()
        for w in ph.split():  # 띄어쓴 낱말 안에서만 자른다
            for i in range(len(w)):
                for j in range(i + 2, min(len(w), i + 6) + 1):
                    x = w[i:j]
                    if not x.endswith(_ENDINGS):
                        out.add(x)
        return out

    # 근거는 '서로 다른 주석 구절' 수로 센다. 한 주석을 여러 식별자가 함께 쓰면(묶음 주석·'업무명' 같은 머리말)
    # 근거 1개로 본다. 그래야 그 식별자들의 모든 조각이 같은 낱말로 잘못 붙지 않는다.
    by_tok = defaultdict(list)
    toks_of = {}
    glob = Counter()
    seen_ph = set()
    for ident, ph in sorted(id_phrase.items()):
        toks = sorted(set(split_ident(ident)))
        toks_of[ident] = toks
        phc = re.sub(r"\s+", " ", ph).strip()
        if phc not in seen_ph:
            seen_ph.add(phc)
            glob.update(subs(phc))
        for t in toks:
            by_tok[t].append((ident, phc))
    N = len(seen_ph)
    best = {}
    for t, lst in sorted(by_tok.items()):
        phs = sorted({ph for _, ph in lst})
        n = len(phs)
        if n < acfg["term_min_support"]:
            continue
        cnt = Counter()
        for ph in phs:
            cnt.update(subs(ph))
        ok = [(s, c) for s, c in cnt.items() if c >= acfg["term_min_support"] and c / n >= acfg["term_min_share"]
              and (c / n) / (glob[s] / N) >= acfg["term_min_lift"] and _edge_ok(s, phs)]
        if not ok:
            continue
        s, top = sorted(ok, key=lambda x: (-len(x[0]), -x[1], x[0]))[0]
        best[t] = (s, top, n, [i for i, ph in lst if s in ph][:3], len(lst))
    # 늘 같이 나오는 다른 조각의 낱말이 들어 있으면 떼어낸다(custNo만 있을 때 cust→고객번호 방지)
    co = defaultdict(Counter)
    for ident, toks in toks_of.items():
        for a in toks:
            for b in toks:
                if a != b:
                    co[a][b] += 1
    # 늘 같이 붙어 다니는 다른 조각과 낱말이 같으면, 근거가 더 많은 쪽에만 남긴다(rate·low·high가 모두 '금리'가 되는 것 방지)
    #  근거 많은 순으로 보며, 이미 남긴 조각과만 비교한다(서로 지워 둘 다 사라지는 것 방지)
    drop, kept = set(), set()
    for t in sorted(best, key=lambda t: (-best[t][1], -best[t][4], t)):
        s, top, n, ex, nid = best[t]
        if any(best[o][0] == s and co[t][o] / nid >= 0.5 for o in kept):
            drop.add(t)
        else:
            kept.add(t)
    out = {}
    for t, (s, top, n, ex, nid) in best.items():
        if t in drop:
            continue
        for o, c in co[t].most_common():
            if o in best and c / nid >= 0.5 and best[o][0] != s and best[o][0] in s and len(best[o][0]) < len(s):
                rest = s.replace(best[o][0], "", 1)
                if rest:
                    s = rest
        out[t] = (s, top, n, ex, nid)
    return out


def _edge_ok(s, phs):
    """낱말 중간에서 잘린 조각은 뺀다: 나올 때마다 바로 뒤(또는 앞)에 같은 글자가 붙어 있으면
    더 긴 말의 일부로 본다(업데이트→'데이', 모니터→'모니'). 뒤·앞 글자가 여러 가지면 합성어의 한 부분으로 둔다."""
    nxt, prv = set(), set()
    for ph in phs:
        for w in ph.split():
            i = w.find(s)
            while i >= 0:
                nxt.add(w[i + len(s)] if i + len(s) < len(w) else "")
                prv.add(w[i - 1] if i > 0 else "")
                i = w.find(s, i + 1)
    if not nxt:
        return False
    return not ((len(nxt) == 1 and "" not in nxt) or (len(prv) == 1 and "" not in prv))


# ---------------------------------------------------------------- 실행
def run(out, cfg, quiet=False):
    log = _log(quiet)
    t0 = time.time()
    acfg = cfg["asset"]
    F = load_fnd(out)
    root = F["root"]
    if not root or not os.path.isdir(root):
        raise SystemExit("소스 폴더를 찾을 수 없습니다: %s (기본 단계를 이 컴퓨터에서 다시 돌리십시오)" % root)
    types, methods = F["types"], F["methods"]
    adir = os.path.join(out, "asset")
    os.makedirs(adir, exist_ok=True)
    rng = _Ranges([(uk, m["path"], m["line"], m["end"]) for uk, m in methods.items()])
    trng = _Ranges([(fqn, t["path"], t["line"], t["end"]) for fqn, t in types.items()])
    fallback = cfg["fnd"]["fallback_encoding"]

    log("[asset 1/6] 자바 소스 다시 읽기(문자열·주석·복잡도·import)")
    J = {}
    for rel in F["java"]:
        try:
            with open(os.path.join(root, rel), "rb") as fh:
                data = fh.read()
        except OSError:
            continue
        text, _ = decode(data, fallback)
        try:
            J[rel] = jscan(rel, text.encode("utf-8"))
        except Exception:
            continue
    log("  자바 파일 %d" % len(J))

    # 3단계 연계(진입점·줄기). 결과가 있든 없든 같은 규칙으로 메모리에서 계산한다.
    from ..lp.run import compute as lp_compute, load as lp_load, scan_screens, _patterns_of_units
    LF = lp_load(out)
    screens = scan_screens(LF["root"], cfg["link"])
    LR = lp_compute(LF, cfg, screens)
    chains, call = LR["chains"], LR["call"]
    sp_of, bp_of = _patterns_of_units(out)

    # ---------------- 1. SQL
    log("[asset 2/6] SQL 찾기·테이블 CRUD")
    sqls = []  # dict
    for rel in sorted(J):
        R = J[rel]
        per = defaultdict(list)
        for line, txt, var, accd in R["strings"]:
            s = txt.strip()
            if not sqlx.looks_like(s.replace(sqlx.VAR, "").strip()) and not sqlx.looks_like(s):
                continue
            s2 = s
            if s2.startswith(sqlx.VAR):
                continue
            p = sqlx.parse(s2)
            if p is None:
                continue
            uk = rng.find(rel, line)
            if uk and not methods[uk]["unit"]:
                uk = None  # 필드 초기값(기본 단계의 가짜 메서드) → 상수 SQL로 본다
            per[uk].append((line, s2, var, p))
        for uk, lst in per.items():
            # 같은 메서드 안에서 더 긴 SQL에 들어 있는 조각은 뺀다
            lst.sort(key=lambda r: (-len(sqlx.normalize(r[1])), r[0]))
            kept = []
            for r in lst:
                n = sqlx.normalize(r[1])
                if any(n in sqlx.normalize(k[1]) for k in kept):
                    continue
                kept.append(r)
            for line, s, var, p in sorted(kept, key=lambda r: (r[0], r[1])):
                owner = uk or trng.find(rel, line)
                sqls.append({"src": "JAVA", "path": rel, "line": line, "unit": uk, "owner": owner, "text": s,
                             "parse": p, "dyn": sqlx.dynamic_marks(s, java_concat=var), "units": set(), "how": []})
    xs, xnodes, xst = _xml_sql(root, F["xml"], log, cfg["fnd"]["fallback_encoding"])
    if xst:
        log("  XML 안 SQL 찾은 방법: " + ", ".join("%s %d" % kv for kv in sorted(xst.items()) if kv[1]))
    for rel, line, owner, text, kids, avals, xp in xs:
        p = sqlx.parse(text)
        sqls.append({"src": "XML", "path": rel, "line": line, "unit": None, "owner": owner, "text": text,
                     "parse": p, "dyn": sqlx.dynamic_marks(text, xml_children=kids), "units": set(), "how": [],
                     "avals": avals, "xpath": xp})
    # 테이블 이름: 앞에 붙은 소유자(스키마) 이름을 떼고 합쳐 센다. 적힌 그대로의 이름은 따로 남긴다.
    written = defaultdict(set)
    for s in sqls:
        if not s["parse"]:
            continue
        tl = []
        for t, op in s["parse"]["tables"]:
            b = t.rsplit(".", 1)[-1] if acfg["table_strip_schema"] else t
            written[b].add(t)
            if (b, op) not in tl:
                tl.append((b, op))
        s["parse"]["tables"] = tl
    # 순번·ID
    cnt = Counter()
    for s in sqls:
        k = (s["src"], s["path"], s["line"])
        cnt[k] += 1
        s["id"] = _sql_id(s["src"], s["path"], s["line"], cnt[k])
    # 메서드와 잇기
    #  (1) 메서드 안에 직접 있는 SQL
    for s in sqls:
        if s["src"] == "JAVA" and s["unit"]:
            s["units"].add(s["unit"])
            s["how"].append("메서드 안")
    #  (2) 필드 상수 SQL → 그 이름을 쓰는 메서드
    fconst = {}
    for s in sqls:
        if s["src"] == "JAVA" and not s["unit"]:
            for kind, name, line in J[s["path"]]["decls"]:
                if kind == "field" and line == s["line"]:
                    fconst[(s["path"], name)] = s
                    t = types.get(s["owner"]) if s["owner"] else None
                    simple = s["owner"].rsplit(".", 1)[-1].split("$")[-1] if s["owner"] else ""
                    fconst[("*", simple + "." + name)] = s
    if fconst:
        for rel, R in J.items():
            for mline, name, line in R["refs"]:
                s = fconst.get((rel, name)) or fconst.get(("*", name))
                if s is None:
                    continue
                uk = rng.at(rel, mline) or rng.find(rel, line)
                if uk and uk not in s["units"]:
                    s["units"].add(uk)
                    s["how"].append("상수 사용")
    #  (3) XML SQL ← 값 연결(기본 단계의 value_links: 메서드 → XML 위치)
    xml_at = defaultdict(list)
    for s in sqls:
        if s["src"] == "XML":
            xml_at[(s["path"], s["line"])].append(s)
    by_xml = defaultdict(list)
    for s in sqls:
        if s["src"] == "XML":
            by_xml[s["path"]].append(s)
    val_files = defaultdict(set)  # (값, 태그, 속성) → 그 값이 가리키는 XML 파일들
    for uk, xp, xl, val, tg, at in F["vlinks"]:
        val_files[(val, tg, at)].add(xp)
    for uk, xp, xl, val, tg, at in F["vlinks"]:
        hits = xml_at.get((xp, xl), ())
        how = "값 연결"
        if not hits:
            # 파일 단위로 이어진 값: 그 파일 안 SQL 요소의 속성값과 같거나, 값이 '.속성값'으로 끝나면
            hits = [s for s in by_xml.get(xp, ()) if val in s["avals"]
                    or any(a and val.endswith("." + a) for a in s["avals"])]
        if not hits and xp in by_xml and len(val_files[(val, tg, at)]) == 1:
            # 값이 SQL 요소 밖의 이웃 요소(예: <이름표>값</이름표><sql>…)를 가리키고, 그 값이 한 파일에만 있을 때
            if xl:
                hits = _scope_hits(by_xml[xp], xnodes.get(xp, ()), xl, tg, at)
            elif len(by_xml[xp]) == 1:
                hits = by_xml[xp]  # 파일 단위 연결이고 그 파일에 SQL이 하나뿐
            how = "값 연결(이웃 요소)"
        for s in hits:
            if uk not in s["units"]:
                s["units"].add(uk)
                s["how"].append(how)
    #  (4) XML SQL ← 클래스와 이어진 XML 파일 안에서 속성값 = 메서드 이름
    meth_by_type = defaultdict(list)
    for uk, m in methods.items():
        meth_by_type[m["type"]].append(uk)
    for t, xp in F["cxlinks"]:
        for s in by_xml.get(xp, ()):
            for uk in meth_by_type.get(t, ()):
                if methods[uk]["name"] in s["avals"] and uk not in s["units"]:
                    s["units"].add(uk)
                    s["how"].append("클래스-XML 이름")
    #  (4b) 같은 이름 짝(클래스 ↔ 이름이 같은 XML 파일) 안에서 속성값 = 메서드 이름
    for t, xp in F.get("pairs", ()):
        for s in by_xml.get(xp, ()):
            for uk in meth_by_type.get(t, ()):
                if methods[uk]["name"] in s["avals"] and uk not in s["units"]:
                    s["units"].add(uk)
                    s["how"].append("같은 이름 파일")
    #  (5) 다른 SQL 요소 안에 든 SQL(예: 키 만들기용 조회)은 바깥 SQL을 부르는 메서드를 함께 쓴다
    for xp, lst in by_xml.items():
        for s in lst:
            if s["units"] or not s.get("xpath"):
                continue
            outer = [o for o in lst if o is not s and o.get("xpath") and len(o["xpath"]) < len(s["xpath"])
                     and tuple(s["xpath"][:len(o["xpath"])]) == tuple(o["xpath"])]
            for o in outer:
                for uk in sorted(o["units"]):
                    if uk not in s["units"]:
                        s["units"].add(uk)
                        s["how"].append("바깥 SQL 안")
    unit_sql = defaultdict(list)
    for s in sqls:
        for uk in s["units"]:
            unit_sql[uk].append(s)
    T = {k: [] for k in SCHEMA}
    for s in sorted(sqls, key=lambda s: s["id"]):
        p = s["parse"]
        tabs = " ".join("%s:%s" % (op, t) for t, op in p["tables"])
        vend = sqlx.vendor_marks(s["text"])
        s["vendor"] = vend
        T["asset_sql"].append((s["id"], s["src"], s["path"], s["line"], s["unit"], s["owner"], p["kind"], tabs,
                               len({t for t, _ in p["tables"]}), ", ".join(s["dyn"]),
                               ", ".join(n for n, _ in vend), ", ".join(sorted(set(s["how"]))),
                               s["text"].replace(sqlx.VAR, "«변수»")[:acfg["max_sql_text"]]))
        for uk in sorted(s["units"]):
            T["asset_sql_units"].append((s["id"], uk, ", ".join(sorted({h for h in s["how"]}))))
        for t, op in p["tables"]:
            T["asset_sql_tables"].append((s["id"], t, op))
    # 테이블 사용
    tu = defaultdict(lambda: {"C": set(), "R": set(), "U": set(), "D": set(), "units": set(), "entries": set(),
                              "areas": set(), "st": set()})
    for s in sqls:
        for t, op in s["parse"]["tables"]:
            x = tu[t]
            x[op].add(s["id"])
            x["st"].add(s["id"])
            x["units"] |= s["units"]
            for uk in s["units"]:
                a = types.get(methods[uk]["type"], {}).get("area") if uk in methods else None
                if a:
                    x["areas"].add(a)
    # 진입점별 CRUD(줄기에 든 메서드의 SQL을 모음)
    for c in sorted(chains, key=lambda c: c["entry"]):
        agg = defaultdict(lambda: [set(), set()])
        for uk in c["methods"]:
            for s in unit_sql.get(uk, ()):
                for t, op in s["parse"]["tables"]:
                    agg[t][0].add(op)
                    agg[t][1].add(uk)
        for t in sorted(agg):
            ops = "".join(o for o in "CRUD" if o in agg[t][0])
            T["asset_crud"].append((c["entry"], c["area"], t, ops, len(agg[t][1])))
            tu[t]["entries"].add(c["entry"])
    for t in sorted(tu):
        x = tu[t]
        T["asset_table_usage"].append((t, len(x["C"]), len(x["R"]), len(x["U"]), len(x["D"]), len(x["st"]),
                                       len(x["units"]), len(x["entries"]), len(x["areas"]),
                                       ", ".join(sorted(x["areas"]))[:500], ", ".join(sorted(written.get(t, ())))[:500]))
    vc = defaultdict(lambda: [set(), set()])
    for s in sqls:
        for n, fam in s["vendor"]:
            vc[(n, fam)][0].add(s["id"])
            vc[(n, fam)][1] |= s["units"]
    for (n, fam), (st, us) in sorted(vc.items(), key=lambda kv: (-len(kv[1][0]), kv[0])):
        T["asset_vendor"].append((n, fam, len(st), len(us)))
    log("  SQL %d (자바 %d, XML %d), 메서드와 이어진 SQL %d, 테이블 %d" % (
        len(sqls), sum(s["src"] == "JAVA" for s in sqls), sum(s["src"] == "XML" for s in sqls),
        sum(bool(s["units"]) for s in sqls), len(tu)))

    # ---------------- 2. 라이브러리
    log("[asset 3/6] 라이브러리(빌드 설정, jar)")
    declared, jinfo = libs.collect(root, cfg["fnd"])
    for r in sorted(set(declared), key=lambda r: tuple("" if x is None else str(x) for x in r)):
        T["lib_declared"].append(r)
    pkg_jar = defaultdict(set)
    for j in jinfo:
        for p in j["packages"]:
            pkg_jar[p].add(j["path"])
    own_pkgs = {t["pkg"] for t in types.values() if t["pkg"]}
    jdk = tuple(cfg["fnd"]["jdk_prefixes"])
    groups = sorted({(r[2], r[3]) for r in declared if r[2]}, key=lambda g: (-len(g[0]), g))
    use = defaultdict(lambda: [set(), set(), None, None])  # 패키지 → [파일, 영역, 근거, 라이브러리]
    jar_files = defaultdict(set)
    area_of = {}
    for fqn in sorted(types):
        area_of.setdefault(types[fqn]["path"], types[fqn]["area"])
    for rel, R in J.items():
        area = area_of.get(rel)
        for name, static, wild in R["imports"]:
            pk = libs.package_of_import(name, static, wild)
            if pk in own_pkgs:
                continue
            u = use[pk]
            u[0].add(rel)
            if area:
                u[1].add(area)
    for pk, u in use.items():
        if pk in pkg_jar:
            u[2] = "jar"
            u[3] = ", ".join(sorted(j.rsplit("/", 1)[-1] for j in pkg_jar[pk]))
            for j in pkg_jar[pk]:
                jar_files[j] |= u[0]
        elif pk.startswith(jdk) or (pk + ".").startswith(jdk):
            u[2] = "JDK(자바 기본)" if not pk.startswith("javax.") else "javax(JDK 또는 별도 jar)"
        else:
            g = next((g for g in groups if pk == g[0] or pk.startswith(g[0] + ".")), None)
            g3 = None if g else next((g for g in groups if len(g[0].split(".")) >= 3
                                      and pk.split(".")[:3] == g[0].split(".")[:3]), None)
            if g:
                u[2] = "빌드 설정(groupId 일치)"
                u[3] = "%s:%s" % g
            elif g3:
                u[2] = "빌드 설정(groupId 앞 3마디 일치)"
                u[3] = "%s:%s" % g3
            else:
                u[2] = "확인 안 됨"
    for pk in sorted(use):
        u = use[pk]
        T["lib_usage"].append((pk, u[2], u[3], len(u[0]), len(u[1])))
    for j in sorted(jinfo, key=lambda j: j["path"]):
        T["lib_jars"].append((j["path"], j["file"], j["title"], j["version"], j["classes"], len(j["packages"]),
                              len(jar_files.get(j["path"], ())), j["error"]))
    log("  빌드 설정 의존성 %d, jar %d, 외부 패키지 %d" % (len(T["lib_declared"]), len(jinfo), len(use)))

    # ---------------- 3. 복잡도
    log("[asset 4/6] 복잡도")
    in_pat = set(sp_of) | set(bp_of)
    for rel, R in J.items():
        for line, end, name, cyc, cog, mx in R["complexity"]:
            uk = rng.at(rel, line)
            if not uk or not methods[uk]["unit"]:
                continue
            m = methods[uk]
            grade = "상" if cyc > acfg["cc_high"] else "중" if cyc > acfg["cc_mid"] else "하"
            T["asset_complexity"].append((uk, m["type"], types.get(m["type"], {}).get("area"), m["stmts"], cyc, cog,
                                          mx, grade, uk in in_pat))
    T["asset_complexity"].sort(key=lambda r: r[0])

    # ---------------- 4. 닿지 않는 코드
    log("[asset 5/6] 진입점에서 닿지 않는 코드")
    called = {v for u in call for v in call[u]}
    decl_types = {t for t, _ in F["cxlinks"]}
    jdk_ann = {"Override", "Deprecated", "SuppressWarnings", "SafeVarargs", "FunctionalInterface"}
    ch_ev = {c["entry"]: c.get("evidence") for c in chains}

    def evidence(uk):
        m = methods[uk]
        t = types.get(m["type"], {})
        if ch_ev.get(uk):
            return True
        if m["type"] in decl_types:
            return True
        if any(a not in jdk_ann for a in m["ann"]) or any(a not in jdk_ann for a in t.get("ann", [])):
            return True
        if "Override" in m["ann"]:
            return True
        if m["name"] == "main" and m["static"] and (m["params"] or "").replace(" ", "") in ("String[]", "String..."):
            return True
        return False

    biz = [uk for uk, m in methods.items() if m["unit"] and not m["ctor"]
           and types.get(m["type"], {}).get("origin") == "BIZ" and m["path"] not in F["generated"]]
    roots = sorted(uk for uk in biz if uk not in called and evidence(uk))
    # 비 BIZ(공용 등)에서 부르는 것도 닿은 것으로 본다: 공용 메서드는 진입점 판정 대상이 아니므로 모두 시작점
    roots += sorted(uk for uk, m in methods.items() if m["unit"] and types.get(m["type"], {}).get("origin") != "BIZ")
    seen = set(roots)
    todo = list(roots)
    while todo:
        u = todo.pop()
        for v in call.get(u, ()):
            if v not in seen:
                seen.add(v)
                todo.append(v)
    cand = []
    for uk in sorted(biz):
        if uk in seen:
            continue
        m = methods[uk]
        if _ACCESSOR.match(m["name"]) and (m["stmts"] or 0) <= acfg["accessor_max_stmts"]:
            continue
        reason = "진입점 근거 없음(아무도 부르지 않음)" if uk not in called else "근거 없는 코드에서만 불림"
        cand.append((uk, reason))
    cset = {uk for uk, _ in cand}
    by_t = defaultdict(list)
    for uk, m in methods.items():
        if m["unit"] and not m["ctor"]:
            by_t[m["type"]].append(uk)
    def _acc(uk):
        m = methods[uk]
        return bool(_ACCESSOR.match(m["name"])) and (m["stmts"] or 0) <= acfg["accessor_max_stmts"]

    whole = {t for t, us in by_t.items() if t not in decl_types and any(u in cset for u in us)
             and all(u in cset or _acc(u) for u in us)}
    for uk, reason in cand:
        m = methods[uk]
        T["asset_unreached"].append((uk, m["type"], types.get(m["type"], {}).get("area"), m["stmts"], reason,
                                     m["type"] in whole))
    log("  시작점 %d, 닿지 않는 메서드 후보 %d (클래스 전체 %d)" % (len(roots), len(cand), len(whole)))

    # ---------------- 5. 외부 연동
    log("[asset 6/6] 외부 연동 지점·약어 사전")
    ext_sites = defaultdict(lambda: [set(), 0])
    for uk, line, kind, meth, rt, ro, tu_ in F["calls"]:
        if not rt or rt.startswith("EXT?"):
            continue
        cat = ext_category(rt)
        if not cat:
            continue
        m = methods.get(uk, {})
        detail = "%s %s" % (rt.rsplit(".", 1)[-1], "생성" if kind == "new" else meth)
        T["asset_external"].append((cat, "자바 표준 API", "%s (%s)" % (detail, rt), m.get("path"), line, uk,
                                    m.get("type")))
        if m.get("type"):
            ext_sites[m["type"]][0].add(cat)
            ext_sites[m["type"]][1] += 1

    def lit_hits(s):
        out = []
        for rx, cat in ((_JDBC, "DB 접속 주소"), (_URL, "URL 주소"), (_IP, "IP 주소")):
            for m in rx.finditer(s):
                out.append((cat, m.group(0)))
        st = s.strip()
        if _WINPATH.match(st) or _UNIXPATH.match(st):
            out.append(("파일 경로", st))
        # 같은 글이 URL·DB 주소 안의 IP로 또 잡히지 않게
        if any(c in ("URL 주소", "DB 접속 주소") for c, _ in out):
            out = [o for o in out if o[0] != "IP 주소"]
        return out

    for rel in sorted(J):
        for line, val in J[rel]["literals"]:
            for cat, v in lit_hits(val):
                uk = rng.find(rel, line)
                T["asset_external"].append((cat, "자바 문자열", v[:300], rel, line, uk,
                                            methods[uk]["type"] if uk else trng.find(rel, line)))
    for path, line, tag, attr, val in F["xml_nodes"]:
        if attr in ("schemaLocation", "noNamespaceSchemaLocation") or attr.startswith("xmlns"):
            continue  # XML 표준의 이름공간 표기(실제 접속 주소 아님)
        for cat, v in lit_hits(val):
            T["asset_external"].append((cat, "XML 값(%s@%s)" % (tag, attr), v[:300], path, line, None, None))
    for dp, dns, fns in os.walk(root):
        dns[:] = sorted(d for d in dns if d not in set(cfg["fnd"]["exclude_dirs"]) and not d.startswith("."))
        for fn in sorted(fns):
            if not fn.lower().endswith(tuple(acfg["properties_exts"])):
                continue
            full = os.path.join(dp, fn)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            try:
                with open(full, "rb") as fh:
                    text, _ = decode(fh.read(), fallback)
            except OSError:
                continue
            for i, ln in enumerate(text.splitlines(), 1):
                s = ln.strip()
                if not s or s[0] in "#!":
                    continue
                kv = re.split(r"\s*[=:]\s*", s, maxsplit=1)
                if len(kv) == 2:
                    for cat, v in lit_hits(kv[1]):
                        T["asset_external"].append((cat, "설정 파일(%s)" % kv[0][:60], v[:300], rel, i, None, None))
    T["asset_external"].sort(key=lambda r: tuple("" if x is None else str(x) for x in r))
    callers = defaultdict(set)
    for uk, line, kind, meth, rt, ro, tgt in F["calls"]:
        if tgt and tgt in methods and uk in methods and methods[tgt]["type"] != methods[uk]["type"]:
            callers[methods[tgt]["type"]].add(uk)
    for t in sorted(ext_sites):
        cats, n = ext_sites[t]
        T["asset_external_owners"].append((t, types.get(t, {}).get("area"), ", ".join(sorted(cats)), n,
                                           len(callers.get(t, ()))))

    # ---------------- 6. 약어 사전
    pairs = defaultdict(Counter)
    kinds = defaultdict(set)
    sample = {}
    for rel in sorted(J):
        R = J[rel]
        by_end = defaultdict(list)
        by_start = defaultdict(list)
        for s, e, col, txt in R["comments"]:
            by_end[e].append(txt)
            by_start[s].append(txt)
        for kind, name, line in R["decls"]:
            got = None
            for txt in by_start.get(line, ()):  # 같은 줄 뒤 주석
                got = _korean(txt) or got
            if not got:
                for txt in by_end.get(line - 1, ()):  # 바로 윗줄 주석
                    got = _korean(txt) or got
            if kind == "method":
                for txt in by_end.get(line - 1, ()):
                    for pn, ko in _params_doc(txt).items():
                        pairs[pn][ko] += 1
                        kinds[pn].add("param")
                        sample.setdefault(pn, "%s:%d" % (rel, line))
            if got:
                pairs[name][got] += 1
                kinds[name].add(kind)
                sample.setdefault(name, "%s:%d" % (rel, line))
    id_phrase = {}
    for ident in sorted(pairs):
        ko, n = sorted(pairs[ident].items(), key=lambda kv: (-kv[1], kv[0]))[0]
        id_phrase[ident] = ko
        T["asset_id_comments"].append((ident, ko, sum(pairs[ident].values()), len(pairs[ident]),
                                       ", ".join(sorted(kinds[ident])), sample.get(ident)))
    terms = infer_terms(id_phrase, acfg)
    for t in sorted(terms):
        s, top, n, ex, nid = terms[t]
        T["asset_terms"].append((t, s, top, nid, round(top / n, 4), ", ".join(ex)))
    log("  외부 연동 %d곳, 주석 짝 식별자 %d, 추정 낱말 %d" % (len(T["asset_external"]), len(T["asset_id_comments"]),
                                                  len(T["asset_terms"])))

    # ---------------- 지표·저장
    from .. import profile as PF
    profs = PF.selected(out, cfg)
    log("[asset +] 프레임워크 정의 파일(프로필: %s)" % (", ".join(pr["name"] for pr in profs) or "없음"))
    T.update(RS.analyze(root, F, F.get("fnd_cfg") or cfg["fnd"], profs, fallback))
    for r in T["asset_resource_summary"]:
        log("  %s(%s) 파일 %d, 항목 %d, 자바와 이어진 파일 %d" % (r[1], r[0], r[3], r[4], r[6]))
    nunits = sum(1 for m in methods.values() if m["unit"])
    sql_units = {uk for s in sqls for uk in s["units"]}
    dyn_sub = sum(1 for s in sqls if any(d.startswith("문자열 치환") for d in s["dyn"]))
    ent_crud = {r[0] for r in T["asset_crud"]}
    grades = Counter(r[7] for r in T["asset_complexity"])
    hi_out = sum(1 for r in T["asset_complexity"] if r[7] == "상" and not r[8])
    M = [
        ("AS-1", "SQL 문장 수(자바 / XML)", "%d (%d / %d)" % (len(sqls), sum(s["src"] == "JAVA" for s in sqls),
                                                       sum(s["src"] == "XML" for s in sqls)), "", "INFO"),
        ("AS-1b", "메서드와 이어진 SQL 비율", "%.3f" % (sum(bool(s["units"]) for s in sqls) / len(sqls)) if sqls else "-",
         "", "INFO"),
        ("AS-1c", "테이블 수 / SQL을 쓰는 메서드 수", "%d / %d" % (len(tu), len(sql_units)), "", "INFO"),
        ("AS-1d", "진입점 중 테이블이 이어진 수", "%d / %d" % (len(ent_crud), len(chains)), "", "INFO"),
        ("AS-1e", "문자열 치환(${}) SQL 수", str(dyn_sub), "", "INFO"),
        ("AS-1f", "DB 전용 문법이 든 SQL 수", str(sum(1 for s in sqls if s["vendor"])), "", "INFO"),
        ("AS-1g", "호출하는 곳을 못 찾은 SQL 수", str(sum(1 for s in sqls if not s["units"])), "", "INFO"),
        ("AS-2", "빌드 설정 의존성 / jar 수", "%d / %d" % (len(T["lib_declared"]), len(jinfo)), "", "INFO"),
        ("AS-2b", "외부 패키지 중 출처 확인 안 됨", "%d / %d" % (sum(1 for u in use.values() if u[2] == "확인 안 됨"),
                                                    len(use)), "", "INFO"),
        ("AS-2c", "javax 패키지를 쓰는 파일 수", str(len({f for pk, u in use.items() if pk.startswith("javax.")
                                                for f in u[0]})), "", "INFO"),
        ("AS-3", "복잡도 등급 하/중/상(순환 복잡도 %d, %d 기준)" % (acfg["cc_mid"], acfg["cc_high"]),
         "%d / %d / %d" % (grades["하"], grades["중"], grades["상"]), "", "INFO"),
        ("AS-3b", "복잡도 상 중 패턴에 안 든 메서드", str(hi_out), "", "INFO"),
        ("AS-4", "닿지 않는 메서드 후보 / 업무 메서드", "%d / %d" % (len(cand), len(biz)), "", "INFO"),
        ("AS-4b", "메서드 전체가 닿지 않는 클래스", str(len(whole)), "", "INFO"),
        ("AS-5", "외부 연동: 자바 표준 API 호출 / 주소·경로 문자열",
         "%d / %d" % (sum(1 for r in T["asset_external"] if r[1] == "자바 표준 API"),
                      sum(1 for r in T["asset_external"] if r[1] != "자바 표준 API")), "", "INFO"),
        ("AS-6", "주석과 짝지은 식별자 / 추정 낱말", "%d / %d" % (len(T["asset_id_comments"]), len(T["asset_terms"])), "",
         "INFO"),
        ("AS-8", "프레임워크 프로필 / 정의 파일 종류", "%s / %d" % (", ".join(pr["name"] for pr in profs) or "없음",
                                                          len(T["asset_resource_summary"])), "", "INFO"),
    ] + [("AS-8:" + r[0], "%s(%s) 파일 / 항목 / 자바와 이어진 파일%s" % (r[1], r[0], " / 이어지지 않은 항목 / 항목 없는 메서드"
                                                               if r[7] is not None else ""),
          "%d / %d / %d" % (r[3], r[4], r[6]) + ((" / %d" % r[7]) + (" / %d" % r[8] if r[8] is not None else "")
                                                   if r[7] is not None else ""), "", "INFO")
         for r in T["asset_resource_summary"]] + [
        ("AS-7", "처리 시간", "%.1fs" % (time.time() - t0), "", "INFO"),
    ]
    T["asset_metrics"] = M
    T["asset_run_info"] = [("tool_version", C.TOOL_VERSION), ("units", str(nunits)), ("root", root)]
    hashes = write_tables(T, SCHEMA, adir, "asset.duckdb", NO_HASH)
    with open(os.path.join(adir, "table_hashes.json"), "w", encoding="utf-8") as fh:
        json.dump(hashes, fh, ensure_ascii=False, indent=1, sort_keys=True)
    write_report(adir, T, M)
    log("  완료: %s" % adir)
    return T, M


def _md(rows, cols, n=20):
    L = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for r in rows[:n]:
        L.append("| " + " | ".join("" if v is None else str(v).replace("|", "\\|").replace("\n", " ")[:120]
                                   for v in r) + " |")
    if len(rows) > n:
        L.append("\n… 외 %d행 (csv 참고)" % (len(rows) - n))
    return L


def short_unit(uk):
    """'경로#패키지.클래스#메서드(인자)' → '클래스.메서드(인자)'."""
    if not uk or "#" not in uk:
        return uk
    parts = uk.split("#")
    if len(parts) >= 3:
        return parts[-2].rsplit(".", 1)[-1] + "." + parts[-1]
    return parts[-1].rsplit(".", 1)[-1]


def write_report(adir, T, M):
    L = ["# 추가 분석 보고서\n",
         "기계적 규칙으로 뽑은 결과다. 업무 의미는 판단하지 않는다. 후보·추정은 사람이 확인해야 한다.\n",
         "## 지표\n"]
    L += _md([(m[0], m[1], m[2]) for m in M], ["ID", "항목", "값"], 50)
    L.append("\n## 1. 테이블 사용(많이 쓰는 순)\n")
    tu = sorted(T["asset_table_usage"], key=lambda r: (-r[5], r[0]))
    L += _md([(r[0], r[1], r[2], r[3], r[4], r[6], r[7], r[8]) for r in tu],
             ["테이블", "생성", "읽기", "수정", "삭제", "메서드", "진입점", "영역"])
    L.append("\n## 1b. DB 전용 문법\n")
    L += _md(T["asset_vendor"], ["문법", "DB", "SQL 수", "메서드 수"])
    L.append("\n## 1c. 호출하는 곳을 못 찾은 SQL(안 쓰는 SQL 후보)\n")
    L.append("소스 안에서 이 SQL을 부르는 곳을 못 찾았다. 다른 시스템·배치·화면에서 부를 수 있으니 확인 후보로만 본다.\n")
    L += _md([(r[2], r[3], r[6], r[7]) for r in T["asset_sql"] if not r[11]], ["파일", "줄", "종류", "테이블"], 50)
    L.append("\n## 2. 라이브러리 사용(파일 많은 순)\n")
    us = sorted(T["lib_usage"], key=lambda r: (-r[3], r[0]))
    L += _md(us, ["패키지", "출처", "라이브러리", "파일", "영역"])
    L.append("\n## 3. 복잡도 상위\n")
    cx = sorted(T["asset_complexity"], key=lambda r: (-r[4], r[0]))
    L += _md([(short_unit(r[0]), r[3], r[4], r[5], r[6], r[7], "예" if r[8] else "아니오") for r in cx],
             ["메서드", "문장", "순환", "인지", "중첩", "등급", "패턴 안"])
    L.append("\n## 4. 닿지 않는 메서드 후보\n")
    L += _md([(short_unit(r[0]), r[3], r[4], "예" if r[5] else "") for r in T["asset_unreached"]],
             ["메서드", "문장", "이유", "클래스 전체"])
    L.append("\n## 5. 외부 연동 담당 클래스\n")
    L += _md(sorted(T["asset_external_owners"], key=lambda r: (-r[4], r[0])),
             ["클래스", "영역", "분류", "호출 위치", "부르는 메서드"])
    L.append("\n## 5b. 주소·경로 문자열\n")
    L += _md([r for r in T["asset_external"] if r[1] != "자바 표준 API"], ["분류", "어디서", "값", "파일", "줄", "메서드",
                                                                     "클래스"])
    L.append("\n## 7. 프레임워크 정의 파일(프로필이 정한 종류)\n")
    L += _md([(r[1], r[0], r[2], r[3], r[4], r[5], r[6], r[7], r[8]) for r in T["asset_resource_summary"]],
             ["이름", "종류", "프로필", "파일", "항목", "필드", "자바와 이어진 파일", "이어지지 않은 항목", "항목 없는 메서드"])
    L.append("\n### 7b. 정의 파일 목록\n")
    L += _md([(r[0], r[2], r[3], r[4], r[5], short_unit(r[6]) if r[6] else "", r[7], r[8]) for r in T["asset_resource_files"]],
             ["종류", "파일", "항목", "필드", "속성", "클래스", "잇는 방법", "메서드 수"], 40)
    L.append("\n### 7c. XML 종류(루트 태그별)\n")
    L += _md(T["asset_xml_kinds"], ["루트", "파일", "부분 읽음", "자주 나오는 요소 경로", "예"], 30)
    L.append("\n## 6. 추정 낱말(약어 사전 초안)\n")
    L += _md(sorted(T["asset_terms"], key=lambda r: (-r[2], r[0])), ["조각", "한글", "근거 주석 수", "식별자 수", "비율", "예"], 50)
    with open(os.path.join(adir, "report.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
