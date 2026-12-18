"""통합 보고서 report.html: 기본·1·2·3단계 결과를 한 화면에서 본다.

있는 단계 DB만 읽는다(fnd.duckdb, pattern/pattern.duckdb, behavior/behavior.duckdb, link/link.duckdb).
외부 파일·인터넷 없이 열리도록 CSS·JS·데이터를 한 파일에 넣는다.
실행 시각은 적지 않는다. 측정값에 처리 시간이 들어 있어 파일이 완전히 같지는 않을 수 있다.
"""
import json
import os
import re

import duckdb

from . import config as C

MAX_UNITS = 30000      # 단위 찾기 표에 넣는 최대 단위 수
MAX_ROWS = 2000        # 긴 표(작업 묶음·영향·항목·미포함 클래스)에 넣는 최대 줄 수
MAX_TEMPLATE = 6000    # 패턴 틀 글자 수 상한
MAX_CY_STEPS = 80000   # 업무 사이클 단계 표에 넣는 최대 줄 수
_TIME = re.compile(r"\d(?:\.\d+)?\s?s\b|/s\b|\d초")  # 처리 시간이 든 측정값

DBS = (("fnd", "fnd.duckdb"), ("sp", os.path.join("pattern", "pattern.duckdb")),
       ("bp", os.path.join("behavior", "behavior.duckdb")), ("lp", os.path.join("link", "link.duckdb")),
       ("ast", os.path.join("asset", "asset.duckdb")), ("cy", os.path.join("cycle", "cycle.duckdb")))


