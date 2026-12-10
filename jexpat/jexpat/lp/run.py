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
"""
import hashlib
import json
import os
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
                  ("classes", V), ("xml_files", V), ("com_classes", V), ("shape", V), ("sp_patterns", V), ("bp_patterns", V)],
    "lp_patterns": [("pattern_id", V), ("scope", V), ("members", I), ("areas", I), ("shape_edges", I), ("shape", V),
                    ("roles", V), ("entry_sp", V), ("entry_bp", V), ("rep_entry", V)],
    "lp_work_units": [("work_unit", I), ("chains", I), ("classes", I), ("xml_files", I), ("areas", I),
                      ("area_list", V), ("joined_by", V)],
    "lp_impact": [("node", V), ("node_kind", V), ("area", V), ("chains", I), ("areas", I), ("work_units", I), ("shared", B)],
    "lp_metrics": [("id", V), ("name", V), ("value", V), ("target", V), ("verdict", V)],
    "lp_run_info": [("key", V), ("value", V)],
}
NO_HASH = {"lp_metrics", "lp_run_info"}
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
    F["methods"] = {r[0]: {"type": r[1], "ctor": r[2], "abstract": r[3], "unit": r[4]}
                    for r in con.execute("select unit_key, type_fqn, is_ctor, is_abstract, is_unit from methods").fetchall()}
    F["calls"] = con.execute("select unit_key, target_unit from calls where target_unit is not null "
                             "order by unit_key, seq").fetchall()
    F["values"] = con.execute("select unit_key, seq, context, target, value, xml_path from value_links "
                              "where xml_path is not null order by unit_key, seq, xml_path").fetchall()
    F["decl"] = con.execute("select distinct type_fqn, xml_path from class_xml_links order by 1, 2").fetchall()
    F["xml_root"] = dict(con.execute("select path, xml_root from files where kind = 'xml'").fetchall())
    F["root"] = dict(con.execute("select key, value from run_info").fetchall()).get("root")
    con.close()
    return F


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
    for uk, seq, ctx, tgt, val, xp in F["values"]:
        if verdict[(ctx, tgt)] == RESOURCE:
            xml[uk].setdefault(xp, "XML:%s %s" % (F["xml_root"].get(xp) or "?", tgt))
    decl = defaultdict(set)
    for t, xp in F["decl"]:
        decl[t].add(xp)
    return call, xml, decl, ctx_rows, (disp_ok, disp_total)


def chain_of(entry, F, call, xml, decl, lcfg):
    """진입점에서 너비 우선으로 따라간다. 반환: 메서드 집합, XML {경로: 표지}, 모양 연결 집합, 깊이, 잘림 여부."""
    types, methods = F["types"], F["methods"]

    def label(uk):
        t = types.get(methods[uk]["type"], {})
        return ("COM:" if t.get("origin") == "COM" else "") + t.get("role", "OTHER")

    seen = {entry: 0}
    todo = [entry]
    xmls, shape = {}, set()
    maxd, trunc = 0, False
    et = methods[entry]["type"]
    for xp in sorted(decl.get(et, ())):
        lb = "XML선언:%s" % (F["xml_root"].get(xp) or "?")
        xmls.setdefault(xp, lb)
        shape.add((0, lb, label(entry)))
    while todo:
        u = todo.pop(0)
        d = seen[u]
        maxd = max(maxd, d)
        for xp, lb in sorted(xml.get(u, {}).items()):
            xmls.setdefault(xp, lb)
            shape.add((d + 1, label(u), lb))
        if types.get(methods[u]["type"], {}).get("origin") == "COM" and u != entry:
            continue  # 공통 클래스는 넣되 더 따라가지 않는다
        for v in sorted(call.get(u, ())):
            if v not in methods:
                continue
            shape.add((d + 1, label(u), label(v)))
            if v in seen:
                continue
            if d + 1 > lcfg["max_depth"] or len(seen) >= lcfg["max_methods"]:
                trunc = True
                continue
            seen[v] = d + 1
            todo.append(v)
    return set(seen), xmls, shape, maxd, trunc


def shape_text(shape):
    return "; ".join("%d %s → %s" % s for s in sorted(shape))


def run(out, cfg, quiet=False):
    log = _log(quiet)
    t0 = time.time()
    lcfg = cfg["link"]
    F = load(out)
    types, methods = F["types"], F["methods"]
    ldir = os.path.join(out, "link")
    os.makedirs(ldir, exist_ok=True)
    log("[link 1/4] 연결 만들기(호출·구현·값·선언)")
    call, xml, decl, ctx_rows, (disp_ok, disp_total) = build_edges(F, lcfg)
    called = {v for u in call for v in call[u]}
    log("  호출 연결 %d, XML 값 연결 메서드 %d, 선언 클래스 %d" % (sum(len(v) for v in call.values()), len(xml), len(decl)))
    log("[link 2/4] 진입점·줄기")
    sp_of, bp_of = _patterns_of_units(out)
    chains = []
    biz_units = [uk for uk, m in methods.items() if m["unit"] and not m["ctor"]
                 and types.get(m["type"], {}).get("origin") == "BIZ"]
    lone = 0
    for uk in sorted(biz_units):
        if uk in called:
            continue
        if not call.get(uk) and not xml.get(uk):
            lone += 1
            continue
        ms, xs, shape, depth, trunc = chain_of(uk, F, call, xml, decl, lcfg)
        if len(ms) < 2 and not any(not lb.startswith("XML선언") for lb in xs.values()):
            lone += 1
            continue
        cls = sorted({methods[m]["type"] for m in ms})
        chains.append({"entry": uk, "type": methods[uk]["type"], "area": types[methods[uk]["type"]]["area"],
                       "methods": ms, "xml": xs, "shape": frozenset(shape), "depth": depth, "trunc": trunc,
                       "classes": [c for c in cls if types.get(c, {}).get("origin") != "COM"],
                       "com": [c for c in cls if types.get(c, {}).get("origin") == "COM"]})
    log("  진입점 %d (연결 없는 메서드 %d 제외)" % (len(chains), lone))
    log("[link 3/4] 연계 패턴·작업 묶음")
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
    # 노드별 사용 줄기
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
    glue = defaultdict(Counter)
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
    for k in sorted(use):
        ix = use[k]
        if k not in shared and len(ix) >= 2:
            glue[chains[ix[0]]["wu"]][k] = len(ix)
    log("  연계 패턴 %d, 작업 묶음 %d, 공유 자원 %d" % (len(pats), len(order), len(shared)))
    log("[link 4/4] 표·보고서")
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
                               cnt(sp_of.get(m) for m in ms), cnt(bp_of.get(m) for m in ms)))
    for p in pats:
        roles = Counter()
        for c in p["chains"]:
            for m in c["methods"]:
                roles[types[methods[m]["type"]]["role"]] += 1
        T["lp_patterns"].append((p["id"], p["scope"], len(p["chains"]), len(p["areas"]), len(p["shape"]), p["text"],
                                 cnt(r for c in p["chains"] for m in c["methods"]
                                     for r in [types[methods[m]["type"]]["role"]]),
                                 cnt(sp_of.get(c["entry"]) for c in p["chains"]),
                                 cnt(bp_of.get(c["entry"]) for c in p["chains"]), p["chains"][0]["entry"]))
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
    M = [
        ("LP-0", "진입점(줄기) 수 / 줄기에 든 메서드 비율", "%d / %.1f%% (%d/%d)" % (
            len(chains), 100 * in_chain / max(n_unit, 1), in_chain, n_unit), "보고", "INFO"),
        ("LP-a", "추상·인터페이스 메서드 호출 중 구현 메서드를 찾은 비율",
         "%.1f%% (%d/%d)" % (100 * disp_ok / disp_total, disp_ok, disp_total) if disp_total else "해당 없음", "보고", "INFO"),
        ("LP-b", "값 연결 문맥: 자원 지정 / 키 접근 / 판단 불가", "%d / %d / %d" % (
            n_res, sum(1 for r in ctx_rows if r[6] == KEY), sum(1 for r in ctx_rows if r[6] == FEW)), "보고", "INFO"),
        ("LP-c", "XML이 붙은 줄기 비율", "%.1f%%" % (100 * sum(1 for c in chains if c["xml"]) / max(len(chains), 1)),
         "보고", "INFO"),
        ("LP-d", "연계 패턴 수 / 패턴에 든 줄기 비율", "%d / %.1f%%" % (
            len(pats), 100 * sum(len(p["chains"]) for p in pats) / max(len(chains), 1)), "보고", "INFO"),
        ("LP-e", "작업 묶음 수 / 가장 큰 묶음의 줄기 수 / 줄기 1개짜리 묶음 수", "%d / %d / %d" % (
            len(order), wsz[0] if wsz else 0, sum(1 for x in wsz if x == 1)), "보고", "INFO"),
        ("LP-f", "잘린 줄기(깊이 %d 또는 메서드 %d 초과)" % (lcfg["max_depth"], lcfg["max_methods"]),
         "%d" % sum(1 for c in chains if c["trunc"]), "보고", "INFO"),
        ("LP-1~4", "합성 정답 대조(줄기 정확도·키 접근 배제·패턴 묶기·작업 묶음)", "jexpat link selftest", "별도", "-"),
        ("LP-5", "사람 판정(상위 연계 패턴·작업 묶음이 실제 전환 단위로 쓸 만한가)", "검수에서", "PENDING", "PENDING"),
    ]
    T["lp_metrics"] = M
    T["lp_run_info"] = [("tool_version", C.TOOL_VERSION), ("out", os.path.abspath(out)), ("root", F["root"] or ""),
                        ("config", json.dumps(lcfg, ensure_ascii=False, sort_keys=True)),
                        ("sp_bp_joined", "behavior" if bp_of else "pattern" if sp_of else "없음")]
    hashes = write_tables(T, SCHEMA, ldir, "link.duckdb", NO_HASH)
    with open(os.path.join(ldir, "table_hashes.json"), "w", encoding="utf-8") as fh:
        json.dump(hashes, fh, indent=1, sort_keys=True)
    from .report import write_report
    rp = write_report(ldir, T, pats, chains, lcfg, bool(sp_of))
    log("완료: %.1fs  보고서: %s" % (time.time() - t0, rp))
    return T, M
