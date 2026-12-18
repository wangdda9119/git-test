"""업무 사이클: 진입점 하나를 업무 한 건으로 보고, 그 한 바퀴(진입 → 부르는 클래스·메서드 → 자원 파일 → SQL)를
업무 폴더 단위로 모아 같은 모양끼리 묶는다 (OUT/cycle/).

재료(모두 앞 단계의 일반 표, 프레임워크 이름 목록 없음)
  - 진입점·연결: 3단계와 같은 규칙으로 다시 계산(lp.run.compute). 진입점 = 다른 메서드가 부르지 않는 업무 메서드 중
    부르는 메서드나 자원 파일이 있는 것.
  - 메서드 세부 틀: 1단계 sp_units.pattern_id(메서드 단위). 얇은 틀도 그대로 적는다.
  - 업무 폴더: 1단계 sp_folder_classes(클래스 → 업무 폴더). 없으면 파일 폴더.
  - SQL: 추가 분석 asset_sql_units·asset_sql(메서드 → SQL 종류·테이블). 없으면 SQL 칸은 비운다.

사이클 표지(묶을 때 비교하는 것)
  E:진입 메서드의 세부 틀(없으면 '틀 없음:역할')
  C:부르는 메서드마다 '역할 표지·세부 틀'(역할 표지는 3단계와 같은 방식, 틀 없으면 '-'). 공통(COM) 클래스는 뺀다.
  R:자원 파일 종류 = '상위 폴더 이름(XML 루트 태그)'. 그 폴더 이름의 자원을 쓰는 진입점의 업무 폴더가
    res_dir_min_folders개보다 적으면(업무마다 자원 폴더를 따로 둔 것) 루트 태그만.
  Q:SQL 종류(SELECT·INSERT 등)
묶기: 자원 종류(R)·SQL 종류(Q)가 똑같은 것끼리만, 표지 집합이 같은 것이 많은 순서로 대표를 삼고 대표와
  겹침 비율(Jaccard) similar 이상이면 같은 사이클 틀(진입·호출 구성은 조금 달라도 됨).
  min_members 이상이면 사이클 틀(CY-…). ID는 대표 표지의 해시라 실행마다 같다.
업무 폴더: 폴더에 진입점이 있는 사이클 틀 구성으로 다시 같은 방식으로 묶는다(CF-…).
"""
import hashlib
import json
import os
import time
from collections import Counter, defaultdict

from .. import config as C
from ..tables import write_tables

V, I, D, B = "VARCHAR", "BIGINT", "DOUBLE", "BOOLEAN"
SCHEMA = {
    "cy_cycles": [("entry_unit", V), ("entry_type", V), ("entry_method", V), ("folder", V), ("cycle_pattern", V),
                  ("similarity", D), ("entry_sp", V), ("n_methods", I), ("n_classes", I), ("n_res", I), ("n_sql", I),
                  ("sql_kinds", V), ("tables", V), ("other_folders", V), ("flow", V), ("signature", V)],
    "cy_steps": [("entry_unit", V), ("step", I), ("depth", I), ("kind", V), ("src", V), ("node", V), ("label", V),
                 ("sp_pattern", V), ("folder", V), ("detail", V)],
    "cy_patterns": [("cycle_pattern", V), ("entries", I), ("same", I), ("folders", I), ("flow", V), ("common", V),
                    ("partial", V), ("sql_kinds", V), ("rep_entry", V), ("examples", V), ("folder_list", V)],
    "cy_folders": [("folder", V), ("entries", I), ("entries_in_pattern", I), ("classes", I), ("classes_in_cycle", I),
                   ("cycle_patterns", V), ("folder_pattern", V), ("similarity", D), ("sql_kinds", V),
                   ("outside_folders", V)],
    "cy_folder_patterns": [("folder_pattern", V), ("folders", I), ("same", I), ("entries", I), ("common", V),
                           ("partial", V), ("rep_folder", V), ("member_list", V)],
    "cy_metrics": [("id", V), ("name", V), ("value", V), ("target", V), ("verdict", V)],
    "cy_run_info": [("key", V), ("value", V)],
}
NO_HASH = {"cy_metrics", "cy_run_info"}
KIND_NAME = (("E", "진입"), ("C", "호출"), ("R", "자원"), ("Q", "SQL"))


