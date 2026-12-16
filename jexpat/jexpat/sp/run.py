"""pattern 단계 실행: FND 결과 + 소스 → 구조 패턴 표·카탈로그·규칙·보고서 (OUT/pattern/)."""
import csv
import json
import os
import random
import sys
import time
from collections import Counter, defaultdict

from .. import config as C
from ..tables import write_tables
from . import cluster as CL
from . import template as TP
from .diff import CATS, member_diffs
from . import folders as FO
from .units import build_units, h

V, I, D, B = "VARCHAR", "BIGINT", "DOUBLE", "BOOLEAN"
SCHEMA = {
    "sp_units": [("unit_id", V), ("unit_key", V), ("type_fqn", V), ("path", V), ("kind", V), ("line", I),
                 ("end_line", I), ("loc", I), ("stmts", I), ("area", V), ("status", V), ("n_lines", I),
                 ("l1_hash", V), ("l2_hash", V), ("l3_hash", V), ("pattern_id", V), ("distance", D)],
    "sp_patterns": [("pattern_id", V), ("scope", V), ("members", I), ("variants", I), ("areas", I),
                    ("area_list", V), ("classes", I), ("loc", I), ("n_required", I), ("n_optional", I),
                    ("holes", I), ("untyped_holes", I), ("specificity", D), ("quality", V),
                    ("generated_suspect", B), ("rep_unit", V), ("inherited_from", V), ("calls_in_order", V),
                    ("trivial_holes", I), ("template", V), ("template_source", V), ("thin", B)],
    "sp_template_lines": [("pattern_id", V), ("line_no", I), ("depth", I), ("required", B), ("presence", D),
                          ("text", V), ("source_text", V), ("other_shape", D), ("absent", D), ("other_shapes", V)],
    "sp_holes": [("pattern_id", V), ("hole_no", I), ("line_no", I), ("pos", I), ("type", V), ("required", B),
                 ("trivial", B), ("distinct_values", I), ("samples", V)],
    "sp_uncovered": [("class_fqn", V), ("path", V), ("methods", I), ("compared_units", I), ("lines", I),
                     ("size", V), ("reason", V), ("similar_count", I), ("similar_example", V)],
    "sp_overview": [("item", V), ("total", I), ("covered", I), ("ratio", D)],
    "sp_pattern_coverage": [("rank", I), ("pattern_id", V), ("classes", I), ("class_ratio", D), ("new_classes", I),
                            ("cum_classes", I), ("cum_ratio", D), ("members", I), ("exact", I), ("repeat_only", I),
                            ("diff1", I), ("diff2", I), ("diff3plus", I), ("min_match", D), ("calls_in_order", V)],
    "sp_member_diff": [("pattern_id", V), ("unit_id", V), ("class_fqn", V), ("category", V), ("diff_lines", I),
                       ("match_ratio", D), ("rep_lines", I), ("member_lines", I), ("is_rep", B), ("detail", V)],
    "sp_class_match": [("class_fqn", V), ("patterns", V), ("units_in_pattern", I), ("units_compared", I),
                       ("worst_category", V), ("min_match", D)],
    "sp_shapes": [("shape_id", V), ("classes", I), ("n_methods", I), ("patterns", V), ("example", V)],
    "sp_class_shapes": [("type_fqn", V), ("shape_id", V)],
    "sp_selfcheck": [("unit_id", V), ("own_pattern", V), ("detected", V), ("cover", D), ("verdict", V)],
    "sp_metrics": [("id", V), ("name", V), ("value", V), ("target", V), ("verdict", V)],
    "sp_run_info": [("key", V), ("value", V)],
}
SCHEMA.update(FO.SCHEMA)
NO_HASH = {"sp_metrics", "sp_run_info"}
SIZE = [(50, "~50줄"), (200, "51~200줄"), (500, "201~500줄"), (10 ** 9, "500줄 초과")]
R_SHORT = "짧은 메서드만 있음(문장 3개 미만)"
R_FEW = "비슷한 것이 있으나 %d개 미만(패턴 기준 미달)"
R_ALONE = "비슷한 것을 찾지 못함"
R_LONG = "긴 메서드(덩어리로 나눠도 묶이지 않음)"


def _size(n):
    return next(lbl for lim, lbl in SIZE if n <= lim)


def _log(quiet):
    def f(s):
        if not quiet:
            print(s, file=sys.stderr, flush=True)
    return f


