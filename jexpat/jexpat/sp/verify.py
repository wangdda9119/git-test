"""합성 정답 대조(SP-1 재현율, SP-2 순도, SP-3 빈칸 정확도)와 selftest."""
import hashlib
import json
import os
import shutil
import tempfile
from collections import Counter, defaultdict


def verify(out, manifest_path, write=True):
    import duckdb
    with open(manifest_path, encoding="utf-8") as fh:
        data = fh.read()
    sha_p = manifest_path + ".sha256"
    sealed = None
    if os.path.exists(sha_p):
        sealed = open(sha_p).read().strip() == hashlib.sha256(data.encode("utf-8")).hexdigest()
    truth = json.loads(data)
    con = duckdb.connect(os.path.join(out, "pattern", "pattern.duckdb"), read_only=True)
    pat_of = {}
    members_of = defaultdict(list)
    for uid, uk, tf, pid in con.execute("select unit_id, unit_key, type_fqn, pattern_id from sp_units where kind='method'").fetchall():
        name = uk.split("#")[2].split("(")[0]
        pat_of[(tf, name)] = pid
    for uid, tf, pid in con.execute("select unit_id, type_fqn, pattern_id from sp_units where pattern_id is not null").fetchall():
        members_of[pid].append((tf, uid.split("#")[2].split("(")[0]))
    mdiff = {}
    for tf, uk, n, det, isrep in con.execute(
            "select u.type_fqn, u.unit_key, d.diff_lines, d.detail, d.is_rep from sp_member_diff d "
            "join sp_units u using(unit_id)").fetchall():
        mdiff[(tf, uk.split("#")[2].split("(")[0])] = (n, det or "", isrep)
    holes = defaultdict(Counter)
    for pid, typ in con.execute("select pattern_id, type from sp_holes").fetchall():
        holes[pid][typ] += 1
    con.close()
    fam_of = {(m["type_fqn"], m["method"]): m["family"] for m in truth["members"]}
    # 가족별 주 패턴
    main = {}
    for fam in truth["families"]:
        c = Counter(pat_of.get((m["type_fqn"], m["method"])) for m in truth["members"] if m["family"] == fam)
        c.pop(None, None)
        main[fam] = c.most_common(1)[0][0] if c else None
    # 패턴별 주 가족
    pfam = {}
    for pid, ms in members_of.items():
        c = Counter(fam_of.get(x) for x in ms)
        c.pop(None, None)
        if c:
            pfam[pid] = c.most_common(1)[0][0]
    rec = Counter()
    tot = Counter()
    rows = []
    for m in truth["members"]:
        pid = pat_of.get((m["type_fqn"], m["method"]))
        ok = pid is not None and pfam.get(pid) == m["family"]
        tot[m["variation"]] += 1
        rec[m["variation"]] += ok
        rows.append((m["family"], m["variation"], m["type_fqn"] + "#" + m["method"], pid or "-", "OK" if ok else "놓침"))
    # SP-7: 다른 줄 세기 정답 대조. 대표가 '이름·값만 다름' 변형일 때, names → 0줄, insert/delete/modify → 1줄이어야 하고
    # 끼운 문장·바꾼 문장 원문이 차이 설명에 그대로 나와야 한다.
    d_ok = Counter()
    d_tot = Counter()
    d_rows = []
    by_fam_rep = {}
    for m in truth["members"]:
        x = mdiff.get((m["type_fqn"], m["method"]))
        if x and x[2]:
            by_fam_rep[m["family"]] = m["variation"]
    for m in truth["members"]:
        x = mdiff.get((m["type_fqn"], m["method"]))
        if x is None or by_fam_rep.get(m["family"]) != "names" or pat_of.get((m["type_fqn"], m["method"])) != main.get(m["family"]):
            continue
        n, det, _ = x
        want = 0 if m["variation"] == "names" else 1
        ok = n == want
        if ok and m.get("changed"):
            ok = "".join(m["changed"].split()) in "".join(det.split())
        if ok and m["variation"] == "delete":
            ok = det.startswith("빠짐")
        d_tot[m["variation"]] += 1
        d_ok[m["variation"]] += ok
        if not ok:
            d_rows.append((m["family"], m["variation"], m["type_fqn"] + "#" + m["method"], n, det.replace("\n", " / ")))
    sp7 = sum(d_ok.values()) / max(1, sum(d_tot.values()))
    sp7_var = {v: d_ok[v] / d_tot[v] for v in sorted(d_tot)}
    sp1 = sum(rec.values()) / max(1, sum(tot.values()))
    per_var = {v: rec[v] / tot[v] for v in sorted(tot)}
    # 순도: 합성 구성원이 들어간 패턴에서 주 가족 비율(잡음 메서드도 불순물로 센다)
    pure = allm = 0
    for pid, fam in pfam.items():
        ms = members_of[pid]
        pure += sum(1 for x in ms if fam_of.get(x) == fam)
        allm += len(ms)
    sp2 = pure / allm if allm else 0.0
    # 빈칸: 가족 정답 빈칸 종류 개수 vs 주 패턴 템플릿 빈칸 종류 개수
    hit = exp = extra = 0
    hrows = []
    for fam, f in truth["families"].items():
        e = Counter(f["slots_folded"]) if "slots_folded" in f else Counter(f["slots"])
        got = holes.get(main[fam], Counter()) if main[fam] else Counter()
        h = sum(min(e[t], got[t]) for t in e)
        hit += h
        exp += sum(e.values())
        extra += sum(max(0, got[t] - e[t]) for t in got)
        hrows.append((fam, main[fam] or "-", dict(e), dict(got), "%d/%d" % (h, sum(e.values()))))
    sp3 = hit / exp if exp else 0.0
    res = {"SP-1": sp1, "SP-1_by_variation": per_var, "SP-2": sp2, "SP-3": sp3, "extra_holes": extra,
           "sealed_ok": sealed, "families": hrows, "rows": rows, "SP-7": sp7, "SP-7_by_variation": sp7_var,
           "SP-7_checked": sum(d_tot.values())}
    res["pass"] = sp1 >= 0.90 and all(v >= 0.80 for v in per_var.values()) and sp2 >= 0.95 and sp3 >= 0.90 and sp7 >= 0.90
    if write:
        L = ["# 합성 정답 대조 결과\n",
             "정답을 알고 만든 가짜 프로젝트에 도구를 돌려, 도구가 찾은 패턴과 정답을 비교한 결과다.\n",
             "| 지표 | 뜻 | 값 | 기준 | 판정 |", "|---|---|---|---|---|",
             "| SP-1 | 심어 둔 패턴 구성원을 맞는 패턴으로 찾은 비율 | %.3f | ≥ 0.90 | %s |" % (sp1, "PASS" if sp1 >= 0.9 else "FAIL")]
        vn = {"names": "이름·값만 다름", "insert": "문장 1개 끼움", "delete": "문장 1개 뺌", "modify": "문장 1개 바꿈"}
        for v, x in per_var.items():
            L.append("| SP-1(%s) | 변형 종류별 찾은 비율 | %.3f | ≥ 0.80 | %s |" % (vn.get(v, v), x, "PASS" if x >= 0.8 else "FAIL"))
        L.append("| SP-2 | 찾은 패턴 안에 다른 것이 섞이지 않은 비율 | %.3f | ≥ 0.95 | %s |" % (sp2, "PASS" if sp2 >= 0.95 else "FAIL"))
        L.append("| SP-3 | 심어 둔 빈칸을 같은 종류로 찾은 비율 | %.3f | ≥ 0.90 | %s |" % (sp3, "PASS" if sp3 >= 0.9 else "FAIL"))
        L.append("| SP-7 | 대표와 다른 줄 수·원문을 맞게 적은 비율(%d개 확인) | %.3f | ≥ 0.90 | %s |" % (
            sum(d_tot.values()), sp7, "PASS" if sp7 >= 0.9 else "FAIL"))
        for v, x in sp7_var.items():
            L.append("| SP-7(%s) | 기대: %s | %.3f | - | INFO |" % (vn.get(v, v), "0줄 다름" if v == "names" else "1줄 다름 + 그 문장 원문", x))
        L.append("| 참고 | 정답에 없는 빈칸 수 | %d | - | INFO |" % extra)
        L.append("| 참고 | 정답표 봉인 해시 일치 | %s | 일치 | %s |" % (sealed, "PASS" if sealed else "확인 불가" if sealed is None else "FAIL"))
        L.append("\n※ SP-3: 바로 이어서 같은 모양으로 반복되는 문장은 도구가 1줄로 접으므로(반복 접기) 정답 빈칸도 1번만 센다.")
        L.append("\n## 가족별 빈칸\n\n| 가족 | 찾은 패턴 | 정답 빈칸 | 찾은 빈칸 | 일치 |\n|---|---|---|---|---|")
        for r in hrows:
            L.append("| %s | %s | %s | %s | %s |" % r)
        if d_rows:
            L.append("\n## SP-7 어긋난 것\n\n| 가족 | 변형 | 메서드 | 센 줄 수 | 설명 |\n|---|---|---|---|---|")
            for r in d_rows:
                L.append("| %s | %s | %s | %d | %s |" % tuple(str(x).replace("|", "\\|") if isinstance(x, str) else x for x in r))
        miss = [r for r in rows if r[4] != "OK"]
        if miss:
            L.append("\n## 놓친 구성원\n\n| 가족 | 변형 | 메서드 | 배정된 패턴 |\n|---|---|---|---|")
            for r in miss:
                L.append("| %s | %s | %s | %s |" % r[:4])
        L.append("\n종합: **%s**" % ("PASS" if res["pass"] else "FAIL"))
        p = os.path.join(out, "pattern", "selftest.md")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("\n".join(L) + "\n")
        res["report"] = p
    return res


