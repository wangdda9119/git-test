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
                                             "inherited_from", "calls_in_order", "template"],
                 order="ORDER BY members DESC, pattern_id")
    for p in pats:
        t = p.get("template") or ""
        p["template"] = t if len(t) <= MAX_TEMPLATE else t[:MAX_TEMPLATE] + "\n… (잘림: catalog.html에서 전체 보기)"
        p["rep_unit"] = _short_unit(p.get("rep_unit"))
    D["sp_patterns"] = [_clean_row(p) for p in pats]
    if "sp_uncovered" in have["sp"]:
        D["sp_uncovered"] = [_clean_row(r) for r in _rows(
            con, "sp", "sp_uncovered", ["class_fqn", "methods", "lines", "size", "reason", "similar_count",
                                         "similar_example"], order="ORDER BY lines DESC NULLS LAST", limit=MAX_ROWS)]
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
  <div class="tools"><input id="gq" type="search" placeholder="클래스·메서드·패턴 ID 찾기" aria-label="단위 찾기"><button id="theme" title="밝게/어둡게 바꾸기">테마</button></div>
</header>
<div class="wrap">
  <nav id="nav"></nav>
  <main id="main"></main>
</div>
<aside id="drawer" aria-hidden="true"><div class="dhead"><b id="dtitle"></b><button id="dclose">✕</button></div><div id="dbody"></div></aside>
<div id="shade"></div>
<script type="application/json" id="data">/*DATA*/</script>
<script>/*JS*/</script>
</body></html>
"""

CSS = r"""
:root{--bg:#f6f6f4;--fg:#1c1917;--mut:#6b6560;--card:#fff;--line:#e5e2de;--code:#f3f2ef;--acc:#0f766e;--acc2:#0f766e14;
--c1:#0f766e;--c2:#b45309;--c3:#4f46e5;--c0:#a8a29e;--ok:#15803d;--bad:#b91c1c;--warn:#a16207;--hole:#fde68a;--shadow:0 1px 2px #0000000d,0 2px 8px #00000008}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--bg:#161412;--fg:#f2f0ee;--mut:#a39d97;--card:#211e1c;--line:#38332f;--code:#1b1917;--acc:#5eead4;--acc2:#5eead41a;
--c1:#2dd4bf;--c2:#fbbf24;--c3:#a5b4fc;--c0:#57534e;--ok:#4ade80;--bad:#f87171;--warn:#facc15;--hole:#854d0e;--shadow:none}}
:root[data-theme=dark]{--bg:#161412;--fg:#f2f0ee;--mut:#a39d97;--card:#211e1c;--line:#38332f;--code:#1b1917;--acc:#5eead4;--acc2:#5eead41a;
--c1:#2dd4bf;--c2:#fbbf24;--c3:#a5b4fc;--c0:#57534e;--ok:#4ade80;--bad:#f87171;--warn:#facc15;--hole:#854d0e;--shadow:none}
*{box-sizing:border-box}
body{background:var(--bg);color:var(--fg);font:14px/1.55 system-ui,-apple-system,"Malgun Gothic","Apple SD Gothic Neo",sans-serif;margin:0}
.top{position:sticky;top:0;z-index:5;display:flex;align-items:center;justify-content:space-between;gap:12px;padding:10px 20px;background:var(--card);border-bottom:1px solid var(--line)}
.brand{display:flex;align-items:center;gap:10px;min-width:0}.logo{width:30px;height:30px;border-radius:8px;background:var(--acc);color:var(--card);display:grid;place-items:center;font-weight:700;font-size:13px;flex:none}
.ttl{font-weight:650;font-size:15px}.sub{color:var(--mut);font-size:12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:60vw}
.tools{display:flex;gap:8px;align-items:center}
input[type=search],input.f{padding:7px 10px;background:var(--bg);color:var(--fg);border:1px solid var(--line);border-radius:8px;font:inherit;width:260px;max-width:100%}
button{white-space:nowrap;font:inherit;background:var(--card);color:var(--fg);border:1px solid var(--line);border-radius:8px;padding:5px 10px;cursor:pointer}
button:hover{border-color:var(--acc)}
.wrap{display:grid;grid-template-columns:200px minmax(0,1fr);gap:24px;max-width:1360px;margin:0 auto;padding:20px}
nav{position:sticky;top:72px;align-self:start;display:flex;flex-direction:column;gap:2px}
nav a{display:flex;justify-content:space-between;align-items:center;padding:7px 10px;border-radius:8px;color:var(--fg);text-decoration:none;font-size:13.5px}
nav a:hover{background:var(--acc2)}nav a.on{background:var(--acc2);color:var(--acc);font-weight:600}
nav a .st{font-size:11px;color:var(--mut);font-weight:400}nav .sep{height:1px;background:var(--line);margin:8px 4px}
nav a.off{color:var(--mut);pointer-events:none;opacity:.6}
main{min-width:0}
h1{font-size:20px;margin:0 0 4px;letter-spacing:-.01em}h2{font-size:15px;margin:0 0 10px}h3{font-size:13.5px;margin:16px 0 6px}
.lead{color:var(--mut);margin:0 0 16px;max-width:820px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px;margin:0 0 16px;box-shadow:var(--shadow)}
.grid{display:grid;gap:12px}.g4{grid-template-columns:repeat(auto-fit,minmax(170px,1fr))}.g2{grid-template-columns:repeat(auto-fit,minmax(340px,1fr))}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 14px;box-shadow:var(--shadow)}
.kpi .l{color:var(--mut);font-size:12px}.kpi .v{font-size:22px;font-weight:650;font-variant-numeric:tabular-nums;margin-top:2px}.kpi .s{color:var(--mut);font-size:12px}
.kpi .tag{display:inline-block;font-size:10.5px;padding:1px 6px;border-radius:99px;margin-right:4px;vertical-align:2px;color:var(--card)}
.t0{background:var(--mut)}.t1{background:var(--c1)}.t2{background:var(--c2)}.t3{background:var(--c3)}
.bar{display:flex;height:14px;border-radius:99px;overflow:hidden;background:var(--line)}.bar span{display:block;height:100%}
.legend{display:flex;flex-wrap:wrap;gap:14px;font-size:12px;color:var(--mut);margin-top:8px}.legend i{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:5px;vertical-align:-1px}
.flow{display:grid;grid-template-columns:repeat(4,1fr);gap:0;position:relative}
.flow .step{padding:12px;border:1px solid var(--line);background:var(--card);border-radius:12px;margin-right:18px;position:relative}
.flow .step:not(:last-child)::after{content:"→";position:absolute;right:-16px;top:50%;transform:translateY(-50%);color:var(--mut)}
.flow .step .n{font-size:20px;font-weight:650;font-variant-numeric:tabular-nums}.flow .step .d{font-size:12px;color:var(--mut)}
.tbl-wrap{overflow:auto;border:1px solid var(--line);border-radius:10px;max-height:640px}
table{border-collapse:separate;border-spacing:0;width:100%;font-size:12.5px}
th{position:sticky;top:0;background:var(--code);text-align:left;font-weight:600;padding:7px 9px;border-bottom:1px solid var(--line);white-space:nowrap;cursor:pointer;user-select:none;z-index:1}
th.num,td.num{text-align:right;font-variant-numeric:tabular-nums}
th .ar{color:var(--mut);font-size:10px;margin-left:3px}
td{padding:6px 9px;border-bottom:1px solid var(--line);vertical-align:top}
tr:last-child td{border-bottom:none}
tbody tr.click{cursor:pointer}tbody tr.click:hover td{background:var(--acc2)}
td.wrapc{max-width:520px;white-space:normal;word-break:break-word}td.mono,.mono{font-family:ui-monospace,Consolas,monospace;font-size:12px}
.tbar{display:flex;gap:8px;align-items:center;justify-content:space-between;margin:0 0 8px;flex-wrap:wrap}.tbar .cnt{color:var(--mut);font-size:12px}
.more{margin-top:8px}
.badge{display:inline-block;font-size:11px;padding:1px 7px;border-radius:99px;border:1px solid var(--line);white-space:nowrap}
.b-PASS{color:var(--ok);border-color:currentColor}.b-FAIL{color:var(--bad);border-color:currentColor}.b-PENDING,.b-CHECK{color:var(--warn);border-color:currentColor}.b-INFO,.b-별도{color:var(--mut)}
.pill{display:inline-block;font-size:11.5px;padding:1px 7px;border-radius:6px;background:var(--code);border:1px solid var(--line);margin:1px 3px 1px 0;font-family:ui-monospace,Consolas,monospace;cursor:pointer;white-space:nowrap}
.pill:hover{border-color:var(--acc)}.pill.p1{border-left:3px solid var(--c1)}.pill.p2{border-left:3px solid var(--c2)}.pill.p3{border-left:3px solid var(--c3)}
.idiom{display:flex;flex-wrap:wrap;gap:4px;align-items:center}.ev{font-family:ui-monospace,Consolas,monospace;font-size:11.5px;padding:2px 6px;border-radius:6px;background:var(--code);border:1px solid var(--line)}
.ev.opt{border-style:dashed;color:var(--mut)}.ev.blk{background:var(--acc2);color:var(--acc);border-color:transparent}.arrow{color:var(--mut);font-size:11px}
pre{background:var(--code);padding:10px;border-radius:8px;overflow:auto;font:12px/1.5 ui-monospace,Consolas,monospace;margin:6px 0;max-height:420px}
.stack{display:flex;height:22px;border-radius:6px;overflow:hidden;background:var(--line);min-width:160px}.stack span{height:100%;display:block;border-right:1px solid var(--card)}
.muted{color:var(--mut)}.small{font-size:12px}.note{font-size:12px;color:var(--mut);border-left:3px solid var(--line);padding:2px 10px;margin:8px 0}
.kv{display:grid;grid-template-columns:140px minmax(0,1fr);gap:4px 12px;font-size:13px}.kv div{word-break:break-word}.sw{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:6px;vertical-align:-1px}.ev.more{border:none;background:none;color:var(--mut)}.kv div:nth-child(odd){color:var(--mut)}
#drawer{position:fixed;top:0;right:0;bottom:0;width:min(760px,100vw);background:var(--card);border-left:1px solid var(--line);z-index:20;transform:translateX(100%);transition:transform .18s ease;display:flex;flex-direction:column;box-shadow:-8px 0 24px #0000001a}
#drawer.open{transform:none}.dhead{display:flex;justify-content:space-between;align-items:center;gap:8px;padding:12px 16px;border-bottom:1px solid var(--line);font-family:ui-monospace,Consolas,monospace;font-size:13px;word-break:break-all}
#dbody{padding:16px;overflow:auto}#shade{position:fixed;inset:0;background:#0000002e;z-index:15;display:none}#shade.open{display:block}
.empty{padding:28px;text-align:center;color:var(--mut)}
a{color:var(--acc)}
@media (max-width:860px){.wrap{grid-template-columns:1fr;padding:16px}nav{position:static;flex-direction:row;flex-wrap:wrap}nav .sep{display:none}
.flow{grid-template-columns:1fr 1fr;gap:10px}.flow .step{margin-right:0}.flow .step::after{display:none}input[type=search]{width:130px}.sub{display:none}.top{padding:10px 16px}}
"""

JS = r"""
const D=JSON.parse(document.getElementById('data').textContent);
const $=s=>document.querySelector(s);
function h(tag,attrs,...kids){const e=document.createElement(tag);if(attrs)for(const k in attrs){const v=attrs[k];if(v==null||v===false)continue;
 if(k==='on')for(const ev in v)e.addEventListener(ev,v[ev]);else if(k==='cls')e.className=v;else if(k==='style')e.style.cssText=v;else e.setAttribute(k,v)}
 for(const c of kids.flat()){if(c==null||c===false)continue;e.append(c instanceof Node?c:document.createTextNode(String(c)))}return e}
const fmt=n=>n==null?'':(typeof n==='number'?n.toLocaleString('ko-KR'):n);
const pct=(a,b)=>b?(100*a/b).toFixed(1)+'%':'-';
const has=k=>D.stages.includes(k);
const STAGE={sp:'1단계 구조',bp:'2단계 행위',lp:'3단계 연계'};
const PAL=['#0f766e','#b45309','#4f46e5','#be185d','#15803d','#0369a1','#a16207','#7c3aed','#c2410c','#0e7490'];
// 패턴 ID 글자로 색을 정해 화면이 달라도 같은 패턴은 같은 색
const colorOf=k=>{if(k==null)return 'var(--c0)';let x=0;for(const c of String(k))x=(x*31+c.charCodeAt(0))>>>0;return PAL[x%PAL.length]};

// ---------- 테마 ----------
(function(){let t=null;try{t=localStorage.getItem('jx-theme')}catch(e){}if(t)document.documentElement.dataset.theme=t;
 $('#theme').onclick=()=>{const cur=document.documentElement.dataset.theme||(matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light');
 const n=cur==='dark'?'light':'dark';document.documentElement.dataset.theme=n;try{localStorage.setItem('jx-theme',n)}catch(e){}}})();

// ---------- 표 ----------
// cols: {k,t,num,f(row)->node|string,w(wrap),mono,sort(row)->value}
function table(cols,rows,opt={}){
 const box=h('div');let q='',sk=opt.sort||null,sd=opt.desc??true,lim=opt.limit||200;
 const inp=opt.search===false?null:h('input',{cls:'f',type:'search',placeholder:opt.ph||'이 표에서 찾기'});
 const cnt=h('span',{cls:'cnt'});const wrap=h('div',{cls:'tbl-wrap'});const more=h('div',{cls:'more'});
 box.append(h('div',{cls:'tbar'},inp||h('span'),cnt),wrap,more);
 const val=(c,r)=>c.sort?c.sort(r):r[c.k];
 function draw(){let R=rows;
  if(q){const ql=q.toLowerCase();R=R.filter(r=>cols.some(c=>{const v=r[c.k];return v!=null&&String(v).toLowerCase().includes(ql)})||(opt.extra&&String(opt.extra(r)).toLowerCase().includes(ql)))}
  if(sk){const c=cols.find(c=>c.k===sk);R=R.slice().sort((a,b)=>{const x=val(c,a),y=val(c,b);if(x==y)return 0;if(x==null)return 1;if(y==null)return -1;return (x<y?-1:1)*(sd?-1:1)})}
  cnt.textContent=(q?R.length.toLocaleString()+' / ':'')+rows.length.toLocaleString()+'줄';
  const thead=h('tr',null,cols.map(c=>h('th',{cls:c.num?'num':null,title:c.tip||null,on:{click:()=>{if(sk===c.k)sd=!sd;else{sk=c.k;sd=!!c.num}draw()}}},c.t,sk===c.k?h('span',{cls:'ar'},sd?'▼':'▲'):'')));
  const tb=h('tbody');for(const r of R.slice(0,lim)){const tr=h('tr',{cls:opt.onRow?'click':null,on:opt.onRow?{click:e=>{if(e.target.closest('.pill'))return;opt.onRow(r)}}:null});
   for(const c of cols){const v=c.f?c.f(r):fmt(r[c.k]);tr.append(h('td',{cls:[c.num?'num':'',c.w?'wrapc':'',c.mono?'mono':''].join(' ')},v))}tb.append(tr)}
  wrap.replaceChildren(R.length?h('table',null,h('thead',null,thead),tb):h('div',{cls:'empty'},'해당 없음'));
  more.replaceChildren(R.length>lim?h('button',{on:{click:()=>{lim+=500;draw()}}},'더 보기 ('+(R.length-lim).toLocaleString()+'줄 남음)'):'')}
 if(inp)inp.addEventListener('input',()=>{q=inp.value.trim();draw()});
 box.setFilter=v=>{q=v;if(inp)inp.value=v;draw()};draw();return box}

// ---------- 공통 조각 ----------
const pill=(id,lv)=>id?h('span',{cls:'pill p'+lv,title:'자세히',on:{click:e=>{e.stopPropagation();openPattern(lv,id)}}},shortId(id)):h('span',{cls:'muted'},'—');
const shortId=id=>id&&id.length>16?id.replace(/^(SP|BP|LP)-([MS])-(\w{6})\w+$/,'$1-$2-$3'):id;
function parseList(s){// "A 12; B 3" → [[A,12],[B,3]]
 if(!s)return[];return String(s).split(/;\s*/).map(x=>{const m=x.match(/^(.*?)\s+(\d+)(?:\s|$)/);return m?[m[1],+m[2]]:[x,null]}).filter(x=>x[0])}
function stack(parts,total,lv){const s=h('div',{cls:'stack'});for(const[k,n]of parts){if(!n)continue;s.append(h('span',{style:`width:${100*n/total}%;background:${k&&!k.startsWith('(')?colorOf(k):'var(--c0)'}`,title:`${k} ${n} (${pct(n,total)})`}))}return s}
function idiom(txt,max){const box=h('div',{cls:'idiom'});if(!txt)return box;const all=String(txt).split(' → ');const ev=max&&all.length>max?all.slice(0,max):all;ev.forEach((e,i)=>{if(i)box.append(h('span',{cls:'arrow'},'→'));
 const opt=e.startsWith('(선택)');const blk=/^\[K\d+\]/.test(e);box.append(h('span',{cls:'ev'+(opt?' opt':'')+(blk?' blk':'')},e))});if(ev.length<all.length)box.append(h('span',{cls:'ev more'},'… +'+(all.length-ev.length)+'개'));return box}
function badge(v){return h('span',{cls:'badge b-'+v},v)}
function kpi(l,v,s,tag){return h('div',{cls:'kpi'},h('div',{cls:'l'},tag!=null?h('span',{cls:'kpi tag t'+tag},['기본','1','2','3'][tag]):'',l),h('div',{cls:'v'},v),s?h('div',{cls:'s'},s):'')}
function card(title,...kids){return h('section',{cls:'card'},title?h('h2',null,title):'',...kids)}
function note(t){return h('p',{cls:'note'},t)}

// ---------- 단위 색인 ----------
const UC=D.units_cols||[];const U=(D.units||[]).map(r=>Object.fromEntries(UC.map((c,i)=>[c,r[i]])));
const by=(k)=>{const m={};for(const u of U){const v=u[k];if(v==null)continue;(m[v]=m[v]||[]).push(u)}return m};
const U_SP=by('sp'),U_BP=by('bp'),U_LP=by('lp');
function countBy(list,k){const m=new Map();for(const u of list){const v=u[k]??null;m.set(v,(m.get(v)||0)+1)}return [...m].sort((a,b)=>b[1]-a[1])}
const P={1:Object.fromEntries((D.sp_patterns||[]).map(p=>[p.pattern_id,p])),2:Object.fromEntries((D.bp_patterns||[]).map(p=>[p.pattern_id,p])),3:Object.fromEntries((D.lp_patterns||[]).map(p=>[p.pattern_id,p]))};

// ---------- 서랍(자세히) ----------
function openDrawer(title,body){$('#dtitle').textContent=title;$('#dbody').replaceChildren(body);$('#drawer').classList.add('open');$('#shade').classList.add('open');$('#dbody').scrollTop=0}
function closeDrawer(){$('#drawer').classList.remove('open');$('#shade').classList.remove('open')}
$('#dclose').onclick=closeDrawer;$('#shade').onclick=closeDrawer;document.addEventListener('keydown',e=>{if(e.key==='Escape')closeDrawer()});

function compBlock(title,list,k,lv,none){const c=countBy(list,k);const tot=list.length;if(!tot)return '';
 return h('div',null,h('h3',null,title),stack(c.map(([a,n])=>[a??none,n]),tot),
  h('table',{style:'margin-top:6px'},h('tbody',null,c.slice(0,12).map(([a,n])=>h('tr',null,h('td',null,h('i',{cls:'sw',style:'background:'+(a?colorOf(a):'var(--c0)')}),a?pill(a,lv):h('span',{cls:'muted'},none)),h('td',{cls:'num'},fmt(n)),h('td',{cls:'num muted'},pct(n,tot)))))),
  c.length>12?h('div',{cls:'small muted'},'외 '+(c.length-12)+'개'):'')}

function unitList(list){return table([{k:'unit',t:'단위',mono:1},{k:'area',t:'영역'},{k:'sp',t:'1단계',f:r=>pill(r.sp,1)},{k:'bp',t:'2단계',f:r=>pill(r.bp,2)},{k:'lp',t:'3단계',f:r=>pill(r.lp,3)},{k:'wu',t:'작업 묶음',num:1}],list,{limit:50,ph:'단위 찾기',onRow:openUnit})}

function openPattern(lv,id){const p=P[lv][id];const list=(lv==1?U_SP:lv==2?U_BP:U_LP)[id]||[];const b=h('div');
 if(!p){b.append(h('p',{cls:'muted'},'패턴 정보가 이 보고서에 없습니다.'));openDrawer(id,b);return}
 const kv=h('div',{cls:'kv'});const add=(k,v)=>{if(v==null||v==='')return;kv.append(h('div',null,k),h('div',null,v))};
 add('범위',p.scope==='M'?'메서드':p.scope==='S'?'클래스':p.scope);add('구성원',fmt(p.members));add('영역 수',fmt(p.areas));add('클래스',fmt(p.classes));
 if(lv==1){add('코드 줄',fmt(p.loc));add('빈칸',fmt(p.holes));add('품질',p.quality);add('생성 코드 의심',p.generated_suspect?'예':null);add('대표 단위',p.rep_unit);add('이전 실행 ID',p.inherited_from);add('영역',p.area_list)}
 if(lv==2){add('종류',p.kind);add('관용구 길이',p.idiom_len);add('갈래',p.branch);add('형제',p.siblings);add('형제 묶음',p.family);add('대표 단위',p.rep_unit);add('1단계에 없던 단위',fmt(p.not_in_sp))}
 if(lv==3){add('모양',p.shape);add('클래스 표지',p.roles);add('세부 모양 수',p.detail_shapes);add('대표 진입점',p.rep_entry);add('근거 없는 진입점',fmt(p.no_evidence))}
 b.append(kv);
 if(lv==1){b.append(h('p',{cls:'small'},h('a',{href:'pattern/catalog.html#'+id,target:'_blank'},'catalog.html에서 틀·빈칸·구성원 차이 보기 ↗')));if(p.template)b.append(h('h3',null,'틀'),h('pre',null,p.template))}
 if(lv==2){b.append(h('h3',null,'관용구'),idiom(p.display||p.idiom));if(p.optional)b.append(note('점선 칸은 일부 단위에만 있는 호출(선택 칸)입니다.'))}
 if(lv==3&&p.detail_top)b.append(h('h3',null,'자주 나온 세부 모양'),h('pre',null,String(p.detail_top).split('; ').join('\n')));
 if(list.length){b.append(h('h3',null,'다른 단계에서는 어떻게 나뉘나'));
  if(lv!=1)b.append(compBlock('1단계 구조 패턴',list,'sp',1,'1단계 패턴 없음'));
  if(lv!=2&&has('bp'))b.append(compBlock('2단계 행위 패턴',list,'bp',2,'2단계 패턴 없음'));
  if(lv!=3&&has('lp'))b.append(compBlock('3단계 연계 패턴 (진입점만)',list.filter(u=>u.entry),'lp',3,'3단계 패턴 없음'));
  b.append(h('h3',null,'구성 단위 ('+list.length+')'),unitList(list))}
 else if(lv==3&&p.entry_sp){b.append(h('h3',null,'진입점의 1단계 패턴'),h('pre',null,String(p.entry_sp).split('; ').join('\n')))}
 openDrawer(id,b)}

function openUnit(u){const b=h('div');const kv=h('div',{cls:'kv'});
 const add=(k,v)=>kv.append(h('div',null,k),h('div',null,v==null||v===''?h('span',{cls:'muted'},'—'):v));
 add('클래스',u.type);add('영역',u.area);add('코드 줄',fmt(u.loc));add('1단계',pill(u.sp,1));add('2단계',pill(u.bp,2));add('3단계',u.entry?pill(u.lp,3):h('span',{cls:'muted'},'진입점 아님'));
 if(u.entry){add('작업 묶음',u.wu);add('줄기 깊이',u.depth);add('줄기 클래스 수',u.n_classes);add('붙은 XML',u.n_xml)}
 b.append(kv);const same=U.filter(x=>x.type===u.type&&x!==u);if(same.length){b.append(h('h3',null,'같은 클래스의 다른 단위'),unitList(same))}
 if(u.entry&&u.wu!=null){const w=U.filter(x=>x.wu===u.wu&&x!==u);if(w.length)b.append(h('h3',null,'같은 작업 묶음의 다른 진입점'),unitList(w))}
 openDrawer(u.unit,b)}

// ---------- 화면들 ----------
const M=D.metrics||[];const K=D.kpi||{};
function metricTable(stage){const rows=M.filter(m=>!stage||m.stage===stage);
 return table([{k:'stage',t:'단계'},{k:'id',t:'ID',mono:1},{k:'name',t:'항목',w:1},{k:'value',t:'값',w:1},{k:'target',t:'기준'},{k:'verdict',t:'판정',f:r=>badge(r.verdict)}],rows,{search:rows.length>12,limit:100})}

const VIEWS={
overview(){const v=[h('h1',null,'개요'),h('p',{cls:'lead'},'단계별 결과를 한 곳에 모은 화면입니다. 숫자를 누르면 해당 화면으로 갑니다. 값은 도구가 정한 규칙으로 계산한 것이며, 업무상 의미는 사람이 확인해야 합니다.')];
 const g=h('div',{cls:'grid g4'});
 if(has('fnd'))g.append(kpi('Java 파일 / XML 파일',fmt(K.files)+' / '+fmt(K.xml),'클래스 '+fmt(K.types)+' · 메서드 '+fmt(K.methods),0));
 if(has('sp'))g.append(kpi('1단계 구조 패턴',fmt(K.sp_patterns),'덮은 단위 '+pct(K.units_sp,K.units),1));
 if(has('bp'))g.append(kpi('2단계 행위 패턴',fmt(K.bp_patterns),'덮은 단위 '+pct(K.units_bp,K.units),2));
 if(has('lp'))g.append(kpi('3단계 연계 패턴',fmt(K.lp_patterns),'진입점 '+fmt(K.lp_chains)+' · 작업 묶음 '+fmt(K.lp_work_units),3));
 v.push(g);
 if(U.length){const n=U.length;const both=U.filter(u=>u.sp&&u.bp).length,spo=U.filter(u=>u.sp&&!u.bp).length,bpo=U.filter(u=>!u.sp&&u.bp).length,none=n-both-spo-bpo;
  const segs=[['1·2단계 모두',both,'var(--c1)'],['1단계만',spo,'color-mix(in srgb,var(--c1) 45%,transparent)'],['2단계만',bpo,'var(--c2)'],['어느 패턴에도 없음',none,'var(--c0)']];
  const bar=h('div',{cls:'bar'},segs.map(([l,c,col])=>h('span',{style:`width:${100*c/n}%;background:${col}`,title:l+' '+c})));
  v.push(card('비교 단위 덮음 (1단계 ∪ 2단계)',h('p',{cls:'small muted',style:'margin:-4px 0 10px'},'비교 단위 '+fmt(n)+'개 중 1단계 또는 2단계 패턴에 든 단위 '+fmt(K.units_spbp)+'개 ('+pct(K.units_spbp,n)+')'),bar,
   h('div',{cls:'legend'},segs.map(([l,c,col])=>h('span',null,h('i',{style:'background:'+col}),l+' '+fmt(c)+' ('+pct(c,n)+')')))))}
 const fl=h('div',{cls:'flow'});
 const step=(t,n,d,view)=>h('div',{cls:'step',style:'cursor:pointer',on:{click:()=>go(view)}},h('div',{cls:'small muted'},t),h('div',{cls:'n'},n),h('div',{cls:'d'},d));
 fl.append(step('기본','클래스 '+fmt(K.types),'파싱·소속·역할·호출·값 연결','overview'),
  step('1단계 구조',fmt(K.sp_patterns)+'개','코드 모양이 같은 단위 묶음','sp'),
  step('2단계 행위',has('bp')?fmt(K.bp_patterns)+'개':'—','호출 순서가 같은 단위 묶음','bp'),
  step('3단계 연계',has('lp')?fmt(K.lp_patterns)+'개':'—','진입점부터 XML까지 줄기 모양','lp'));
 v.push(card('단계 흐름',fl));
 v.push(card('측정값 (모든 단계)',metricTable()));
 const m=D.meta||{};const kv=h('div',{cls:'kv'});const add=(k,x)=>{if(x)kv.append(h('div',null,k),h('div',{cls:'mono'},x))};
 add('분석 대상',m.root);add('보고서 도구',D.tool);add('기본 단계',m.fnd_version);add('1단계',m.sp_version);add('2단계',m.bp_version);add('3단계',m.lp_version);add('영역 접두어',m.area_prefix);add('영역 수',m.area_groups);
 const vs=[m.fnd_version,m.sp_version,m.bp_version,m.lp_version].filter(Boolean);
 v.push(card('실행 정보',kv,new Set(vs).size>1?note('단계마다 실행한 도구 버전이 다릅니다. 일부 항목(선택 칸·형제 묶음·데이터 항목 등)은 해당 버전 이후에만 나옵니다.'):'',
  h('p',{cls:'small muted'},'자세한 표: ',h('a',{href:'report.md'},'report.md'),' · ',h('a',{href:'pattern/report.md'},'pattern/report.md'),' · ',h('a',{href:'behavior/report.md'},'behavior/report.md'),' · ',h('a',{href:'link/report.md'},'link/report.md'),' · CSV는 각 폴더의 csv/')));
 return v},

sp(){const v=[h('h1',null,'1단계 · 구조 패턴'),h('p',{cls:'lead'},'코드 모양(문장 구조)이 같은 단위를 묶은 결과입니다. 오른쪽 두 열은 같은 패턴 안에서 2단계(호출 순서)가 몇 갈래로 나뉘는지, 진입점이 3단계 어느 패턴에 드는지를 보여 줍니다. 줄을 누르면 자세히 봅니다.')];
 if(D.sp_overview)v.push(card('덮음',table([{k:'item',t:'항목'},{k:'total',t:'전체',num:1},{k:'covered',t:'덮음',num:1},{k:'ratio',t:'비율',num:1,f:r=>(100*r.ratio).toFixed(1)+'%'}],D.sp_overview,{search:false})));
 const rows=(D.sp_patterns||[]).map(p=>{const L=U_SP[p.pattern_id]||[];return Object.assign({},p,{_bp:countBy(L,'bp'),_lp:countBy(L.filter(u=>u.entry),'lp'),_n:L.length})});
 const cols=[{k:'pattern_id',t:'패턴',f:r=>pill(r.pattern_id,1)},{k:'scope',t:'범위'},{k:'members',t:'구성원',num:1},{k:'classes',t:'클래스',num:1},{k:'areas',t:'영역',num:1},{k:'loc',t:'코드 줄',num:1},{k:'quality',t:'품질'}];
 if(has('bp'))cols.push({k:'_bpn',t:'2단계 갈래',num:1,tip:'구성원이 든 2단계 패턴 수(패턴 없음 제외)',sort:r=>r._bp.filter(x=>x[0]).length,f:r=>h('div',{style:'display:flex;gap:8px;align-items:center;justify-content:flex-end'},stack(r._bp.map(([a,n])=>[a??'(없음)',n]),r._n),h('span',null,r._bp.filter(x=>x[0]).length))});
 if(has('lp'))cols.push({k:'_lpn',t:'3단계 패턴',num:1,sort:r=>r._lp.filter(x=>x[0]).length,f:r=>h('div',{style:'display:flex;gap:8px;align-items:center;justify-content:flex-end'},r._lp.length?stack(r._lp.map(([a,n])=>[a??'(없음)',n]),r._lp.reduce((s,x)=>s+x[1],0)):'',h('span',null,r._lp.filter(x=>x[0]).length))});
 v.push(card('구조 패턴 ('+rows.length+')',table(cols,rows,{sort:'members',onRow:r=>openPattern(1,r.pattern_id),extra:r=>r.area_list+' '+r.rep_unit})));
 if(D.sp_uncovered)v.push(card('어느 구조 패턴에도 들지 않은 클래스 ('+fmt(K.sp_uncovered)+')',note('긴 순서로 최대 '+D.sp_uncovered.length+'개. 이유와 비슷한 클래스 수는 1단계 판정 결과입니다.'),
  table([{k:'class_fqn',t:'클래스',mono:1,w:1},{k:'methods',t:'메서드',num:1},{k:'lines',t:'줄',num:1},{k:'reason',t:'이유',w:1},{k:'similar_count',t:'비슷한 클래스',num:1}],D.sp_uncovered,{sort:'lines'})));
 return v},

bp(){const v=[h('h1',null,'2단계 · 행위 패턴'),h('p',{cls:'lead'},'단위 안의 호출 순서(관용구)가 같은 단위를 묶은 결과입니다. 1단계 구성 열은 이 행위 패턴의 단위가 1단계에서 어느 구조 패턴이었는지입니다. 점선 칸은 일부 단위에만 있는 선택 칸, 강조 칸은 반복 덩어리입니다.')];
 const rows=(D.bp_patterns||[]).map(p=>{const L=U_BP[p.pattern_id]||[];return Object.assign({},p,{_sp:countBy(L,'sp'),_n:L.length})});
 v.push(card('행위 패턴 ('+rows.length+')',table([{k:'pattern_id',t:'패턴',f:r=>pill(r.pattern_id,2)},{k:'members',t:'구성원',num:1},{k:'classes',t:'클래스',num:1},{k:'idiom_len',t:'길이',num:1},
  {k:'display',t:'관용구',w:1,f:r=>idiom(r.display||r.idiom,6),sort:r=>r.display||r.idiom},{k:'not_in_sp',t:'1단계에 없던',num:1},
  {k:'_sp',t:'1단계 구성',sort:r=>r._sp.length,f:r=>stack(r._sp.map(([a,n])=>[a??'(없음)',n]),r._n||1)},{k:'family',t:'형제 묶음',num:1}],rows,{sort:'members',onRow:r=>openPattern(2,r.pattern_id),extra:r=>r.idiom})));
 if(D.bp_cross){const sp=D.bp_cross.filter(r=>r.split_candidate);
  v.push(card('1단계 패턴 분할 후보 ('+sp.length+')',note('한 구조 패턴 안에서 호출 순서가 여러 갈래로 나뉜 경우입니다. 갈래가 업무상 다른 처리인지는 확인이 필요합니다.'),
   table([{k:'sp_pattern',t:'1단계 패턴',f:r=>pill(r.sp_pattern,1)},{k:'members',t:'구성원',num:1},{k:'idioms',t:'관용구 수',num:1},{k:'top_share',t:'최다 비율',num:1,f:r=>pct(r.top_share,1)},{k:'entropy',t:'흩어짐',num:1},
    {k:'breakdown',t:'나뉨',sort:r=>r.idioms,f:r=>stack(parseList(r.breakdown),r.members)}],sp,{sort:'members',onRow:r=>openPattern(1,r.sp_pattern)})))}
 if(D.bp_merge&&D.bp_merge.length)v.push(card('1단계 패턴 병합 후보',note('모양은 다르지만 호출 순서가 같은 구조 패턴들입니다.'),table([{k:'group_no',t:'묶음',num:1},{k:'bp_pattern',t:'2단계 패턴',f:r=>pill(r.bp_pattern,2)},{k:'sp_count',t:'1단계 패턴 수',num:1},{k:'sp_patterns',t:'1단계 패턴',w:1,f:r=>h('div',null,parseList(r.sp_patterns).map(x=>pill(x[0].split(' ')[0],1)))}],D.bp_merge,{search:false})));
 if(D.bp_families&&D.bp_families.length)v.push(card('형제 묶음 ('+D.bp_families.length+')',note('공통 호출 순서가 긴 행위 패턴끼리 묶은 것입니다. 다른 부분만 따로 보면 됩니다.'),table([{k:'family_no',t:'묶음',num:1},{k:'patterns',t:'패턴 수',num:1},{k:'units',t:'단위',num:1},{k:'common_len',t:'공통 길이',num:1},{k:'members',t:'패턴',w:1,f:r=>h('div',null,String(r.members||'').split(/;\s*/).filter(Boolean).map(x=>pill(x.split(' ')[0],2)))},{k:'differs',t:'다른 부분',w:1}],D.bp_families,{search:false})));
 const g=h('div',{cls:'grid g2'});
 if(D.bp_blocks&&D.bp_blocks.length)g.append(card('반복 덩어리',table([{k:'block_id',t:'ID',mono:1},{k:'events',t:'호출',w:1,f:r=>idiom(r.events)},{k:'units',t:'단위',num:1},{k:'unit_share',t:'비율',num:1,f:r=>pct(r.unit_share,1)},{k:'occurrences',t:'횟수',num:1}],D.bp_blocks,{search:false})));
 if(D.bp_concerns&&D.bp_concerns.length)g.append(card('공통 관심사 후보',table([{k:'event',t:'호출',mono:1,w:1},{k:'units',t:'단위',num:1},{k:'unit_share',t:'비율',num:1,f:r=>pct(r.unit_share,1)},{k:'verdict',t:'판정'}],D.bp_concerns,{search:false,limit:30})));
 v.push(g);return v},

lp(){const v=[h('h1',null,'3단계 · 연계 패턴'),h('p',{cls:'lead'},'진입 메서드에서 부르는 메서드·XML을 따라간 줄기를 모양으로 묶은 결과입니다. 작업 묶음은 같은 XML·클래스를 함께 쓰는 진입점 묶음, 영향 범위는 여러 줄기가 함께 쓰는 노드입니다.')];
 const g=h('div',{cls:'grid g4'});g.append(kpi('진입점(줄기)',fmt(K.lp_chains),null,3),kpi('연계 패턴',fmt(K.lp_patterns),null,3),kpi('작업 묶음',fmt(K.lp_work_units),'줄기 1개짜리 '+fmt(K.lp_work_single),3));if(K.lp_items!=null)g.append(kpi('데이터 항목',fmt(K.lp_items),'키 접근 값 종류',3));v.push(g);
 const rows=(D.lp_patterns||[]).map(p=>{const L=U_LP[p.pattern_id]||[];return Object.assign({},p,{_sp:countBy(L,'sp'),_bp:countBy(L,'bp'),_n:L.length})});
 const cols=[{k:'pattern_id',t:'패턴',f:r=>pill(r.pattern_id,3)},{k:'members',t:'줄기',num:1},{k:'areas',t:'영역',num:1},{k:'shape',t:'모양',w:1,mono:1},{k:'detail_shapes',t:'세부 모양',num:1},
  {k:'_sp',t:'진입점 1단계',sort:r=>r._sp.length,f:r=>stack(r._sp.map(([a,n])=>[a??'(없음)',n]),r._n||1)}];
 if(has('bp'))cols.push({k:'_bp',t:'진입점 2단계',sort:r=>r._bp.length,f:r=>stack(r._bp.map(([a,n])=>[a??'(없음)',n]),r._n||1)});
 v.push(card('연계 패턴 ('+rows.length+')',table(cols,rows,{sort:'members',onRow:r=>openPattern(3,r.pattern_id),extra:r=>r.roles})));
 if(D.lp_work_units)v.push(card('작업 묶음',note('줄기가 많은 순서. 함께 바꿔야 할 가능성이 있는 진입점 묶음입니다.'),table([{k:'work_unit',t:'묶음',num:1},{k:'chains',t:'줄기',num:1},{k:'classes',t:'클래스',num:1},{k:'xml_files',t:'XML',num:1},{k:'areas',t:'영역 수',num:1},{k:'area_list',t:'영역',w:1},{k:'joined_by',t:'이어 준 자원',w:1,mono:1}],D.lp_work_units,{sort:'chains',limit:100,onRow:r=>{const L=U.filter(u=>u.wu===r.work_unit);const b=h('div',null,h('p',{cls:'small muted'},'이어 준 자원: '+(r.joined_by||'-')),compBlock('1단계',L,'sp',1,'없음'),has('bp')?compBlock('2단계',L,'bp',2,'없음'):'',compBlock('3단계',L,'lp',3,'없음'),h('h3',null,'진입점'),unitList(L));openDrawer('작업 묶음 '+r.work_unit,b)}})));
 if(D.lp_impact)v.push(card('영향 범위',note('여러 줄기가 함께 쓰는 노드(클래스·XML). 바꾸면 영향이 여러 진입점에 미칠 수 있습니다.'),table([{k:'node',t:'노드',mono:1,w:1},{k:'node_kind',t:'종류'},{k:'chains',t:'줄기',num:1},{k:'areas',t:'영역 수',num:1},{k:'work_units',t:'작업 묶음',num:1},{k:'shared',t:'공용',f:r=>r.shared?'예':''}],D.lp_impact,{sort:'chains',limit:100})));
 const g2=h('div',{cls:'grid g2'});
 if(D.lp_items)g2.append(card('데이터 항목',table([{k:'item',t:'항목',mono:1},{k:'chains',t:'줄기',num:1},{k:'areas',t:'영역',num:1},{k:'work_units',t:'작업 묶음',num:1},{k:'contexts',t:'문맥',w:1,mono:1}],D.lp_items,{sort:'chains',limit:50})));
 if(D.lp_contexts)g2.append(card('값 연결 문맥 판정',table([{k:'context',t:'문맥',mono:1,w:1},{k:'sites',t:'호출 수',num:1},{k:'values',t:'값 종류',num:1},{k:'verdict',t:'판정'}],D.lp_contexts,{search:false})));
 v.push(g2);return v},

cross(){const v=[h('h1',null,'교차 보기'),h('p',{cls:'lead'},'같은 단위가 단계마다 어디에 들었는지 맞대어 봅니다. 왼쪽 1단계 구조 패턴마다, 그 구성원이 2단계·3단계에서 어떻게 나뉘는지를 막대로 표시합니다. 막대 색은 패턴별로 다르고, 회색은 해당 단계 패턴이 없는 단위입니다.')];
 if(!U.length){v.push(card(null,h('div',{cls:'empty'},'단위 정보가 없습니다.')));return v}
 const keys=[...new Set(U.map(u=>u.sp))];const rows=keys.map(k=>{const L=U_SP[k]||U.filter(u=>u.sp==null);const E=L.filter(u=>u.entry);
  return {sp:k,n:L.length,_bp:countBy(L,'bp'),_lp:countBy(E,'lp'),ne:E.length,wu:new Set(E.map(u=>u.wu).filter(x=>x!=null)).size,bpn:countBy(L,'bp').filter(x=>x[0]).length}});
 const cols=[{k:'sp',t:'1단계 구조 패턴',f:r=>r.sp?pill(r.sp,1):h('span',{cls:'muted'},'(1단계 패턴 없음)'),sort:r=>r.sp||''},{k:'n',t:'단위',num:1}];
 if(has('bp'))cols.push({k:'bpn',t:'2단계 갈래',num:1},{k:'_bp',t:'2단계로 나뉨',sort:r=>r.bpn,f:r=>stack(r._bp.map(([a,n])=>[a??'(없음)',n]),r.n)});
 if(has('lp'))cols.push({k:'ne',t:'진입점',num:1},{k:'_lp',t:'3단계로 나뉨',sort:r=>r._lp.length,f:r=>r.ne?stack(r._lp.map(([a,n])=>[a??'(없음)',n]),r.ne):h('span',{cls:'muted'},'—')},{k:'wu',t:'작업 묶음',num:1});
 v.push(card('1단계 → 2단계 → 3단계',table(cols,rows,{sort:'n',search:false,limit:300,onRow:r=>r.sp?openPattern(1,r.sp):null})));
 if(has('bp')){const bk=[...new Set(U.map(u=>u.bp).filter(Boolean))];const r2=bk.map(k=>{const L=U_BP[k];const sp=countBy(L,'sp');return {bp:k,n:L.length,sp:sp,spn:sp.filter(x=>x[0]).length,nosp:L.filter(u=>!u.sp).length}}).filter(r=>r.spn>1||r.nosp);
  v.push(card('2단계가 1단계를 넘나드는 경우 ('+r2.length+')',note('호출 순서는 같은데 1단계에서는 여러 구조 패턴으로 나뉘었거나, 1단계 패턴이 없던 단위가 들어온 행위 패턴입니다.'),
   table([{k:'bp',t:'2단계 패턴',f:r=>pill(r.bp,2)},{k:'n',t:'단위',num:1},{k:'spn',t:'1단계 패턴 수',num:1},{k:'nosp',t:'1단계 없음',num:1},{k:'sp',t:'1단계 구성',sort:r=>r.spn,f:r=>stack(r.sp.map(([a,n])=>[a??'(없음)',n]),r.n)}],r2,{sort:'n',search:false,onRow:r=>openPattern(2,r.bp)})))}
 return v},

units(){const v=[h('h1',null,'단위 찾기'),h('p',{cls:'lead'},'비교 단위(메서드) 하나가 단계마다 어느 패턴에 들었는지 한 줄로 봅니다. 위쪽 검색창에서도 찾을 수 있습니다.')];
 const cols=[{k:'unit',t:'단위',mono:1,w:1},{k:'type',t:'클래스',mono:1,w:1},{k:'area',t:'영역'},{k:'loc',t:'줄',num:1},{k:'sp',t:'1단계',f:r=>pill(r.sp,1)}];
 if(has('bp'))cols.push({k:'bp',t:'2단계',f:r=>pill(r.bp,2)});
 if(has('lp'))cols.push({k:'lp',t:'3단계',f:r=>r.entry?pill(r.lp,3):h('span',{cls:'muted small'},'진입점 아님')},{k:'wu',t:'작업 묶음',num:1});
 const t=table(cols,U,{limit:200,ph:'클래스·메서드·영역·패턴 ID',onRow:openUnit});VIEWS._ut=t;v.push(card('비교 단위 ('+fmt(U.length)+')',t));return v}
};

const NAV=[['overview','개요',null],['sp','1단계 구조','sp'],['bp','2단계 행위','bp'],['lp','3단계 연계','lp'],['sep'],['cross','교차 보기',null],['units','단위 찾기',null]];
function navDraw(cur){$('#nav').replaceChildren(...NAV.map(([k,t,need])=>{if(k==='sep')return h('div',{cls:'sep'});const off=need&&!has(need);
 const cnt=k==='sp'?K.sp_patterns:k==='bp'?K.bp_patterns:k==='lp'?K.lp_patterns:k==='units'?K.units:null;
 return h('a',{href:'#'+k,cls:(k===cur?'on':'')+(off?' off':'')},t,h('span',{cls:'st'},off?'없음':cnt!=null?fmt(cnt):''))}))}
let cache={};
function go(k){if(!VIEWS[k]||k.startsWith('_'))k='overview';if(location.hash!=='#'+k)history.replaceState(null,'','#'+k);navDraw(k);
 if(!cache[k])cache[k]=h('div',null,VIEWS[k]());$('#main').replaceChildren(cache[k]);window.scrollTo(0,0)}
window.addEventListener('hashchange',()=>go(location.hash.slice(1)));
$('#gq').addEventListener('keydown',e=>{if(e.key!=='Enter')return;const q=e.target.value.trim();if(!q)return;
 for(const lv of [1,2,3]){const id=Object.keys(P[lv]).find(x=>x===q||shortId(x)===q);if(id){openPattern(lv,id);return}}
 go('units');VIEWS._ut&&VIEWS._ut.setFilter(q)});
(function(){const m=D.meta||{};$('#sub').textContent=[m.root,'단계: '+D.stages.map(s=>({fnd:'기본',sp:'1',bp:'2',lp:'3'})[s]).join('·'),'jexpat '+D.tool].filter(Boolean).join('  ·  ')})();
go(location.hash.slice(1)||'overview');
"""