def load_fnd(out):
    import duckdb
    dbp = os.path.join(out, "fnd.duckdb")
    if not os.path.exists(dbp):
        raise SystemExit("FND 결과가 없습니다: %s  (먼저 'jexpat fnd run' 또는 'jexpat pattern run 소스폴더 -o %s')"
                         % (dbp, out))
    con = duckdb.connect(dbp, read_only=True)
    info = dict(con.execute("select key, value from run_info").fetchall())
    fcfg = json.loads(info["config"])
    types = {}
    for fqn, simple, anon, local, outer, sup, path in con.execute(
            "select fqn, simple, is_anon, is_local, \"outer\", super_fqn, path from types").fetchall():
        types[fqn] = {"simple": simple, "anon": anon, "local": local, "outer": outer, "super": sup}
    fields = defaultdict(set)
    for t, n in con.execute("select type_fqn, name from fields").fetchall():
        fields[t].add(n)
    cache = {}

    def fields_of(fqn):
        if fqn in cache:
            return cache[fqn]
        acc, seen, todo = set(), set(), [fqn]
        while todo:
            f = todo.pop()
            if f in seen or f not in types:
                continue
            seen.add(f)
            acc |= fields.get(f, set())
            todo += [types[f]["outer"], types[f]["super"]]
        cache[fqn] = acc
        return acc

    methods = [dict(zip(("unit_key", "type_fqn", "path", "name", "line", "end_line", "stmts", "area"), r))
               for r in con.execute("""select m.unit_key, m.type_fqn, m.path, m.name, m.line, m.end_line, m.stmts, t.area
                                       from methods m join types t on t.fqn = m.type_fqn and t.path = m.path
                                       where m.is_unit order by m.unit_key""").fetchall()]
    int_calls = defaultdict(set)
    for uk, line, name in con.execute("select unit_key, line, method from calls where recv_origin in ('COM','BIZ')").fetchall():
        int_calls[uk].add((line, name))
    vl = set(con.execute("select unit_key, value from value_links").fetchall())
    keys = set()
    ktypes = {r[0] for r in con.execute("select type from key_containers").fetchall()}
    if ktypes:
        for uk, rt, sa in con.execute("select unit_key, recv_type, str_args from calls where str_args <> ''").fetchall():
            if rt in ktypes:
                for i, v, _ in json.loads(sa):
                    if i == 0:
                        keys.add((uk, v))
    con.close()
    def top_of(fqn):
        seen = set()
        while fqn in types and types[fqn]["outer"] and fqn not in seen:
            seen.add(fqn)
            fqn = types[fqn]["outer"]
        return fqn

    return {"info": info, "fcfg": fcfg, "top_of": top_of, "methods": methods, "fields_of": fields_of, "int_calls": int_calls,
            "internal_simple": {t["simple"] for t in types.values() if not t["anon"] and not t["local"]},
            "internal_fqns": set(types), "vl": vl, "keys": keys}


def _prev_ids(pdir):
    p = os.path.join(pdir, "csv", "sp_units.csv")
    old = defaultdict(set)
    if os.path.exists(p):
        with open(p, encoding="utf-8-sig") as fh:
            for r in csv.DictReader(fh):
                if r["pattern_id"]:
                    old[r["pattern_id"]].add(r["unit_id"])
    return old