def _gen_folders(root):
    """업무 폴더 점검용 합성 소스. 폴더·확장자 이름은 모두 임의.
    정답: 업무 폴더 = ord, pay, dlv, cst, adm, misc / 틀 A = {ord, pay, dlv}(api·core·res + .qmap, ord는 core/impl 더 가짐),
    틀 B = {cst, adm}(api·core) / misc(하위 폴더 없음)는 틀 없음 / 테스트 폴더는 세지 않음."""
    def w(rel, text):
        p = os.path.join(root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)

    def cls(rel, pkg, name, body="return p;"):
        w(rel, "package %s;\npublic class %s {\n    public Object run(Object p) {\n        Object a = p;\n"
               "        Object b = a;\n        %s\n    }\n}\n" % (pkg, name, body))
    base = "app/src/main/java/zz/shop/"
    for biz, mod in (("ord", "app"), ("pay", "app"), ("dlv", "app"), ("cst", "app"), ("adm", "adm")):
        b = (base if mod == "app" else "adm/src/main/java/zz/shop/") + biz + "/"
        pk = "zz.shop." + biz
        N = biz.capitalize()
        cls(b + "core/%sCore.java" % N, pk + ".core", N + "Core")
        cls(b + "api/%sApi.java" % N, pk + ".api", N + "Api", "return new %s.core.%sCore().run(b);" % (pk, N))
        if biz in ("ord", "pay", "dlv"):
            w(b + "res/%sApi.qmap" % N, "<?xml version=\"1.0\"?>\n<qmap><q id=\"run\">x</q></qmap>\n")
    cls(base + "ord/core/impl/OrdImpl.java", "zz.shop.ord.core.impl", "OrdImpl")
    cls("app/src/main/java/zz/misc/Misc.java", "zz.misc", "Misc")
    cls("app/src/test/java/zz/shop/ord/api/OrdApiTest.java", "zz.shop.ord.api", "OrdApiTest")
    # 평평한 모듈: 역할 하위 폴더 없이 업무 폴더에 거래 클래스만 둠. 'lnd' 이름이 서로 다른 부모 3곳에 따로 되풀이됨(역할 아님).
    # 거래 틀 P(반복)·Q(예외)를 심는다. 정답 틀: {kx/lnd, ky/lnd}(P만), {kw/crd, kv/crd}(Q만), kz/lnd(P+Q)는 혼자.
    P = ("java.util.List<Object> r = new java.util.ArrayList<>();\n        for (Object x : (java.util.List<?>) p) {\n"
         "            if (x != null) {\n                r.add(x);\n            }\n        }\n        String k = \"%s\";\n"
         "        r.add(k);\n        return r;")
    Q = ("Object v = null;\n        try {\n            v = ((java.util.Map<?, ?>) p).get(\"%s\");\n"
         "        } catch (RuntimeException e) {\n            v = e.getMessage();\n        }\n"
         "        if (v == null) {\n            v = \"D\";\n        }\n        return v;")
    fb = "web/src/main/java/yy/web/"
    plan = {"kx/lnd": "PPP", "ky/lnd": "PP", "kz/lnd": "PQ", "kw/crd": "QQ", "kv/crd": "QQ"}
    n = 0
    for d, kinds in plan.items():
        for kd in kinds:
            n += 1
            nm = "Tx%02d" % n
            pk = "yy.web." + d.replace("/", ".")
            w(fb + d + "/" + nm + ".java", "package %s;\npublic class %s {\n    public Object run(Object p) {\n        %s\n    }\n}\n"
              % (pk, nm, (P if kd == "P" else Q) % ("K%d" % n)))
    pre = "app/src/main/java/zz/"
    return {"folders": {pre + "shop/ord", pre + "shop/pay", pre + "shop/dlv", pre + "shop/cst",
                        "adm/src/main/java/zz/shop/adm", pre + "misc"} | {fb + d for d in plan},
            "groups": [{pre + "shop/ord", pre + "shop/pay", pre + "shop/dlv"},
                       {pre + "shop/cst", "adm/src/main/java/zz/shop/adm"},
                       {fb + "kx/lnd", fb + "ky/lnd"}, {fb + "kw/crd", fb + "kv/crd"}],
            "none": {pre + "misc", fb + "kz/lnd"}}