def _open(out):
    con = None
    have = {}
    for k, rel in DBS:
        p = os.path.join(out, rel)
        if not os.path.exists(p):
            continue
        if con is None:
            con = duckdb.connect(":memory:")
        con.execute("ATTACH '%s' AS %s (READ_ONLY)" % (p.replace("\\", "/").replace("'", "''"), k))
        have[k] = set(r[0] for r in con.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_catalog=?", [k]).fetchall())
    return con, have


def _cols(con, db, t):
    return [r[0] for r in con.execute("DESCRIBE %s.%s" % (db, t)).fetchall()]


def _rows(con, db, t, cols=None, where="", order="", limit=None):
    """있는 열만 골라 dict 목록으로. 없는 열은 None."""
    have = _cols(con, db, t)
    want = cols or have
    sel = ", ".join(('"%s"' % c) if c in have else ("NULL AS \"%s\"" % c) for c in want)
    sql = "SELECT %s FROM %s.%s %s %s" % (sel, db, t, where, order)
    if limit:
        sql += " LIMIT %d" % limit
    return [dict(zip(want, r)) for r in con.execute(sql).fetchall()]


def _clean(v):
    if isinstance(v, float):
        return round(v, 4)
    if isinstance(v, (list, tuple)):
        return [_clean(x) for x in v]
    if v is None or isinstance(v, (int, str, bool)):
        return v
    return str(v)


def _info(con, db, t):
    try:
        return dict(con.execute("SELECT key, value FROM %s.%s" % (db, t)).fetchall())
    except Exception:
        return {}


def _short_unit(uid):
    # 경로#클래스#메서드 → 클래스 단순명.메서드
    parts = (uid or "").split("#")
    if len(parts) >= 3:
        return parts[1].rsplit(".", 1)[-1] + "." + parts[2]
    return uid or ""


def collect(out):
    con, have = _open(out)
    if con is None:
        return None
    D = {"tool": C.TOOL_VERSION, "stages": [k for k, _ in DBS if k in have], "meta": {}, "metrics": [], "kpi": {}}
    if "fnd" in have:
        ri = _info(con, "fnd", "run_info")
        D["meta"].update(root=ri.get("root"), fnd_version=ri.get("tool_version"),
                         area_prefix=ri.get("area_prefix"), area_groups=ri.get("area_groups"))
        for r in _rows(con, "fnd", "metrics"):
            D["metrics"].append(dict(stage="기본", **r))
        k = D["kpi"]
        k["files"] = con.execute("SELECT count(*) FROM fnd.files WHERE kind='java'").fetchone()[0]
        k["xml"] = con.execute("SELECT count(*) FROM fnd.files WHERE kind='xml'").fetchone()[0]
        k["types"] = con.execute("SELECT count(*) FROM fnd.types").fetchone()[0]
        k["methods"] = con.execute("SELECT count(*) FROM fnd.methods").fetchone()[0]
        if "area_groups" in have["fnd"]:
            D["areas"] = [_clean_row(r) for r in _rows(con, "fnd", "area_groups", order="ORDER BY types DESC")]
    for st, db, mt, ri in (("1단계", "sp", "sp_metrics", "sp_run_info"), ("2단계", "bp", "bp_metrics", "bp_run_info"),
                           ("3단계", "lp", "lp_metrics", "lp_run_info"), ("추가", "ast", "asset_metrics", "asset_run_info"),
                           ("사이클", "cy", "cy_metrics", "cy_run_info")):
        if db in have and mt in have[db]:
            for r in _rows(con, db, mt):
                D["metrics"].append(dict(stage=st, **r))
            D["meta"][db + "_version"] = _info(con, db, ri).get("tool_version")
    if "sp" in have:
        _sp(con, have, D)
    if "bp" in have:
        _bp(con, have, D)
    if "lp" in have:
        _lp(con, have, D)
    if "ast" in have:
        _as(con, have, D)
    if "cy" in have:
        _cy(con, have, D)
    _units(con, have, D)
    D["metrics"] = [_clean_row(r) for r in D["metrics"]]
    con.close()
    return D


def _clean_row(r):
    return {k: _clean(v) for k, v in r.items()}


def _sp(con, have, D):
    D["sp_overview"] = [_clean_row(r) for r in _rows(con, "sp", "sp_overview")]
    if "sp_folders" in have["sp"]:
        D["sp_folders"] = [_clean_row(r) for r in _rows(con, "sp", "sp_folders", order="ORDER BY classes DESC, folder",
                                                       limit=MAX_ROWS)]
        D["sp_folder_patterns"] = [_clean_row(r) for r in _rows(con, "sp", "sp_folder_patterns",
                                                               order="ORDER BY folders DESC, folder_pattern")]
    if "sp_folder_classes" in have["sp"]:
        D["sp_folder_classes"] = [_clean_row(r) for r in _rows(con, "sp", "sp_folder_classes",
                                                               order="ORDER BY folder, type_fqn", limit=MAX_ROWS)]
    if "sp_shapes" in have["sp"]:
        D["sp_shapes"] = [_clean_row(r) for r in _rows(con, "sp", "sp_shapes", order="ORDER BY classes DESC, shape_id",
                                                      limit=200)]
    pats = _rows(con, "sp", "sp_patterns", ["pattern_id", "scope", "members", "variants", "areas", "area_list",
                                             "classes", "loc", "holes", "quality", "generated_suspect", "rep_unit",
                                             "inherited_from", "template_source", "thin"],
                 order="ORDER BY members DESC, pattern_id")
    for p in pats:
        # 대표 메서드의 실제 코드(빈칸 자리는 ⟦H1⟧값⟦/⟧ 표시). 기호로 바꾼 비교 형태는 catalog.html에 있다.
        t = p.pop("template_source", None) or ""
        p["code"] = t if len(t) <= MAX_TEMPLATE else t[:MAX_TEMPLATE] + "\n… (잘림: catalog.html에서 전체 보기)"
        p["rep_unit"] = _short_unit(p.get("rep_unit"))
    D["sp_patterns"] = [_clean_row(p) for p in pats]
    if "sp_holes" in have["sp"]:
        H = {}
        for r in _rows(con, "sp", "sp_holes", ["pattern_id", "hole_no", "type", "trivial", "distinct_values",
                                                "samples"], order="ORDER BY pattern_id, hole_no"):
            smp = r.get("samples") or ""
            r["samples"] = smp if len(smp) <= 300 else smp[:300] + " …"
            H.setdefault(r.pop("pattern_id"), []).append(_clean_row(r))
        D["sp_holes"] = H
    if "sp_uncovered" in have["sp"]:
        D["sp_uncovered"] = [_clean_row(r) for r in _rows(
            con, "sp", "sp_uncovered", ["class_fqn", "methods", "lines", "reason", "similar_count"],
            order="ORDER BY lines DESC NULLS LAST", limit=MAX_ROWS)]
        D["kpi"]["sp_uncovered"] = con.execute("SELECT count(*) FROM sp.sp_uncovered").fetchone()[0]
    D["kpi"]["sp_patterns"] = len(pats)


def _bp(con, have, D):
    t = have["bp"]
    pats = _rows(con, "bp", "bp_patterns", ["pattern_id", "scope", "members", "areas", "classes", "idiom_len",
                                             "idiom", "display", "sp_patterns", "not_in_sp", "rep_unit",
                                             "inherited_from", "kind", "full_len", "branch", "siblings",
                                             "optional", "family"], order="ORDER BY members DESC, pattern_id")
    for p in pats:
        p["rep_unit"] = _short_unit(p.get("rep_unit"))
    D["bp_patterns"] = [_clean_row(p) for p in pats]
    D["kpi"]["bp_patterns"] = len(pats)
    for name, tb, order in (("bp_families", "bp_families", "ORDER BY family_no"),
                            ("bp_blocks", "bp_blocks", "ORDER BY units DESC"),
                            ("bp_concerns", "bp_concerns", "ORDER BY units DESC"),
                            ("bp_cross", "bp_sp_cross", "ORDER BY members DESC"),
                            ("bp_merge", "bp_merge", "ORDER BY group_no")):
        if tb in t:
            D[name] = [_clean_row(r) for r in _rows(con, "bp", tb, order=order)]


def _lp(con, have, D):
    t = have["lp"]
    D["lp_patterns"] = [_clean_row(r) for r in _rows(
        con, "lp", "lp_patterns", ["pattern_id", "scope", "members", "areas", "shape_edges", "shape", "roles",
                                    "entry_sp", "entry_bp", "rep_entry", "no_evidence", "detail_shapes",
                                    "detail_top"], order="ORDER BY members DESC, pattern_id")]
    for p in D["lp_patterns"]:
        p["rep_entry"] = _short_unit(p.get("rep_entry"))
    D["kpi"]["lp_patterns"] = len(D["lp_patterns"])
    D["kpi"]["lp_chains"] = con.execute("SELECT count(*) FROM lp.lp_chains").fetchone()[0]
    if "lp_work_units" in t:
        D["kpi"]["lp_work_units"] = con.execute("SELECT count(*) FROM lp.lp_work_units").fetchone()[0]
        D["kpi"]["lp_work_single"] = con.execute(
            "SELECT count(*) FROM lp.lp_work_units WHERE chains=1").fetchone()[0]
        D["lp_work_units"] = [_clean_row(r) for r in _rows(
            con, "lp", "lp_work_units", order="ORDER BY chains DESC, work_unit", limit=MAX_ROWS)]
    if "lp_impact" in t:
        D["lp_impact"] = [_clean_row(r) for r in _rows(
            con, "lp", "lp_impact", order="ORDER BY chains DESC, node", limit=MAX_ROWS)]
    if "lp_items" in t:
        D["lp_items"] = [_clean_row(r) for r in _rows(
            con, "lp", "lp_items", order="ORDER BY chains DESC, item", limit=MAX_ROWS)]
        D["kpi"]["lp_items"] = con.execute("SELECT count(*) FROM lp.lp_items").fetchone()[0]
    if "lp_link_contexts" in t:
        D["lp_contexts"] = [_clean_row(r) for r in _rows(con, "lp", "lp_link_contexts", order="ORDER BY sites DESC")]


def _cy(con, have, D):
    """업무 사이클: 폴더 틀·사이클 틀·업무 폴더·사이클·단계(단계는 사이클 번호로 묶어 짧게)."""
    D["cy_folder_patterns"] = [_clean_row(r) for r in _rows(con, "cy", "cy_folder_patterns",
                                                           order="ORDER BY folders DESC, entries DESC, folder_pattern")]
    D["cy_patterns"] = [_clean_row(r) for r in _rows(con, "cy", "cy_patterns",
                                                    order="ORDER BY entries DESC, cycle_pattern")]
    D["cy_folders"] = [_clean_row(r) for r in _rows(con, "cy", "cy_folders", order="ORDER BY entries DESC, folder")]
    cols = ["entry_unit", "entry_type", "entry_method", "folder", "cycle_pattern", "similarity", "entry_sp",
            "n_methods", "n_classes", "n_res", "n_sql", "sql_kinds", "tables", "other_folders", "flow"]
    cyc = [_clean_row(r) for r in _rows(con, "cy", "cy_cycles", cols, order="ORDER BY folder, entry_unit")]
    idx = {}
    for i, c in enumerate(cyc):
        idx[c.pop("entry_unit")] = i
        c["i"] = i
    D["cy_cycles"] = cyc
    st = {}
    n = 0
    for eu, d, kind, src, node, lb, sp, fo, det in con.execute(
            "SELECT entry_unit, depth, kind, src, node, label, sp_pattern, folder, detail FROM cy.cy_steps "
            "ORDER BY entry_unit, step").fetchall():
        if n >= MAX_CY_STEPS:
            break
        n += 1
        st.setdefault(str(idx.get(eu)), []).append([d, kind, node, lb, sp, fo, det])
    D["cy_steps"] = st
    D["kpi"]["cy_cycles"] = len(cyc)
    D["kpi"]["cy_patterns"] = len(D["cy_patterns"])


def _as(con, have, D):
    """추가 분석 표. 큰 표는 상한(MAX_ROWS)까지만 넣고 개수는 kpi에 적는다."""
    t = have["ast"]
    k = D["kpi"]

    def put(name, tb, order, cols=None, limit=MAX_ROWS):
        if tb not in t:
            return
        D[name] = [_clean_row(r) for r in _rows(con, "ast", tb, cols, order=order, limit=limit)]
        k[name] = con.execute("SELECT count(*) FROM ast.%s" % tb).fetchone()[0]

    put("as_tables", "asset_table_usage", "ORDER BY statements DESC, table_name")
    put("as_crud", "asset_crud", "ORDER BY table_name, entry_unit", limit=20000)
    for r in D.get("as_crud", []):
        r["entry_unit"] = _short_unit(r["entry_unit"])
    put("as_vendor", "asset_vendor", "ORDER BY statements DESC, feature")
    put("as_sql", "asset_sql", "ORDER BY (dynamic <> '') DESC, (vendor <> '') DESC, sql_id",
        ["sql_id", "src_kind", "path", "line", "unit_key", "owner", "kind", "tables", "dynamic", "vendor", "linked_by",
         "text"])
    for r in D.get("as_sql", []):
        r["unit_key"] = _short_unit(r.get("unit_key"))
        r["text"] = (r.get("text") or "")[:1200]
    if "asset_sql" in t:
        k["as_sql_xml"] = con.execute("SELECT count(*) FROM ast.asset_sql WHERE src_kind='XML'").fetchone()[0]
        k["as_sql_linked"] = con.execute("SELECT count(*) FROM ast.asset_sql WHERE linked_by <> ''").fetchone()[0]
        k["as_sql_dyn"] = con.execute("SELECT count(*) FROM ast.asset_sql WHERE dynamic LIKE '%치환%'").fetchone()[0]
        k["as_sql_vendor"] = con.execute("SELECT count(*) FROM ast.asset_sql WHERE vendor <> ''").fetchone()[0]
        D["as_sql_orphan"] = [_clean_row(r) for r in _rows(
            con, "ast", "asset_sql", ["sql_id", "src_kind", "path", "line", "unit_key", "owner", "kind", "tables",
                                      "dynamic", "vendor", "linked_by", "text"],
            where="WHERE coalesce(linked_by, '') = ''", order="ORDER BY path, line", limit=MAX_ROWS)]
        for r in D["as_sql_orphan"]:
            r["text"] = (r.get("text") or "")[:1200]
        k["as_sql_orphan"] = con.execute("SELECT count(*) FROM ast.asset_sql WHERE coalesce(linked_by, '') = ''"
                                         ).fetchone()[0]
    put("as_libuse", "lib_usage", "ORDER BY files DESC, package")
    put("as_jars", "lib_jars", "ORDER BY path")
    put("as_declared", "lib_declared", "ORDER BY path, group_id, artifact_id")
    put("as_cc", "asset_complexity", "ORDER BY cyclomatic DESC, unit_key")
    for r in D.get("as_cc", []):
        r["unit_key"] = _short_unit(r["unit_key"])
    if "asset_complexity" in t:
        k["as_cc_grade"] = dict(con.execute("SELECT grade, count(*) FROM ast.asset_complexity GROUP BY 1").fetchall())
        k["as_cc_hi_out"] = con.execute("SELECT count(*) FROM ast.asset_complexity WHERE grade='상' AND NOT in_pattern"
                                        ).fetchone()[0]
    put("as_unreached", "asset_unreached", "ORDER BY type_fqn, unit_key")
    for r in D.get("as_unreached", []):
        r["unit_key"] = _short_unit(r["unit_key"])
    if "asset_unreached" in t:
        k["as_unreached_cls"] = con.execute("SELECT count(DISTINCT type_fqn) FROM ast.asset_unreached WHERE whole_class"
                                            ).fetchone()[0]
        D["as_unreached_by_cls"] = [list(r) for r in con.execute(
            "SELECT type_fqn, count(*), bool_or(whole_class) FROM ast.asset_unreached GROUP BY 1 "
            "ORDER BY 2 DESC, 1 LIMIT %d" % MAX_ROWS).fetchall()]
    put("as_ext", "asset_external", "ORDER BY category, path, line")
    for r in D.get("as_ext", []):
        r["unit_key"] = _short_unit(r.get("unit_key"))
    if "asset_external" in t:
        D["as_ext_cat"] = [list(r) for r in con.execute(
            "SELECT category, how = '자바 표준 API', count(*) FROM ast.asset_external GROUP BY 1, 2 ORDER BY 3 DESC, 1, 2"
        ).fetchall()]
    put("as_ext_owners", "asset_external_owners", "ORDER BY callers DESC, type_fqn")
    put("as_terms", "asset_terms", "ORDER BY support DESC, token")
    put("as_ids", "asset_id_comments", "ORDER BY uses DESC, identifier")
    put("as_res_summary", "asset_resource_summary", "ORDER BY kind")
    put("as_res_files", "asset_resource_files", "ORDER BY kind, path",
        ["kind", "path", "items", "fields", "props", "class_fqn", "link_how", "note"])
    put("as_xml_kinds", "asset_xml_kinds", "ORDER BY files DESC, kind")


def _units(con, have, D):
    """비교 단위 1개 = 1줄. 단계별 배정(1단계 패턴·2단계 패턴·3단계 패턴·작업 묶음)을 한 줄에 모은다."""
    if "sp" not in have and "bp" not in have and "lp" not in have:
        return
    if "sp" in have:
        base = ("SELECT unit_id, type_fqn, area, coalesce(loc, 0) AS loc, pattern_id AS sp FROM sp.sp_units "
                "WHERE status = 'UNIT'")
    elif "bp" in have:
        base = "SELECT unit_id, type_fqn, area, 0 AS loc, sp_pattern AS sp FROM bp.bp_units"
    else:
        base = "SELECT entry_unit AS unit_id, entry_type AS type_fqn, area, 0 AS loc, NULL AS sp FROM lp.lp_chains"
    sql = "SELECT u.unit_id, u.type_fqn, u.area, u.loc, u.sp"
    joins = ""
    if "bp" in have:
        sql += ", b.bp_pattern, b.n_core"
        joins += " LEFT JOIN bp.bp_units b ON b.unit_id = u.unit_id"
    else:
        sql += ", NULL, NULL"
    if "lp" in have:
        sql += ", l.lp_pattern, l.work_unit, l.depth, l.n_xml, l.n_classes, l.entry_unit IS NOT NULL"
        joins += " LEFT JOIN lp.lp_chains l ON l.entry_unit = u.unit_id"
    else:
        sql += ", NULL, NULL, NULL, NULL, NULL, FALSE"
    sql += " FROM (%s) u %s ORDER BY u.unit_id LIMIT %d" % (base, joins, MAX_UNITS)
    rows = con.execute(sql).fetchall()
    # 짧은 키로 줄여 파일 크기를 줄인다
    U = []
    for (uid, tf, area, loc, sp, bp, ncore, lp, wu, depth, nx, nc, haslp) in rows:
        U.append([_short_unit(uid), tf, area, loc, sp, bp, lp, wu, depth, nx, nc, 1 if haslp else 0])
    D["units"] = U
    D["units_cols"] = ["unit", "type", "area", "loc", "sp", "bp", "lp", "wu", "depth", "n_xml", "n_classes", "entry"]
    k = D["kpi"]
    k["units"] = len(U)
    k["units_sp"] = sum(1 for u in U if u[4])
    k["units_bp"] = sum(1 for u in U if u[5])
    k["units_spbp"] = sum(1 for u in U if u[4] or u[5])
    k["units_entry"] = sum(1 for u in U if u[11])


def content_key(out):
    """처리 시간이 든 측정값을 뺀 보고서 내용(결정성 점검용)."""
    D = collect(out)
    if D is None:
        return None
    D["metrics"] = [m for m in D["metrics"] if not _TIME.search(str(m.get("value")))]
    return json.dumps(D, ensure_ascii=False, sort_keys=True)


def build(out):
    """OUT/report.html을 쓴다. 읽을 단계 DB가 하나도 없으면 None."""
    D = collect(out)
    if D is None:
        return None
    data = json.dumps(D, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    data = data.replace("</", "<\\/")
    page = PAGE.replace("/*CSS*/", CSS).replace("/*JS*/", JS).replace("/*DATA*/", data)
    p = os.path.join(out, "report.html")
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(page)
    return p


def safe_build(out, quiet=False):
    """단계 실행 끝에 부른다. 실패해도 단계 결과에는 영향을 주지 않는다."""
    try:
        p = build(out)
        if p and not quiet:
            print("통합 보고서: %s" % os.path.abspath(p))
        return p
    except Exception as e:  # 보고서 실패로 분석 결과를 잃지 않게
        print("통합 보고서 생성 실패: %s" % e)
        return None


PAGE = """<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>jexpat 통합 보고서</title><style>/*CSS*/</style></head>
<body>
<header class="top">
  <div class="brand"><span class="logo">jx</span><div><div class="ttl">jexpat 통합 보고서</div><div class="sub" id="sub"></div></div></div>
  <div class="tools"><input id="gq" type="search" placeholder="메서드·클래스 이름 찾기" aria-label="메서드 찾기"><button id="theme" title="밝게/어둡게 바꾸기">테마</button></div>
</header>
<div class="wrap">
  <nav id="nav"></nav>
  <main id="main"></main>
</div>
<aside id="drawer" role="dialog" aria-modal="true"><div class="dhead"><div><b id="dtitle"></b><div id="dsub" class="small muted mono"></div></div><button id="dclose">닫기</button></div><div id="dbody"></div></aside>
<div id="shade"></div>
<script type="application/json" id="data">/*DATA*/</script>
<script>/*JS*/</script>
</body></html>
"""

CSS = r"""
:root{--bg:#f6f6f4;--fg:#1c1917;--mut:#6b6560;--card:#fff;--line:#e5e2de;--code:#f3f2ef;--acc:#0f766e;--acc2:#0f766e14;
--ok:#15803d;--bad:#b91c1c;--warn:#a16207;--hole:#fde68a;--shadow:0 1px 2px #0000000d,0 2px 8px #00000008}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--bg:#161412;--fg:#f2f0ee;--mut:#a39d97;--card:#211e1c;--line:#38332f;--code:#1b1917;--acc:#5eead4;--acc2:#5eead41a;
--ok:#4ade80;--bad:#f87171;--warn:#facc15;--hole:#854d0e;--shadow:none}}
:root[data-theme=dark]{--bg:#161412;--fg:#f2f0ee;--mut:#a39d97;--card:#211e1c;--line:#38332f;--code:#1b1917;--acc:#5eead4;--acc2:#5eead41a;
--ok:#4ade80;--bad:#f87171;--warn:#facc15;--hole:#854d0e;--shadow:none}
*{box-sizing:border-box}
body{background:var(--bg);color:var(--fg);font:14px/1.6 system-ui,-apple-system,"Malgun Gothic","Apple SD Gothic Neo",sans-serif;margin:0}
.top{position:sticky;top:0;z-index:5;display:flex;align-items:center;justify-content:space-between;gap:12px;padding:10px 20px;background:var(--card);border-bottom:1px solid var(--line)}
.brand{display:flex;align-items:center;gap:10px;min-width:0}.logo{width:30px;height:30px;border-radius:8px;background:var(--acc);color:var(--card);display:grid;place-items:center;font-weight:700;font-size:13px;flex:none}
.ttl{font-weight:650;font-size:15px}.sub{color:var(--mut);font-size:12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:60vw}
.tools{display:flex;gap:8px;align-items:center}
input[type=search]{padding:7px 10px;background:var(--bg);color:var(--fg);border:1px solid var(--line);border-radius:8px;font:inherit;width:260px;max-width:100%}
button{white-space:nowrap;font:inherit;background:var(--card);color:var(--fg);border:1px solid var(--line);border-radius:8px;padding:5px 10px;cursor:pointer}
button:hover{border-color:var(--acc)}
.wrap{display:grid;grid-template-columns:190px minmax(0,1fr);gap:28px;max-width:1240px;margin:0 auto;padding:20px}
nav{position:sticky;top:72px;align-self:start;display:flex;flex-direction:column;gap:2px}
nav a{display:block;padding:8px 10px;border-radius:8px;color:var(--fg);text-decoration:none;font-size:13.5px}
nav a small{display:block;color:var(--mut);font-size:11.5px}
nav a:hover{background:var(--acc2)}nav a.on{background:var(--acc2);color:var(--acc);font-weight:600}nav a.off{opacity:.45;pointer-events:none}
main{min-width:0}
h1{font-size:20px;margin:0 0 6px}h2{font-size:15px;margin:0 0 10px}h3{font-size:14px;margin:20px 0 6px}
.lead{color:var(--mut);margin:0 0 14px;max-width:780px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px 18px;margin:0 0 16px;box-shadow:var(--shadow)}
.how{background:var(--acc2);border:1px solid transparent;border-radius:12px;padding:12px 16px;margin:0 0 16px;font-size:13.5px}
.how b{color:var(--acc)}.how ul{margin:4px 0 0;padding-left:18px}.how li{margin:2px 0}
.stages{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin-bottom:16px}
.stg{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;box-shadow:var(--shadow);display:flex;flex-direction:column;gap:6px}
.stg{border-top:4px solid var(--sc)}.stg .q{font-weight:650;color:var(--sc)}.stg .n{font-size:24px;font-weight:650;font-variant-numeric:tabular-nums}.stg .d{font-size:13px;color:var(--mut)}
.stg .go{margin-top:auto;align-self:flex-start}
.num-b{font-variant-numeric:tabular-nums;font-weight:600}
.bar{display:flex;height:12px;border-radius:99px;overflow:hidden;background:var(--line);margin:10px 0 6px}.bar span{display:block;height:100%}
.legend{display:flex;flex-wrap:wrap;gap:14px;font-size:12.5px;color:var(--mut)}.legend i{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:5px;vertical-align:-1px}
.tbl-wrap{overflow:auto;border:1px solid var(--line);border-radius:10px;max-height:680px}
table{border-collapse:separate;border-spacing:0;width:100%;font-size:13px}
th{position:sticky;top:0;background:var(--code);text-align:left;font-weight:600;padding:8px 10px;border-bottom:1px solid var(--line);white-space:nowrap;cursor:pointer;user-select:none;z-index:1}
th.num,td.num{text-align:right;font-variant-numeric:tabular-nums}th .ar{color:var(--mut);font-size:10px;margin-left:3px}
td{padding:8px 10px;border-bottom:1px solid var(--line);vertical-align:top}tr:last-child td{border-bottom:none}
tbody tr.click{cursor:pointer}tbody tr.click:hover td{background:var(--acc2)}
td.wrapc{white-space:normal;word-break:break-word}.mono{font-family:ui-monospace,Consolas,monospace;font-size:12.5px}
.tbar{display:flex;gap:8px;align-items:center;justify-content:space-between;margin:0 0 8px;flex-wrap:wrap}.tbar .cnt{color:var(--mut);font-size:12px}
.tbar input{width:240px}
.more{margin-top:8px}
.badge{display:inline-block;font-size:11px;padding:1px 7px;border-radius:99px;border:1px solid var(--line);white-space:nowrap}
.b-PASS{color:var(--ok);border-color:currentColor}.b-FAIL{color:var(--bad);border-color:currentColor}.b-PENDING,.b-CHECK{color:var(--warn);border-color:currentColor}.b-INFO{color:var(--mut)}
.nm{display:inline-block;font-weight:600;color:var(--acc);cursor:pointer;white-space:nowrap}.nm:hover{text-decoration:underline}
.dim{color:var(--mut)}.small{font-size:12.5px}.muted{color:var(--mut)}
.mb{display:inline-block;width:80px;height:8px;border-radius:99px;background:var(--line);vertical-align:1px;overflow:hidden;margin-right:6px}.mb i{display:block;height:100%;background:var(--acc)}
.split{list-style:none;padding:0;margin:6px 0}.split li{display:grid;grid-template-columns:90px 70px 1fr;gap:10px;align-items:baseline;padding:6px 0;border-bottom:1px dashed var(--line)}
.split li:last-child{border-bottom:none}.split .cnt{font-variant-numeric:tabular-nums;text-align:right;color:var(--mut);font-size:12.5px}
.chip{display:inline-block;font-family:ui-monospace,Consolas,monospace;font-size:12px;padding:1px 6px;border-radius:6px;background:var(--code);border:1px solid var(--line);margin:1px 3px 1px 0}
.calls{list-style:none;padding:0;margin:6px 0;counter-reset:c}.calls li{display:grid;grid-template-columns:28px 76px 1fr;gap:8px;padding:3px 0;align-items:baseline;font-size:13px}
.calls li::before{counter-increment:c;content:counter(c);color:var(--mut);text-align:right;font-size:12px}
.calls .k{font-size:11px;color:var(--mut);border:1px solid var(--line);border-radius:6px;padding:0 5px;text-align:center}
.calls .t{font-family:ui-monospace,Consolas,monospace;font-size:12.5px;word-break:break-all}.calls li.opt .t{color:var(--mut)}.calls li.opt .t::after{content:" (일부만)";font-family:system-ui;font-size:11px}
.calls li.diff .t{background:var(--hole);border-radius:4px;padding:0 4px}
.steps{display:flex;flex-direction:column;gap:6px;margin:6px 0}.steps .row{display:flex;flex-wrap:wrap;align-items:center;gap:6px}
.node{padding:3px 9px;border-radius:8px;border:1px solid var(--line);background:var(--card);font-size:12.5px}.node.x{background:var(--acc2);border-color:transparent}
.arw{color:var(--mut)}
pre.code{background:var(--code);padding:12px;border-radius:8px;overflow:auto;font:12.5px/1.6 ui-monospace,Consolas,monospace;margin:6px 0;max-height:460px;white-space:pre}
pre.code .hl{background:var(--hole);border-radius:3px;padding:0 2px}pre.code .hl sup{font-size:9px;margin-right:2px;font-weight:700}pre.code .op{opacity:.6}
.kv{display:grid;grid-template-columns:120px minmax(0,1fr);gap:4px 12px;font-size:13px;margin:6px 0}.kv div{word-break:break-word}.kv div:nth-child(odd){color:var(--mut)}
.say{font-size:14px;margin:0 0 10px}.say b{font-variant-numeric:tabular-nums}
details{margin:8px 0}details summary{cursor:pointer;color:var(--acc);font-size:13px}
.legend2{font-size:12px;color:var(--mut);margin:4px 0 0}
#drawer{position:fixed;top:50%;left:50%;width:min(1100px,calc(100vw - 32px));max-height:calc(100vh - 48px);background:var(--card);border:1px solid var(--line);border-radius:14px;z-index:20;display:flex;flex-direction:column;box-shadow:0 24px 64px #00000040;opacity:0;pointer-events:none;transform:translate(-50%,-48%) scale(.98);transition:opacity .15s ease,transform .15s ease}
#drawer.open{opacity:1;pointer-events:auto;transform:translate(-50%,-50%)}.dhead{display:flex;justify-content:space-between;align-items:flex-start;gap:8px;padding:16px 24px;border-bottom:1px solid var(--line)}
#dtitle{font-size:18px}#dbody{padding:20px 24px 24px;overflow:auto;overflow-x:hidden;font-size:14px;line-height:1.6}#dclose{font-size:14px;padding:6px 14px}body.modal{overflow:hidden}.ht{table-layout:fixed}.ht td{overflow-wrap:anywhere}#shade{position:fixed;inset:0;background:#0000006b;backdrop-filter:blur(2px);z-index:15;display:none}#shade.open{display:block}
.empty{padding:24px;text-align:center;color:var(--mut)}
a{color:var(--acc)}
/* 단계 색: 1 청록, 2 주황, 3 남색 */
:root{--s4:#0369a1;--s1:#0f766e;--s2:#c2410c;--s3:#4338ca;--add:#15803d;--addb:#dcfce7;--del:#b91c1c;--delb:#fee2e2}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--s4:#7dd3fc;--s1:#2dd4bf;--s2:#fb923c;--s3:#a5b4fc;--add:#4ade80;--addb:#14532d55;--del:#f87171;--delb:#7f1d1d55}}
:root[data-theme=dark]{--s4:#7dd3fc;--s1:#2dd4bf;--s2:#fb923c;--s3:#a5b4fc;--add:#4ade80;--addb:#14532d55;--del:#f87171;--delb:#7f1d1d55}
.s1{--sc:var(--s1)}.s2{--sc:var(--s2)}.s3{--sc:var(--s3)}.s4{--sc:var(--s4)}
.use{font-size:13px;margin:-4px 0 10px;line-height:1.6}.use b{color:var(--sc,var(--acc))}
.ops{font-family:ui-monospace,Consolas,monospace;letter-spacing:2px;font-weight:700}
.gr-상{color:var(--del);font-weight:700}.gr-중{color:var(--warn);font-weight:600}
pre.sql{white-space:pre-wrap;overflow-wrap:anywhere;font-size:12.5px;background:var(--code);border:1px solid var(--line);border-radius:8px;padding:10px 12px;margin:6px 0}
.stt{display:inline-block;font-size:11.5px;font-weight:600;color:#fff;background:var(--sc);border-radius:6px;padding:2px 8px;white-space:nowrap}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin:0 0 16px}
.tile{border:1px solid var(--line);border-top:4px solid var(--sc);border-radius:10px;padding:10px 12px}
.tile .tl{font-size:11.5px;font-weight:700;color:var(--sc)}.tile .tv{font-size:24px;font-weight:700;font-variant-numeric:tabular-nums}.tile .tv small{font-size:13px;font-weight:400;color:var(--mut);margin-left:3px}.tile .tl2{font-size:12.5px;color:var(--mut)}
.sblk{border:1px solid var(--line);border-left:5px solid var(--sc,var(--line));border-radius:10px;padding:12px 14px;margin:0 0 16px}
.sbh{display:flex;align-items:center;gap:10px;flex-wrap:wrap}.sbt{font-weight:700;font-size:15px}.sbd{font-size:13px;color:var(--mut);margin:6px 0 10px;line-height:1.65}
.sub2{font-weight:600;font-size:13px;margin:12px 0 4px}
.ht{width:100%;font-size:12.5px;border:1px solid var(--line);border-radius:8px;border-collapse:separate;border-spacing:0}.ht th{cursor:default;position:static}
.hlno{display:inline-block;min-width:20px;text-align:center;background:var(--hole);border-radius:4px;font-weight:700;font-size:11px}
.tree{margin:6px 0}.troot{display:inline-block;font-weight:700;padding:6px 12px;border-radius:8px;border:2px solid var(--sc);background:var(--card)}
.tbrs{margin-left:18px;padding-left:20px;border-left:2px solid var(--sc)}
.br{position:relative;border:1px solid var(--line);border-radius:10px;padding:10px 12px;margin:12px 0;background:var(--card)}
.br::before{content:"";position:absolute;left:-22px;top:22px;width:21px;border-top:2px solid var(--sc)}
.br.base{border-color:var(--sc)}.br.none{opacity:.75;border-style:dashed}
.bh{display:flex;align-items:center;gap:10px;flex-wrap:wrap}.bh .nm{font-size:15px}.bn{font-size:13px}.bn b{font-variant-numeric:tabular-nums}.bp{font-size:12.5px;color:var(--mut);font-variant-numeric:tabular-nums}
.bbar{flex:1;min-width:80px;max-width:220px;height:8px;background:var(--line);border-radius:99px;overflow:hidden}.bbar i{display:block;height:100%;background:var(--sc)}
.btag{font-size:11px;border:1px solid var(--sc);color:var(--sc);border-radius:99px;padding:0 8px}
.bb{margin-top:8px}.bl{font-size:12.5px;color:var(--mut);margin:2px 0 6px}
.drow{display:grid;grid-template-columns:150px 1fr;gap:10px;align-items:start;margin:6px 0}
.dl{font-size:12px;font-weight:600;padding-top:3px}.dl.add{color:var(--add)}.dl.del{color:var(--del)}
.ccs{display:flex;flex-wrap:wrap;gap:6px}
.cc{display:inline-flex;align-items:baseline;gap:0;font-family:ui-monospace,Consolas,monospace;font-size:12.5px;padding:3px 8px;border-radius:6px;border:1px solid var(--line);background:var(--code)}
.cc{max-width:100%;overflow-wrap:anywhere;flex-wrap:wrap}.cc .ccc{color:var(--mut);font-weight:400}.cc .sg{font-weight:700;margin-right:6px}.cc b{font-weight:600}
.cc.add{background:var(--addb);border-color:transparent;color:var(--add)}.cc.add .ccc{color:inherit;opacity:.7}
.cc.del{background:var(--delb);border-color:transparent;color:var(--del);}.cc.del .ccc{color:inherit;opacity:.7}
h1 .stt{font-size:13px;vertical-align:3px;margin-right:8px}
nav a .dot{display:inline-block;width:8px;height:8px;border-radius:50%;background:var(--sc);margin-right:7px;vertical-align:1px}
@media (max-width:860px){.drow{grid-template-columns:1fr;gap:4px}.tbrs{margin-left:8px;padding-left:12px}.br::before{left:-14px;width:13px}}
@media (max-width:860px){.wrap{grid-template-columns:1fr;padding:16px}nav{position:static;flex-direction:row;flex-wrap:wrap}nav a small{display:none}
.stages{grid-template-columns:1fr}input[type=search]{width:130px}.sub{display:none}.top{padding:10px 16px}.split li{grid-template-columns:80px 60px 1fr}}
"""

JS = r"""
const D=JSON.parse(document.getElementById('data').textContent);
const $=s=>document.querySelector(s);
function h(tag,attrs,...kids){const e=document.createElement(tag);if(attrs)for(const k in attrs){const v=attrs[k];if(v==null||v===false)continue;
 if(k==='on')for(const ev in v)e.addEventListener(ev,v[ev]);else if(k==='cls')e.className=v;else if(k==='style')e.style.cssText=v;else e.setAttribute(k,v)}
 for(const c of kids.flat()){if(c==null||c===false)continue;e.append(c instanceof Node?c:document.createTextNode(String(c)))}return e}
const fmt=n=>n==null?'':(typeof n==='number'?n.toLocaleString('ko-KR'):n);
const pct=(a,b)=>b?Math.round(100*a/b)+'%':'-';
const has=k=>D.stages.includes(k);
const K=D.kpi||{};

// ---------- 테마 ----------
(function(){let t=null;try{t=localStorage.getItem('jx-theme')}catch(e){}if(t)document.documentElement.dataset.theme=t;
 $('#theme').onclick=()=>{const cur=document.documentElement.dataset.theme||(matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light');
 const n=cur==='dark'?'light':'dark';document.documentElement.dataset.theme=n;try{localStorage.setItem('jx-theme',n)}catch(e){}}})();

// ---------- 패턴 이름: 큰 순서대로 구조 1, 행위 1, 연계 1 ----------
const KIND={1:'구조',2:'행위',3:'연계'};
const P={1:{},2:{},3:{}},NAME={1:{},2:{},3:{}};
[[1,D.sp_patterns],[2,D.bp_patterns],[3,D.lp_patterns]].forEach(([lv,L])=>(L||[]).forEach((p,i)=>{P[lv][p.pattern_id]=p;NAME[lv][p.pattern_id]=KIND[lv]+' '+(i+1)}));
const nm=(lv,id)=>id&&NAME[lv][id]?h('span',{cls:'nm',title:id,on:{click:e=>{e.stopPropagation();openPattern(lv,id)}}},NAME[lv][id]):h('span',{cls:'dim'},'없음');

// ---------- 메서드 색인 ----------
const UC=D.units_cols||[];const U=(D.units||[]).map(r=>Object.fromEntries(UC.map((c,i)=>[c,r[i]])));
const by=k=>{const m={};for(const u of U){const v=u[k];if(v==null)continue;(m[v]=m[v]||[]).push(u)}return m};
const U_SP=by('sp'),U_BP=by('bp'),U_LP=by('lp');
function countBy(list,k){const m=new Map();for(const u of list){const v=u[k]??null;m.set(v,(m.get(v)||0)+1)}return [...m].sort((a,b)=>b[1]-a[1])}

// ---------- 호출 이벤트를 읽기 쉬운 말로 ----------
const CTRL={IF:'조건문',LOOP:'반복문',TRY:'예외 처리 시작',CATCH:'예외 잡기',FINALLY:'마무리',THROW:'예외 던짐',RETURN:'값 반환'};
const ORG={FW:'프레임워크',JDK:'자바 기본',EXT:'소스 밖',BIZ:'업무 코드',COM:'공용 코드',UNK:'미확인'};
const BLK=Object.fromEntries((D.bp_blocks||[]).map(b=>[b.block_id,b.events]));
function ev(e){// → {k:종류, t:보이는 글, opt}
 let opt=false,s=e;const m=s.match(/^\(선택\)\s*(.*?)\s*\((\d+%)\)$/);if(m){opt=m[2];s=m[1]}
 if(CTRL[s])return {k:'제어',t:CTRL[s],opt,raw:s};
 if(/^\[K\d+\]$/.test(s))return {k:'덩어리',t:'반복 덩어리 '+s+(BLK[s]?' = '+BLK[s].split(' → ').map(x=>ev(x).t).join(', '):''),opt,raw:s};
 const n=s.match(/^NEW (\w+):(.*)$/);if(n)return {k:ORG[n[1]]||n[1],t:'new '+n[2],opt,raw:s};
 const c=s.match(/^(\w+):(.*)$/);if(c)return {k:ORG[c[1]]||c[1],t:c[2],opt,raw:s};
 return {k:'',t:s,opt,raw:s}}
const evShort=e=>{const x=ev(e);return x.k==='제어'?x.t:x.t.split('.').slice(-2).join('.')};
const events=p=>String((p&&(p.display||p.idiom))||'').split(' → ').filter(Boolean);
const evRaw=e=>ev(e).raw;
// 행위 패턴의 특징 호출: 다른 행위 패턴에 덜 나오는 호출 2개(제어문 제외)
const DF={};for(const p of D.bp_patterns||[])for(const e of new Set(events(p).map(evRaw)))DF[e]=(DF[e]||0)+1;
function feature(p){const E=[...new Set(events(p).map(evRaw))].filter(e=>!CTRL[e]&&!/^\[K/.test(e));
 const pick=E.map((e,i)=>[e,DF[e],i]).sort((a,b)=>a[1]-b[1]||a[2]-b[2]).slice(0,2).sort((a,b)=>a[2]-b[2]);return pick.map(x=>evShort(x[0])).join(' · ')}
function callList(evs,mark){return h('ol',{cls:'calls'},evs.map(e=>{const x=ev(e);return h('li',{cls:(x.opt?'opt ':'')+(mark&&mark.has(x.raw)?'diff':'')},h('span',{cls:'k'},x.k||'-'),h('span',{cls:'t',title:e},x.t+(x.opt?' '+x.opt:'')))}))}

// ---------- 연결 모양을 읽기 쉬운 말로 ----------
function nodeTxt(x){x=x.trim();if(x.startsWith('COM:'))return nodeTxt(x.slice(4))+' (공용)';
 if(x.startsWith('XML선언:'))return 'XML '+x.slice(6)+' 에 등록';
 if(x.startsWith('XML:'))return 'XML '+x.slice(4).split(' ')[0];
 if(x.startsWith('상위:'))return x.slice(3)+' 상속 클래스';if(x==='OTHER')return '기타 클래스';return x+' 클래스'}
function edges(shape){return String(shape||'').split(/;\s*/).filter(Boolean).map(s=>{const m=s.match(/^(\d+)\s+(.*?)\s+→\s+(.*)$/);return m?{d:+m[1],a:m[2],b:m[3]}:null}).filter(Boolean)}
function shapeLine(shape){const seen=[];for(const e of edges(shape).sort((x,y)=>x.d-y.d))for(const n of [e.a,e.b])if(!seen.includes(n))seen.push(n);return seen.map(nodeTxt).join(' → ')}
function shapeSteps(shape){const E=edges(shape);const box=h('div',{cls:'steps'});
 for(const e of E)box.append(h('div',{cls:'row'},h('span',{cls:'dim small',style:'width:52px'},e.d===0?'등록':e.d+'번째'),h('span',{cls:'node'+(e.a.startsWith('XML')?' x':'')},nodeTxt(e.a)),h('span',{cls:'arw'},'→'),h('span',{cls:'node'+(e.b.startsWith('XML')?' x':'')},nodeTxt(e.b))));return box}

// ---------- 표 ----------
function table(cols,rows,opt={}){
 const box=h('div');let q='',sk=opt.sort||null,sd=true,lim=opt.limit||100;
 const inp=opt.search===false?null:h('input',{type:'search',placeholder:opt.ph||'이 표에서 찾기'});
 const cnt=h('span',{cls:'cnt'});const wrap=h('div',{cls:'tbl-wrap'});const more=h('div',{cls:'more'});
 box.append(h('div',{cls:'tbar'},inp||h('span'),cnt),wrap,more);
 const val=(c,r)=>c.sort?c.sort(r):r[c.k];
 function draw(){let R=rows;
  if(q){const ql=q.toLowerCase();R=R.filter(r=>(opt.text?opt.text(r):cols.map(c=>r[c.k]).join(' ')).toLowerCase().includes(ql))}
  if(sk){const c=cols.find(c=>c.k===sk);R=R.slice().sort((a,b)=>{const x=val(c,a),y=val(c,b);if(x==y)return 0;if(x==null)return 1;if(y==null)return -1;return (x<y?-1:1)*(sd?-1:1)})}
  cnt.textContent=(q?R.length.toLocaleString()+' / ':'')+rows.length.toLocaleString()+'개';
  const thead=h('tr',null,cols.map(c=>h('th',{cls:c.num?'num':null,title:c.tip||null,on:{click:()=>{if(sk===c.k)sd=!sd;else{sk=c.k;sd=!!c.num}draw()}}},c.t,sk===c.k?h('span',{cls:'ar'},sd?'▼':'▲'):'')));
  const tb=h('tbody');for(const r of R.slice(0,lim)){const tr=h('tr',{cls:opt.onRow?'click':null,on:opt.onRow?{click:e=>{if(e.target.closest('.nm'))return;opt.onRow(r)}}:null});
   for(const c of cols){const v=c.f?c.f(r):fmt(r[c.k]);tr.append(h('td',{cls:[c.num?'num':'',c.w?'wrapc':'',c.mono?'mono':''].join(' ')},v))}tb.append(tr)}
  wrap.replaceChildren(R.length?h('table',null,h('thead',null,thead),tb):h('div',{cls:'empty'},'해당 없음'));
  more.replaceChildren(R.length>lim?h('button',{on:{click:()=>{lim+=300;draw()}}},'더 보기 ('+(R.length-lim).toLocaleString()+'개 남음)'):'')}
 if(inp)inp.addEventListener('input',()=>{q=inp.value.trim();draw()});
 box.setFilter=v=>{q=v;if(inp)inp.value=v;draw()};draw();return box}

// ---------- 공통 조각 ----------
function sqlTable(list,lim){return table([{k:'kind',t:'종류'},{k:'tables',t:'테이블',mono:1,w:1},{k:'dynamic',t:'동적',w:1},{k:'vendor',t:'DB 전용 문법',w:1},{k:'unit_key',t:'메서드',mono:1,w:1,f:r=>r.unit_key||h('span',{cls:'dim'},r.linked_by?'(이어짐)':'-')},{k:'path',t:'위치',mono:1,w:1,f:r=>r.path+':'+r.line}],list,{limit:lim||30,
 text:r=>[r.tables,r.path,r.unit_key,r.owner,r.text].join(' '),onRow:r=>openDrawer(r.kind+' · '+(r.src_kind==='XML'?'XML':'자바'),r.path+':'+r.line,h('div',null,h('div',{cls:'kv'},h('div',null,'테이블'),h('div',{cls:'mono'},r.tables||'-'),h('div',null,'동적'),h('div',null,r.dynamic||'-'),h('div',null,'DB 전용 문법'),h('div',null,r.vendor||'-'),h('div',null,'어디에'),h('div',{cls:'mono'},r.owner||'-'),h('div',null,'이은 방법'),h('div',null,r.linked_by||'이어지지 않음')),h('pre',{cls:'sql'},String(r.text||'').replace(/\u2063V\u2063/g,'«변수»'))))})}
const card=(title,...kids)=>h('section',{cls:'card'},title?h('h2',null,title):'',...kids);
function how(title,items){return h('div',{cls:'how'},h('b',null,title),h('ul',null,items.map(t=>h('li',null,t))))}
const mbar=(n,tot)=>h('span',{cls:'mb'},h('i',{style:'width:'+(tot?100*n/tot:0)+'%'}));
function splitList(pairs,tot,lv,descr){// pairs [[id,n]] → 목록
 return h('ul',{cls:'split'},pairs.map(([id,n])=>h('li',null,id?nm(lv,id):h('span',{cls:'dim'},'해당 없음'),h('span',{cls:'cnt'},fmt(n)+'개'),h('span',null,mbar(n,tot),h('span',{cls:'small'},id&&descr?descr(id):''))))) }
function codeView(src){const pre=h('pre',{cls:'code'});
 for(const line of String(src).split('\n')){const optl=line.trimStart().startsWith('[선택]');const row=h('span',{cls:optl?'op':null});
  const re=/⟦H(\d+)⟧(.*?)⟦\/⟧/g;let last=0,m;while((m=re.exec(line))){row.append(line.slice(last,m.index),h('span',{cls:'hl',title:'자리 '+m[1]+': 메서드마다 값이 다름'},h('sup',null,m[1]),m[2]));last=re.lastIndex}
  row.append(line.slice(last)+'\n');pre.append(row)}return pre}

// ---------- 자세히 창(가운데 팝업) ----------
function openDrawer(title,sub,body){$('#dtitle').textContent=title;$('#dsub').textContent=sub||'';$('#dbody').replaceChildren(body);$('#drawer').classList.add('open');$('#shade').classList.add('open');document.body.classList.add('modal');$('#dbody').scrollTop=0;$('#dclose').focus()}
function closeDrawer(){$('#drawer').classList.remove('open');$('#shade').classList.remove('open');document.body.classList.remove('modal')}
$('#dclose').onclick=closeDrawer;$('#shade').onclick=closeDrawer;document.addEventListener('keydown',e=>{if(e.key==='Escape')closeDrawer()});

function methodList(list){return table([{k:'unit',t:'메서드',mono:1,w:1},{k:'area',t:'업무영역'},{k:'sp',t:'구조',f:r=>nm(1,r.sp)},{k:'bp',t:'행위',f:r=>nm(2,r.bp)},{k:'lp',t:'연계',f:r=>r.entry?nm(3,r.lp):h('span',{cls:'dim'},'-')}],list,{limit:30,ph:'메서드 찾기',onRow:openUnit,text:r=>r.unit+' '+r.type+' '+r.area})}

// ---------- 단계 구분 조각 ----------
const STG={1:['1단계','코드 모양'],2:['2단계','호출 순서'],3:['3단계','연결 구조']};
const stTag=lv=>h('span',{cls:'stt s'+lv},STG[lv][0]+' · '+STG[lv][1]);
// 단계 블록: 색 띠 + 단계 표 + 제목 + 한 줄 설명
function stageBlock(lv,title,desc,...kids){return h('section',{cls:'sblk s'+lv},h('div',{cls:'sbh'},stTag(lv),h('span',{cls:'sbt'},title)),desc?h('p',{cls:'sbd'},desc):'',...kids)}
// 맨 위 요약 칸 3개
function tiles(items){return h('div',{cls:'tiles'},items.filter(Boolean).map(([lv,label,val,unit])=>h('div',{cls:'tile s'+lv},h('div',{cls:'tl'},STG[lv][0]),h('div',{cls:'tv'},val,h('small',null,unit)),h('div',{cls:'tl2'},label))))}
// 호출 칩: 클래스는 흐리게, 메서드 이름은 굵게
function callChip(e,kind){const x=ev(e);let cls='',m=x.t;const i=x.t.lastIndexOf('.');if(x.k!=='제어'&&i>0){cls=x.t.slice(0,i+1);m=x.t.slice(i+1)}
 return h('span',{cls:'cc '+(kind||''),title:x.k+' · '+e},kind==='add'?h('span',{cls:'sg'},'+'):kind==='del'?h('span',{cls:'sg'},'−'):'',cls?h('span',{cls:'ccc'},cls):'',h('b',null,m))}
const chips=(list,kind)=>h('div',{cls:'ccs'},list.map(e=>callChip(e,kind)));
// 트리: 뿌리(이 묶음) → 갈래 카드
function tree(rootLv,rootTxt,branchLv,total,branches,unit){
 return h('div',{cls:'tree'},h('div',{cls:'troot s'+rootLv},rootTxt),h('div',{cls:'tbrs s'+branchLv},branches.map(br=>{
  const head=h('div',{cls:'bh'},br.id?nm(branchLv,br.id):h('span',{cls:'dim'},br.none),h('span',{cls:'bn'},(unit||'메서드')+' ',h('b',null,fmt(br.n)),'개'),h('span',{cls:'bp'},pct(br.n,total)),h('span',{cls:'bbar'},h('i',{style:'width:'+(100*br.n/total)+'%'})),br.tag?h('span',{cls:'btag'},br.tag):'');
  return h('div',{cls:'br'+(br.base?' base':'')+(br.id?'':' none')},head,br.body||'')})))}
// 2단계 갈래의 차이(기준 갈래와 비교)
function bpDiff(base,id){const A=events(P[2][base]).map(evRaw),B=events(P[2][id]).map(evRaw);const sa=new Set(A),sb=new Set(B);
 const plus=[...new Set(B.filter(e=>!sa.has(e)&&!/^\[K/.test(e)))],minus=[...new Set(A.filter(e=>!sb.has(e)&&!/^\[K/.test(e)))];return {plus,minus}}
function bpBody(base,id){if(id===base){const f=new Set(feature(P[2][id]).split(' · '));
  const E=[...new Set(events(P[2][id]).map(evRaw))].filter(e=>f.has(evShort(e)));
  return h('div',{cls:'bb'},h('div',{cls:'bl'},'기준 갈래(가장 많음). 다른 묶음에 잘 안 나오는 호출:'),chips(E),fullCalls(id,null))}
 const d=bpDiff(base,id);const rows=[];
 if(d.plus.length)rows.push(h('div',{cls:'drow'},h('span',{cls:'dl add'},'기준보다 더 부름'),chips(d.plus,'add')));
 if(d.minus.length)rows.push(h('div',{cls:'drow'},h('span',{cls:'dl del'},'기준에는 있는데 안 부름'),chips(d.minus,'del')));
 if(!rows.length)rows.push(h('div',{cls:'bl'},'부르는 메서드는 기준과 같고, 부르는 순서만 다릅니다.'));
 return h('div',{cls:'bb'},rows,fullCalls(id,new Set(d.plus)))}
function fullCalls(id,mark){const d=h('details',null,h('summary',null,'전체 호출 순서 보기 ('+events(P[2][id]).length+'단계)'));d.addEventListener('toggle',()=>{if(d.open&&d.children.length<2)d.append(callList(events(P[2][id]),mark))},{once:false});return d}
// 3단계 갈래: 연결 모양 + 기준과 다른 연결
function lpBody(base,id){const steps=shapeSteps(P[3][id].shape);if(!base||id===base)return h('div',{cls:'bb'},h('div',{cls:'bl'},id===base?'기준 모양(가장 많음):':'연결 모양:'),steps);
 const key=e=>e.a+' → '+e.b;const A=new Set(edges(P[3][base].shape).map(key)),B=edges(P[3][id].shape);const add=B.filter(e=>!A.has(key(e)));
 const Bk=new Set(B.map(key));const del=edges(P[3][base].shape).filter(e=>!Bk.has(key(e)));
 const ed=(e,k)=>h('span',{cls:'cc '+k},h('span',{cls:'sg'},k==='add'?'+':'−'),nodeTxt(e.a)+' → '+nodeTxt(e.b));
 return h('div',{cls:'bb'},add.length?h('div',{cls:'drow'},h('span',{cls:'dl add'},'기준보다 더 있는 연결'),h('div',{cls:'ccs'},add.map(e=>ed(e,'add')))):'',
  del.length?h('div',{cls:'drow'},h('span',{cls:'dl del'},'기준에는 있는데 없는 연결'),h('div',{cls:'ccs'},del.map(e=>ed(e,'del')))):'',
  h('details',null,h('summary',null,'연결 모양 전체 보기'),steps))}
function spBody(id){const p=P[1][id];return p?h('div',{cls:'bb'},h('div',{cls:'bl'},'대표 메서드: ',h('span',{cls:'mono'},p.rep_unit))):''}
const branches=(pairs0,bodyFn,none)=>{const pairs=pairs0.filter(x=>x[0]).concat(pairs0.filter(x=>!x[0]));const base=(pairs.find(x=>x[0])||[])[0];return pairs.map(([id,n])=>({id,n,base:id&&id===base,tag:id&&id===base?'기준':'',none,body:id?bodyFn(base,id):h('div',{cls:'bb'},h('div',{cls:'bl'},none==='2단계 묶음 없음'?'호출 순서가 같은 메서드가 충분하지 않아 어느 행위 묶음에도 들지 않았습니다.':none==='3단계 묶음 없음'?'같은 연결 모양의 진입점이 충분하지 않아 어느 연계 묶음에도 들지 않았습니다.':'1단계에서 어느 구조 묶음에도 들지 않았던 메서드입니다.'))}))};

function holesTable(H){return h('table',{cls:'ht'},h('thead',null,h('tr',null,h('th',null,'자리'),h('th',null,'종류'),h('th',{cls:'num'},'값 가짓수'),h('th',null,'값 예'))),
 h('tbody',null,H.map(x=>h('tr',null,h('td',null,h('span',{cls:'hlno'},x.hole_no)),h('td',null,x.trivial?'공백만 다름(무시해도 됨)':x.type),h('td',{cls:'num'},fmt(x.distinct_values)),h('td',{cls:'wrapc'},h('div',{cls:'ccs'},String(x.samples).split(' | ').slice(0,4).map(v=>h('span',{cls:'cc',style:'white-space:pre'},v))))))))}

function openPattern(lv,id){const p=P[lv][id];if(!p)return;const b=h('div');const list=(lv==1?U_SP:lv==2?U_BP:U_LP)[id]||[];const E=list.filter(u=>u.entry);
 const bp=countBy(list,'bp'),sp=countBy(list,'sp'),lp=countBy(E,'lp');const cnt=c=>c.filter(x=>x[0]).length;
 if(lv==1){
  b.append(tiles([[1,'같은 코드 모양',fmt(list.length||p.members),' 메서드'],has('bp')&&[2,'하는 일로 나누면',cnt(bp),' 갈래'],has('lp')&&E.length&&[3,'진입점 '+fmt(E.length)+'개의 연결',cnt(lp),' 가지']]));
  b.append(stageBlock(1,'무엇이 같고 무엇만 다른가','대표 메서드 하나의 실제 코드입니다. 이 묶음의 메서드는 노란 칸의 값만 다르고 나머지 코드는 같습니다. 흐린 줄은 일부 메서드에만 있는 줄입니다.',
   h('div',{cls:'small muted'},'대표: ',h('span',{cls:'mono'},p.rep_unit||''),' · 업무영역 '+fmt(p.areas)+'개'),codeView(p.code||''),
   ((D.sp_holes||{})[id]||[]).length?[h('div',{cls:'sub2'},'노란 칸에 들어간 값'),holesTable(D.sp_holes[id])]:'',
   h('p',{cls:'small'},h('a',{href:'pattern/catalog.html#'+id,target:'_blank'},'메서드별로 어느 줄이 다른지: catalog.html ↗'))));
  if(has('bp'))b.append(stageBlock(2,'같은 모양인데 하는 일이 같은가','이 묶음의 메서드를 부르는 메서드 순서로 다시 나눴습니다. 1갈래면 하는 일도 같고, 여러 갈래면 갈래마다 다른 호출이 전환 규칙의 분기점 후보입니다.',
   tree(1,NAME[1][id]+' · 메서드 '+fmt(list.length)+'개',2,list.length,branches(bp,bpBody,'2단계 묶음 없음'))));
  if(has('lp')&&E.length)b.append(stageBlock(3,'진입점이면 어디까지 이어지나','이 묶음 메서드 중 진입점 '+fmt(E.length)+'개가 어떤 클래스·XML로 이어지는지 모양별로 나눴습니다.',
   tree(1,NAME[1][id]+' 중 진입점 '+fmt(E.length)+'개',3,E.length,branches(lp,lpBody,'3단계 묶음 없음'),'진입점')))}
 if(lv==2){
  b.append(tiles([[2,'같은 호출 순서',fmt(list.length||p.members),' 메서드'],[1,'1단계에서 온 곳',cnt(sp),' 묶음'],has('lp')&&E.length&&[3,'진입점 '+fmt(E.length)+'개의 연결',cnt(lp),' 가지']]));
  b.append(stageBlock(2,'이 메서드들이 부르는 순서','위에서 아래로 부르는 순서입니다. 왼쪽 칸은 호출 대상이 어디 것인지(프레임워크, 자바 기본, 소스 밖, 업무 코드 등)입니다. 회색 글자는 일부 메서드에만 있는 호출입니다.',callList(events(p))));
  b.append(stageBlock(1,'1단계에서는 어떤 코드 모양이었나','같은 일을 하는 메서드가 1단계에서 여러 구조 묶음에 나뉘어 있었다면, 코드 모양만 다르고 하는 일이 같은 것입니다(합칠 후보).',
   tree(2,NAME[2][id]+' · 메서드 '+fmt(list.length)+'개',1,list.length,branches(sp,(base,x)=>spBody(x),'1단계 묶음 없음'))));
  if(has('lp')&&E.length)b.append(stageBlock(3,'진입점이면 어디까지 이어지나','',tree(2,NAME[2][id]+' 중 진입점 '+fmt(E.length)+'개',3,E.length,branches(lp,lpBody,'3단계 묶음 없음'),'진입점')))}
 if(lv==3){
  b.append(tiles([[3,'같은 연결 모양',fmt(list.length||p.members),' 진입점'],[1,'진입 메서드의 코드 모양',cnt(sp),' 묶음'],has('bp')&&[2,'진입 메서드의 호출 순서',cnt(bp),' 묶음']]));
  b.append(stageBlock(3,'연결 모양','진입 클래스(1번째)부터 부르는 순서대로 닿는 클래스·XML입니다. 클래스는 이름 끝 단어(Dao, Service 등)나 상속한 상위 클래스로 부릅니다.'+(p.detail_shapes>1?' 클래스 역할 이름까지 구분하면 '+p.detail_shapes+'가지로 더 나뉩니다.':''),shapeSteps(p.shape)));
  if(sp.length)b.append(stageBlock(1,'진입 메서드의 코드 모양','',tree(3,NAME[3][id]+' · 진입점 '+fmt(list.length)+'개',1,list.length,branches(sp.slice(0,10),(base,x)=>spBody(x),'1단계 묶음 없음'),'진입점')));
  if(has('bp')&&bp.length)b.append(stageBlock(2,'진입 메서드의 호출 순서','',tree(3,NAME[3][id]+' · 진입점 '+fmt(list.length)+'개',2,list.length,branches(bp.slice(0,10),bpBody,'2단계 묶음 없음'),'진입점')))}
 if(list.length)b.append(h('section',{cls:'sblk'},h('div',{cls:'sbh'},h('span',{cls:'sbt'},'메서드 목록 ('+fmt(list.length)+'개)')),methodList(list)));
 openDrawer(NAME[lv][id],id,b)}

function openUnit(u){const b=h('div');const kv=h('div',{cls:'kv'});
 const add=(k,v)=>kv.append(h('div',null,k),h('div',null,v==null||v===''?h('span',{cls:'dim'},'-'):v));
 add('클래스',u.type);add('업무영역',u.area);add('줄 수',fmt(u.loc));add('1단계 구조',nm(1,u.sp));add('2단계 행위',nm(2,u.bp));
 add('3단계 연계',u.entry?nm(3,u.lp):'진입점 아님');if(u.entry){add('작업 묶음',u.wu!=null?'#'+u.wu:null);add('거치는 클래스',u.n_classes);add('닿는 XML',u.n_xml)}
 b.append(kv);
 if(u.entry&&u.wu!=null){const w=U.filter(x=>x.wu===u.wu&&x!==u);if(w.length)b.append(h('h3',null,'같은 작업 묶음의 진입점 ('+w.length+')'),h('p',{cls:'small muted',style:'margin:0'},'같은 클래스·XML을 함께 쓰는 진입점입니다. 바꿀 때 같이 볼 후보입니다.'),methodList(w))}
 const same=U.filter(x=>x.type===u.type&&x!==u);if(same.length)b.append(h('h3',null,'같은 클래스의 다른 메서드'),methodList(same));
 openDrawer(u.unit,u.type,b)}

// ---------- 화면 ----------
const VIEWS={
home(){const v=[h('h1',null,'처음 보는 분께'),h('p',{cls:'lead'},'소스 전환 전에, 지금 코드에서 되풀이되는 모양을 찾아 한 번에 처리할 수 있는 묶음 후보를 보여 줍니다. 같은 메서드를 세 가지 기준으로 묶어 봅니다.')];
 const n=K.units||0;const st=h('div',{cls:'stages'});
 const stg=(q,num,unit,d,use,view,ok)=>h('div',{cls:'stg s'+({sp:1,bp:2,lp:3}[view])},h('div',{cls:'q'},q),h('div',null,h('span',{cls:'n'},ok?fmt(num):'-'),h('span',{cls:'dim'},' '+unit)),h('div',{cls:'d'},d),h('div',{cls:'d'},h('b',null,'쓰임 '),use),ok?h('button',{cls:'go',on:{click:()=>go(view)}},'보러 가기'):h('span',{cls:'d'},'아직 실행 안 함'));
 st.append(stg('1단계 · 코드 모양이 같은 메서드',K.sp_patterns,'개 구조 묶음','변수 이름·값만 다르고 문장 구조가 같은 메서드를 묶습니다.','전환 규칙(템플릿) 하나로 처리할 후보','sp',has('sp')),
  stg('2단계 · 하는 일(호출 순서)이 같은 메서드',K.bp_patterns,'개 행위 묶음','부르는 메서드의 순서가 같으면 묶습니다. 코드 모양이 달라도 묶이고, 같아도 갈릴 수 있습니다.','1단계 묶음을 나눌지·합칠지 판단','bp',has('bp')),
  stg('3단계 · 진입점에서 XML까지 연결이 같은 거래',K.lp_patterns,'개 연계 묶음','진입 메서드가 부르는 클래스·XML을 따라가 연결 모양이 같으면 묶습니다.','함께 옮겨야 할 범위, 여러 곳이 같이 쓰는 곳 확인','lp',has('lp')));
 v.push(st);
 if(has('ast'))v.push(h('div',{cls:'stg s4',style:'margin:-6px 0 16px'},h('div',{cls:'q'},'추가 분석 · SQL·라이브러리·복잡도·안 쓰는 코드·외부 연동·약어'),
  h('div',{cls:'d'},'SQL ',h('b',null,fmt(K.as_sql)),'개 · 테이블 ',h('b',null,fmt(K.as_tables)),'개 · 외부 패키지 ',h('b',null,fmt(K.as_libuse)),'개 · 닿지 않는 메서드 후보 ',h('b',null,fmt(K.as_unreached)),'개 · 외부 연동 ',h('b',null,fmt(K.as_ext)),'곳'),
  h('div',{cls:'d'},h('b',null,'쓰임 '),'테이블 영향 범위, DB 바꿀 때 고칠 SQL, 라이브러리 교체 범위, 어려운 메서드, 전환 제외 후보, 외부 연결 목록, 용어 사전 초안'),
  h('button',{cls:'go',on:{click:()=>go('ast')}},'보러 가기')));
 if(n){const both=U.filter(u=>u.sp&&u.bp).length,spo=U.filter(u=>u.sp&&!u.bp).length,bpo=U.filter(u=>!u.sp&&u.bp).length,none=n-both-spo-bpo;
  const seg=[['1·2단계 모두 묶임',both,'var(--acc)'],['1단계에서만',spo,'color-mix(in srgb,var(--acc) 50%,transparent)'],['2단계에서만',bpo,'var(--warn)'],['어디에도 안 묶임',none,'var(--line)']];
  v.push(card('메서드 '+fmt(n)+'개 중 얼마나 묶였나',h('p',{cls:'say'},'1단계나 2단계 묶음에 든 메서드는 ',h('b',null,fmt(both+spo+bpo)+'개 ('+pct(both+spo+bpo,n)+')'),'입니다. 2단계에서만 묶인 ',h('b',null,fmt(bpo)+'개'),'는 코드 모양은 달라도 하는 일이 같은 메서드입니다.'),
   h('div',{cls:'bar'},seg.map(([l,c,col])=>h('span',{style:`width:${100*c/n}%;background:${col}`,title:l+' '+c}))),h('div',{cls:'legend'},seg.map(([l,c,col])=>h('span',null,h('i',{style:'background:'+col}),l+' '+fmt(c))))))}
 v.push(card('읽는 순서',h('ol',{style:'margin:0;padding-left:20px'},
  h('li',null,h('b',null,'1단계'),'에서 큰 묶음부터 누릅니다. 대표 코드와 노란 칸(메서드마다 다른 값)을 봅니다.'),
  h('li',null,'같은 창 아래 ',h('b',null,'"호출 순서로 다시 보면"'),'에서 몇 갈래로 나뉘는지, 갈래마다 무엇이 다른지 봅니다. 하는 일이 다르면 묶음을 나눌 후보입니다.'),
  h('li',null,h('b',null,'2단계'),'에서 "1단계 구조"에 "외 n개"가 붙은 행위를 봅니다. 코드 모양은 달라도 하는 일이 같아 합칠 후보입니다.'),
  h('li',null,h('b',null,'3단계'),'에서 연결 모양과 작업 묶음을 봅니다. 함께 옮겨야 하는 범위를 정할 때 씁니다.'),
  h('li',null,'특정 메서드는 위쪽 검색창에 이름을 넣으면 세 단계 결과를 한 번에 봅니다.')),
  h('p',{cls:'small muted'},'숫자는 도구가 규칙으로 계산한 것입니다. 업무상 같은 처리인지는 사람이 확인해야 합니다.')));
 v.push(card('용어',h('div',{cls:'kv'},
  h('div',null,'메서드'),h('div',null,'비교 단위. 짧은 메서드(getter 등)는 빼고, 아주 긴 메서드는 덩어리로 나눠 셉니다.'),
  h('div',null,'진입점'),h('div',null,'밖에서 불리는 메서드(애너테이션·XML 등록·상속 근거). 3단계는 진입점마다 연결을 따라갑니다.'),
  h('div',null,'작업 묶음'),h('div',null,'같은 XML·클래스를 함께 쓰는 진입점끼리 이은 묶음. 함께 바꿔야 할 가능성이 있습니다.'),
  h('div',null,'업무영역'),h('div',null,'패키지 경로로 나눈 영역. 여러 영역에 걸친 묶음일수록 공통 처리일 가능성이 큽니다.'))));
 const M=D.metrics||[];const m=D.meta||{};
 v.push(card('측정값·실행 정보',h('details',null,h('summary',null,'측정값 전체 보기 ('+M.length+'개)'),
   table([{k:'stage',t:'단계'},{k:'id',t:'ID',mono:1},{k:'name',t:'항목',w:1},{k:'value',t:'값',w:1},{k:'target',t:'기준'},{k:'verdict',t:'판정',f:r=>h('span',{cls:'badge b-'+r.verdict},r.verdict)}],M,{limit:100})),
  h('div',{cls:'kv'},...[['분석 대상',m.root],['보고서 도구',D.tool],['단계별 버전',[['기본',m.fnd_version],['1',m.sp_version],['2',m.bp_version],['3',m.lp_version],['추가',m.ast_version]].filter(x=>x[1]).map(x=>x[0]+' '+x[1]).join(' · ')]].filter(x=>x[1]).flatMap(([k,x])=>[h('div',null,k),h('div',{cls:'mono'},x)])),
  h('p',{cls:'small muted'},'원본 표: ',h('a',{href:'report.md'},'report.md'),' · ',h('a',{href:'pattern/report.md'},'pattern/report.md'),' · ',h('a',{href:'behavior/report.md'},'behavior/report.md'),' · ',h('a',{href:'link/report.md'},'link/report.md'),' · ',h('a',{href:'asset/report.md'},'asset/report.md'),' · 각 폴더 csv/')));
 return v},

sp(){const v=[h('h1',{cls:'s1'},stTag(1),'업무 폴더와 코드 모양'),
  how('읽는 법',['위에서 아래로: 업무 폴더 → 폴더 틀(구성이 같은 업무 폴더 묶음) → 클래스 모양 → 메서드 세부 틀.','폴더 틀 줄을 누르면 든 폴더와 공통 세부 틀이, 업무 폴더 줄을 누르면 그 폴더의 클래스가 열립니다.','메서드 세부 틀 중 틀이 짧은 것(감싸기·단순 위임)은 "얇은 틀"로 따로 접어 두었습니다.'])];
 const pidList=t=>h('span',null,...String(t||'').split(/,\s*/).filter(Boolean).map((x,i)=>{const m=x.match(/^(SP-[^()]+)(\(.*\))?$/);return h('span',null,i?', ':'',m?nm(1,m[1]):x,m&&m[2]?h('span',{cls:'dim small'},m[2]):'')}));
 const FC=D.sp_folder_classes||[];
 const openFolder=f=>{const L=FC.filter(c=>c.folder===f.folder);openDrawer(f.folder,'업무 폴더 · 클래스 '+L.length+'개',h('div',null,
   h('div',{cls:'kv'},...[['폴더 틀',f.folder_pattern||'없음'],['하위 폴더',f.sub_dirs||'-'],['역할',f.roles||'-'],['정의 파일',f.exts||'-'],['역할 간 호출',f.edges||'-'],['주요 세부 틀',f.main_patterns?pidList(f.main_patterns):'-']].flatMap(([k,x])=>[h('div',null,k),h('div',null,x)])),
   h('h3',null,'클래스'),table([{k:'type_fqn',t:'클래스',mono:1,w:1,f:r=>r.type_fqn.split('.').pop()},{k:'role',t:'역할'},{k:'shape_id',t:'클래스 모양',mono:1},{k:'units',t:'비교 메서드',num:1},{k:'units_in_pattern',t:'세부 틀에 듦',num:1},{k:'thin_units',t:'그중 얇은 틀',num:1},{k:'patterns',t:'세부 틀',w:1,f:r=>r.patterns?pidList(r.patterns):h('span',{cls:'dim'},'-')}],L,{limit:100,search:L.length>15})))};
 const openFP=p=>{const names=String(p.member_list||'').split('\n').filter(Boolean);const F=(D.sp_folders||[]).filter(f=>names.includes(f.folder));openDrawer(p.folder_pattern,'폴더 틀 · 업무 폴더 '+p.folders+'개',h('div',null,
   h('div',{cls:'kv'},h('div',null,'공통'),h('div',null,p.common||'-'),h('div',null,'일부'),h('div',null,p.partial||'-'),h('div',null,'공통 세부 틀'),h('div',null,p.common_patterns?pidList(p.common_patterns):'-')),
   h('h3',null,'든 업무 폴더'),table([{k:'folder',t:'업무 폴더',mono:1,w:1},{k:'similarity',t:'구성 겹침',num:1},{k:'classes',t:'클래스',num:1},{k:'sub_dirs',t:'하위 폴더',mono:1},{k:'roles',t:'역할'}],F,{sort:'classes',limit:100,onRow:openFolder})))};
 if((D.sp_folders||[]).length){const fp=D.sp_folder_patterns||[];
  v.push(card('업무 폴더 '+fmt(D.sp_folders.length)+'개 · 폴더 틀 '+fp.length+'개',
   h('p',{cls:'small muted',style:'margin-top:-4px'},'업무 폴더 = 여러 곳에 되풀이되는 하위 폴더(biz·service·mapper 같은 역할 폴더)를 건너뛰고 올라가 만나는 폴더. 폴더 틀 = 하위 폴더·정의 파일 배치가 비슷한 업무 폴더 묶음입니다. 하위 폴더가 없는 업무 폴더는 안에 든 메서드 세부 틀 구성으로 묶습니다(묶은 기준: 세부 틀 구성).'),
   fp.length?table([{k:'folder_pattern',t:'폴더 틀',mono:1},{k:'basis',t:'묶은 기준'},{k:'folders',t:'폴더',num:1},{k:'classes',t:'클래스',num:1},{k:'common',t:'공통 구성',w:1},{k:'common_patterns',t:'공통 세부 틀',w:1,f:r=>r.common_patterns?pidList(r.common_patterns):h('span',{cls:'dim'},'-')}],fp,{sort:'folders',search:false,onRow:openFP}):h('p',{cls:'small muted'},'배치가 비슷한 업무 폴더가 2개 이상인 틀이 없습니다.'),
   h('h3',null,'업무 폴더'),table([{k:'folder',t:'업무 폴더',mono:1,w:1},{k:'folder_pattern',t:'폴더 틀',mono:1},{k:'classes',t:'클래스',num:1},{k:'units',t:'비교 메서드',num:1},{k:'units_in_pattern',t:'세부 틀에 듦',num:1},{k:'sub_dirs',t:'하위 폴더',mono:1},{k:'exts',t:'정의 파일',mono:1},{k:'main_patterns',t:'주요 세부 틀',w:1,f:r=>r.main_patterns?pidList(r.main_patterns):h('span',{cls:'dim'},'-')}],D.sp_folders,{sort:'classes',limit:50,onRow:openFolder})))}
 if((D.sp_shapes||[]).length)v.push(card('클래스 모양 '+D.sp_shapes.length+'개',h('p',{cls:'small muted',style:'margin-top:-4px'},'가진 메서드 세부 틀의 조합이 같은 클래스 묶음입니다(- = 세부 틀에 안 든 메서드).'),
   table([{k:'shape_id',t:'모양',mono:1},{k:'classes',t:'클래스',num:1},{k:'n_methods',t:'메서드',num:1},{k:'patterns',t:'구성',w:1,f:r=>h('span',null,...String(r.patterns||'').split(' + ').map((x,i)=>h('span',null,i?' + ':'',x.startsWith('SP-')?nm(1,x):x)))},{k:'example',t:'예',mono:1,w:1,f:r=>String(r.example||'').split('.').pop()}],D.sp_shapes,{sort:'classes',limit:30,search:false})));
 const all=(D.sp_patterns||[]).map(p=>{const L=U_SP[p.pattern_id]||[];return Object.assign({},p,{_bp:countBy(L,'bp').filter(x=>x[0]).length,_lp:countBy(L.filter(u=>u.entry),'lp').filter(x=>x[0]).length})});
 const rows=all.filter(p=>!p.thin),thin=all.filter(p=>p.thin);
 const cols=[{k:'pattern_id',t:'묶음',f:r=>nm(1,r.pattern_id),sort:r=>r.members},{k:'members',t:'메서드 수',num:1},{k:'areas',t:'업무영역',num:1},{k:'rep_unit',t:'대표 메서드',mono:1,w:1},{k:'loc',t:'코드 줄 합',num:1}];
 if(has('bp'))cols.push({k:'_bp',t:'호출 갈래',num:1,tip:'2단계에서 몇 가지 행위로 나뉘었나',f:r=>r._bp>1?h('b',null,r._bp+'가지'):r._bp+'가지'});
 if(has('lp'))cols.push({k:'_lp',t:'연결 모양',num:1,tip:'진입점의 3단계 연결 모양 가짓수',f:r=>r._lp?r._lp+'가지':h('span',{cls:'dim'},'-')});
 const ptab=list=>table(cols,list,{sort:'members',onRow:r=>openPattern(1,r.pattern_id),text:r=>NAME[1][r.pattern_id]+' '+r.pattern_id+' '+r.rep_unit+' '+r.area_list});
 v.push(card('메서드 세부 틀 '+rows.length+'개'+(thin.length?' (+ 얇은 틀 '+thin.length+'개)':''),rows.length?ptab(rows):h('p',{cls:'small muted'},'얇은 틀 말고는 없습니다.'),
  thin.length?h('details',null,h('summary',null,'얇은 틀 '+thin.length+'개 — 틀이 짧은 감싸기·단순 위임 메서드'),ptab(thin)):''));
 if(D.sp_uncovered)v.push(card('어느 구조 묶음에도 안 든 클래스 ('+fmt(K.sp_uncovered)+')',h('p',{cls:'small muted',style:'margin-top:-4px'},'비슷한 모양이 없어 따로 봐야 하는 클래스입니다. 긴 순서.'),
  table([{k:'class_fqn',t:'클래스',mono:1,w:1},{k:'methods',t:'메서드',num:1},{k:'lines',t:'줄',num:1},{k:'reason',t:'안 묶인 이유',w:1},{k:'similar_count',t:'비슷한 클래스',num:1}],D.sp_uncovered,{sort:'lines',limit:50})));
 return v},

bp(){const v=[h('h1',{cls:'s2'},stTag(2),'하는 일(호출 순서)이 같은 메서드'),
  how('읽는 법',['한 줄 = 한 묶음. 부르는 메서드의 순서가 같은 메서드끼리 묶었습니다(변수·값·코드 모양은 보지 않음).','"특징 호출"은 다른 묶음에는 잘 안 나오는 호출입니다. 묶음끼리 무엇이 다른지 빠르게 볼 수 있습니다.','"1단계 구조"는 이 메서드들이 1단계에서 주로 든 묶음입니다. "외 n개"가 붙으면 코드 모양이 다른 메서드도 하는 일이 같아 함께 묶인 것입니다. "1단계에 없던"은 1단계에서 안 묶였다가 여기서 묶인 메서드 수입니다.'])];
 const rows=(D.bp_patterns||[]).map(p=>{const L=U_BP[p.pattern_id]||[];const c=countBy(L,'sp').filter(x=>x[0]);return Object.assign({},p,{_sp:c.length,_top:c.length?c[0][0]:null,_f:feature(p),_no:L.filter(u=>!u.sp).length})});
 v.push(card('행위 묶음 '+rows.length+'개',table([{k:'pattern_id',t:'묶음',f:r=>nm(2,r.pattern_id),sort:r=>r.members},{k:'members',t:'메서드 수',num:1},{k:'_f',t:'특징 호출',mono:1,w:1},{k:'idiom_len',t:'호출 수',num:1},
  {k:'_sp',t:'1단계 구조',sort:r=>r._sp,tip:'이 행위 메서드들이 1단계에서 든 구조 묶음',f:r=>r._top?h('span',null,nm(1,r._top),r._sp>1?h('span',{cls:'dim small'},' 외 '+(r._sp-1)+'개'):''):h('span',{cls:'dim'},'없음')},{k:'_no',t:'1단계에 없던',num:1}],rows,{sort:'members',onRow:r=>openPattern(2,r.pattern_id),text:r=>NAME[2][r.pattern_id]+' '+r.pattern_id+' '+r.idiom})));
 if(D.bp_cross){const sp=D.bp_cross.filter(r=>r.split_candidate);if(sp.length)v.push(card('나눌 후보: 모양은 같은데 하는 일이 여러 갈래인 1단계 묶음 ('+sp.length+')',
  table([{k:'sp_pattern',t:'1단계 묶음',f:r=>nm(1,r.sp_pattern),sort:r=>r.members},{k:'members',t:'메서드 수',num:1},{k:'idioms',t:'갈래 수',num:1},{k:'top_share',t:'가장 큰 갈래 비율',num:1,f:r=>pct(r.top_share,1)}],sp,{sort:'members',search:false,onRow:r=>openPattern(1,r.sp_pattern)})))}
 if(D.bp_merge&&D.bp_merge.length)v.push(card('합칠 후보: 모양은 다른데 하는 일이 같은 1단계 묶음들',h('ul',{style:'margin:0;padding-left:18px'},D.bp_merge.map(r=>h('li',null,nm(2,r.bp_pattern),' 안에 1단계 묶음 '+r.sp_count+'개: ',String(r.sp_patterns||'').split(/;\s*/).map(x=>{const id=x.split(' ')[0];return h('span',null,nm(1,id),' ')}))))));
 if(D.bp_blocks&&D.bp_blocks.length)v.push(card('여러 메서드에 되풀이되는 호출 덩어리',h('p',{cls:'small muted',style:'margin-top:-4px'},'호출 순서 안에 [K1]처럼 나오는 덩어리입니다. 공통 함수로 뺄 후보입니다.'),
  table([{k:'block_id',t:'이름',mono:1},{k:'events',t:'호출',w:1,f:r=>r.events.split(' → ').map(e=>ev(e).t).join(' → ')},{k:'units',t:'메서드 수',num:1},{k:'unit_share',t:'비율',num:1,f:r=>pct(r.unit_share,1)}],D.bp_blocks,{search:false})));
 return v},

lp(){const v=[h('h1',{cls:'s3'},stTag(3),'진입점에서 XML까지 연결이 같은 거래'),
  how('읽는 법',['한 줄 = 한 묶음. 진입 메서드에서 부르는 클래스·XML을 따라가, 연결 모양이 같은 진입점끼리 묶었습니다.','"연결 모양"은 진입 클래스부터 닿는 곳을 순서대로 적은 것입니다. 클래스는 이름 끝 단어(Dao, Service 등)나 상속한 상위 클래스로 부릅니다.','아래 "작업 묶음"은 같은 XML·클래스를 함께 쓰는 진입점 묶음, "같이 쓰는 곳"은 여러 진입점이 닿는 클래스·XML입니다.'])];
 v.push(h('p',{cls:'say'},'진입점 ',h('b',null,fmt(K.lp_chains)),'개 · 연계 묶음 ',h('b',null,fmt(K.lp_patterns)),'개 · 작업 묶음 ',h('b',null,fmt(K.lp_work_units)),'개(그중 진입점 1개짜리 '+fmt(K.lp_work_single)+'개)'));
 const rows=D.lp_patterns||[];
 v.push(card('연계 묶음 '+rows.length+'개',table([{k:'pattern_id',t:'묶음',f:r=>nm(3,r.pattern_id),sort:r=>r.members},{k:'members',t:'진입점 수',num:1},{k:'areas',t:'업무영역',num:1},{k:'shape',t:'연결 모양',w:1,f:r=>shapeLine(r.shape)}],rows,{sort:'members',onRow:r=>openPattern(3,r.pattern_id),text:r=>NAME[3][r.pattern_id]+' '+r.pattern_id+' '+shapeLine(r.shape)})));
 if(D.lp_work_units)v.push(card('작업 묶음 (진입점이 많은 순)',h('p',{cls:'small muted',style:'margin-top:-4px'},'같은 XML·클래스를 함께 써서 이어진 진입점들입니다. 함께 바꿔야 할 범위 후보입니다.'),
  table([{k:'work_unit',t:'묶음',num:1,f:r=>'#'+r.work_unit},{k:'chains',t:'진입점',num:1},{k:'classes',t:'클래스',num:1},{k:'xml_files',t:'XML',num:1},{k:'area_list',t:'업무영역',w:1},{k:'joined_by',t:'이어 준 XML·클래스',w:1,mono:1}],D.lp_work_units,{sort:'chains',limit:30,
   onRow:r=>{const L=U.filter(u=>u.wu===r.work_unit);openDrawer('작업 묶음 #'+r.work_unit,'',h('div',null,h('p',{cls:'say'},'진입점 '+r.chains+'개가 XML·클래스를 함께 써서 이어졌습니다.'),h('h3',null,'이어 준 XML·클래스'),h('p',{cls:'mono small'},r.joined_by||'-'),h('h3',null,'진입점'),methodList(L)))}})));
 if(D.lp_impact)v.push(card('여러 진입점이 같이 쓰는 클래스·XML',h('p',{cls:'small muted',style:'margin-top:-4px'},'바꾸면 영향이 여러 진입점에 미칠 수 있는 곳입니다.'),
  table([{k:'node',t:'이름',mono:1,w:1},{k:'node_kind',t:'종류'},{k:'chains',t:'진입점',num:1},{k:'areas',t:'업무영역',num:1},{k:'work_units',t:'작업 묶음',num:1}],D.lp_impact,{sort:'chains',limit:30})));
 if(D.lp_items)v.push(card('자주 쓰는 데이터 항목',h('p',{cls:'small muted',style:'margin-top:-4px'},'거래가 키 이름으로 꺼내고 넣는 항목(예: put("REC", …))입니다.'),
  table([{k:'item',t:'항목',mono:1},{k:'chains',t:'진입점',num:1},{k:'areas',t:'업무영역',num:1}],D.lp_items,{sort:'chains',limit:30})));
 return v},

cy(){const v=[h('h1',{cls:'s4'},h('span',{cls:'stt s4'},'업무 사이클'),'진입점 하나의 한 바퀴를 업무 폴더 단위로'),
  how('읽는 법',['진입점 하나 = 업무 한 건(다른 메서드가 부르지 않고, 다른 메서드나 자원 파일로 이어지는 업무 메서드).','한 바퀴 = 진입 메서드 → 부르는 클래스·메서드(각 메서드의 1단계 세부 틀) → 자원 파일(XML) → SQL 종류.','사이클 틀 = 한 바퀴의 구성이 같은(또는 거의 같은) 진입점 묶음. 자원 종류·SQL 종류가 같은 것끼리만 묶습니다.','폴더 틀 = 든 사이클 틀 구성이 같은 업무 폴더 묶음. 각 줄을 누르면 안쪽이 열립니다.'])];
 const C=D.cy_cycles||[],S=D.cy_steps||{},CP=D.cy_patterns||[],CF=D.cy_folder_patterns||[],FO=D.cy_folders||[];
 const CYN={};CP.forEach((p,i)=>CYN[p.cycle_pattern]='사이클 '+(i+1));const CFN={};CF.forEach((p,i)=>CFN[p.folder_pattern]='폴더 틀 '+(i+1));
 const cyn=id=>id&&CYN[id]?h('span',{cls:'nm',title:id,on:{click:e=>{e.stopPropagation();openCP(CP.find(p=>p.cycle_pattern===id))}}},CYN[id]):h('span',{cls:'dim'},'없음');
 const cyList=t=>h('span',null,...String(t||'').split(/,\s*/).filter(Boolean).map((x,i)=>{const m=x.match(/^(CY-[^()]+)(\(.*\))?$/);return h('span',null,i?', ':'',m?cyn(m[1]):x,m&&m[2]?h('span',{cls:'dim small'},m[2]):'')}));
 const KC={'진입':'s1','호출':'s2','자원':'s3','SQL':'s4'};
 const flowView=t=>h('div',{cls:'ccs'},String(t||'').split(' → ').flatMap((x,i)=>{const k=x.split(' ')[0];return [i?h('span',{cls:'arw'},'→'):'',h('span',{cls:'cc'},h('b',{style:'margin-right:6px'},k),x.slice(k.length+1).split('·').join(' · '))]}));
 const shortN=(k,n)=>k==='진입'||k==='호출'?String(n).split('#').slice(1).map((x,i)=>i?x:x.split('.').pop()).join('.'):k==='자원'?String(n).split('/').pop():String(n).split('/').pop();
 function stepTree(c){const L=S[String(c.i)]||[];if(!L.length)return h('p',{cls:'small muted'},'단계 기록 없음(보고서 상한 초과)');
  return h('div',{cls:'steps'},L.map(([d,k,n,lb,sp,fo,det])=>h('div',{cls:'row',style:'padding-left:'+(Math.min(d,8)*18)+'px'},
   h('span',{cls:'stt '+(KC[k]||'')},k),h('span',{cls:'mono',title:n},shortN(k,n)),h('span',{cls:'dim small'},lb||''),sp?nm(1,sp):'',
   fo&&fo!==c.folder?h('span',{cls:'small'},'다른 폴더: '+fo.split('/').slice(-2).join('/')):'',det?h('span',{cls:'small muted'},det):'')))}
 function openCycle(c){openDrawer(c.entry_method,c.folder,h('div',null,
   h('div',{cls:'kv'},...[['사이클 틀',cyn(c.cycle_pattern)],['진입 메서드 세부 틀',c.entry_sp?nm(1,c.entry_sp):'없음'],['메서드 / 클래스',c.n_methods+' / '+c.n_classes],['자원 파일 / SQL',c.n_res+' / '+c.n_sql],['SQL 종류',c.sql_kinds||'-'],['테이블',c.tables||'-'],['다른 업무 폴더 호출',c.other_folders||'-']].flatMap(([k,x])=>[h('div',null,k),h('div',null,x)])),
   h('h3',null,'한 바퀴'),flowView(c.flow),h('h3',null,'단계(들여쓰기 = 깊이)'),stepTree(c)))}
 const cycTable=L=>table([{k:'entry_method',t:'진입 메서드',mono:1,w:1},{k:'folder',t:'업무 폴더',mono:1,w:1,f:r=>r.folder.split('/').slice(-3).join('/')},{k:'cycle_pattern',t:'사이클 틀',f:r=>cyn(r.cycle_pattern)},{k:'n_methods',t:'메서드',num:1},{k:'n_res',t:'자원',num:1},{k:'sql_kinds',t:'SQL',w:1}],L,{limit:50,onRow:openCycle,text:r=>r.entry_method+' '+r.folder+' '+(r.tables||'')});
 function openCP(p){if(!p)return;const L=C.filter(c=>c.cycle_pattern===p.cycle_pattern);const rep=C.find(c=>c.entry_method&&L.includes(c))||L[0];
  openDrawer(CYN[p.cycle_pattern],p.cycle_pattern+' · 진입점 '+p.entries+'개 · 업무 폴더 '+p.folders+'개',h('div',null,
   h('h3',null,'한 바퀴(대표)'),flowView(p.flow),h('div',{cls:'kv'},h('div',null,'모두 같음'),h('div',null,p.common||'-'),h('div',null,'일부만'),h('div',null,String(p.partial||'-').replace(/(^|, )([ECRQ]):/g,(m,a,k)=>a+({E:'진입 ',C:'호출 ',R:'자원 ',Q:'SQL '}[k])).replace(/·-/g,'')),h('div',null,'SQL'),h('div',null,p.sql_kinds||'-'),h('div',null,'업무 폴더'),h('div',{cls:'small mono'},String(p.folder_list||'-').split(/,\s*/).map(x=>x.split('/').slice(-3).join('/')).join(', '))),
   rep?[h('h3',null,'대표 진입점의 단계: '+rep.entry_method),stepTree(rep)]:'',h('h3',null,'진입점'),cycTable(L)))}
 function openFolderC(f){const L=C.filter(c=>c.folder===f.folder);openDrawer(f.folder,'업무 폴더 · 진입점 '+L.length+'개',h('div',null,
   h('div',{cls:'kv'},...[['폴더 틀',f.folder_pattern?CFN[f.folder_pattern]||f.folder_pattern:'없음'],['사이클 틀 구성',f.cycle_patterns?cyList(f.cycle_patterns):'-'],['클래스 / 사이클이 거치는 클래스',(f.classes||0)+' / '+(f.classes_in_cycle||0)],['SQL',f.sql_kinds||'-'],['다른 업무 폴더 호출',f.outside_folders||'-']].flatMap(([k,x])=>[h('div',null,k),h('div',null,x)])),
   h('h3',null,'진입점(누르면 한 바퀴)'),cycTable(L)))}
 function openCF(p){const names=String(p.member_list||'').split('\n').filter(Boolean);const F=FO.filter(f=>names.includes(f.folder));
  openDrawer(CFN[p.folder_pattern],p.folder_pattern+' · 업무 폴더 '+p.folders+'개',h('div',null,
   h('div',{cls:'kv'},h('div',null,'공통 사이클 틀'),h('div',null,cyList(p.common)||'-'),h('div',null,'일부'),h('div',null,p.partial?cyList(p.partial):'-')),
   h('h3',null,'든 업무 폴더'),table([{k:'folder',t:'업무 폴더',mono:1,w:1},{k:'similarity',t:'구성 겹침',num:1},{k:'entries',t:'진입점',num:1},{k:'cycle_patterns',t:'사이클 틀 구성',w:1,f:r=>cyList(r.cycle_patterns)}],F,{sort:'entries',search:false,onRow:openFolderC})))}
 v.push(card('폴더 틀(사이클 기준) '+CF.length+'개',CF.length?table([{k:'folder_pattern',t:'폴더 틀',f:r=>h('b',null,CFN[r.folder_pattern])},{k:'folders',t:'폴더',num:1},{k:'same',t:'구성 완전 같음',num:1},{k:'entries',t:'진입점',num:1},{k:'common',t:'공통 사이클 틀',w:1,f:r=>cyList(r.common)},{k:'rep_folder',t:'예',mono:1,w:1,f:r=>String(r.rep_folder).split('/').slice(-3).join('/')}],CF,{sort:'folders',search:false,onRow:openCF}):h('p',{cls:'small muted'},'사이클 틀 구성이 같은 업무 폴더가 2개 이상인 것이 없습니다.')));
 v.push(card('사이클 틀 '+CP.length+'개',table([{k:'cycle_pattern',t:'사이클 틀',f:r=>h('b',null,CYN[r.cycle_pattern])},{k:'entries',t:'진입점',num:1},{k:'same',t:'구성 완전 같음',num:1},{k:'folders',t:'업무 폴더',num:1},{k:'flow',t:'한 바퀴(대표)',w:1},{k:'sql_kinds',t:'SQL',w:1}],CP,{sort:'entries',limit:50,onRow:openCP,text:r=>r.cycle_pattern+' '+r.flow})));
 v.push(card('업무 폴더 '+FO.length+'개',table([{k:'folder',t:'업무 폴더',mono:1,w:1},{k:'entries',t:'진입점',num:1},{k:'entries_in_pattern',t:'틀에 듦',num:1},{k:'folder_pattern',t:'폴더 틀',f:r=>r.folder_pattern?CFN[r.folder_pattern]:h('span',{cls:'dim'},'없음')},{k:'cycle_patterns',t:'사이클 틀 구성',w:1,f:r=>cyList(r.cycle_patterns)},{k:'sql_kinds',t:'SQL',w:1}],FO,{sort:'entries',limit:50,onRow:openFolderC})));
 v.push(card('진입점 '+fmt(C.length)+'개',cycTable(C)));
 return v},
ast(){const v=[h('h1',{cls:'s4'},h('span',{cls:'stt s4'},'추가 분석'),'SQL·라이브러리·복잡도·안 쓰는 코드·외부 연동·약어'),
  how('읽는 법',['소스를 다시 읽어 1·2·3단계와 다른 정보를 뽑았습니다. 모두 기계 규칙이고, "후보"·"추정"은 사람이 확인해야 합니다.','각 칸 위 "쓰임"은 소스 전환 때 어디에 쓰는지입니다. 줄을 누르면 자세히 열리는 표도 있습니다.','상한을 넘는 긴 표는 앞부분만 넣었습니다. 전체는 asset/csv/ 에 있습니다.'])];
 const g=K.as_cc_grade||{};const sh=(n,tot)=>tot>(n||0)?' (표에는 앞 '+fmt(n)+'개)':'';
 v.push(h('div',{cls:'tiles'},[['SQL 문장',K.as_sql,'개'],['테이블',K.as_tables,'개'],['외부 패키지',K.as_libuse,'개'],['복잡도 상',g['상']||0,'개'],['닿지 않는 메서드 후보',K.as_unreached,'개'],['외부 연동',K.as_ext,'곳'],['추정 낱말',K.as_terms,'개']].map(([l,x,u])=>h('div',{cls:'tile s4'},h('div',{cls:'tl'},'추가 분석'),h('div',{cls:'tv'},fmt(x||0),h('small',null,u)),h('div',{cls:'tl2'},l)))));
 const use=t=>h('p',{cls:'use s4'},h('b',null,'쓰임 '),t);
 // 1. 테이블
 const T=D.as_tables||[];const CR=D.as_crud||[];const SQ=D.as_sql||[];
 const openTable=r=>{const es=CR.filter(c=>c.table_name===r.table_name);const ss=SQ.filter(q=>(' '+(q.tables||'')+' ').includes(':'+r.table_name+' '));
  openDrawer(r.table_name,'테이블',h('div',null,h('p',{cls:'say'},'생성 '+r.c+' · 읽기 '+r.r+' · 수정 '+r.u+' · 삭제 '+r.d+' (SQL 문장 수). 이 테이블을 쓰는 메서드 '+fmt(r.units)+'개, 진입점 '+fmt(r.entries)+'개.'),r.written_as&&r.written_as!==r.table_name?h('p',{cls:'small muted'},'소스에 적힌 이름: '+r.written_as+' (앞의 소유자 이름을 떼고 한 테이블로 셈)'):null,
   h('h3',null,'이 테이블에 닿는 진입점'),table([{k:'entry_unit',t:'진입점',mono:1,w:1},{k:'area',t:'업무영역'},{k:'ops',t:'동작',f:x=>h('span',{cls:'ops'},x.ops)}],es,{limit:30}),
   h('h3',null,'이 테이블을 쓰는 SQL'),sqlTable(ss,10)))};
 v.push(card('1. 테이블별 생성·읽기·수정·삭제(CRUD)'+sh(T.length,K.as_tables),use('테이블을 바꾸면 영향받는 진입점·메서드 범위. 여러 업무영역이 쓰는 테이블은 전환 순서를 정할 때 함께 봐야 합니다.'),
  h('p',{cls:'small muted',style:'margin-top:-4px'},'SQL은 XML 글과 자바 문자열에서 찾았습니다(태그 이름은 보지 않음). 메서드와는 기본 단계의 값 연결, 메서드 안 위치, 상수 이름, 클래스와 이어진 XML 안 이름, SQL 바로 옆 요소의 이름표로 이었습니다. 테이블 이름 앞의 소유자 이름(SCH.)은 떼고 셉니다. 이어진 SQL '+fmt(K.as_sql_linked)+' / '+fmt(K.as_sql)+'개.'),
  table([{k:'table_name',t:'테이블',mono:1},{k:'statements',t:'SQL 수',num:1},{k:'c',t:'생성',num:1},{k:'r',t:'읽기',num:1},{k:'u',t:'수정',num:1},{k:'d',t:'삭제',num:1},{k:'units',t:'메서드',num:1},{k:'entries',t:'진입점',num:1},{k:'areas',t:'업무영역',num:1},{k:'area_list',t:'영역 목록',w:1,f:r=>{const a=String(r.area_list||'').split(', ').filter(Boolean);return a.slice(0,6).join(', ')+(a.length>6?' 외 '+(a.length-6)+'개':'')}}],T,{sort:'statements',limit:50,onRow:openTable})));
 // 2. SQL
 v.push(card('2. SQL 문장: DB 전용 문법·동적 SQL',use('DB를 바꾸면 고쳐야 할 SQL(DB 전용 문법), 전환 때 손으로 봐야 할 SQL(문자열 치환 ${}·코드에서 이어 붙인 SQL).'),
  h('p',{cls:'say'},'DB 전용 문법이 든 SQL ',h('b',null,fmt(K.as_sql_vendor)),'개 · 문자열 치환(${}) SQL ',h('b',null,fmt(K.as_sql_dyn)),'개'),
  (D.as_vendor||[]).length?table([{k:'feature',t:'문법'},{k:'family',t:'DB'},{k:'statements',t:'SQL 수',num:1},{k:'units',t:'메서드 수',num:1}],D.as_vendor,{search:false,sort:'statements'}):h('p',{cls:'dim'},'DB 전용 문법 없음'),
  h('h3',null,'호출하는 곳을 못 찾은 SQL'+sh((D.as_sql_orphan||[]).length,K.as_sql_orphan)),h('p',{cls:'small muted'},'소스 안에서 이 SQL을 부르는 곳을 못 찾았습니다. 안 쓰는 SQL이면 전환 범위에서 뺄 수 있습니다. 다른 시스템·배치·화면에서 부를 수도 있으니 확인 후보로만 보세요.'),(D.as_sql_orphan||[]).length?sqlTable(D.as_sql_orphan,10):h('p',{cls:'dim'},'없음'),
  h('h3',null,'SQL 목록'+sh(SQ.length,K.as_sql)),h('p',{cls:'small muted'},'동적·DB 전용 문법이 든 것부터. 줄을 누르면 SQL 글이 열립니다.'),sqlTable(SQ,30)));
 // 3. 라이브러리
 const LU=D.as_libuse||[];
 v.push(card('3. 라이브러리',use('바꾸거나 없애야 할 라이브러리와 그걸 쓰는 파일 수. "확인 안 됨"은 jar도 빌드 설정도 못 찾은 패키지입니다.'),
  table([{k:'package',t:'패키지',mono:1,w:1},{k:'matched_by',t:'어디서 확인'},{k:'library',t:'라이브러리',mono:1,w:1},{k:'files',t:'쓰는 파일',num:1},{k:'areas',t:'업무영역',num:1}],LU,{sort:'files',limit:30}),
  (D.as_jars||[]).length?h('details',null,h('summary',null,'jar 파일 '+fmt(K.as_jars)+'개'),table([{k:'file',t:'jar',mono:1,w:1},{k:'version',t:'버전'},{k:'title',t:'이름',w:1},{k:'classes',t:'클래스',num:1},{k:'files_using',t:'쓰는 파일',num:1}],D.as_jars,{limit:50})):'',
  (D.as_declared||[]).length?h('details',null,h('summary',null,'빌드 설정 의존성 '+fmt(K.as_declared)+'개'),table([{k:'source',t:'파일 종류'},{k:'group_id',t:'groupId',mono:1},{k:'artifact_id',t:'artifactId',mono:1},{k:'version',t:'버전'},{k:'scope',t:'범위'},{k:'path',t:'위치',mono:1,w:1}],D.as_declared,{limit:50})):''));
 // 4. 복잡도
 const CC=D.as_cc||[];
 v.push(card('4. 복잡도',use('패턴에 안 묶이고 복잡도가 높은 메서드는 규칙 전환이 어렵고 손이 많이 갈 후보입니다.'),
  h('p',{cls:'say'},'하 ',h('b',null,fmt(g['하']||0)),' · 중 ',h('b',null,fmt(g['중']||0)),' · 상 ',h('b',null,fmt(g['상']||0)),' (순환 복잡도 10 이하 하, 25 이하 중, 넘으면 상). 상 중 패턴에 안 든 메서드 ',h('b',null,fmt(K.as_cc_hi_out)),'개.'),
  h('p',{cls:'small muted'},'순환 복잡도 = 1 + 갈림길 수(if·반복·catch·case·&&·||·?:). 인지 복잡도는 중첩이 깊을수록 더 무겁게 셉니다.'),
  table([{k:'unit_key',t:'메서드',mono:1,w:1},{k:'area',t:'업무영역'},{k:'stmts',t:'문장',num:1},{k:'cyclomatic',t:'순환',num:1},{k:'cognitive',t:'인지',num:1},{k:'max_nesting',t:'중첩',num:1},{k:'grade',t:'등급',f:r=>h('span',{cls:'gr-'+r.grade},r.grade)},{k:'in_pattern',t:'패턴 안',f:r=>r.in_pattern?'예':h('b',null,'아니오')}],CC,{sort:'cyclomatic',limit:30})));
 // 5. 닿지 않는 코드
 const UR=D.as_unreached||[];
 v.push(card('5. 진입점에서 닿지 않는 코드(후보)',use('전환 범위에서 뺄지 확인할 후보. 설정 파일·리플렉션으로 부르는 코드는 도구가 못 따라가므로 지우기 전에 반드시 확인해야 합니다.'),
  h('p',{cls:'say'},'후보 메서드 ',h('b',null,fmt(K.as_unreached)),'개 · 메서드 전체가 닿지 않는 클래스 ',h('b',null,fmt(K.as_unreached_cls)),'개'),
  h('p',{cls:'small muted'},'시작점: 근거 있는 진입점(XML 등록·애너테이션·재정의·main)과 공용 코드. 여기서 호출을 따라가 한 번도 닿지 않는 업무 메서드를 적었습니다. 단순 get/set은 뺐습니다.'),
  table([{k:0,t:'클래스',mono:1,w:1},{k:1,t:'후보 메서드',num:1},{k:2,t:'클래스 전체',f:r=>r[2]?h('b',null,'예'):''}],D.as_unreached_by_cls||[],{sort:1,limit:30,text:r=>r[0],
   onRow:r=>openDrawer(r[0],'닿지 않는 메서드 후보',table([{k:'unit_key',t:'메서드',mono:1,w:1},{k:'stmts',t:'문장',num:1},{k:'reason',t:'이유',w:1}],UR.filter(x=>x.type_fqn===r[0]),{limit:100}))})));
 // 6. 외부 연동
 v.push(card('6. 외부 연동 지점',use('전환 뒤에 끊기면 안 되는 외부 연결 목록(통신·파일·DB 직접 연결·외부 프로그램), 코드에 박힌 IP·주소·경로.'),
  h('div',{cls:'kv'},...(D.as_ext_cat||[]).flatMap(([c,api,n])=>[h('div',null,c),h('div',null,fmt(n)+'곳 ',h('span',{cls:'dim small'},api?'(자바 표준 API 호출)':'(문자열·설정값)'))])),
  (D.as_ext_owners||[]).length?h('div',null,h('h3',null,'연동을 맡은 클래스'),h('p',{cls:'small muted'},'자바 표준 통신·파일 API를 직접 부르는 클래스와, 그 클래스를 부르는 다른 메서드 수입니다.'),
   table([{k:'type_fqn',t:'클래스',mono:1,w:1},{k:'categories',t:'분류'},{k:'sites',t:'호출 위치',num:1},{k:'callers',t:'부르는 메서드',num:1}],D.as_ext_owners,{sort:'callers',limit:20})):'',
  h('h3',null,'전체 위치'+sh((D.as_ext||[]).length,K.as_ext)),table([{k:'category',t:'분류'},{k:'how',t:'어디서',w:1},{k:'detail',t:'값',mono:1,w:1},{k:'path',t:'파일',mono:1,w:1},{k:'line',t:'줄',num:1}],D.as_ext||[],{limit:30})));
 // 7. 약어 사전
 v.push(card('7. 약어 사전 초안',use('TO-BE 표준 용어로 바꿀 때 쓸 약어→한글 대응표 초안. 주석이 틀리면 결과도 틀리므로 사람이 확인해야 합니다.'),
  h('p',{cls:'small muted'},'변수·메서드 이름을 대문자·밑줄로 쪼개고, 선언 옆·윗줄 한글 주석과 짝지은 뒤, 같은 조각이 든 이름들에 되풀이해 나오는 한글을 골랐습니다.'),
  table([{k:'token',t:'조각',mono:1},{k:'korean',t:'한글(추정)'},{k:'support',t:'근거 수',num:1},{k:'identifiers',t:'조각이 든 이름',num:1},{k:'share',t:'비율',num:1,f:r=>pct(r.share,1)},{k:'examples',t:'예',mono:1,w:1}],D.as_terms||[],{sort:'support',limit:40}),
  (D.as_ids||[]).length?h('details',null,h('summary',null,'이름별 주석 짝 '+fmt(K.as_ids)+'개'),table([{k:'identifier',t:'이름',mono:1},{k:'korean',t:'주석'},{k:'uses',t:'횟수',num:1},{k:'kinds',t:'종류'},{k:'sample',t:'예',mono:1,w:1}],D.as_ids,{sort:'uses',limit:50})):''));
 // 8. 프레임워크 정의 파일
 if((D.as_res_summary||[]).length||(D.as_xml_kinds||[]).length)v.push(card('8. 프레임워크 정의 파일',use('프레임워크 프로필에 적힌 정의 파일(SQL 매핑·화면 입출력·전문 레이아웃·배치 스크립트 등)의 개수, 항목, 자바와의 연결.'),
  h('p',{cls:'small muted'},'프로필이 고른 확장자의 파일을 읽어 항목(태그·id)을 세고, 같은 이름 클래스 또는 코드에 적힌 파일 이름으로 자바와 이었습니다. 프로필이 없으면 이 표는 비어 있습니다.'),
  table([{k:'kind',t:'종류'},{k:'title',t:'설명',w:1},{k:'profile',t:'프로필'},{k:'files',t:'파일',num:1},{k:'items',t:'항목',num:1},{k:'fields',t:'필드',num:1},{k:'linked_files',t:'자바와 이어진 파일',num:1},{k:'items_no_method',t:'이어지지 않은 항목',num:1},{k:'methods_no_item',t:'항목 없는 메서드',num:1}],D.as_res_summary||[],{}),
  (D.as_res_files||[]).length?h('details',null,h('summary',null,'파일 목록 '+fmt(K.as_res_files)+'개'),table([{k:'kind',t:'종류'},{k:'path',t:'파일',mono:1,w:1},{k:'items',t:'항목',num:1},{k:'fields',t:'필드',num:1},{k:'class_fqn',t:'이어진 클래스',mono:1,w:1},{k:'link_how',t:'어떻게'},{k:'props',t:'속성',mono:1,w:1}],D.as_res_files,{limit:50})):'',
  (D.as_xml_kinds||[]).length?h('div',null,h('h3',null,'XML 종류(최상위 태그 기준)'),table([{k:'kind',t:'종류',mono:1},{k:'files',t:'파일',num:1},{k:'partial_files',t:'부분 읽음',num:1},{k:'common_paths',t:'공통 구조',mono:1,w:1},{k:'example',t:'예',mono:1,w:1}],D.as_xml_kinds,{sort:'files',limit:30})):''));
 return v},

units(){const v=[h('h1',null,'메서드 찾기'),how('읽는 법',['메서드 하나가 1·2·3단계에서 각각 어느 묶음에 들었는지 한 줄로 봅니다.','묶음 이름을 누르면 그 묶음이, 줄을 누르면 같은 작업 묶음·같은 클래스의 메서드가 열립니다.'])];
 const cols=[{k:'unit',t:'메서드',mono:1,w:1},{k:'area',t:'업무영역'},{k:'sp',t:'1단계 구조',f:r=>nm(1,r.sp)}];
 if(has('bp'))cols.push({k:'bp',t:'2단계 행위',f:r=>nm(2,r.bp)});
 if(has('lp'))cols.push({k:'lp',t:'3단계 연계',f:r=>r.entry?nm(3,r.lp):h('span',{cls:'dim small'},'진입점 아님')},{k:'wu',t:'작업 묶음',num:1,f:r=>r.wu!=null?'#'+r.wu:''});
 const t=table(cols,U,{limit:100,ph:'메서드·클래스·업무영역',onRow:openUnit,text:r=>r.unit+' '+r.type+' '+r.area+' '+(NAME[1][r.sp]||'')+' '+(NAME[2][r.bp]||'')+' '+(NAME[3][r.lp]||'')});
 VIEWS._ut=t;v.push(card('메서드 '+fmt(U.length)+'개',t));return v}
};

const NAV=[['home','처음 보는 분께','',null],['cy','업무 사이클','진입점 한 바퀴·폴더','cy'],['sp','1단계 구조','코드 모양','sp'],['bp','2단계 행위','호출 순서','bp'],['lp','3단계 연계','진입점→XML','lp'],['ast','추가 분석','SQL·라이브러리 등','ast'],['units','메서드 찾기','',null]];
function navDraw(cur){$('#nav').replaceChildren(...NAV.map(([k,t,s,need])=>{const lv={sp:1,bp:2,lp:3,ast:4}[k];return h('a',{href:'#'+k,cls:(k===cur?'on':'')+(need&&!has(need)?' off':'')+(lv?' s'+lv:'')},lv?h('span',{cls:'dot'}):'',t,s?h('small',null,s):'')}))}
const cache={};
function go(k){if(!VIEWS[k]||k.startsWith('_'))k='home';closeDrawer();if(location.hash!=='#'+k)history.replaceState(null,'','#'+k);navDraw(k);
 if(!cache[k])cache[k]=h('div',null,VIEWS[k]());$('#main').replaceChildren(cache[k]);window.scrollTo(0,0)}
window.addEventListener('hashchange',()=>go(location.hash.slice(1)));
$('#gq').addEventListener('keydown',e=>{if(e.key!=='Enter')return;const q=e.target.value.trim();if(!q)return;
 for(const lv of [1,2,3])for(const id in P[lv])if(id===q||NAME[lv][id]===q){openPattern(lv,id);return}
 go('units');VIEWS._ut&&VIEWS._ut.setFilter(q)});
(function(){const m=D.meta||{};$('#sub').textContent=[m.root,'jexpat '+D.tool].filter(Boolean).join('  ·  ')})();
go(location.hash.slice(1)||'home');
"""