def run(out, cfg, quiet=False, root=None):
    log = _log(quiet)
    t0 = time.time()
    pcfg = cfg["pattern"]
    fnd = load_fnd(out)
    root = root or fnd["info"]["root"]
    pdir = os.path.join(out, "pattern")
    os.makedirs(pdir, exist_ok=True)
    old = _prev_ids(pdir)
    log("[pattern 1/5] 단위 만들기(메서드, 긴 메서드는 블록으로 나눔)")
    units = build_units(root, fnd, pcfg, fnd["fcfg"], log)
    work = [u for u in units if u["status"] == "UNIT"]
    log("  단위 %d (짧은 메서드 %d, 긴 메서드 %d개 → 블록)" % (
        len(work), sum(u["status"] == "TRIVIAL" for u in units), sum(u["status"] == "LONG" for u in units)))
    log("[pattern 2/5] 같은 모양 묶기")
    byh = defaultdict(list)
    for u in work:
        byh[u["rep"]["hc3"]].append(u)  # 변수 번호를 지운 비교 줄 기준으로 같은 모양
    hs = sorted(byh)
    variants = [{"h3": k, "l3": byh[k][0]["rep"]["c3"], "weight": len(byh[k])} for k in hs]
    units_of = [sorted(byh[k], key=lambda u: u["unit_id"]) for k in hs]
    for vi, us in enumerate(units_of):
        for u in us:
            u["_v"] = vi
    clusters, dist, cst = CL.cluster(variants, pcfg, log)
    log("  모양 종류 %d, 후보 확인 %d쌍" % (len(variants), cst["pairs_checked"]))
    log("[pattern 3/5] 템플릿·빈칸")
    pats = []
    for mem in clusters:
        w = sum(variants[v]["weight"] for v in mem)
        if w < pcfg["min_members"]:
            continue
        tp = TP.build(mem, variants, units_of, fnd["vl"], fnd["keys"], pcfg)
        us = [u for v in mem for u in units_of[v]]
        areas = sorted({u["area"] for u in us})
        h1c = Counter(u["rep"]["h1"] for u in us)
        tp.update(members=mem, units=us, weight=w, areas=areas,
                  scope="M" if len(areas) >= pcfg["min_areas"] else "S",
                  generated=w >= pcfg["generated_size"] and h1c.most_common(1)[0][1] / w >= pcfg["generated_identical"])
        tp["thin"] = len(tp["lines"]) <= pcfg.get("thin_max_lines", 5)
        pats.append(tp)
    pats.sort(key=lambda p: (-p["weight"], p["sig"]))
    used = set()
    taken_old = set()
    for p in pats:
        mids = {u["unit_id"] for u in p["units"]}
        best, bj = None, 0.0
        for oid in sorted(old):
            if oid in taken_old:
                continue
            j = len(mids & old[oid]) / len(mids | old[oid])
            if j > bj:
                best, bj = oid, j
        if best is not None and bj >= pcfg["id_inherit_min"]:
            pid, p["inherited"] = best, "%s (겹침 %.2f)" % (best, bj)
            taken_old.add(best)
        else:
            pid, p["inherited"] = "SP-%s-%s" % (p["scope"], p["sig"]), None
            k = 2
            while pid in used or pid in taken_old:
                pid = "SP-%s-%s-%d" % (p["scope"], p["sig"], k)
                k += 1
        used.add(pid)
        p["id"] = pid
    assign = {}
    for p in pats:
        for v in p["members"]:
            for u in units_of[v]:
                assign[u["unit_id"]] = (p["id"], dist.get(v, 0.0))
    log("  패턴 %d개" % len(pats))
    log("  구성원마다 대표와 다른 줄 세기")
    for p in pats:
        p["diff"] = member_diffs(p, variants, units_of, fnd["top_of"])
    log("[pattern 4/5] 규칙 자체 확인·클래스 모양·덮는 비율")
    T = {k: [] for k in SCHEMA}
    for u in units:
        rp = u["rep"]
        pid, d = assign.get(u["unit_id"], (None, None))
        T["sp_units"].append((u["unit_id"], u["unit_key"], u["type_fqn"], u["path"], u["kind"], u["line"], u["end"],
                              u["end"] - u["line"] + 1, u["stmts"], u["area"], u["status"],
                              len(rp["l3"]) if rp else None, rp["h1"] if rp else None, rp["h2"] if rp else None,
                              rp["h3"] if rp else None, pid, d))
    for p in pats:
        req = [t for t in p["lines"] if t["required"]]
        T["sp_patterns"].append((p["id"], p["scope"], p["weight"], len(p["members"]), len(p["areas"]),
                                 ";".join(p["areas"][:20]), len({u["type_fqn"] for u in p["units"]}),
                                 sum(u["end"] - u["line"] + 1 for u in p["units"]), len(req),
                                 len(p["lines"]) - len(req), len(p["holes"]), p["untyped"], p["specificity"],
                                 "LOW" if p["low"] else "OK", p["generated"], p["units"][0]["unit_id"],
                                 p["inherited"], " → ".join(p["summary"]["calls"]),
                                 sum(1 for x in p["holes"] if x["trivial"]),
                                 "\n".join("  " * t["depth"] + ("" if t["required"] else "[선택] ")
                                           + t["text"] for t in p["lines"]),
                                 "\n".join("  " * t["depth"] + ("" if t["required"] else "[선택] ")
                                           + t["raw"] for t in p["lines"]), p["thin"]))
        for t in p["lines"]:
            T["sp_template_lines"].append((p["id"], t["no"], t["depth"], t["required"], t["presence"], t["text"],
                                           t["raw"], t["other"], t["absent"],
                                           "\n".join("%d%%: %s" % (round(a["share"] * 100), a["raw"]) for a in t["alts"])))
        for x in p["holes"]:
            T["sp_holes"].append((p["id"], x["no"], x["line"] + 1, x["pos"], x["type"], x["required"], x["trivial"],
                                  x["distinct"], " | ".join(x["samples"])))
    # 규칙 자체 확인(SP-5)
    rules = [{"pattern_id": p["id"], "required": p["rule"]} for p in pats]
    sc = selfcheck(work, rules, assign, pcfg)
    T["sp_selfcheck"] = sc["rows"]
    # 클래스 모양
    per_cls = defaultdict(list)
    for u in units:
        if u["kind"] != "method" or u["status"] == "TRIVIAL":
            continue
        per_cls[u["type_fqn"]].append("LONG" if u["status"] == "LONG" else assign.get(u["unit_id"], ("-",))[0])
    shape_of = {}
    for t, ps in per_cls.items():
        if any(x.startswith("SP-") for x in ps):
            shape_of[t] = tuple(sorted(ps))
    shc = Counter(shape_of.values())
    shape_id = {}
    for sh, n in sorted(shc.items(), key=lambda x: (-x[1], x[0])):
        if n >= pcfg["min_members"]:
            sid = "SH-" + h("\n".join(sh))[:10]
            shape_id[sh] = sid
            ex = sorted(t for t, s in shape_of.items() if s == sh)[0]
            T["sp_shapes"].append((sid, n, len(sh), " + ".join(sh), ex))
    T["sp_class_shapes"] = sorted((t, shape_id[s]) for t, s in shape_of.items() if s in shape_id)
    # 폴더(업무) 단위
    from ..profile import selected as _profiles
    ft, fst = FO.analyze(out, units, assign, dict(T["sp_class_shapes"]), pcfg, _profiles(out, cfg),
                         {p["id"] for p in pats if p["thin"]})
    T.update(ft)
    log("  업무 폴더 %d개, 폴더 틀 %d개(틀에 든 폴더 %d), 역할 폴더 이름 %d개" % (
        fst["folders"], fst["patterns"], fst["in_pattern"], len(fst["role_dir_names"])))
    # 덮는 비율(줄 수 기준) + 정합성
    meth = [u for u in units if u["kind"] == "method"]
    total = sum(u["end"] - u["line"] + 1 for u in meth)
    covered = sum(u["end"] - u["line"] + 1 for u in units if u["unit_id"] in assign)
    trivial = sum(u["end"] - u["line"] + 1 for u in meth if u["status"] == "TRIVIAL")
    integ = covered <= total and len(assign) == sum(p["weight"] for p in pats)
    cov = {"total": total, "covered": covered, "trivial": trivial, "ratio": covered / total if total else 0.0,
           "integrity": integ}
    # 한눈에 보기 + 묶이지 않은 클래스
    ov, unc = overview(units, pats, assign, clusters, variants, units_of, fnd, pcfg)
    T["sp_overview"] = ov["rows"]
    T["sp_uncovered"] = unc
    cov["overview"] = ov
    pc, cm, qa = match_tables(pats, variants, dist, units, assign, ov, fnd, pcfg)
    T["sp_pattern_coverage"] = pc
    T["sp_member_diff"] = [r for p in pats for r in p["diff"]]
    T["sp_class_match"] = cm
    cov["match"] = qa
    # 지표
    M = [("SP-4", "패턴이 덮는 코드 줄 비율(메서드 줄 기준)", "%.3f (%d/%d)" % (cov["ratio"], covered, total), "보고", "INFO"),
         ("SP-4b", "덮는 비율 계산 정합성(덮은 줄 ≤ 전체, 단위 중복 배정 없음)", "OK" if integ else "오류", "OK",
          "PASS" if integ else "FAIL"),
         ("SP-5a", "규칙 자체 확인: 패턴 구성원이 자기 규칙에 걸리는 비율", "%.3f" % sc["recall"], ">= 0.95",
          "PASS" if sc["recall"] >= 0.95 else "FAIL"),
         ("SP-5b", "규칙 자체 확인: 다른 패턴으로 잘못 걸리는 비율", "%.3f" % sc["fp"], "<= 0.05",
          "PASS" if sc["fp"] <= 0.05 else "FAIL"),
         ("SP-5c", "참고: 묶음 밖 단위가 규칙에 맞은 수(표본 %d 중)" % sc["outside_checked"], str(sc["outside_hit"]), "-", "INFO"),
         ("SP-6a", "일치 정도 분포 합 = 패턴 구성원 수(모든 패턴)", "OK" if qa["sum_ok"] else "오류", "OK",
          "PASS" if qa["sum_ok"] else "FAIL"),
         ("SP-6b", "다른 줄 수 = 묶을 때 잰 거리 × 큰 쪽 줄 수(모든 구성원)", "%d건 어긋남" % qa["dist_bad"], "0건",
          "PASS" if qa["dist_bad"] == 0 else "FAIL"),
         ("SP-6c", "모든 구성원의 같은 줄 비율 ≥ 1 - apted_max", "최저 %.3f" % qa["min_match"],
          ">= %.2f" % (1 - pcfg["apted_max"]), "PASS" if qa["min_match"] >= 1 - pcfg["apted_max"] - 1e-9 else "FAIL"),
         ("SP-6d", "대표 단위는 '완전 일치'", "OK" if qa["rep_ok"] else "오류", "OK", "PASS" if qa["rep_ok"] else "FAIL"),
         ("SP-6e", "패턴별 클래스 누적 끝값 = 덮인 클래스 수", "%d / %d" % (qa["cum_last"], qa["covered_cls"]), "같음",
          "PASS" if qa["cum_last"] == qa["covered_cls"] else "FAIL"),
         ("SP-1~3", "합성 정답 대조(재현율·순도·빈칸 정확도)", "jexpat pattern selftest", "SP-1 ≥ 0.90, SP-2 ≥ 0.95, SP-3 ≥ 0.90",
          "별도")]
    T["sp_metrics"] = M
    T["sp_units"].sort(key=lambda r: r[0])
    T["sp_run_info"] = [("tool_version", C.TOOL_VERSION), ("root", root),
                        ("config", json.dumps(pcfg, ensure_ascii=False, sort_keys=True)),
                        ("cluster", json.dumps(cst, ensure_ascii=False, sort_keys=True)),
                        ("folders", json.dumps(fst, ensure_ascii=False, sort_keys=True))]
    log("[pattern 5/5] 저장: %s" % pdir)
    hashes = write_tables(T, SCHEMA, pdir, "pattern.duckdb", NO_HASH)
    with open(os.path.join(pdir, "table_hashes.json"), "w", encoding="utf-8") as fh:
        json.dump(hashes, fh, indent=1, sort_keys=True)
    with open(os.path.join(pdir, "rules.json"), "w", encoding="utf-8") as fh:
        json.dump({"tool_version": C.TOOL_VERSION, "rule_min_cover": pcfg["rule_min_cover"],
                   "compare": "v-anon",
                   "how": "단위의 문장 줄(L3, 변수 번호 v1·v2…는 v로 바꿔 비교) 안에 required 줄이 순서대로 모두 있고, required 줄 수 / 단위 줄 수 ≥ rule_min_cover 이면 일치",
                   "rules": rules}, fh, ensure_ascii=False, indent=1)
    from .report import write_all
    cov["folders"] = fst
    rp = write_all(pdir, T, pats, cov, cst, sc, dict(pcfg, _long=fnd["fcfg"]["long_method_stmts"]), units, root, hashes)
    log("완료: %.1fs  보고서: %s" % (time.time() - t0, rp))
    return T, M


