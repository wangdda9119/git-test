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
_TIME = re.compile(r"\d(?:\.\d+)?\s?s\b|/s\b|\d초")  # 처리 시간이 든 측정값

DBS = (("fnd", "fnd.duckdb"), ("sp", os.path.join("pattern", "pattern.duckdb")),
       ("bp", os.path.join("behavior", "behavior.duckdb")), ("lp", os.path.join("link", "link.duckdb")))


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
                           ("3단계", "lp", "lp_metrics", "lp_run_info")):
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
    _units(con, have, D)
    D["metrics"] = [_clean_row(r) for r in D["metrics"]]
    con.close()
    return D


def _clean_row(r):
    return {k: _clean(v) for k, v in r.items()}


def _sp(con, have, D):
    D["sp_overview"] = [_clean_row(r) for r in _rows(con, "sp", "sp_overview")]
    pats = _rows(con, "sp", "sp_patterns", ["pattern_id", "scope", "members", "variants", "areas", "area_list",
                                             "classes", "loc", "holes", "quality", "generated_suspect", "rep_unit",
                                             "inherited_from", "template_source"],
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
<aside id="drawer" aria-hidden="true"><div class="dhead"><div><b id="dtitle"></b><div id="dsub" class="small muted mono"></div></div><button id="dclose">닫기</button></div><div id="dbody"></div></aside>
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
#drawer{position:fixed;top:0;right:0;bottom:0;width:min(780px,100vw);background:var(--card);border-left:1px solid var(--line);z-index:20;transform:translateX(100%);transition:transform .18s ease;display:flex;flex-direction:column;box-shadow:-8px 0 24px #0000001a}
#drawer.open{transform:none}.dhead{display:flex;justify-content:space-between;align-items:flex-start;gap:8px;padding:12px 18px;border-bottom:1px solid var(--line)}
#dtitle{font-size:16px}#dbody{padding:16px 18px;overflow:auto;overflow-x:hidden}.ht{table-layout:fixed}.ht td{overflow-wrap:anywhere}#shade{position:fixed;inset:0;background:#0000002e;z-index:15;display:none}#shade.open{display:block}
.empty{padding:24px;text-align:center;color:var(--mut)}
a{color:var(--acc)}
/* 단계 색: 1 청록, 2 주황, 3 남색 */
:root{--s1:#0f766e;--s2:#c2410c;--s3:#4338ca;--add:#15803d;--addb:#dcfce7;--del:#b91c1c;--delb:#fee2e2}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--s1:#2dd4bf;--s2:#fb923c;--s3:#a5b4fc;--add:#4ade80;--addb:#14532d55;--del:#f87171;--delb:#7f1d1d55}}
:root[data-theme=dark]{--s1:#2dd4bf;--s2:#fb923c;--s3:#a5b4fc;--add:#4ade80;--addb:#14532d55;--del:#f87171;--delb:#7f1d1d55}
.s1{--sc:var(--s1)}.s2{--sc:var(--s2)}.s3{--sc:var(--s3)}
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
const card=(title,...kids)=>h('section',{cls:'card'},title?h('h2',null,title):'',...kids);
function how(title,items){return h('div',{cls:'how'},h('b',null,title),h('ul',null,items.map(t=>h('li',null,t))))}
const mbar=(n,tot)=>h('span',{cls:'mb'},h('i',{style:'width:'+(tot?100*n/tot:0)+'%'}));
function splitList(pairs,tot,lv,descr){// pairs [[id,n]] → 목록
 return h('ul',{cls:'split'},pairs.map(([id,n])=>h('li',null,id?nm(lv,id):h('span',{cls:'dim'},'해당 없음'),h('span',{cls:'cnt'},fmt(n)+'개'),h('span',null,mbar(n,tot),h('span',{cls:'small'},id&&descr?descr(id):''))))) }
function codeView(src){const pre=h('pre',{cls:'code'});
 for(const line of String(src).split('\n')){const optl=line.trimStart().startsWith('[선택]');const row=h('span',{cls:optl?'op':null});
  const re=/⟦H(\d+)⟧(.*?)⟦\/⟧/g;let last=0,m;while((m=re.exec(line))){row.append(line.slice(last,m.index),h('span',{cls:'hl',title:'자리 '+m[1]+': 메서드마다 값이 다름'},h('sup',null,m[1]),m[2]));last=re.lastIndex}
  row.append(line.slice(last)+'\n');pre.append(row)}return pre}

// ---------- 자세히 창 ----------
function openDrawer(title,sub,body){$('#dtitle').textContent=title;$('#dsub').textContent=sub||'';$('#dbody').replaceChildren(body);$('#drawer').classList.add('open');$('#shade').classList.add('open');$('#dbody').scrollTop=0}
function closeDrawer(){$('#drawer').classList.remove('open');$('#shade').classList.remove('open')}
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
  h('div',{cls:'kv'},...[['분석 대상',m.root],['보고서 도구',D.tool],['단계별 버전',[['기본',m.fnd_version],['1',m.sp_version],['2',m.bp_version],['3',m.lp_version]].filter(x=>x[1]).map(x=>x[0]+' '+x[1]).join(' · ')]].filter(x=>x[1]).flatMap(([k,x])=>[h('div',null,k),h('div',{cls:'mono'},x)])),
  h('p',{cls:'small muted'},'원본 표: ',h('a',{href:'report.md'},'report.md'),' · ',h('a',{href:'pattern/report.md'},'pattern/report.md'),' · ',h('a',{href:'behavior/report.md'},'behavior/report.md'),' · ',h('a',{href:'link/report.md'},'link/report.md'),' · 각 폴더 csv/')));
 return v},

