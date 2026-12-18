"""업무 사이클 합성 정답 대조(selftest). 지어낸 이름(zz.*, ext.base.*)만 쓰고 특정 프레임워크를 흉내 내지 않는다.

합성 소스
  계층형 업무 폴더 4개(zz/biz/a1~a4): web/XCtl → service/XSvc(인터페이스) → service/impl/XSvcImpl → dao/XDao → 업무별 쿼리 XML
    진입 메서드 2개: list(조회 → SELECT), save(저장 → INSERT). 쿼리 XML은 업무마다 따로 둔 폴더(res/q/a1 …)에 있다.
  평평한 업무 폴더 6개(zz/tx/t1~t6): 거래 클래스마다 진입 메서드 run 하나(소스 밖 ext.base.Task 상속).
    t1~t3: run → 조회 쿼리(공용 폴더 res/def/DQ, 파일 하나에 쿼리 하나)
    t4~t6: run → 메시지 정의(공용 폴더 res/def/MQ), SQL 없음
  자원 종류: 업무마다 따로 둔 쿼리 폴더(a1 …)는 루트 태그만, 여러 업무가 함께 쓰는 DQ·MQ는 폴더 이름으로 나와야 한다.
  기타 폴더(zz/misc/m1): 서로 다른 일을 하는 진입점 1개(틀 없음 기대)
CY-1 사이클 단계: 계층형 진입점의 단계에 정답 클래스(Ctl·SvcImpl·Dao)·쿼리 XML·SQL 종류가 모두 있음
CY-2 사이클 틀: 같은 가족(계층 조회 / 계층 저장 / 거래 조회 / 거래 메시지) 진입점끼리 같은 틀, 다른 가족은 다른 틀
CY-3 폴더 틀: {a1~a4}, {t1~t3}, {t4~t6} 가 각각 한 폴더 틀, m1은 틀 없음
CY-4 자원 종류: 공용 폴더 DQ·MQ는 '폴더(루트)', 업무별 쿼리 폴더는 '(루트)'로 나옴
"""
import os
import shutil
import tempfile

BIZ = ["a1", "a2", "a3", "a4"]
TXA, TXB = ["t1", "t2", "t3"], ["t4", "t5", "t6"]
TAB = {"a1": "T_ORD", "a2": "T_PAY", "a3": "T_DLV", "a4": "T_CST"}


def _w(root, rel, text):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(text)


