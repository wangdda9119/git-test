"""3단계 합성 정답 대조와 selftest.
LP-1 줄기 정확도: 정답 거래의 줄기가 정답 클래스·XML과 같은 비율(여러 영역 공용 클래스·XML은 있어도 되고 없어도 됨)
LP-2 키 접근 배제: 항목 이름 정의 XML이 줄기에 섞인 비율
LP-3 패턴 묶기: 같은 가족 줄기가 같은 연계 패턴에 든 비율 / 패턴 안에 다른 가족이 섞이지 않은 비율 / 가족마다 다른 패턴
LP-4 작업 묶음: 거래 두 개씩 짝지어, 같은 모듈이면 같은 묶음·다른 모듈이면 다른 묶음인 비율
LP-6 진입점 근거·화면: 화면 연결 정밀도·재현율, 근거 없게 심은 메서드의 '근거 없음' 표시, 근거 있는 진입점의 오표시
LP-7 데이터 항목: 거래 줄기의 항목 이름 목록이 정답(닿는 메서드가 꺼내는 항목 이름)과 같은 비율
(F4 가족은 이름 끝 단어가 제각각이라 표지 규칙이 이름만 보면 LP-3a가 떨어진다)
"""
import hashlib
import json
import os
import shutil
import tempfile
from collections import Counter, defaultdict