sp(){const v=[h('h1',{cls:'s1'},stTag(1),'코드 모양이 같은 메서드'),
  how('읽는 법',['한 줄 = 한 묶음. 같은 묶음의 메서드는 변수 이름·값만 다르고 코드 구조가 같습니다.','"호출 갈래"가 2 이상이면 모양은 같아도 부르는 메서드가 달라 2단계에서 갈라진 것입니다.','줄을 누르면 대표 코드, 다른 자리의 값, 2·3단계에서 어떻게 나뉘는지가 열립니다.'])];
 const rows=(D.sp_patterns||[]).map(p=>{const L=U_SP[p.pattern_id]||[];return Object.assign({},p,{_bp:countBy(L,'bp').filter(x=>x[0]).length,_lp:countBy(L.filter(u=>u.entry),'lp').filter(x=>x[0]).length})});
 const cols=[{k:'pattern_id',t:'묶음',f:r=>nm(1,r.pattern_id),sort:r=>r.members},{k:'members',t:'메서드 수',num:1},{k:'areas',t:'업무영역',num:1},{k:'rep_unit',t:'대표 메서드',mono:1,w:1},{k:'loc',t:'코드 줄 합',num:1}];
 if(has('bp'))cols.push({k:'_bp',t:'호출 갈래',num:1,tip:'2단계에서 몇 가지 행위로 나뉘었나',f:r=>r._bp>1?h('b',null,r._bp+'가지'):r._bp+'가지'});
 if(has('lp'))cols.push({k:'_lp',t:'연결 모양',num:1,tip:'진입점의 3단계 연결 모양 가짓수',f:r=>r._lp?r._lp+'가지':h('span',{cls:'dim'},'-')});
 v.push(card('구조 묶음 '+rows.length+'개',table(cols,rows,{sort:'members',onRow:r=>openPattern(1,r.pattern_id),text:r=>NAME[1][r.pattern_id]+' '+r.pattern_id+' '+r.rep_unit+' '+r.area_list})));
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

units(){const v=[h('h1',null,'메서드 찾기'),how('읽는 법',['메서드 하나가 1·2·3단계에서 각각 어느 묶음에 들었는지 한 줄로 봅니다.','묶음 이름을 누르면 그 묶음이, 줄을 누르면 같은 작업 묶음·같은 클래스의 메서드가 열립니다.'])];
 const cols=[{k:'unit',t:'메서드',mono:1,w:1},{k:'area',t:'업무영역'},{k:'sp',t:'1단계 구조',f:r=>nm(1,r.sp)}];
 if(has('bp'))cols.push({k:'bp',t:'2단계 행위',f:r=>nm(2,r.bp)});
 if(has('lp'))cols.push({k:'lp',t:'3단계 연계',f:r=>r.entry?nm(3,r.lp):h('span',{cls:'dim small'},'진입점 아님')},{k:'wu',t:'작업 묶음',num:1,f:r=>r.wu!=null?'#'+r.wu:''});
 const t=table(cols,U,{limit:100,ph:'메서드·클래스·업무영역',onRow:openUnit,text:r=>r.unit+' '+r.type+' '+r.area+' '+(NAME[1][r.sp]||'')+' '+(NAME[2][r.bp]||'')+' '+(NAME[3][r.lp]||'')});
 VIEWS._ut=t;v.push(card('메서드 '+fmt(U.length)+'개',t));return v}
};

const NAV=[['home','처음 보는 분께','',null],['sp','1단계 구조','코드 모양','sp'],['bp','2단계 행위','호출 순서','bp'],['lp','3단계 연계','진입점→XML','lp'],['units','메서드 찾기','',null]];
function navDraw(cur){$('#nav').replaceChildren(...NAV.map(([k,t,s,need])=>{const lv={sp:1,bp:2,lp:3}[k];return h('a',{href:'#'+k,cls:(k===cur?'on':'')+(need&&!has(need)?' off':'')+(lv?' s'+lv:'')},lv?h('span',{cls:'dot'}):'',t,s?h('small',null,s):'')}))}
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