def generate(root):
    J = "src/main/java/zz"
    truth = {"entries": {}, "folders": {}}
    for b in BIZ:
        B = b.upper()
        pk = "zz.biz.%s" % b
        _w(root, "%s/biz/%s/web/%sCtl.java" % (J, b, B), """package %s.web;

import ext.base.Bag;
import %s.service.%sSvc;

public class %sCtl {
    private %sSvc svc;

    public Object list(Bag in) {
        Object r = svc.list(in);
        in.put("out", r);
        return r;
    }

    public Object save(Bag in) {
        int n = svc.save(in);
        in.put("cnt", n);
        return n;
    }
}
""" % (pk, pk, B, B, B))
        _w(root, "%s/biz/%s/service/%sSvc.java" % (J, b, B), """package %s.service;

import ext.base.Bag;

public interface %sSvc {
    Object list(Bag in);
    int save(Bag in);
}
""" % (pk, B))
        _w(root, "%s/biz/%s/service/impl/%sSvcImpl.java" % (J, b, B), """package %s.service.impl;

import ext.base.Bag;
import %s.service.%sSvc;
import %s.dao.%sDao;

public class %sSvcImpl implements %sSvc {
    private %sDao dao;

    public Object list(Bag in) {
        return dao.selectList(in);
    }

    public int save(Bag in) {
        return dao.insert(in);
    }
}
""" % (pk, pk, B, pk, B, B, B, B))
        _w(root, "%s/biz/%s/dao/%sDao.java" % (J, b, B), """package %s.dao;

import ext.base.Bag;
import ext.base.Db;

public class %sDao {
    private Db db;

    public Object selectList(Bag in) {
        return db.list("%s_LIST", in);
    }

    public int insert(Bag in) {
        return db.exec("%s_INS", in);
    }
}
""" % (pk, B, B, B))
        _w(root, "src/main/res/q/%s/%s.xml" % (b, B), """<?xml version="1.0" encoding="UTF-8"?>
<queries>
  <query id="%s_LIST">SELECT K, V FROM %s WHERE K = :k</query>
  <query id="%s_INS">INSERT INTO %s (K, V) VALUES (:k, :v)</query>
</queries>
""" % (B, TAB[b], B, TAB[b]))
        truth["entries"]["zz.biz.%s.web.%sCtl#list" % (b, B)] = {
            "fam": "L", "classes": ["%s.web.%sCtl" % (pk, B), "%s.service.impl.%sSvcImpl" % (pk, B), "%s.dao.%sDao" % (pk, B)],
            "xml": "src/main/res/q/%s/%s.xml" % (b, B), "sql": "SELECT"}
        truth["entries"]["zz.biz.%s.web.%sCtl#save" % (b, B)] = {
            "fam": "S", "classes": ["%s.web.%sCtl" % (pk, B), "%s.service.impl.%sSvcImpl" % (pk, B), "%s.dao.%sDao" % (pk, B)],
            "xml": "src/main/res/q/%s/%s.xml" % (b, B), "sql": "INSERT"}
        truth["folders"]["%s/biz/%s" % (J, b)] = "FB"
    n = 0
    for grp, fam in ((TXA, "TQ"), (TXB, "TM")):
        for t in grp:
            for k in range(2):
                n += 1
                cn = "Tx%s%02d" % (t.upper(), k)
                qid = "%s_%s_%02d" % ("DQ" if fam == "TQ" else "MQ", t.upper(), k)
                if fam == "TQ":
                    body = """        String a = in.get("KEY");
        Object r = db.list("%s", a);
        in.put("out", r);
        return r;""" % qid
                    xml = """<?xml version="1.0" encoding="UTF-8"?>
<def><query id="%s">SELECT A, B FROM T_TX%02d WHERE A = :a</query></def>
""" % (qid, n)
                    rel = "src/main/res/def/DQ/%s.xml" % qid
                else:
                    body = """        String a = in.get("KEY");
        Object r = msg.send("%s", a);
        in.put("out", r);
        return r;""" % qid
                    xml = """<?xml version="1.0" encoding="UTF-8"?>
<def><message id="%s"><field name="A" len="10"/></message></def>
""" % qid
                    rel = "src/main/res/def/MQ/%s.xml" % qid
                _w(root, "%s/tx/%s/%s.java" % (J, t, cn), """package zz.tx.%s;

import ext.base.Bag;
import ext.base.Db;
import ext.base.Msg;
import ext.base.Task;

public class %s extends Task {
    private Db db;
    private Msg msg;

    @Override
    public Object run(Bag in) {
%s
    }
}
""" % (t, cn, body))
                _w(root, rel, xml)
                truth["entries"]["zz.tx.%s.%s#run" % (t, cn)] = {"fam": fam, "classes": ["zz.tx.%s.%s" % (t, cn)],
                                                                   "xml": rel, "sql": "SELECT" if fam == "TQ" else None}
            truth["folders"]["%s/tx/%s" % (J, t)] = "F" + fam
    _w(root, "%s/misc/m1/Odd.java" % J, """package zz.misc.m1;

import ext.base.Bag;
import ext.base.Db;

public class Odd {
    private Db db;

    public Object work(Bag in) {
        for (int i = 0; i < 3; i++) {
            in.put("i" + i, i);
        }
        return db.exec("ODD_ONE", in);
    }
}
""")
    _w(root, "src/main/res/misc/Odd.xml", """<?xml version="1.0" encoding="UTF-8"?>
<other><step id="ODD_ONE">UPDATE T_ODD SET V = 1</step></other>
""")
    truth["folders"]["%s/misc/m1" % J] = None
    return truth


