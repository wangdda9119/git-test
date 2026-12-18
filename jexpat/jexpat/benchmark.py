"""범용 테스트: 여러 프레임워크의 공개 코드로 기본·패턴 단계를 돌려 같은 기준으로 점검·비교한다.

  jexpat bench fetch            corpora.yaml의 저장소를 고정 커밋으로 받기(git 필요)
  jexpat bench run              전체 실행(코퍼스마다 2회: 결정성 확인) + 합성 정답 selftest
  jexpat bench run --only egov  일부만
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

import yaml

from .pipeline import run as fnd_run
from .sp.run import run as sp_run
from .bp.run import run as bp_run
from .lp.run import run as lp_run
from .asset.run import run as as_run
from .cy.run import run as cy_run

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bench_data")


def load(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def fetch(cdir, only):
    os.makedirs(cdir, exist_ok=True)
    for c in load("corpora.yaml"):
        if only and c["name"] not in only:
            continue
        d = os.path.join(cdir, c["name"])
        if os.path.isdir(d):
            print("[%s] 이미 있음: %s" % (c["name"], d))
            continue
        print("[%s] 받는 중 %s @ %s" % (c["name"], c["repo"], c["commit"][:10]))
        os.makedirs(d)
        for cmd in (["git", "init", "-q"], ["git", "remote", "add", "origin", c["repo"]],
                    ["git", "fetch", "-q", "--depth", "1", "origin", c["commit"]],
                    ["git", "checkout", "-q", "FETCH_HEAD"]):
            subprocess.run(cmd, cwd=d, check=True)


SUMMARY = [
    ("Java", "select count(*) from files where kind='java'"),
    ("XML", "select count(*) from files where kind='xml'"),
    ("타입", "select count(*) from types"),
    ("단위", "select count(*) from methods where is_unit"),
    ("호출", "select count(*) from calls"),
    ("EXT?", "select round(avg(case when recv_type like 'EXT?%' then 1.0 else 0 end), 3) from calls"),
    ("FW·JDK 호출 비율", "select round(avg(case when recv_origin in ('FW','JDK') then 1.0 else 0 end), 3) from calls"),
    ("외부(EXT) 호출 비율", "select round(avg(case when recv_origin = 'EXT' then 1.0 else 0 end), 3) from calls"),
    ("COM(최상위)", "select count(*) from types where origin='COM' and \"outer\" is null and not is_anon"),
    ("역할 어휘", "select count(*) from vocab_role"),
    ("영역 깊이", "select value from run_info where key='area_depth'"),
    ("영역 판정", "select value from run_info where key='area_how'"),
    ("키 컨테이너", "select count(distinct type) from key_containers"),
    ("값 연결 규칙(채택)", "select count(*) from link_rules where status='ADOPTED'"),
    ("값 연결 행", "select count(*) from value_links"),
    ("클래스↔XML", "select count(*) from class_xml_links"),
    ("패턴 수", "select count(*) from p.sp_patterns"),
    ("행위 패턴 수", "select count(*) from b.bp_patterns"),
    ("행위 패턴 단위", "select count(*) from b.bp_units where bp_pattern is not null"),
    ("공통 관심사", "select count(*) from b.bp_concerns where verdict='공통 관심사'"),
    ("연계: 진입점(줄기)", "select count(*) from l.lp_chains"),
    ("연계 패턴 수", "select count(*) from l.lp_patterns"),
    ("연계 패턴에 든 줄기", "select count(*) from l.lp_chains where lp_pattern is not null"),
    ("작업 묶음(줄기 2개 이상)", "select count(*) from l.lp_work_units where chains >= 2"),
    ("진입점 근거 없음", "select count(*) from l.lp_chains where evidence = '근거 없음'"),
    ("화면과 이어진 진입점", "select count(*) from l.lp_chains where screens is not null and screens <> ''"),
    ("값 연결 문맥 자원/키", "select sum(case when verdict='자원 지정' then 1 else 0 end) || '/' || "
                         "sum(case when verdict like '키 접근%' then 1 else 0 end) from l.lp_link_contexts"),
    ("패턴(여러 영역)", "select count(*) from p.sp_patterns where scope='M'"),
    ("클래스 모양 수", "select count(*) from p.sp_shapes"),
]


def _cmp(v, op, th):
    return {">=": v >= th, "<=": v <= th, "==": v == th, ">": v > th, "<": v < th}[op]


def _hashes(o):
    h = json.load(open(os.path.join(o, "table_hashes.json"), encoding="utf-8"))
    hp = json.load(open(os.path.join(o, "pattern", "table_hashes.json"), encoding="utf-8"))
    h.update({"pattern." + k: v for k, v in hp.items()})
    hb = json.load(open(os.path.join(o, "behavior", "table_hashes.json"), encoding="utf-8"))
    h.update({"behavior." + k: v for k, v in hb.items()})
    hl = json.load(open(os.path.join(o, "link", "table_hashes.json"), encoding="utf-8"))
    h.update({"link." + k: v for k, v in hl.items()})
    ha = json.load(open(os.path.join(o, "asset", "table_hashes.json"), encoding="utf-8"))
    h.update({"asset." + k: v for k, v in ha.items()})
    hc = os.path.join(o, "cycle", "table_hashes.json")
    if os.path.exists(hc):
        h.update({"cycle." + k: v for k, v in json.load(open(hc, encoding="utf-8")).items()})
    return h


def run_all(cdir, out, only, jobs, base_cfg):
    import duckdb
    corpora = load("corpora.yaml")
    checks = load("checks.yaml")
    os.makedirs(out, exist_ok=True)
    rows, summ, notes = [], {}, []
    for c in corpora:
        name = c["name"]
        if only and name not in only:
            continue
        root = os.path.join(cdir, name)
        if not os.path.isdir(root):
            print("[%s] 코퍼스 없음(%s) - 건너뜀. fetch 하거나 압축을 풀어 두십시오." % (name, root))
            continue
        import copy
        cfg = copy.deepcopy(base_cfg)
        for k, v in (c.get("set") or {}).items():
            sec, key = k.split(".", 1) if "." in k else ("fnd", k)
            cfg[sec][key] = v
        o1, o2 = os.path.join(out, name), os.path.join(out, name + "_rerun")
        for o in (o1, o2):
            shutil.rmtree(o, ignore_errors=True)
        print("[%s] 1차 실행" % name, flush=True)
        t0 = time.time()
        try:
            fnd_run(root, o1, cfg["fnd"], jobs=jobs, quiet=True)
            sp_run(o1, cfg, quiet=True)
            bp_run(o1, cfg, quiet=True)
            lp_run(o1, cfg, quiet=True)
            as_run(o1, cfg, quiet=True)
            cy_run(o1, cfg, quiet=True)
        except Exception as e:  # 한 코퍼스 실패가 전체를 멈추지 않게
            rows.append((name, "G-RUN", "실행 오류", "gate", repr(e)[:200], "", "FAIL", ""))
            continue
        sec = time.time() - t0
        print("[%s] 2차 실행(결정성)" % name, flush=True)
        fnd_run(root, o2, cfg["fnd"], jobs=1, quiet=True)
        sp_run(o2, cfg, quiet=True)
        bp_run(o2, cfg, quiet=True)
        lp_run(o2, cfg, quiet=True)
        as_run(o2, cfg, quiet=True)
        cy_run(o2, cfg, quiet=True)
        from .report_html import build as html_build, content_key
        r1, r2 = html_build(o1), html_build(o2)
        same = bool(r1 and r2) and content_key(o1) == content_key(o2)
        rows.append((name, "G-R", "통합 보고서 report.html 생성, 2회 내용 동일(처리 시간이 든 측정값 제외)", "gate",
                     "동일" if same else ("없음" if not (r1 and r2) else "다름"), "동일", "PASS" if same else "FAIL", ""))
        h1, h2 = _hashes(o1), _hashes(o2)
        diff = sorted(k for k in h1 if h1[k] != h2.get(k))
        rows.append((name, "G0", "결정성: 2회 실행(병렬 %d / 단일) 기본·패턴·행위·연계·추가 분석·사이클 표 해시 동일" % jobs, "gate",
                     "동일" if not diff else "다름: " + ",".join(diff), "동일", "PASS" if not diff else "FAIL", ""))
        shutil.rmtree(o2, ignore_errors=True)
        con = duckdb.connect(os.path.join(o1, "fnd.duckdb"), read_only=True)
        con.execute("ATTACH '%s' AS p (READ_ONLY)" % os.path.join(o1, "pattern", "pattern.duckdb").replace("\\", "/").replace("'", "''"))
        con.execute("ATTACH '%s' AS b (READ_ONLY)" % os.path.join(o1, "behavior", "behavior.duckdb").replace("\\", "/").replace("'", "''"))
        con.execute("ATTACH '%s' AS l (READ_ONLY)" % os.path.join(o1, "link", "link.duckdb").replace("\\", "/").replace("'", "''"))
        for ck in checks:
            ap = ck.get("applies", "all")
            if ap != "all" and name not in ap:
                continue
            try:
                v = con.execute(ck["sql"]).fetchone()[0]
            except Exception as e:
                rows.append((name, ck["id"], ck["name"], ck["level"], "SQL 오류: %s" % str(e)[:120], "", "ERROR", ""))
                continue
            if ck["level"] == "info":
                verdict, th = "INFO", ""
            elif v is None:
                verdict, th = "N/A(대상 없음)", "%s %s" % (ck["op"], ck["threshold"])
            else:
                verdict = "PASS" if _cmp(float(v), ck["op"], float(ck["threshold"])) else "FAIL"
                th = "%s %s" % (ck["op"], ck["threshold"])
            vs = "" if v is None else (("%.4f" % v) if isinstance(v, float) else str(v))
            rows.append((name, ck["id"], ck["name"], ck["level"], vs, th, verdict, ck.get("note", "")))
        s = {k: con.execute(q).fetchone()[0] for k, q in SUMMARY}
        s["실행(초)"] = round(sec, 1)
        summ[name] = s
        con.close()
    # 합성 정답 대조(어느 코드에도 맞추지 않은 가짜 프로젝트)
    from .sp.verify import selftest
    print("[selftest] 합성 정답 대조", flush=True)
    try:
        r = selftest(base_cfg, workdir=os.path.join(out, "_selftest"), quiet=True)
        for k, nm, th in (("SP-1", "합성: 심은 패턴 구성원을 찾은 비율", 0.90), ("SP-2", "합성: 패턴 순도", 0.95),
                          ("SP-7", "합성: 대표와 다른 줄 수·원문을 맞게 적은 비율", 0.90),
                          ("SP-3", "합성: 빈칸을 같은 종류로 찾은 비율", 0.90)):
            rows.append(("selftest", k, nm, "gate", "%.4f" % r[k], ">= %s" % th, "PASS" if r[k] >= th else "FAIL", ""))
        for k, nm in (("SP-F1", "합성: 업무 폴더 찾기"), ("SP-F2", "합성: 폴더 틀 묶기"), ("SP-F3", "합성: 하위 폴더 없는 폴더 틀 없음")):
            if k in r:
                rows.append(("selftest", k, nm, "gate", str(bool(r[k])), "True", "PASS" if r[k] else "FAIL", ""))
        for v, x in r["SP-1_by_variation"].items():
            rows.append(("selftest", "SP-1:" + v, "합성: 변형 '%s' 찾은 비율" % v, "gate", "%.4f" % x, ">= 0.8",
                         "PASS" if x >= 0.8 else "FAIL", ""))
        summ["selftest"] = {}
    except Exception as e:
        rows.append(("selftest", "S-RUN", "selftest 실행", "gate", repr(e)[:200], "", "FAIL", ""))
        summ["selftest"] = {}
    from .bp.verify import selftest as bp_selftest
    print("[selftest] 2단계 합성 정답 대조", flush=True)
    try:
        r = bp_selftest(base_cfg, workdir=os.path.join(out, "_bp_selftest"), quiet=True)
        for k, nm, op, th in (("BP-1", "합성: 모양만 다른 변형의 같은 관용구 귀속", ">=", 0.85),
                              ("BP-2", "합성: 순서만 바꾼 변형 분리", ">=", 0.90),
                              ("BP-3a", "합성: 심은 공통 관심사 판정", ">=", 0.90),
                              ("BP-3b", "합성: 업무 호출 오판정", "<=", 0.05),
                              ("BP-5", "합성: 병합 후보 정밀도", ">=", 0.70),
                              ("BP-8", "합성: 갈래 구분", ">=", 1.0),
                              ("BP-9", "합성: 선택 구간 한 관용구", ">=", 0.90),
                              ("BP-9m", "합성: 선택 칸 표시", ">=", 1.0)):
            v = r[k]
            if v is None:
                rows.append(("selftest", k, nm, "gate", "후보 없음", "%s %s" % (op, th), "N/A(대상 없음)", ""))
            else:
                rows.append(("selftest", k, nm, "gate", "%.4f" % v, "%s %s" % (op, th),
                             "PASS" if _cmp(v, op, th) else "FAIL", ""))
    except Exception as e:
        rows.append(("selftest", "B-RUN", "2단계 selftest 실행", "gate", repr(e)[:200], "", "FAIL", ""))
    from .lp.verify import selftest as lp_selftest
    print("[selftest] 3단계 합성 정답 대조", flush=True)
    try:
        r = lp_selftest(base_cfg, workdir=os.path.join(out, "_lp_selftest"), quiet=True)
        for k, nm, op, th in (("LP-1", "합성: 줄기 정확도", ">=", 0.90),
                              ("LP-2", "합성: 키 접근 XML 섞임", "<=", 0.05),
                              ("LP-3r", "합성: 같은 가족 같은 연계 패턴", ">=", 0.90),
                              ("LP-3p", "합성: 연계 패턴 순도", ">=", 0.95),
                              ("LP-4", "합성: 작업 묶음 일치", ">=", 0.95),
                              ("LP-6p", "합성: 화면 연결 정밀도", ">=", 0.95),
                              ("LP-6r", "합성: 화면 연결 재현율", ">=", 0.90),
                              ("LP-6d", "합성: 근거 없는 메서드 표시", ">=", 0.90),
                              ("LP-6l", "합성: 근거 있는 진입점 오표시", "<=", 0.05),
                              ("LP-7", "합성: 데이터 항목 일치", ">=", 0.90)):
            if r[k] is None:
                rows.append(("selftest", k, nm, "gate", "대상 없음", "%s %s" % (op, th), "N/A(대상 없음)", ""))
                continue
            rows.append(("selftest", k, nm, "gate", "%.4f" % r[k], "%s %s" % (op, th),
                         "PASS" if _cmp(r[k], op, th) else "FAIL", ""))
    except Exception as e:
        rows.append(("selftest", "L-RUN", "3단계 selftest 실행", "gate", repr(e)[:200], "", "FAIL", ""))
    from .asset.verify import selftest as as_selftest
    print("[selftest] 추가 분석 합성 정답 대조", flush=True)
    try:
        r = as_selftest(base_cfg, workdir=os.path.join(out, "_as_selftest"), quiet=True)
        for k, nm, op, th in (("AS-T1", "합성: SQL 찾기 재현율", ">=", 1.0), ("AS-T1n", "합성: 사람 문장을 SQL로 본 수", "<=", 0),
                              ("AS-T2", "합성: 테이블·동작 일치", ">=", 1.0), ("AS-T3", "합성: SQL-메서드 잇기", ">=", 1.0),
                              ("AS-T4", "합성: 진입점 CRUD 일치", ">=", 1.0), ("AS-T5", "합성: 라이브러리 점검", ">=", 1.0),
                              ("AS-T6", "합성: 복잡도 일치", ">=", 1.0), ("AS-T7", "합성: 닿지 않는 메서드 찾기", ">=", 1.0),
                              ("AS-T7f", "합성: 근거 있는·접근자 메서드 오표시", "<=", 0),
                              ("AS-T8", "합성: 외부 연동 찾기", ">=", 1.0), ("AS-T9", "합성: 약어 사전 일치", ">=", 1.0)):
            v = float(r[k])
            rows.append(("selftest", k, nm, "gate", "%.4f" % v, "%s %s" % (op, th),
                         "PASS" if _cmp(v, op, th) else "FAIL", ""))
        for k, nm in (("AS-X1", "합성: 다른 확장자 XML·주석 시작 SQL"), ("AS-X2", "합성: 같은 이름 파일 SQL로만 잇기"),
                      ("AS-X3", "합성: 조각 끼워 넣기·자식 먼저 SQL"), ("AS-X4", "합성: 안에 든 SQL 따로 세기"),
                      ("AS-X5", "합성: 인코딩 선언 틀린 XML"), ("AS-X6", "합성: 깨진 XML 부분 읽음"),
                      ("AS-P1", "합성: 팀 프로필 고르기"), ("AS-P2", "합성: 정의 항목↔메서드 잇기"),
                      ("AS-P3", "합성: 정의 파일 필드·레이아웃·머리 주석"), ("AS-P4", "합성: 표지 모자라면 프로필 안 고름")):
            if k in r:
                rows.append(("selftest", k, nm, "gate", str(bool(r[k])), "True", "PASS" if r[k] else "FAIL", ""))
    except Exception as e:
        rows.append(("selftest", "A-RUN", "추가 분석 selftest 실행", "gate", repr(e)[:200], "", "FAIL", ""))
    from .cy.verify import selftest as cy_selftest
    print("[selftest] 업무 사이클 합성 정답 대조", flush=True)
    try:
        r = cy_selftest(base_cfg, workdir=os.path.join(out, "_cy_selftest"), quiet=True)
        for k, nm in (("CY-1", "합성: 사이클 단계(진입→호출→자원→SQL)"), ("CY-2", "합성: 사이클 틀 묶기"),
                      ("CY-3", "합성: 폴더 틀(사이클 기준)"), ("CY-4", "합성: 자원 종류 표지")):
            rows.append(("selftest", k, nm, "gate", str(bool(r[k])), "True", "PASS" if r[k] else "FAIL", ""))
    except Exception as e:
        rows.append(("selftest", "C-RUN", "업무 사이클 selftest 실행", "gate", repr(e)[:200], "", "FAIL", ""))
    write_report(out, rows, summ, corpora)
    return 0 if all(r[6] not in ("FAIL", "ERROR") for r in rows) else 1


def write_report(out, rows, summ, corpora):
    import csv
    with open(os.path.join(out, "bench_results.csv"), "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["corpus", "id", "check", "level", "value", "threshold", "verdict", "note"])
        w.writerows(rows)
    names = list(summ)
    L = ["# 범용 테스트 결과(기본 + 1·2·3단계)\n"]
    L.append("## 코퍼스\n")
    L.append("| 이름 | 프레임워크 | 커밋 | 라이선스 |\n|---|---|---|---|")
    for c in corpora:
        if c["name"] in summ:
            L.append("| %s | %s | `%s` | %s |" % (c["name"], c["framework"], c["commit"][:10], c["license"]))
    L.append("\n## 판정 요약\n")
    L.append("| 코퍼스 | gate 통과 | oracle 통과 | 실패 항목 |\n|---|---|---|---|")
    for n in names:
        rs = [r for r in rows if r[0] == n]
        g = [r for r in rs if r[3] == "gate"]
        o = [r for r in rs if r[3] == "oracle" and not r[6].startswith("N/A")]
        fails = [r[1] for r in rs if r[6] in ("FAIL", "ERROR")]
        L.append("| %s | %d/%d | %d/%d | %s |" % (n, sum(r[6] == "PASS" for r in g), len(g),
                                               sum(r[6] == "PASS" for r in o), len(o), ", ".join(fails) or "-"))
    L.append("\n## 점검 상세\n")
    ids = []
    for r in rows:
        if r[1] not in ids:
            ids.append(r[1])
    L.append("| ID | 점검 | 기준 | " + " | ".join(names) + " |")
    L.append("|---|---|---|" + "---|" * len(names))
    for i in ids:
        rs = {r[0]: r for r in rows if r[1] == i}
        any_r = next(iter(rs.values()))
        cells = []
        for n in names:
            r = rs.get(n)
            cells.append("-" if r is None else ("%s %s" % (r[4], "" if r[6] == "INFO" else r[6])).strip())
        L.append("| %s | %s | %s | %s |" % (i, any_r[2] + (" ※" if any_r[7] else ""), any_r[5], " | ".join(cells)))
    nts = sorted({(r[1], r[7]) for r in rows if r[7]})
    for i, n in nts:
        L.append("\n※ %s: %s" % (i, n))
    L.append("\n## 코퍼스 비교\n")
    L.append("| 항목 | " + " | ".join(names) + " |")
    L.append("|---|" + "---|" * len(names))
    for k in [k for k, _ in SUMMARY] + ["실행(초)"]:
        L.append("| %s | %s |" % (k, " | ".join(str(summ[n].get(k, "-")) for n in names)))
    p = os.path.join(out, "bench_report.md")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    i0 = next(i for i, x in enumerate(L) if "## 판정 요약" in x)
    i1 = next(i for i, x in enumerate(L) if "## 점검 상세" in x)
    print("\n".join(L[i0:i1]))
    print("보고서: %s" % p)
