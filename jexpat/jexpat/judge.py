"""label-sample / score / sensitivity: 사람 판정과 민감도(FND-2,3,4,6)."""
import csv
import json
import os
import random
from collections import Counter

FMT = "utf-8-sig"


def _read(path):
    with open(path, encoding=FMT, newline="") as fh:
        return list(csv.DictReader(fh))


def _write(path, head, rows):
    with open(path, "w", encoding=FMT, newline="") as fh:
        w = csv.writer(fh)
        w.writerow(head)
        w.writerows(rows)


def _cfg(out):
    info = {r["key"]: r["value"] for r in _read(os.path.join(out, "csv", "run_info.csv"))}
    return json.loads(info["config"]), info


def label_sample(out):
    cfg, info = _cfg(out)
    rnd = random.Random(cfg["seed"])
    types = [r for r in _read(os.path.join(out, "csv", "types.csv"))
             if r["is_anon"] == "false" and r["is_local"] == "false" and r["is_dup"] == "false" and not r["outer"]]
    types.sort(key=lambda r: r["fqn"])
    top = sorted(types, key=lambda r: (-(float(r["com_score"] or 0)), r["fqn"]))[:cfg["sample_top"]]
    topset = {r["fqn"] for r in top}
    rest = [r for r in types if r["fqn"] not in topset]
    pick = top + rnd.sample(rest, min(cfg["sample_random"], len(rest)))
    rnd.shuffle(pick)
    d = os.path.join(out, "labels")
    os.makedirs(d, exist_ok=True)
    rows = [(i + 1, r["fqn"], r["path"], r["line"], r["superclass_raw"], r["interfaces"], r["annotations"], "", "", "")
            for i, r in enumerate(pick)]
    _write(os.path.join(d, "class_labels.csv"),
           ["no", "fqn", "path", "line", "superclass", "interfaces", "annotations", "label_origin", "label_role",
            "memo"], rows)
    # 연결 표본: 값 연결 + 클래스↔XML
    vl = _read(os.path.join(out, "csv", "value_links.csv"))
    seen, vls = set(), []
    for r in vl:
        k = (r["unit_key"], r["seq"], r["value"])
        if k not in seen:
            seen.add(k)
            vls.append(r)
    cx = _read(os.path.join(out, "csv", "class_xml_links.csv"))
    n = cfg["link_sample"]
    a = rnd.sample(vls, min(n // 2 if cx else n, len(vls)))
    b = rnd.sample(cx, min(n - len(a), len(cx)))
    lrows = []
    for r in a:
        lrows.append(("value", r["unit_key"], r["line"], r["value"], r["target"], r["xml_path"], r["xml_line"],
                      "%s@%s" % (r["tag"], r["attr"]), ""))
    for r in b:
        lrows.append(("class", r["type_fqn"], "", r["value"], r["match"], r["xml_path"], r["line"],
                      "%s@%s" % (r["tag"], r["attr"]), ""))
    rnd.shuffle(lrows)
    _write(os.path.join(d, "link_labels.csv"),
           ["no", "link", "java_side", "java_line", "value", "target", "xml_path", "xml_line", "xml_pos", "label_ok"],
           [(i + 1,) + r for i, r in enumerate(lrows)])
    roles = [r["token"] for r in _read(os.path.join(out, "csv", "vocab_role.csv"))]
    with open(os.path.join(d, "label_guide.md"), "w", encoding="utf-8") as fh:
        fh.write("# 라벨 작성 안내 (FND-2/3/4)\n\n"
                 "- 블라인드 원칙(C-7): 도구 판정(types.csv의 origin·role)을 보지 않고 소스만 보고 적는다.\n"
                 "- 2명이 각자 파일을 복사해 따로 적는다. 합의율(κ ≥ 0.61)을 score에서 함께 계산한다.\n\n"
                 "## class_labels.csv\n"
                 "- label_origin: `COM`(여러 업무가 같이 쓰는 공통 코드) 또는 `BIZ`(특정 업무 전용)\n"
                 "- label_role: 아래 어휘 중 하나. 맞는 것이 없으면 `OTHER`\n"
                 "  - " + ", ".join(roles) + "\n\n"
                 "## link_labels.csv\n"
                 "- label_ok: 이 Java 쪽 값/클래스가 실제로 그 XML 위치를 가리키면 `Y`, 아니면 `N`\n")
    print("표본 작성: %s (클래스 %d, 연결 %d)" % (d, len(rows), len(lrows)))


def _kappa(a, b):
    n = len(a)
    if n == 0:
        return None
    po = sum(1 for x, y in zip(a, b) if x == y) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[k] * cb.get(k, 0) for k in ca) / (n * n)
    return 1.0 if pe == 1 else (po - pe) / (1 - pe)


def score(out, labels=None, labels2=None, links=None):
    d = os.path.join(out, "labels")
    labels = labels or os.path.join(d, "class_labels.csv")
    links = links or os.path.join(d, "link_labels.csv")
    tool = {r["fqn"]: r for r in _read(os.path.join(out, "csv", "types.csv"))}
    L = ["# 판정 점수(FND-2/3/4)\n"]
    rows = _read(labels)
    o_ok = o_n = r_ok = r_n = 0
    miss_o, miss_r = [], []
    conf = Counter()
    for r in rows:
        t = tool.get(r["fqn"])
        if t is None:
            continue
        lo = (r.get("label_origin") or "").strip().upper()
        lr = (r.get("label_role") or "").strip()
        if lo:
            o_n += 1
            conf[(lo, t["origin"])] += 1
            if lo == t["origin"]:
                o_ok += 1
            else:
                miss_o.append((r["fqn"], lo, t["origin"], t["fanin_areas"], t["com_score"]))
        if lr:
            r_n += 1
            if lr.lower() == t["role"].lower():
                r_ok += 1
            else:
                miss_r.append((r["fqn"], lr, t["role"], t["role_src"]))

    def verdict(v, th, ge=True):
        if v is None:
            return "라벨 없음"
        return "PASS" if (v >= th if ge else v <= th) else "FAIL"

    oa = o_ok / o_n if o_n else None
    ra = r_ok / r_n if r_n else None
    L.append("| 지표 | 값 | 기준 | 판정 |\n|---|---|---|---|")
    L.append("| FND-2 소속 정확도 | %s (%d/%d) | ≥ 0.90 | %s |" % ("%.3f" % oa if oa is not None else "-", o_ok, o_n,
                                                           verdict(oa, 0.90)))
    L.append("| FND-3 역할 정확도 | %s (%d/%d) | ≥ 0.85 | %s |" % ("%.3f" % ra if ra is not None else "-", r_ok, r_n,
                                                           verdict(ra, 0.85)))
    if os.path.exists(links):
        lk = [r for r in _read(links) if (r.get("label_ok") or "").strip()]
        bad = sum(1 for r in lk if r["label_ok"].strip().upper().startswith("N"))
        fp = bad / len(lk) if lk else None
        L.append("| FND-4 연결 오탐률 | %s (%d/%d) | ≤ 0.10 | %s |" % ("%.3f" % fp if fp is not None else "-", bad,
                                                               len(lk), verdict(fp, 0.10, ge=False)))
    if labels2:
        r2 = {r["fqn"]: r for r in _read(labels2)}
        pa, pb, qa, qb = [], [], [], []
        for r in rows:
            s = r2.get(r["fqn"])
            if not s:
                continue
            x, y = (r.get("label_origin") or "").strip().upper(), (s.get("label_origin") or "").strip().upper()
            if x and y:
                pa.append(x)
                pb.append(y)
            x, y = (r.get("label_role") or "").strip().lower(), (s.get("label_role") or "").strip().lower()
            if x and y:
                qa.append(x)
                qb.append(y)
        ko, kr = _kappa(pa, pb), _kappa(qa, qb)
        L.append("| 판정자 합의 κ(소속) | %s (n=%d) | ≥ 0.61, n ≥ 30 | %s |" % (
            "%.3f" % ko if ko is not None else "-", len(pa), verdict(ko, 0.61) if len(pa) >= 30 else "표본 부족"))
        L.append("| 판정자 합의 κ(역할) | %s (n=%d) | ≥ 0.61, n ≥ 30 | %s |" % (
            "%.3f" % kr if kr is not None else "-", len(qa), verdict(kr, 0.61) if len(qa) >= 30 else "표본 부족"))
    L.append("\n## 소속 혼동표(사람 → 도구)\n")
    L.append("| 사람 | 도구 | 건수 |\n|---|---|---|")
    for (a, b), c in sorted(conf.items()):
        L.append("| %s | %s | %d |" % (a, b, c))
    if miss_o:
        L.append("\n## 소속 불일치\n\n| FQN | 사람 | 도구 | 참조 영역 | 점수 |\n|---|---|---|---|---|")
        L.extend("| %s | %s | %s | %s | %s |" % x for x in miss_o)
    if miss_r:
        L.append("\n## 역할 불일치\n\n| FQN | 사람 | 도구 | 근거 |\n|---|---|---|---|")
        L.extend("| %s | %s | %s | %s |" % x for x in miss_r)
    p = os.path.join(out, "score.md")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    print("\n".join(L[:8]))
    print("상세: %s" % p)


def sensitivity(out):
    """같은 사실로 주요 문턱값만 바꿔 분석을 다시 돌려 결과 변화를 본다(FND-6, 보고 전용)."""
    import pickle
    from . import scan
    from .pipeline import analyze_all
    cfg, info = _cfg(out)
    root = info["root"]
    with open(os.path.join(out, "cache", "facts.pkl"), "rb") as fh:
        files = pickle.load(fh)["files"]
    java, xml, allfiles, _ = scan.walk(root, cfg)
    jf = [files[p][1] for p in java if p in files]
    xf = [files[p][1] for p in xml if p in files]

    def summary(c):
        r = analyze_all(jf, xf, allfiles, c, copy_facts=True)
        idx = r["idx"]
        com = {t["fqn"] for t in idx.all_types if t["origin"] == "COM" and not t["outer_fqn"]}
        named = [t for t in idx.all_types if not t["anon"] and not t["local_class"]]
        other = sum(1 for t in named if t["role"] == "OTHER") / (len(named) or 1)
        rules = {x["context"] for x in r["link_rules"] if x["status"] == "ADOPTED"}
        return com, len(r["role_vocab"]), other, rules

    base = summary(cfg)

    def jac(a, b):
        return len(a & b) / len(a | b) if (a | b) else 1.0

    grid = [("com_top", [0.03, 0.05, 0.08]), ("com_min_fanin", [1, 2, 3]), ("min_match", [0.7, 0.8, 0.9]),
            ("min_values", [5, 10, 20, 40]), ("role_min_share", [0.005, 0.01, 0.02]),
            ("area_group_max", [15, 30, 60])]
    L = ["# 민감도(FND-6, 보고 전용)\n", "- 기준선: 현재 설정. Jaccard는 기준선 대비 집합 일치도(1.0 = 동일).\n",
         "| 설정 | 값 | COM 수 | COM Jaccard | 역할 어휘 수 | OTHER 비율 | 채택 연결 규칙 | 규칙 Jaccard |",
         "|---|---|---|---|---|---|---|---|"]
    for k, vals in grid:
        for v in vals:
            c = dict(cfg)
            c[k] = v
            com, nv, oth, rules = base if v == cfg[k] else summary(c)
            L.append("| %s | %s%s | %d | %.3f | %d | %.3f | %d | %.3f |" % (
                k, v, " (현재)" if v == cfg[k] else "", len(com), jac(com, base[0]), nv, oth, len(rules),
                jac(rules, base[3])))
            print(L[-1], flush=True)
    p = os.path.join(out, "sensitivity.md")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    print("상세: %s" % p)