def verify(out, manifest_path):
    import duckdb
    with open(manifest_path, encoding="utf-8") as fh:
        data = fh.read()
    sha_p = manifest_path + ".sha256"
    sealed = open(sha_p).read().strip() == hashlib.sha256(data.encode("utf-8")).hexdigest() if os.path.exists(sha_p) else None
    truth = json.loads(data)
    con = duckdb.connect(os.path.join(out, "link", "link.duckdb"), read_only=True)
    rows = {}
    for eu, et, lp, wu, cls, xs, com, ev, scr in con.execute(
            "select entry_unit, entry_type, lp_pattern, work_unit, classes, xml_files, com_classes, evidence, screens "
            "from lp_chains").fetchall():
        name = eu.rsplit("#", 1)[-1].split("(")[0]
        rows[(et, name)] = {"lp": lp, "wu": wu, "classes": set(filter(None, (cls or "").split("; "))) | set(
            filter(None, (com or "").split("; "))), "xml": set(filter(None, (xs or "").split("; "))),
            "ev": ev or "", "screens": set(filter(None, (scr or "").split("; ")))}
    items = defaultdict(set)
    for eu, it in con.execute("select entry_unit, item from lp_data_items").fetchall():
        items[eu].add(it)
    for eu, et in con.execute("select entry_unit, entry_type from lp_chains").fetchall():
        rows[(et, eu.rsplit("#", 1)[-1].split("(")[0])]["items"] = items.get(eu, set())
    con.close()
    shared = set(truth["shared_classes"])
    E = truth["entries"]
    ok1, miss = 0, []
    key_in = 0
    for e in E:
        r = rows.get((e["type_fqn"], e["method"]))
        if r is None:
            miss.append((e["module"], "%s#%s" % (e["type_fqn"], e["method"]), "줄기 없음"))
            continue
        good_c = (r["classes"] - shared) == set(e["classes"])
        sx = set(truth.get("shared_xml", []))
        good_x = (r["xml"] - {truth["key_xml"]} - sx) == set(e["xml"])
        if good_c and good_x:
            ok1 += 1
        else:
            why = []
            if not good_c:
                why.append("클래스 +%s -%s" % (sorted(r["classes"] - shared - set(e["classes"])),
                                               sorted(set(e["classes"]) - r["classes"])))
            if not good_x:
                why.append("XML +%s -%s" % (sorted(r["xml"] - {truth["key_xml"]} - sx - set(e["xml"])),
                                           sorted(set(e["xml"]) - r["xml"])))
            miss.append((e["module"], "%s#%s" % (e["type_fqn"], e["method"]), "; ".join(why)))
        key_in += truth["key_xml"] in r["xml"]
    lp1 = ok1 / len(E)
    lp2 = key_in / len(E)
    fam_lp = defaultdict(Counter)
    lp_fam = defaultdict(Counter)
    for e in E:
        r = rows.get((e["type_fqn"], e["method"]))
        lp = r["lp"] if r else None
        fam_lp[e["family"]][lp] += 1
        if lp:
            lp_fam[lp][e["family"]] += 1
    main = {}
    rec_ok = 0
    for f, c in fam_lp.items():
        cc = Counter({k: v for k, v in c.items() if k})
        main[f] = cc.most_common(1)[0][0] if cc else None
        rec_ok += cc[main[f]] if main[f] else 0
    lp3r = rec_ok / len(E)
    lp3p = sum(c.most_common(1)[0][1] for c in lp_fam.values()) / max(sum(sum(c.values()) for c in lp_fam.values()), 1)
    distinct = len({m for m in main.values() if m}) == len(main)
    pairs = ok4 = same_n = same_ok = diff_n = diff_ok = 0
    for i in range(len(E)):
        for j in range(i + 1, len(E)):
            a, b = rows.get((E[i]["type_fqn"], E[i]["method"])), rows.get((E[j]["type_fqn"], E[j]["method"]))
            same = E[i]["module"] == E[j]["module"]
            got = a is not None and b is not None and a["wu"] == b["wu"]
            pairs += 1
            ok4 += got == same
            if same:
                same_n += 1
                same_ok += got
            else:
                diff_n += 1
                diff_ok += not got
    lp4 = ok4 / max(pairs, 1)
    # LP-6 진입점 근거·화면
    want = {((e["type_fqn"], e["method"]), f) for e in E for f in e.get("screens", [])}
    dead = truth.get("dead", [])
    known = [(e["type_fqn"], e["method"]) for e in E] + [(d["type_fqn"], d["method"]) for d in dead]
    got = {(k, f) for k in known if k in rows for f in rows[k]["screens"]}
    s_tp = len(want & got)
    lp6p = s_tp / len(got) if got else None
    lp6r = s_tp / len(want) if want else None
    dead_ok = sum(1 for d in dead if rows.get((d["type_fqn"], d["method"]), {}).get("ev") == "근거 없음")
    live_bad = sum(1 for e in E if rows.get((e["type_fqn"], e["method"]), {}).get("ev") == "근거 없음")
    lp6d = dead_ok / len(dead) if dead else None
    lp6l = live_bad / len(E)
    it_ok, it_bad = 0, []
    for e in E:
        r = rows.get((e["type_fqn"], e["method"]))
        got_i = r["items"] if r else set()
        if got_i == set(e.get("items", [])):
            it_ok += 1
        else:
            it_bad.append((e["module"], "%s#%s" % (e["type_fqn"], e["method"]),
                           "항목 +%s -%s" % (sorted(got_i - set(e["items"])), sorted(set(e["items"]) - got_i))))
    lp7 = it_ok / len(E)
    miss += it_bad
    ok6 = (lp6p is None or lp6p >= 0.95) and (lp6r is None or lp6r >= 0.9) and (lp6d is None or lp6d >= 0.9) and lp6l <= 0.05
    res = {"pass": ok6 and lp1 >= 0.9 and lp2 <= 0.05 and lp3r >= 0.9 and lp3p >= 0.95 and distinct and lp4 >= 0.95 and lp7 >= 0.9,
           "LP-1": lp1, "LP-2": lp2, "LP-3r": lp3r, "LP-3p": lp3p, "LP-4": lp4,
           "LP-6p": lp6p, "LP-6r": lp6r, "LP-6d": lp6d, "LP-6l": lp6l, "LP-7": lp7}
    pf = lambda ok: "PASS" if ok else "FAIL"
    L = ["# 3단계 selftest (합성 정답 대조)\n", "| ID | 항목 | 값 | 기준 | 판정 |", "|---|---|---|---|---|"]
    L.append("| LP-1 | 거래 줄기가 정답 클래스·XML과 같은 비율 | %.3f (%d/%d) | ≥ 0.90 | %s |" % (lp1, ok1, len(E), pf(lp1 >= 0.9)))
    L.append("| LP-2 | 항목 이름 정의 XML(키 접근)이 줄기에 섞인 비율 | %.3f (%d/%d) | ≤ 0.05 | %s |" % (lp2, key_in, len(E), pf(lp2 <= 0.05)))
    L.append("| LP-3a | 같은 가족 줄기가 가족의 주 연계 패턴에 든 비율 | %.3f | ≥ 0.90 | %s |" % (lp3r, pf(lp3r >= 0.9)))
    L.append("| LP-3b | 연계 패턴 안에서 주 가족 비율 | %.3f | ≥ 0.95 | %s |" % (lp3p, pf(lp3p >= 0.95)))
    L.append("| LP-3c | 가족마다 주 연계 패턴이 다름 | %s | 예 | %s |" % ("예" if distinct else "아니오", pf(distinct)))
    L.append("| LP-4 | 거래 짝: 같은 모듈↔같은 작업 묶음 일치 비율 | %.3f (%d/%d) | ≥ 0.95 | %s |" % (lp4, ok4, pairs, pf(lp4 >= 0.95)))
    L.append("| LP-4(같은 모듈) | 같은 모듈 짝이 같은 묶음 | %d/%d | - | INFO |" % (same_ok, same_n))
    L.append("| LP-4(다른 모듈) | 다른 모듈 짝이 다른 묶음 | %d/%d | - | INFO |" % (diff_ok, diff_n))
    f3 = lambda v: "-" if v is None else "%.3f" % v
    L.append("| LP-6a | 화면 연결 정밀도(찾은 화면→진입점 중 정답) | %s (%d/%d) | ≥ 0.95 | %s |" % (
        f3(lp6p), s_tp, len(got), pf(lp6p is None or lp6p >= 0.95)))
    L.append("| LP-6b | 화면 연결 재현율(심은 화면→진입점 중 찾은 것) | %s (%d/%d) | ≥ 0.90 | %s |" % (
        f3(lp6r), s_tp, len(want), pf(lp6r is None or lp6r >= 0.9)))
    L.append("| LP-6c | 근거 없게 심은 메서드를 '근거 없음'으로 적은 비율 | %s (%d/%d) | ≥ 0.90 | %s |" % (
        f3(lp6d), dead_ok, len(dead), pf(lp6d is None or lp6d >= 0.9)))
    L.append("| LP-6d | 근거를 심은 진입점을 '근거 없음'으로 잘못 적은 비율 | %.3f (%d/%d) | ≤ 0.05 | %s |" % (
        lp6l, live_bad, len(E), pf(lp6l <= 0.05)))
    L.append("| LP-7 | 거래 줄기의 데이터 항목이 정답과 같은 비율 | %.3f (%d/%d) | ≥ 0.90 | %s |" % (lp7, it_ok, len(E), pf(lp7 >= 0.9)))
    L.append("| 참고 | 공용 코드 조회 XML이 든 줄기 | %d/%d | - | INFO |" % (
        sum(1 for e in E if rows.get((e["type_fqn"], e["method"])) and set(truth.get("shared_xml", [])) & rows[(e["type_fqn"], e["method"])]["xml"]), len(E)))
    L.append("| 참고 | 정답표 봉인 해시 일치 | %s | 일치 | %s |" % (sealed, "PASS" if sealed else "확인 불가" if sealed is None else "FAIL"))
    L.append("\n## 가족별 주 연계 패턴\n\n| 가족 | 주 연계 패턴 |\n|---|---|")
    for f in sorted(main):
        L.append("| %s | %s |" % (f, main[f] or "-"))
    if miss:
        L.append("\n## 어긋난 줄기\n\n| 모듈 | 진입 메서드 | 차이 |\n|---|---|---|")
        L += ["| %s | %s | %s |" % m for m in miss]
    L.append("\n종합: **%s**" % pf(res["pass"]))
    p = os.path.join(out, "link", "selftest.md")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    res["report"] = p
    res["report_text"] = "\n".join(L)
    return res


def selftest(cfg, workdir=None, quiet=True, seed=None):
    from ..pipeline import run as fnd_run
    from .inject import generate
    from .run import run as lp_run
    tmp = workdir or tempfile.mkdtemp(prefix="jexpat_lp_selftest_")
    corpus = os.path.join(tmp, "corpus")
    out = os.path.join(tmp, "out")
    manifest = os.path.join(tmp, "answer", "manifest.json")
    shutil.rmtree(corpus, ignore_errors=True)
    shutil.rmtree(out, ignore_errors=True)
    generate(corpus, manifest, seed=seed or cfg["link"]["seed"])
    fnd_run(corpus, out, cfg["fnd"], jobs=1, quiet=quiet)
    lp_run(out, cfg, quiet=quiet)
    res = verify(out, manifest)
    if workdir is None:
        shutil.rmtree(tmp, ignore_errors=True)
    return res