def overview(units, pats, assign, clusters, variants, units_of, fnd, pcfg):
    """클래스·메서드·줄 기준 덮는 비율, 상위 k개 패턴 누적, 묶이지 않은 클래스와 그 이유(기계적 판정)."""
    top = fnd["top_of"]
    cls_units = defaultdict(list)
    for u in units:
        cls_units[top(u["type_fqn"])].append(u)
    cls_pats = {c: {assign[u["unit_id"]][0] for u in us if u["unit_id"] in assign} for c, us in cls_units.items()}
    n_cls = len(cls_units)
    n_cov_cls = sum(1 for c in cls_units if cls_pats[c])
    meth = [u for u in units if u["kind"] == "method"]
    blk_cov = {u["unit_key"] for u in units if u["kind"] == "block" and u["unit_id"] in assign}
    comp = [u for u in units if u["status"] == "UNIT"]
    tot_lines = sum(u["end"] - u["line"] + 1 for u in meth)
    cov_lines = sum(u["end"] - u["line"] + 1 for u in units if u["unit_id"] in assign)
    rows = [("클래스(메서드가 있는 최상위 클래스)", n_cls, n_cov_cls, round(n_cov_cls / n_cls, 4) if n_cls else 0.0),
            ("메서드(전체)", len(meth), sum(1 for u in meth if u["unit_id"] in assign or u["unit_key"] in blk_cov), None),
            ("비교 단위(짧은 메서드 제외, 긴 메서드는 덩어리)", len(comp), sum(1 for u in comp if u["unit_id"] in assign), None),
            ("코드 줄(메서드 줄 합)", tot_lines, cov_lines, None)]
    rows = [(a, b, c, round(c / b, 4) if b else 0.0) for a, b, c, _ in rows]
    # 상위 k개 패턴 누적(클래스 기준)
    cum = []
    seen = set()
    order = [p["id"] for p in pats]
    for k, pid in enumerate(order, 1):
        seen |= {c for c, ps in cls_pats.items() if pid in ps}
        if k in (1, 3, 5, 10, 20, 50) or k == len(order):
            cum.append((k, len(seen), round(len(seen) / n_cls, 4) if n_cls else 0.0))
    # 묶이지 않은 클래스: 이유는 실제 계산 결과만으로 정한다
    vweight = {}
    vexample = {}
    for mem in clusters:
        w = sum(variants[v]["weight"] for v in mem)
        ex = units_of[mem[0]][0]["unit_id"]
        for v in mem:
            vweight[v] = w
            vexample[v] = ex
    var_of = {}
    for vi, us in enumerate(units_of):
        for u in us:
            var_of[u["unit_id"]] = vi
    unc = []
    for c in sorted(cls_units):
        if cls_pats[c]:
            continue
        us = cls_units[c]
        ms = [u for u in us if u["kind"] == "method"]
        lines = sum(u["end"] - u["line"] + 1 for u in ms)
        cu = [u for u in us if u["status"] == "UNIT"]
        best_w, best_ex = 1, ""
        for u in cu:
            vi = var_of[u["unit_id"]]
            w = vweight.get(vi, variants[vi]["weight"])
            if w > best_w:
                best_w, best_ex = w, vexample.get(vi, "")
        if not cu and not any(u["status"] == "LONG" for u in ms):
            reason = R_SHORT
        elif best_w > 1:
            reason = R_FEW % pcfg["min_members"]
        elif any(u["status"] == "LONG" for u in ms) and all(u["kind"] == "block" for u in cu):
            reason = R_LONG
        else:
            reason = R_ALONE
        unc.append((c, ms[0]["path"] if ms else us[0]["path"], len(ms), len(cu), lines, _size(lines), reason,
                    best_w if best_w > 1 else 0, best_ex))
    return {"rows": rows, "cum": cum, "n_cls": n_cls}, unc