def _log(quiet):
    def f(s):
        if not quiet:
            print(s, flush=True)
    return f


def _h(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def _jac(a, b):
    return len(a & b) / len(a | b) if (a or b) else 1.0


def _parent(p):
    return p.rsplit("/", 1)[0] if "/" in p else ""


def _base(p):
    return p.rsplit("/", 1)[-1]


def _mname(uk):
    """unit_key의 '클래스이름#메서드(파라미터)' 부분을 짧게."""
    parts = uk.split("#")
    if len(parts) >= 3:
        return "%s.%s" % (parts[1].rsplit(".", 1)[-1], parts[2])
    return uk


def res_kinds(xml_root, users, min_folders):
    """자원 파일 종류 표지 함수. users: 폴더 이름 → 그 폴더의 자원 파일을 쓰는 진입점의 업무 폴더 집합.
    여러 업무 폴더(min_folders개 이상)가 함께 쓰는 폴더 이름이면 폴더가 '종류'를 나눈 것으로 보고 '폴더 이름(루트 태그)',
    한두 업무만 쓰는 폴더(업무마다 자원 폴더를 따로 둔 것)면 '(루트 태그)'만 쓴다. 프레임워크 이름 목록은 쓰지 않는다."""
    def kind(path):
        r = xml_root.get(path)
        d = _base(_parent(path))
        if d and len(users.get(d, ())) >= min_folders:
            return "%s(%s)" % (d, r or "?")
        return "(%s)" % (r or "?")
    return kind


def _desc(feats):
    by = defaultdict(list)
    for x in sorted(feats):
        k, v = x.split(":", 1)
        by[k].append(v)
    return " | ".join("%s: %s" % (nm, ", ".join(by[k])) for k, nm in KIND_NAME if by.get(k))


def flow_text(feats):
    """표지 집합 → '진입 … → 호출 … → 자원 … → SQL …' 한 줄."""
    by = defaultdict(list)
    for x in sorted(feats):
        k, v = x.split(":", 1)
        by[k].append(v)
    out = []
    for k, nm in KIND_NAME:
        if by.get(k):
            out.append("%s %s" % (nm, ", ".join(by[k])))
    return " → ".join(out)


def group(keys, order_hint, th, part=None):
    """keys: 이름 → frozenset. 흔한 집합을 먼저 대표로, Jaccard th 이상이면 붙인다. part(집합 → 값)가 주어지면
    그 값이 같은 것끼리만 붙인다. 반환 [[이름…]…], {이름: (그룹, 겹침)}."""
    freq = Counter(keys.values())
    order = sorted(keys, key=lambda b: (-freq[keys[b]], -order_hint.get(b, 0), b))
    groups, member = [], {}
    pk = (lambda b: part(keys[b])) if part else (lambda b: None)
    for b in order:
        fs = keys[b]
        best, bk = None, (-1.0, 0)
        for gi, g in enumerate(groups):
            if pk(g[0]) != pk(b):
                continue
            j = _jac(fs, keys[g[0]])
            if j >= th and (j, -gi) > bk:
                best, bk = gi, (j, -gi)
        if best is not None:
            groups[best].append(b)
            member[b] = (best, bk[0])
        else:
            groups.append([b])
            member[b] = (len(groups) - 1, 1.0)
    return groups, member


def _load_extra(out):
    import duckdb
    X = {"sp": {}, "thin": set(), "folder": {}, "sql": defaultdict(list), "outer": {}, "path": {}, "has_sp": False,
         "has_asset": False}
    con = duckdb.connect(os.path.join(out, "fnd.duckdb"), read_only=True)
    for fqn, outer, path in con.execute('select fqn, "outer", path from types').fetchall():
        X["outer"][fqn] = outer
        X["path"][fqn] = path
    con.close()
    q = os.path.join(out, "pattern", "pattern.duckdb")
    if os.path.exists(q):
        con = duckdb.connect(q, read_only=True)
        X["sp"] = dict(con.execute("select unit_key, pattern_id from sp_units where kind = 'method' "
                                   "and pattern_id is not null").fetchall())
        tabs = {r[0] for r in con.execute("show tables").fetchall()}
        cols = {r[0] for r in con.execute("describe sp_patterns").fetchall()}
        if "thin" in cols:
            X["thin"] = {r[0] for r in con.execute("select pattern_id from sp_patterns where thin").fetchall()}
        if "sp_folder_classes" in tabs:
            X["folder"] = dict(con.execute("select type_fqn, folder from sp_folder_classes").fetchall())
        X["has_sp"] = True
        con.close()
    a = os.path.join(out, "asset", "asset.duckdb")
    if os.path.exists(a):
        con = duckdb.connect(a, read_only=True)
        rows = con.execute("select u.unit_key, s.sql_id, s.kind, s.tables, s.path from asset_sql_units u "
                           "join asset_sql s on s.sql_id = u.sql_id").fetchall()
        rows += con.execute("select unit_key, sql_id, kind, tables, path from asset_sql "
                            "where unit_key is not null").fetchall()
        seen = set()
        for uk, sid, kind, tabs_, path in sorted(rows, key=lambda r: tuple(str(x) for x in r)):
            if (uk, sid) in seen:
                continue
            seen.add((uk, sid))
            X["sql"][uk].append((sid, kind or "?", tabs_ or "", path or ""))
        X["has_asset"] = True
        con.close()
    return X


def compute(out, cfg, log=lambda s: None):
    from ..lp.run import compute as lp_compute, load as lp_load, node_label
    ccfg = cfg["cycle"]
    F = lp_load(out)
    types, methods = F["types"], F["methods"]
    R = lp_compute(F, cfg, None, None, None, lambda s: None)
    call, xmlmap, counts = R["call"], R["xml"], R["counts"]
    X = _load_extra(out)

    def top(fqn):
        seen = set()
        while X["outer"].get(fqn) and fqn not in seen:
            seen.add(fqn)
            fqn = X["outer"][fqn]
        return fqn

    def folder(fqn):
        t = top(fqn)
        return X["folder"].get(t) or _parent(X["path"].get(t) or "") or "(최상위)"

    lab_cache = {}

    def label(fqn):
        if fqn not in lab_cache:
            lab_cache[fqn] = node_label(fqn, types, counts)
        return lab_cache[fqn]

    users = defaultdict(set)
    for ch in R["chains"]:
        for xp in ch["xml"]:
            users[_base(_parent(xp))].add(folder(methods[ch["entry"]]["type"]))
    res_kind = res_kinds(F["xml_root"], users, ccfg["res_dir_min_folders"])
    cycles = []
    for ch in R["chains"]:
        e = ch["entry"]
        ms = ch["methods"]
        # 줄기 안에서 너비 우선으로 깊이·부모를 다시 매긴다(3단계 줄기와 같은 메서드 집합)
        depth, parent, order = {e: 0}, {e: None}, [e]
        i = 0
        while i < len(order):
            u = order[i]
            i += 1
            if types.get(methods[u]["type"], {}).get("origin") == "COM" and u != e:
                continue
            for v in sorted(call.get(u, ())):
                if v in ms and v not in depth:
                    depth[v], parent[v] = depth[u] + 1, u
                    order.append(v)
        steps, feats = [], set()
        et = methods[e]["type"]
        esp = X["sp"].get(e)
        feats.add("E:" + (esp or "틀 없음:" + label(et)))
        steps.append((0, "진입", None, e, label(et), esp, folder(et), ""))
        for u in order[1:]:
            t = methods[u]["type"]
            sp = X["sp"].get(u)
            if types.get(t, {}).get("origin") != "COM":  # 공통 클래스 호출은 단계에는 적되 묶는 표지에서는 뺀다
                feats.add("C:%s·%s" % (label(t), sp or "-"))
            steps.append((depth[u], "호출", parent[u], u, label(t), sp, folder(t),
                          "공통" if types.get(t, {}).get("origin") == "COM" else ""))
        res_of = {}
        for u in order:
            for xp in sorted(xmlmap.get(u, {})):
                res_of.setdefault(xp, u)
        for xp in sorted(ch["xml"]):
            k = res_kind(xp)
            feats.add("R:" + k)
            src = res_of.get(xp)
            steps.append(((depth[src] + 1) if src else 0, "자원", src, xp, k, None, None,
                          "" if src else "진입 클래스 이름이 적힌 파일"))
        sqls = []
        for u in order:
            for sid, kind, tabs_, path in X["sql"].get(u, ()):
                sqls.append((u, sid, kind, tabs_, path))
                feats.add("Q:" + kind)
        rdepth = {s[3]: s[0] for s in steps if s[1] == "자원"}
        for u, sid, kind, tabs_, path in sqls:
            if path in rdepth:  # SQL이 든 자원 파일 밑에 단다
                steps.append((rdepth[path] + 1, "SQL", path, sid, kind, None, None, tabs_))
            else:
                steps.append((depth[u] + 1, "SQL", u, sid, kind, None, None, tabs_))
        # 나무 순서(부모 바로 밑에 자식): 같은 부모 안에서는 호출 → 자원 → SQL, 이름 순
        steps.sort(key=lambda s: (s[0], ["진입", "호출", "자원", "SQL"].index(s[1]), s[3]))
        kids = defaultdict(list)
        for st in steps[1:]:
            kids[st[2]].append(st)
        ordered, todo = [], [steps[0]] + [st for st in steps[1:] if st[2] is None]
        seen_n = set()
        while todo:
            st = todo.pop(0)
            if (st[1], st[3]) in seen_n:
                continue
            seen_n.add((st[1], st[3]))
            ordered.append(st)
            todo[0:0] = kids.get(st[3], [])
        ordered += [st for st in steps if (st[1], st[3]) not in seen_n]
        steps = ordered
        ef = folder(et)
        other = Counter(s[6] for s in steps if s[1] == "호출" and s[6] and s[6] != ef)
        cycles.append({"entry": e, "type": et, "folder": ef, "esp": esp, "steps": steps, "feats": frozenset(feats),
                       "n_methods": len(order), "n_classes": len({methods[u]["type"] for u in order}),
                       "n_res": len(ch["xml"]), "sqls": sqls, "other": other})
    log("  진입점 %d (3단계와 같은 규칙)" % len(cycles))
    th, mm = ccfg["similar"], ccfg["min_members"]
    keys = {c["entry"]: c["feats"] for c in cycles}
    # 자원 종류·SQL 종류가 같은 것끼리만(조회 사이클과 저장 사이클을 섞지 않게) 진입·호출 구성으로 겹침을 본다
    groups, member = group(keys, {c["entry"]: c["n_methods"] for c in cycles}, th,
                           lambda fs: frozenset(x for x in fs if x[0] in "RQ"))
    byk = {c["entry"]: c for c in cycles}
    pats, used = [], set()
    for gi, g in enumerate(groups):
        if len(g) < mm:
            continue
        rep = byk[g[0]]
        sig = _h("\n".join(sorted(rep["feats"])))[:10]
        pid, k = "CY-" + sig, 2
        while pid in used:
            pid = "CY-%s-%d" % (sig, k)
            k += 1
        used.add(pid)
        allf = [byk[b]["feats"] for b in g]
        common = frozenset.intersection(*allf)
        part = Counter(x for f in allf for x in f if x not in common)
        pats.append({"id": pid, "gi": gi, "members": g, "common": common, "partial": part, "rep": g[0],
                     "same": sum(1 for b in g if keys[b] == keys[g[0]])})
        for b in g:
            byk[b]["cy"] = pid
            byk[b]["sim"] = member[b][1]
    pats.sort(key=lambda p: (-len(p["members"]), p["id"]))
    # 업무 폴더 단위
    FD = defaultdict(lambda: {"entries": [], "pats": Counter(), "sql": Counter(), "outside": Counter()})
    for c in cycles:
        f = FD[c["folder"]]
        f["entries"].append(c["entry"])
        if c.get("cy"):
            f["pats"][c["cy"]] += 1
        for s in c["sqls"]:
            f["sql"][s[2]] += 1
        f["outside"].update(c["other"])
    cls_in_folder = Counter()
    for t, fo in X["folder"].items():
        cls_in_folder[fo] += 1
    reached = defaultdict(set)
    for c in cycles:
        for s in c["steps"]:
            if s[1] in ("진입", "호출") and s[6] == c["folder"]:
                reached[c["folder"]].add(top(methods[s[3]]["type"]))
    fkeys = {b: frozenset(f["pats"]) for b, f in FD.items() if f["pats"]}
    fgroups, fmember = group(fkeys, {b: len(FD[b]["entries"]) for b in fkeys}, th)
    fpats, fused = [], set()
    for gi, g in enumerate(fgroups):
        if len(g) < mm:
            continue
        sig = _h("\n".join(sorted(fkeys[g[0]])))[:8]
        pid, k = "CF-" + sig, 2
        while pid in fused:
            pid = "CF-%s-%d" % (sig, k)
            k += 1
        fused.add(pid)
        allf = [fkeys[b] for b in g]
        common = frozenset.intersection(*allf)
        part = Counter(x for f in allf for x in f if x not in common)
        fpats.append({"id": pid, "members": g, "common": common, "partial": part, "rep": g[0],
                      "same": sum(1 for b in g if fkeys[b] == fkeys[g[0]])})
        for b in g:
            FD[b]["fp"] = pid
            FD[b]["sim"] = fmember[b][1]
    fpats.sort(key=lambda p: (-len(p["members"]), p["id"]))
    return {"cycles": cycles, "pats": pats, "FD": FD, "fpats": fpats, "cls_in_folder": cls_in_folder,
            "reached": reached, "X": X, "lone": R["lone"]}


def _cnt(c, k=None):
    items = sorted(c.items(), key=lambda x: (-x[1], x[0]))
    s = ", ".join("%s(%d)" % kv for kv in items[:k] if True)
    return s + (", 외 %d" % (len(items) - k) if k and len(items) > k else "")


def run(out, cfg, quiet=False):
    log = _log(quiet)
    t0 = time.time()
    cdir = os.path.join(out, "cycle")
    os.makedirs(cdir, exist_ok=True)
    log("[cycle 1/3] 진입점·연결·업무 폴더")
    Rz = compute(out, cfg, log)
    cycles, pats, FD, fpats = Rz["cycles"], Rz["pats"], Rz["FD"], Rz["fpats"]
    log("[cycle 2/3] 표")
    T = {k: [] for k in SCHEMA}
    for c in sorted(cycles, key=lambda c: c["entry"]):
        tabs_ = Counter(t.split(":", 1)[-1] for s in c["sqls"] for t in s[3].split(",") if t.strip())
        T["cy_cycles"].append((c["entry"], c["type"], _mname(c["entry"]), c["folder"], c.get("cy"),
                               round(c["sim"], 3) if c.get("cy") else None, c["esp"], c["n_methods"], c["n_classes"],
                               c["n_res"], len(c["sqls"]), _cnt(Counter(s[2] for s in c["sqls"])),
                               _cnt(tabs_, 10), _cnt(c["other"], 5), flow_text(c["feats"]),
                               "\n".join(sorted(c["feats"]))))
        for i, s in enumerate(c["steps"]):
            d, kind, src, node, lb, sp, fo, det = s
            T["cy_steps"].append((c["entry"], i, d, kind, src, node, lb, sp, fo, det))
    byk = {c["entry"]: c for c in cycles}
    for p in pats:
        g = p["members"]
        fs = Counter(byk[b]["folder"] for b in g)
        T["cy_patterns"].append((p["id"], len(g), p["same"], len(fs), flow_text(byk[p["rep"]]["feats"]),
                                 _desc(p["common"]),
                                 ", ".join("%s(%d/%d)" % (x, n, len(g)) for x, n in
                                           sorted(p["partial"].items(), key=lambda x: (-x[1], x[0]))[:12]),
                                 _cnt(Counter(s[2] for b in g for s in byk[b]["sqls"])), p["rep"],
                                 ", ".join(_mname(b) for b in sorted(g)[:5]), _cnt(fs)))
    for b in sorted(FD):
        f = FD[b]
        T["cy_folders"].append((b, len(f["entries"]), sum(f["pats"].values()), Rz["cls_in_folder"].get(b, 0),
                                len(Rz["reached"].get(b, ())), _cnt(f["pats"]), f.get("fp"),
                                round(f["sim"], 3) if f.get("fp") else None, _cnt(f["sql"]), _cnt(f["outside"], 5)))
    for p in fpats:
        g = p["members"]
        T["cy_folder_patterns"].append((p["id"], len(g), p["same"], sum(len(FD[b]["entries"]) for b in g),
                                        ", ".join(sorted(p["common"])),
                                        ", ".join("%s(%d/%d)" % (x, n, len(g)) for x, n in
                                                  sorted(p["partial"].items(), key=lambda x: (-x[1], x[0]))[:12]),
                                        p["rep"], "\n".join(sorted(g))))
    nc = max(len(cycles), 1)
    inp = sum(1 for c in cycles if c.get("cy"))
    nf = max(len(FD), 1)
    M = [
        ("CY-0", "진입점(업무 사이클) 수 / 진입점이 있는 업무 폴더 수", "%d / %d" % (len(cycles), len(FD)), "보고", "INFO"),
        ("CY-a", "사이클 틀 수 / 틀에 든 사이클 비율", "%d / %.1f%%" % (len(pats), 100 * inp / nc), "보고", "INFO"),
        ("CY-b", "사이클 크기 중앙값: 메서드 / 클래스 / 자원 파일 / SQL", "%s / %s / %s / %s" % (
            _median([c["n_methods"] for c in cycles]), _median([c["n_classes"] for c in cycles]),
            _median([c["n_res"] for c in cycles]), _median([len(c["sqls"]) for c in cycles])), "보고", "INFO"),
        ("CY-c", "다른 업무 폴더 클래스를 부르는 사이클 비율", "%.1f%%" % (
            100 * sum(1 for c in cycles if c["other"]) / nc), "보고", "INFO"),
        ("CY-d", "폴더 틀(사이클 기준) 수 / 틀에 든 폴더 비율", "%d / %.1f%%" % (
            len(fpats), 100 * sum(len(p["members"]) for p in fpats) / nf), "보고", "INFO"),
        ("CY-e", "재료: 1단계 세부 틀 / 업무 폴더 / 추가 분석 SQL", "%s / %s / %s" % (
            "있음" if Rz["X"]["has_sp"] else "없음", "있음" if Rz["X"]["folder"] else "없음(파일 폴더)",
            "있음" if Rz["X"]["has_asset"] else "없음"), "보고", "INFO"),
        ("CY-1~4", "합성 정답 대조(사이클 단계·사이클 틀·폴더 틀·자원 종류)", "jexpat cycle selftest", "별도", "-"),
    ]
    T["cy_metrics"] = M
    T["cy_run_info"] = [("tool_version", C.TOOL_VERSION), ("out", os.path.abspath(out)),
                        ("config", json.dumps(cfg["cycle"], ensure_ascii=False, sort_keys=True))]
    hashes = write_tables(T, SCHEMA, cdir, "cycle.duckdb", NO_HASH)
    with open(os.path.join(cdir, "table_hashes.json"), "w", encoding="utf-8") as fh:
        json.dump(hashes, fh, indent=1, sort_keys=True)
    log("[cycle 3/3] 보고서")
    rp = write_report(cdir, T, M)
    log("완료: %.1fs  보고서: %s" % (time.time() - t0, rp))
    return T, M


def _median(xs):
    xs = sorted(xs)
    if not xs:
        return "-"
    m = len(xs) // 2
    return str(xs[m]) if len(xs) % 2 else "%g" % ((xs[m - 1] + xs[m]) / 2)


def write_report(cdir, T, M):
    L = ["# 업무 사이클", "",
         "진입점 하나 = 업무 한 건. 진입 메서드 → 부르는 클래스·메서드(세부 틀) → 자원 파일 → SQL 을 한 바퀴로 보고,",
         "업무 폴더 단위로 모아 같은 모양끼리 묶은 결과입니다.", "", "| ID | 항목 | 값 |", "|---|---|---|"]
    for m in M:
        L.append("| %s | %s | %s |" % (m[0], m[1], m[2]))
    L += ["", "## 업무 폴더 틀(사이클 기준)", "", "| 폴더 틀 | 폴더 | 구성 같음 | 진입점 | 공통 사이클 틀 | 일부 | 예 |",
          "|---|---|---|---|---|---|---|"]
    for r in T["cy_folder_patterns"][:30]:
        L.append("| %s | %d | %d | %d | %s | %s | %s |" % (r[0], r[1], r[2], r[3], r[4], r[5] or "-", r[6]))
    L += ["", "## 사이클 틀", "", "| 사이클 틀 | 진입점 | 표지 같음 | 폴더 | 한 바퀴 | SQL | 예 |", "|---|---|---|---|---|---|---|"]
    for r in T["cy_patterns"][:40]:
        L.append("| %s | %d | %d | %d | %s | %s | %s |" % (r[0], r[1], r[2], r[3], r[4].replace("|", "/"), r[7] or "-",
                                                         r[9]))
    p = os.path.join(cdir, "report.md")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    return p