def verify_folders(out, ans):
    import duckdb
    con = duckdb.connect(os.path.join(out, "pattern", "pattern.duckdb"), read_only=True)
    rows = con.execute("select folder, folder_pattern from sp_folders").fetchall()
    con.close()
    got = dict(rows)
    by = defaultdict(set)
    for f, p in rows:
        if p:
            by[p].add(f)
    R = {"SP-F1": set(got) == ans["folders"],
         "SP-F2": sorted(map(sorted, by.values())) == sorted(map(sorted, ans["groups"])),
         "SP-F3": all(got.get(f, "x") is None for f in ans["none"])}
    R["_F"] = {"folders": sorted(got), "groups": sorted(map(sorted, by.values()))}
    return R


def selftest(cfg, workdir=None, keep=False, quiet=True, seed=None):
    from ..pipeline import run as fnd_run
    from .inject import generate
    from .run import run as sp_run
    tmp = workdir or tempfile.mkdtemp(prefix="jexpat_selftest_")
    corpus = os.path.join(tmp, "corpus")
    out = os.path.join(tmp, "out")
    manifest = os.path.join(tmp, "answer", "manifest.json")
    shutil.rmtree(corpus, ignore_errors=True)
    shutil.rmtree(out, ignore_errors=True)
    generate(corpus, manifest, seed=seed or cfg["pattern"]["seed"])
    fnd_run(corpus, out, cfg["fnd"], jobs=1, quiet=quiet)
    sp_run(out, cfg, quiet=quiet)
    res = verify(out, manifest)
    # 업무 폴더 점검(따로 만든 작은 소스)
    fc, fo = os.path.join(tmp, "corpus_folders"), os.path.join(tmp, "out_folders")
    shutil.rmtree(fc, ignore_errors=True)
    shutil.rmtree(fo, ignore_errors=True)
    ans = _gen_folders(fc)
    fnd_run(fc, fo, cfg["fnd"], jobs=1, quiet=quiet)
    sp_run(fo, cfg, quiet=quiet)
    FR = verify_folders(fo, ans)
    res.update({k: v for k, v in FR.items()})
    res["pass"] = res["pass"] and FR["SP-F1"] and FR["SP-F2"] and FR["SP-F3"]
    with open(res["report"], "a", encoding="utf-8") as fh:
        fh.write("\n## 업무 폴더(합성)\n\n| 지표 | 뜻 | 값 |\n|---|---|---|\n")
        for k, nm in (("SP-F1", "업무 폴더를 정답대로 찾음(역할 폴더 건너뜀, 모듈 반복 경로·테스트 폴더 제외, 따로 되풀이되는 업무 이름은 역할 아님)"),
                      ("SP-F2", "배치가 같은 폴더끼리, 평평한 폴더는 세부 틀 구성이 같은 것끼리 같은 틀"),
                      ("SP-F3", "배치도 세부 틀도 없는 폴더·구성이 다른 폴더는 틀 없음")):
            fh.write("| %s | %s | %s |\n" % (k, nm, "PASS" if FR[k] else "FAIL"))
        if not all(FR[k] for k in ("SP-F1", "SP-F2", "SP-F3")):
            fh.write("\n상세: %s\n" % (FR["_F"],))
        fh.write("\n종합(업무 폴더 포함): **%s**\n" % ("PASS" if res["pass"] else "FAIL"))
    res["workdir"] = tmp
    if not keep and workdir is None:
        rep = open(res["report"], encoding="utf-8").read()
        shutil.rmtree(tmp, ignore_errors=True)
        res["report_text"] = rep
    return res