def match_tables(pats, variants, dist, units, assign, ov, fnd, pcfg):
    """패턴별 덮는 클래스(누적)와 일치 정도, 클래스별 가장 많이 다른 정도, 그리고 정합성 확인."""
    top = fnd["top_of"]
    n_cls = ov["n_cls"]
    cls_of = {p["id"]: {top(u["type_fqn"]) for u in p["units"]} for p in pats}
    # 순서: 아직 안 덮인 클래스를 가장 많이 더 덮는 패턴부터(같으면 클래스 수·구성원 수·ID 순)
    left = sorted(pats, key=lambda p: (-len(cls_of[p["id"]]), -p["weight"], p["id"]))
    order, got = [], set()
    while left:
        best = max(left, key=lambda p: (len(cls_of[p["id"]] - got), len(cls_of[p["id"]]), p["weight"]))
        best = next(p for p in left if (len(cls_of[p["id"]] - got), len(cls_of[p["id"]]), p["weight"])
                    == (len(cls_of[best["id"]] - got), len(cls_of[best["id"]]), best["weight"]))
        order.append(best)
        got |= cls_of[best["id"]]
        left.remove(best)
    seen = set()
    pc = []
    sum_ok = rep_ok = True
    dist_bad = 0
    min_all = 1.0
    for k, p in enumerate(order, 1):
        cs = cls_of[p["id"]]
        new = len(cs - seen)
        seen |= cs
        cnt = Counter(r[3] for r in p["diff"])
        mn = min(r[5] for r in p["diff"])
        min_all = min(min_all, mn)
        sum_ok &= sum(cnt.values()) == p["weight"] == len(p["diff"])
        rep_ok &= all(r[3] == CATS[0] for r in p["diff"] if r[8])
        c = p["members"][0]
        first = {}
        for u in p["units"]:
            first.setdefault(u["_v"], u["unit_id"])
        n_of = {r[1]: r[4] for r in p["diff"]}
        for v in p["members"]:
            big = max(len(variants[c]["l3"]), len(variants[v]["l3"]))
            if abs(n_of[first[v]] / big - dist.get(v, 0.0)) > 1e-3:
                dist_bad += 1
        pc.append((k, p["id"], len(cs), round(len(cs) / n_cls, 4) if n_cls else 0.0, new, len(seen),
                   round(len(seen) / n_cls, 4) if n_cls else 0.0, p["weight"]) + tuple(cnt.get(x, 0) for x in CATS)
                  + (round(mn, 4), " → ".join(p["summary"]["calls"])))
    # 클래스별: 패턴에 든 단위 중 대표와 가장 많이 다른 것
    row_of = {r[1]: r for p in pats for r in p["diff"]}
    per = defaultdict(list)
    comp = defaultdict(int)
    for u in units:
        if u["status"] == "UNIT":
            comp[top(u["type_fqn"])] += 1
        if u["unit_id"] in row_of:
            per[top(u["type_fqn"])].append(row_of[u["unit_id"]])
    cm = []
    for c in sorted(per):
        rs = per[c]
        worst = max(rs, key=lambda r: (CATS.index(r[3]), -r[5]))
        cm.append((c, ";".join(sorted({r[0] for r in rs})), len(rs), comp[c], worst[3], min(r[5] for r in rs)))
    covered = ov["rows"][0][2]
    return pc, cm, {"sum_ok": sum_ok, "rep_ok": rep_ok, "dist_bad": dist_bad, "min_match": min_all,
                    "cum_last": len(seen), "covered_cls": covered, "class_cnt": Counter(r[4] for r in cm),
                    "class_full": sum(1 for r in cm if r[2] == r[3]), "n_cls": n_cls}