def verify(out, truth):
    import duckdb
    con = duckdb.connect(os.path.join(out, "cycle", "cycle.duckdb"), read_only=True)
    cyc = {}
    for eu, cp in con.execute("select entry_unit, cycle_pattern from cy_cycles").fetchall():
        p = eu.split("#")
        cyc["%s#%s" % (p[1], p[2].split("(")[0])] = (eu, cp)
    steps = {}
    for eu, kind, node, lb in con.execute("select entry_unit, kind, node, label from cy_steps").fetchall():
        steps.setdefault(eu, []).append((kind, node, lb))
    meth_cls = {}
    for eu, L in steps.items():
        meth_cls[eu] = {n.split("#")[1] for k, n, _ in L if k in ("진입", "호출")}
    fpat = dict(con.execute("select folder, folder_pattern from cy_folders").fetchall())
    rk = {n: lb for k, n, lb in con.execute("select kind, node, label from cy_steps where kind = '자원'").fetchall()}
    con.close()
    E = truth["entries"]
    ok1, bad1 = 0, []
    for k, e in E.items():
        if k not in cyc:
            bad1.append("%s 사이클 없음" % k)
            continue
        eu = cyc[k][0]
        L = steps.get(eu, [])
        good = set(e["classes"]) <= meth_cls.get(eu, set()) and any(kd == "자원" and n == e["xml"] for kd, n, _ in L) \
            and (e["sql"] is None or any(kd == "SQL" and lb == e["sql"] for kd, n, lb in L))
        ok1 += good
        if not good:
            bad1.append("%s 단계 %s" % (k, sorted((kd, lb) for kd, n, lb in L)))
    keys = sorted(k for k in E if k in cyc)
    same_ok = diff_ok = same_n = diff_n = 0
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            pa, pb = cyc[a][1], cyc[b][1]
            if E[a]["fam"] == E[b]["fam"]:
                same_n += 1
                same_ok += bool(pa) and pa == pb
            else:
                diff_n += 1
                diff_ok += not (pa and pa == pb)
    want = {}
    for f, g in truth["folders"].items():
        if g:
            want.setdefault(g, set()).add(f)
    got = {}
    for f, p in fpat.items():
        if p:
            got.setdefault(p, set()).add(f)
    ok3 = sorted(map(sorted, want.values())) == sorted(map(sorted, got.values())) and all(
        fpat.get(f) is None for f, g in truth["folders"].items() if g is None)
    want4 = {e["xml"]: ("DQ(def)" if "/DQ/" in e["xml"] else "MQ(def)" if "/MQ/" in e["xml"] else "(queries)")
             for e in E.values()}
    ok4 = sum(1 for x, w in want4.items() if rk.get(x) == w)
    r = {"CY-1": ok1 == len(E), "CY-2": same_ok == same_n and diff_ok == diff_n, "CY-3": ok3, "CY-4": ok4 == len(want4),
         "detail": {"CY-1": "%d/%d" % (ok1, len(E)), "CY-1 bad": bad1[:5],
                    "CY-2": "같은 가족 같은 틀 %d/%d, 다른 가족 다른 틀 %d/%d" % (same_ok, same_n, diff_ok, diff_n),
                    "CY-4": "%d/%d" % (ok4, len(want4)),
                    "CY-3": "정답 %s / 결과 %s" % (sorted(map(sorted, want.values())), sorted(map(sorted, got.values())))}}
    r["pass"] = r["CY-1"] and r["CY-2"] and r["CY-3"] and r["CY-4"]
    return r


def selftest(cfg, workdir=None, quiet=True):
    from ..asset.run import run as as_run
    from ..pipeline import run as fnd_run
    from ..sp.run import run as sp_run
    from .run import run as cy_run
    tmp = workdir or tempfile.mkdtemp(prefix="jexpat_cy_selftest_")
    corpus, out = os.path.join(tmp, "corpus"), os.path.join(tmp, "out")
    shutil.rmtree(corpus, ignore_errors=True)
    shutil.rmtree(out, ignore_errors=True)
    truth = generate(corpus)
    import copy
    cfg = copy.deepcopy(cfg)
    cfg["fnd"]["min_values"] = 3  # 합성 소스는 작아서 값 연결 문맥 기준(값 종류 수)만 낮춘다
    fnd_run(corpus, out, cfg["fnd"], jobs=1, quiet=quiet)
    sp_run(out, cfg, quiet=quiet)
    as_run(out, cfg, quiet=quiet)
    cy_run(out, cfg, quiet=quiet)
    r = verify(out, truth)
    L = ["# 업무 사이클 selftest", "", "| 지표 | 뜻 | 결과 | 값 |", "|---|---|---|---|"]
    for k, nm in (("CY-1", "사이클 단계: 진입 → 부르는 클래스 → 자원 파일 → SQL 종류가 정답과 같음"),
                  ("CY-2", "같은 가족 진입점은 같은 사이클 틀, 다른 가족은 다른 틀"),
                  ("CY-3", "업무 폴더가 사이클 틀 구성대로 묶임(기타 폴더는 틀 없음)"),
                  ("CY-4", "자원 종류: 여러 업무가 함께 쓰는 폴더는 폴더 이름, 업무별 폴더는 루트 태그만")):
        L.append("| %s | %s | %s | %s |" % (k, nm, "PASS" if r[k] else "FAIL", r["detail"][k]))
    if r["detail"]["CY-1 bad"]:
        L += ["", "CY-1 어긋난 것: " + "; ".join(r["detail"]["CY-1 bad"])]
    L += ["", "판정: %s" % ("PASS" if r["pass"] else "FAIL")]
    r["report_text"] = "\n".join(L)
    if workdir is None:
        shutil.rmtree(tmp, ignore_errors=True)
    return r
