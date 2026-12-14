"""2단계 합성 정답 대조(BP-1 행위 동일 귀속, BP-2 순서 구분, BP-3 공통 관심사, BP-5 병합 후보 정밀도, BP-8 갈래 구분,
BP-9 선택 구간: 구성원 절반에만 있는 구간이 갈래로 나뉘지 않고 한 주 관용구에 들며 그 관용구에 선택 칸이 표시됨)와 selftest."""
import hashlib
import json
import os
import shutil
import tempfile
from collections import Counter, defaultdict

SAME = ("plain", "extra", "expr", "wrap")
VN = {"plain": "그대로", "extra": "문장 1개 끼움", "expr": "선언·대입 나눔", "wrap": "try/catch로 감쌈", "swap": "호출 순서 바꿈"}


def _key(uid):
    p = uid.split("#")
    return p[1], p[2].split("(")[0]


def verify(out, manifest_path):
    import duckdb
    with open(manifest_path, encoding="utf-8") as fh:
        data = fh.read()
    sha_p = manifest_path + ".sha256"
    sealed = open(sha_p).read().strip() == hashlib.sha256(data.encode("utf-8")).hexdigest() if os.path.exists(sha_p) else None
    truth = json.loads(data)
    con = duckdb.connect(os.path.join(out, "behavior", "behavior.duckdb"), read_only=True)
    bp, sp = {}, {}
    for uid, b, s in con.execute("select unit_id, bp_pattern, sp_pattern from bp_units").fetchall():
        bp[_key(uid)] = b
        sp[_key(uid)] = s
    conc = {r[0]: r[1] for r in con.execute("select event, verdict from bp_concerns").fetchall()}
    nopt = dict(con.execute("select pattern_id, optional from bp_patterns").fetchall())
    merges = []
    for (sps,) in con.execute("select sp_patterns from bp_merge order by group_no").fetchall():
        names = sorted(x.split(" (", 1)[0] for x in sps.split("; ") if x)
        merges += [(a, b) for i, a in enumerate(names) for b in names[i + 1:]]
    con.close()
    fam_of = {(m["type_fqn"], m["method"]): m["family"] for m in truth["members"]}
    group = {f: v["group"] for f, v in truth["families"].items()}
    main = {}
    for fam in truth["families"]:
        c = Counter(bp.get((m["type_fqn"], m["method"])) for m in truth["members"]
                    if m["family"] == fam and m["variation"] == "plain")
        c.pop(None, None)
        main[fam] = c.most_common(1)[0][0] if c else None
    ok1, n1, ok2, n2 = Counter(), Counter(), 0, 0
    miss = []
    for m in truth["members"]:
        k = (m["type_fqn"], m["method"])
        b = bp.get(k)
        if m["variation"] in SAME:
            good = b is not None and b == main[m["family"]]
            n1[m["variation"]] += 1
            ok1[m["variation"]] += good
        else:
            good = b != main[m["family"]] or main[m["family"]] is None
            n2 += 1
            ok2 += good
        if not good:
            miss.append((m["family"], VN[m["variation"]], "%s#%s" % k, b or "-", main[m["family"]] or "-"))
    bp1 = sum(ok1.values()) / max(sum(n1.values()), 1)
    bp2 = ok2 / max(n2, 1)
    inj = truth["concerns"]
    bp3a = sum(1 for e in inj if conc.get(e) == "공통 관심사") / len(inj)
    biz = [e for e in conc if e not in inj]
    bp3b = sum(1 for e in biz if conc[e] == "공통 관심사") / len(biz) if biz else 0.0
    # SP 패턴의 주 가족
    sp_fam = defaultdict(Counter)
    for k, s in sp.items():
        if s and k in fam_of:
            sp_fam[s][fam_of[k]] += 1
    major = {s: c.most_common(1)[0][0] for s, c in sp_fam.items()}
    good_m = [(a, b) for a, b in merges if a in major and b in major and major[a] != major[b]
              and group[major[a]] == group[major[b]]]
    bp5 = len(good_m) / len(merges) if merges else None  # 후보가 없으면 정밀도는 정의되지 않는다
    sp_ready = {g: sum(1 for s in major.values() if group[s] == g) for g in set(group.values())}
    want_groups = {g for g in group.values() if list(group.values()).count(g) > 1}
    found_groups = {group[major[a]] for a, b in good_m}
    br = truth.get("branches", [])
    bok = sum(1 for a, b in br if main.get(a) and main.get(b) and main[a] != main[b])
    bp8 = bok / len(br) if br else None
    o_ok = o_n = 0
    o_main = {}
    for fam in truth.get("optional", []):
        ms = [m for m in truth["members"] if m["family"] == fam and m["variation"] in SAME]
        c = Counter(bp.get((m["type_fqn"], m["method"])) for m in ms)
        c.pop(None, None)
        top = c.most_common(1)[0][0] if c else None
        o_main[fam] = top
        o_n += len(ms)
        o_ok += sum(1 for m in ms if top and bp.get((m["type_fqn"], m["method"])) == top)
    bp9 = o_ok / o_n if o_n else None
    bp9m = all(o_main[f] and nopt.get(o_main[f], 0) > 0 for f in o_main) if o_main else None
    ok9 = bp9 is None or (bp9 >= 0.9 and bp9m)
    res = {"pass": ok9 and bp1 >= 0.85 and bp2 >= 0.9 and bp3a >= 0.9 and bp3b <= 0.05 and (bp5 is None or bp5 >= 0.7)
           and (bp8 is None or bp8 >= 1.0),
           "BP-1": bp1, "BP-2": bp2, "BP-3a": bp3a, "BP-3b": bp3b, "BP-5": bp5, "BP-8": bp8, "BP-9": bp9, "BP-9m": 1.0 if bp9m else 0.0 if bp9m is not None else None}
    L = ["# 2단계 selftest (합성 정답 대조)\n", "| ID | 항목 | 값 | 기준 | 판정 |", "|---|---|---|---|---|"]
    pf = lambda ok: "PASS" if ok else "FAIL"
    L.append("| BP-1 | 순서는 같고 모양만 다른 변형이 같은 주 관용구에 든 비율 | %.3f | ≥ 0.85 | %s |" % (bp1, pf(bp1 >= 0.85)))
    for v in SAME:
        if n1[v]:
            L.append("| BP-1(%s) | 변형별 | %.3f (%d/%d) | - | INFO |" % (VN[v], ok1[v] / n1[v], ok1[v], n1[v]))
    L.append("| BP-2 | 호출 순서만 바꾼 변형이 원본과 다른 주 관용구로 갈린 비율 | %.3f (%d/%d) | ≥ 0.90 | %s |" % (bp2, ok2, n2, pf(bp2 >= 0.9)))
    L.append("| BP-3a | 심은 공통 관심사 호출을 공통 관심사로 판정한 비율 | %.3f | ≥ 0.90 | %s |" % (bp3a, pf(bp3a >= 0.9)))
    L.append("| BP-3b | 업무 호출(단위 %s 이상 등장)을 공통 관심사로 잘못 판정한 비율 | %.3f (%d종 중) | ≤ 0.05 | %s |" % (
        "20%", bp3b, len(biz), pf(bp3b <= 0.05)))
    if bp5 is None:
        L.append("| BP-5 | 병합 후보 묶음 안 SP 쌍 중 실제로 같은 행위(모양만 다른 가족)인 쌍 | 후보 0쌍 | ≥ 0.70 | 판정 불가 |")
    else:
        L.append("| BP-5 | 병합 후보 묶음 안 SP 쌍 중 실제로 같은 행위(모양만 다른 가족)인 쌍 | %.3f (%d/%d) | ≥ 0.70 | %s |" % (
            bp5, len(good_m), len(merges), pf(bp5 >= 0.7)))
    if bp8 is not None:
        L.append("| BP-8 | 호출 하나만 다른 갈래 짝이 서로 다른 주 관용구로 갈린 비율 | %.3f (%d/%d) | = 1.00 | %s |" % (
            bp8, bok, len(br), pf(bp8 >= 1.0)))
    if bp9 is not None:
        L.append("| BP-9 | 선택 구간 가족(절반에만 구간 있음)이 한 주 관용구에 든 비율 | %.3f (%d/%d) | ≥ 0.90 | %s |" % (
            bp9, o_ok, o_n, pf(bp9 >= 0.9)))
        L.append("| BP-9m | 그 주 관용구에 선택 칸이 표시됨 | %s | 예 | %s |" % ("예" if bp9m else "아니오", pf(bp9m)))
    L.append("| 참고 | 심어 둔 병합 짝 중 찾은 것 | %d/%d | - | INFO |" % (len(found_groups), len(want_groups)))
    for g in sorted(want_groups):
        if g not in found_groups:
            L.append("| 참고 | 짝 %s: 1단계가 짝 가족을 각각 패턴으로 묶은 수 | %d/2 | 2/2여야 후보가 나올 수 있음 | INFO |" % (
                g, min(sp_ready.get(g, 0), 2)))
    L.append("| 참고 | 정답표 봉인 해시 일치 | %s | 일치 | %s |" % (sealed, "PASS" if sealed else "확인 불가" if sealed is None else "FAIL"))
    L.append("\n## 가족별 주 관용구\n\n| 가족 | 주 관용구(그대로 변형의 최다) |\n|---|---|")
    for f in truth["families"]:
        L.append("| %s | %s |" % (f, main[f] or "-"))
    if miss:
        L.append("\n## 어긋난 구성원\n\n| 가족 | 변형 | 메서드 | 배정된 행위 패턴 | 가족 주 관용구 |\n|---|---|---|---|---|")
        L += ["| %s | %s | %s | %s | %s |" % r for r in miss]
    L.append("\n종합: **%s**" % pf(res["pass"]))
    p = os.path.join(out, "behavior", "selftest.md")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    res["report"] = p
    res["report_text"] = "\n".join(L)
    return res


def selftest(cfg, workdir=None, quiet=True, seed=None):
    from ..pipeline import run as fnd_run
    from ..sp.run import run as sp_run
    from .inject import generate
    from .run import run as bp_run
    tmp = workdir or tempfile.mkdtemp(prefix="jexpat_bp_selftest_")
    corpus = os.path.join(tmp, "corpus")
    out = os.path.join(tmp, "out")
    manifest = os.path.join(tmp, "answer", "manifest.json")
    shutil.rmtree(corpus, ignore_errors=True)
    shutil.rmtree(out, ignore_errors=True)
    generate(corpus, manifest, seed=seed or 20261209)
    fnd_run(corpus, out, cfg["fnd"], jobs=1, quiet=quiet)
    sp_run(out, cfg, quiet=quiet)
    bp_run(out, cfg, quiet=quiet)
    res = verify(out, manifest)
    if workdir is None:
        shutil.rmtree(tmp, ignore_errors=True)
    return res