def selfcheck(work, rules, assign, pcfg):
    idx = defaultdict(list)
    for k, r in enumerate(rules):
        if r["required"]:
            idx[r["required"][0]].append(k)
    members = [u for u in work if u["unit_id"] in assign]
    outside = [u for u in work if u["unit_id"] not in assign]
    rnd = random.Random(pcfg["seed"])
    if len(outside) > pcfg["fp_sample"]:
        outside = rnd.sample(outside, pcfg["fp_sample"])
    rows = []
    rec = wrong = 0
    out_hit = 0
    for u in sorted(members, key=lambda u: u["unit_id"]) + sorted(outside, key=lambda u: u["unit_id"]):
        l3 = u["rep"]["c3"]
        cands = sorted({k for ln in set(l3) for k in idx.get(ln, ())})
        best = None
        own = assign.get(u["unit_id"], (None,))[0]
        own_hit = False
        for k in cands:
            cv = TP.match_rule(rules[k]["required"], l3)
            if cv is None or cv < pcfg["rule_min_cover"]:
                continue
            if rules[k]["pattern_id"] == own:
                own_hit = True
            if best is None or cv > best[1] or (cv == best[1] and rules[k]["pattern_id"] < best[0]):
                best = (rules[k]["pattern_id"], cv)
        if own is not None:
            rec += own_hit
            bad = best is not None and best[0] != own and not own_hit
            wrong += bad
            verdict = "OK" if own_hit else ("다른 패턴" if bad else "못 찾음")
        else:
            out_hit += best is not None
            verdict = "묶음 밖·규칙 일치" if best else "묶음 밖·불일치"
        rows.append((u["unit_id"], own, best[0] if best else None, round(best[1], 4) if best else None, verdict))
    n = len(members) or 1
    return {"rows": rows, "recall": rec / n if members else 1.0, "fp": wrong / n if members else 0.0,
            "outside_checked": len(outside), "outside_hit": out_hit}
