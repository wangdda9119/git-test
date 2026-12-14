"""2단계 행위 패턴 실행: 기본 단계·1단계 결과 + 소스 → 이벤트 순서 묶음·주 관용구·공통 관심사·SP 병합/분할 후보 (OUT/behavior/).

흐름
 1) 단위별 이벤트 줄 만들기(events.py). 단위는 1단계와 같다(BP-R1).
 2) 공통 관심사 판정(BP-R3): 단위 20% 이상에 나오고, 앞·중간·끝에 고르게 퍼지고, 반환값을 쓰지 않고(문장으로 호출),
    수신자가 지역 변수·파라미터가 아닌(데이터를 받아 넘기지 않는) 호출. 지우지 않고 표시하며, 묶기에서만 뺀다.
 3) 같은 이벤트 줄은 하나로 합치고 단위 수를 무게로(BP-R4).
 4) 비슷한 이벤트 줄 묶기: 1단계와 같은 방식(MinHash 후보 → 나무 편집 거리 확인). 묶음마다 80% 이상(behavior.required_ratio)이 같은 순서로 가진
    이벤트를 순서대로 이은 것이 관용구 후보.
 5) 주 관용구(BP-R6): 단위의 핵심 이벤트 안에 관용구가 순서대로 다 있고 핵심 이벤트의 절반 이상을 차지하면 일치.
    일치하는 것 중 (길이 × 일치 단위 수)가 가장 큰 것 하나. 순서가 다르면 일치하지 않는다.
 6) SP 교차(BP-R8): SP 패턴 두 개의 구성원이 80% 이상 같은 주 관용구 → 병합 후보.
    한 SP 패턴 안의 주 관용구 분포가 가장 고르게 갈린 상위 10% → 분할 후보. 후보만 낸다.
"""
import csv
import hashlib
import json
import math
import os
import sys
import time
from collections import Counter, defaultdict

from .. import config as C
from ..sp import cluster as CL
from ..sp.run import load_fnd
from ..sp.units import build_units
from ..tables import write_tables
from .events import Meta, unit_events

V, I, D, B = "VARCHAR", "BIGINT", "DOUBLE", "BOOLEAN"
SCHEMA = {
    "bp_units": [("unit_id", V), ("type_fqn", V), ("path", V), ("line", I), ("end_line", I), ("area", V),
                 ("n_events", I), ("n_core", I), ("events", V), ("core", V), ("sp_pattern", V), ("bp_pattern", V),
                 ("cover", D)],
    "bp_patterns": [("pattern_id", V), ("scope", V), ("members", I), ("areas", I), ("classes", I), ("idiom_len", I),
                    ("idiom", V), ("sp_patterns", V), ("not_in_sp", I), ("rep_unit", V), ("inherited_from", V),
                    ("kind", V), ("full_len", I), ("branch", V), ("siblings", V), ("optional", I), ("display", V),
                    ("family", I)],
    "bp_families": [("family_no", I), ("patterns", I), ("units", I), ("common_len", I), ("common_idiom", V),
                    ("members", V), ("differs", V)],
    "bp_blocks": [("block_id", V), ("length", I), ("events", V), ("units", I), ("unit_share", D),
                  ("units_repeated", I), ("occurrences", I)],
    "bp_concerns": [("event", V), ("units", I), ("unit_share", D), ("occurrences", I), ("front", D), ("middle", D),
                    ("end", D), ("stmt_ratio", D), ("local_recv_ratio", D), ("verdict", V), ("reason", V)],
    "bp_sp_cross": [("sp_pattern", V), ("members", I), ("idioms", I), ("top_idiom", V), ("top_share", D),
                    ("no_idiom", I), ("entropy", D), ("split_candidate", B), ("breakdown", V)],
    "bp_merge": [("group_no", I), ("bp_pattern", V), ("sp_count", I), ("sp_members", I), ("sp_patterns", V)],
    "bp_metrics": [("id", V), ("name", V), ("value", V), ("target", V), ("verdict", V)],
    "bp_run_info": [("key", V), ("value", V)],
}
NO_HASH = {"bp_metrics", "bp_run_info"}
CC = "공통 관심사"
FLOW = "업무 흐름으로 둠"
SEP = " → "


def _log(quiet):
    def f(s):
        if not quiet:
            print(s, file=sys.stderr, flush=True)
    return f


def is_call(ev):
    return ":" in ev and not ev.startswith("NEW ") and not ev.startswith("CATCH ")


def concerns(units, bcfg):
    """반환: (공통 관심사 이벤트 집합, 표 행)."""
    n = len(units) or 1
    per_unit = Counter()
    occ = defaultdict(list)
    for u in units:
        evs = u["_ev"]
        L = max(len(evs) - 1, 1)
        seen = set()
        for x in evs:
            if not is_call(x["ev"]):
                continue
            occ[x["ev"]].append((x["pos"] / L, x["call"]))
            seen.add(x["ev"])
        per_unit.update(seen)
    cc, rows = set(), []
    for ev, cnt in sorted(per_unit.items(), key=lambda kv: (-kv[1], kv[0])):
        share = cnt / n
        if share < bcfg["cc_min_share"]:
            continue
        os_ = occ[ev]
        m = len(os_)
        thirds = [sum(1 for p, _ in os_ if (p < 1 / 3 if k == 0 else (p >= 2 / 3 if k == 2 else 1 / 3 <= p < 2 / 3)))
                  / m for k in range(3)]
        rws = [c for _, c in os_ if c is not None]
        stmt = sum(1 for c in rws if c["as_stmt"]) / len(rws) if rws else 0.0
        loc = sum(1 for c in rws if c["how"] in ("local", "param")) / len(rws) if rws else 1.0
        why = []
        if min(thirds) < bcfg["cc_min_third"]:
            why.append("위치가 한쪽에 몰림(앞·중간·끝 중 %d%% 미만인 곳 있음)" % round(bcfg["cc_min_third"] * 100))
        if stmt < bcfg["cc_stmt_min"]:
            why.append("반환값을 쓰는 호출이 %d%%" % round((1 - stmt) * 100))
        if loc > bcfg["cc_local_max"]:
            why.append("지역 변수·파라미터에 대고 부르는 호출이 %d%%(데이터 흐름의 일부)" % round(loc * 100))
        verdict = FLOW if why else CC
        if not why:
            cc.add(ev)
        rows.append((ev, cnt, round(share, 4), m, round(thirds[0], 3), round(thirds[1], 3), round(thirds[2], 3),
                     round(stmt, 3), round(loc, 3), verdict, "; ".join(why) or "네 조건 모두 만족"))
    return cc, rows


def is_subseq(idiom, seq):
    it = iter(seq)
    return all(any(x == y for y in it) for x in idiom)


BLK = "[K%d]"


def _periodic(g):
    """더 짧은 줄을 되풀이한 것(예: 같은 6개 × 2)이면 참. 그런 것은 짧은 쪽을 접는다."""
    L = len(g)
    return any(all(g[i] == g[i + p] for i in range(L - p)) for p in range(1, L // 2 + 1))


def find_blocks(units, bcfg):
    """반복 덩어리: 단위 block_min_share 이상에 나오고, 그 단위 중 block_repeat_min 이상에서는 한 단위 안에서도 2번 이상
    되풀이되는 연속 이벤트(길이 block_min_len~block_max_len, 호출 2개 이상). 가장 가장 많은 단위에 나오는 것(같으면 긴 것)부터 하나씩 골라 '[K번호]' 한 칸으로 접는다(바로 이어 되풀이되면 한 칸).
    메서드 첫머리처럼 한 번만 나오는 흔한 순서는 되풀이 조건에 걸리지 않아 접지 않는다."""
    n = len(units) or 1
    blocks = []
    for no in range(1, bcfg["max_blocks"] + 1):
        units_with = Counter()
        repeated = Counter()
        for u in units:
            s = [x["ev"] for x in u["_core_ev"]]
            per = Counter()
            for L in range(bcfg["block_min_len"], bcfg["block_max_len"] + 1):
                for i in range(len(s) - L + 1):
                    g = tuple(s[i:i + L])
                    if any(e.startswith("[K") for e in g) or sum(1 for e in g if is_call(e)) < 2:
                        continue
                    per[g] += 1
            units_with.update(per.keys())
            repeated.update(g for g, c in per.items() if c >= 2)
        cand = [g for g, c in units_with.items()
                if c >= bcfg["block_min_share"] * n and repeated[g] >= bcfg["block_repeat_min"] * c and not _periodic(g)]
        if not cand:
            break
        best = max(cand, key=lambda g: (units_with[g], len(g), tuple(reversed(g))))
        tok = BLK % no
        occ = 0
        for u in units:
            evs, out, i = u["_core_ev"], [], 0
            while i < len(evs):
                if tuple(x["ev"] for x in evs[i:i + len(best)]) == best:
                    if not (out and out[-1]["ev"] == tok):  # 바로 이어 되풀이되면 한 칸으로
                        out.append({"d": evs[i]["d"], "ev": tok, "call": None})
                    i += len(best)
                    occ += 1
                else:
                    out.append(evs[i])
                    i += 1
            u["_core_ev"] = out
        blocks.append({"id": tok, "events": best, "units": units_with[best], "repeated": repeated[best],
                       "occurrences": occ})
    return blocks


def _align_all(members, variants):
    """중심 줄(base)의 칸마다 각 구성원이 가진 값: 같은 이벤트 / 다른 이벤트(바뀜) / 없음(None)."""
    import difflib
    c = members[0]
    base = variants[c]["names"]
    vals = {}
    for v in members:
        row = [None] * len(base)
        if v == c:
            row = list(base)
        else:
            other = variants[v]["names"]
            sm = difflib.SequenceMatcher(None, base, other, autojunk=False)
            for op, i1, i2, j1, j2 in sm.get_opcodes():
                if op == "equal":
                    for k in range(i2 - i1):
                        row[i1 + k] = base[i1 + k]
                elif op == "replace":
                    for k in range(min(i2 - i1, j2 - j1)):
                        row[i1 + k] = other[j1 + k]
        vals[v] = row
    return base, vals


OPT = "(선택) "


def idioms_of(members, variants, bcfg):
    """묶음 하나 → 관용구 후보들. 반환: [(관용구, 갈래 설명 또는 None)].
    관용구 = 구성원 required_ratio 이상이 같은 이벤트를 가진 칸을 순서대로.
    관용구에 못 든 칸 중 값(다른 이벤트 또는 없음)이 각각 branch_min_share 이상·min_members 이상인 것이 둘 이상이면:
      - 그 값들이 '한 이벤트 / 없음'뿐이면 갈래를 만들지 않는다(0.5.0. 있다/없다 차이는 같은 흐름에 한 구간이 더 붙은 것).
        이런 구간은 패턴에 든 단위를 보고 optional_slots()가 '(선택) 이벤트'로 적는다.
      - 서로 다른 이벤트가 둘 이상이면 갈래: 구성원을 그 칸들의 값 조합으로 나눠 조합마다 하위 관용구(예: IMO 쪽 / IDO 쪽)."""
    base, vals = _align_all(members, variants)
    w = {v: variants[v]["weight"] for v in members}
    tot = sum(w.values())
    keep = [i for i in range(len(base)) if sum(w[v] for v in members if vals[v][i] == base[i]) / tot >= bcfg["required_ratio"]]
    need = max(bcfg["branch_min_share"] * tot, bcfg["min_members"])
    forks = []
    for i in range(len(base)):
        if i in keep:
            continue
        dist = Counter()
        for v in members:
            dist[vals[v][i]] += w[v]
        big = [x for x, c in dist.items() if c >= need]
        if len(big) < 2:
            continue
        if not (None in big and len(big) == 2):
            forks.append(i)
    ks = set(keep)

    out = [(tuple(base[i] for i in keep), None)]
    if not forks:
        return out
    groups = Counter()
    for v in members:
        groups[tuple(vals[v][i] for i in forks)] += w[v]
    fs = set(forks)
    for sig, c in sorted(groups.items(), key=lambda x: (-x[1], str(x[0]))):
        if c < bcfg["min_members"]:
            continue
        pick = dict(zip(forks, sig))
        idm = tuple(base[i] if i in ks else pick[i] for i in range(len(base))
                    if i in ks or (i in fs and pick[i] is not None))
        desc = ", ".join("%d번째 칸 %s" % (j + 1, pick[i] or "(없음)") for j, i in enumerate(forks))
        out.append((idm, desc))
    return out


def optional_slots(idiom, cores, bcfg):
    """패턴에 든 단위들의 핵심 이벤트를 관용구에 맞춰 보고(관용구는 각 단위의 부분 순서), 관용구 칸 사이에 끼인 이벤트 중
    가진 단위·안 가진 단위가 각각 max(branch_min_share × 단위 수, min_members) 이상인 것을 '(선택) 이벤트 (가진 비율)'로
    끼워 넣은 보여 줄 줄을 돌려준다. 관용구 일치에는 쓰지 않는다."""
    n = len(cores)
    if not n:
        return tuple(idiom)
    need = max(bcfg["branch_min_share"] * n, bcfg["min_members"])
    have = Counter()
    pos = defaultdict(list)
    for core in cores:
        at, j, seen = 0, 0, set()
        for e in core:  # 왼쪽부터 맞춰 가며 관용구 칸 사이(gap j)에 끼인 이벤트를 모은다
            if j < len(idiom) and e == idiom[j]:
                j += 1
                at = 0
                continue
            at += 1
            if (j, e) not in seen:
                seen.add((j, e))
                have[(j, e)] += 1
                pos[(j, e)].append(at)
    opt = defaultdict(list)
    for (j, e), c in have.items():
        if c >= need and n - c >= need:
            opt[j].append((sum(pos[(j, e)]) / len(pos[(j, e)]), e, c / n))
    out = []
    for j in range(len(idiom) + 1):
        for _, e, sh in sorted(opt.get(j, ())):
            out.append("%s%s (%d%%)" % (OPT, e, round(sh * 100)))
        if j < len(idiom):
            out.append(idiom[j])
    return tuple(out)


def assign(units, idioms, bcfg):
    """주 관용구 지정. 반환: {unit_id: (관용구 번호, 덮는 비율)}, 관용구별 일치 수.
    여럿이 맞으면 단위를 더 많이 설명하는 것(덮는 비율이 큰 것 = 더 구체적인 갈래), 같으면 일치 단위가 많은 것."""
    support = Counter()
    hits = {}
    first = defaultdict(list)
    for k, idm in enumerate(idioms):
        first[idm[0]].append(k)
    for u in units:
        core = u["_core"]
        if not core:
            continue
        hs = []
        for k in sorted({k for e in set(core) for k in first.get(e, ())}):
            idm = idioms[k]
            cv = len(idm) / len(core)
            if cv >= bcfg["rule_min_cover"] and is_subseq(idm, core):
                hs.append((k, cv))
                support[k] += 1
        hits[u["unit_id"]] = hs
    out = {}
    for uid, hs in hits.items():
        if not hs:
            continue
        k, cv = max(hs, key=lambda x: (round(x[1], 9), support[x[0]], len(idioms[x[0]]), -x[0]))
        out[uid] = (k, cv)
    return out, support


def _prev(bdir):
    p = os.path.join(bdir, "csv", "bp_units.csv")
    old = defaultdict(set)
    if os.path.exists(p):
        with open(p, encoding="utf-8-sig") as fh:
            for r in csv.DictReader(fh):
                if r["bp_pattern"]:
                    old[r["bp_pattern"]].add(r["unit_id"])
    return old


def _sp_assign(out):
    import duckdb
    p = os.path.join(out, "pattern", "pattern.duckdb")
    if not os.path.exists(p):
        raise SystemExit("1단계 결과가 없습니다: %s  (먼저 'jexpat pattern run')" % p)
    con = duckdb.connect(p, read_only=True)
    r = dict(con.execute("select unit_id, pattern_id from sp_units where pattern_id is not null").fetchall())
    con.close()
    return r


def entropy(cnt):
    t = sum(cnt.values())
    return -sum(c / t * math.log2(c / t) for c in cnt.values() if c) if t else 0.0


def run(out, cfg, quiet=False):
    import duckdb
    log = _log(quiet)
    t0 = time.time()
    bcfg = cfg["behavior"]
    fnd = load_fnd(out)
    root = fnd["info"]["root"]
    bdir = os.path.join(out, "behavior")
    os.makedirs(bdir, exist_ok=True)
    old = _prev(bdir)
    sp_of = _sp_assign(out)
    log("[behavior 1/5] 단위별 이벤트 줄 만들기")
    units = [u for u in build_units(root, fnd, cfg["pattern"], fnd["fcfg"], log) if u["status"] == "UNIT"]
    con = duckdb.connect(os.path.join(out, "fnd.duckdb"), read_only=True)
    meta = Meta(con)
    con.close()
    cache = {}
    for u in units:
        u["_ev"] = unit_events(u, meta, cache)
    log("  단위 %d" % len(units))
    log("[behavior 2/5] 공통 관심사 판정")
    cc, cc_rows = concerns(units, bcfg)
    for u in units:
        u["_core_ev"] = [x for x in u["_ev"] if x["ev"] not in cc]
        u["_core"] = tuple(x["ev"] for x in u["_core_ev"])
    log("  공통 관심사 %d종" % len(cc))
    blocks = find_blocks(units, bcfg)
    blk_len = {b["id"]: len(b["events"]) for b in blocks}
    for u in units:
        u["_core"] = tuple(x["ev"] for x in u["_core_ev"])
    log("  반복 덩어리 %d개 접음" % len(blocks))
    log("[behavior 3/5] 비슷한 이벤트 줄 묶기 → 관용구 후보")
    work = [u for u in units if len(u["_core"]) >= bcfg["min_events"]]
    byk = defaultdict(list)
    for u in work:
        lines = tuple("%d|%s" % (x["d"], x["ev"]) for x in u["_core_ev"])
        byk[lines].append(u)
    keys = sorted(byk, key=lambda k: hashlib.sha256("\n".join(k).encode("utf-8")).hexdigest())
    variants = [{"h3": hashlib.sha256("\n".join(k).encode("utf-8")).hexdigest()[:16], "l3": list(k),
                 "names": [x.partition("|")[2] for x in k], "weight": len(byk[k])} for k in keys]
    clusters, _, cst = CL.cluster(variants, bcfg, log)
    cand, common = {}, {}
    for ci, mem in enumerate(clusters):
        if sum(variants[v]["weight"] for v in mem) < bcfg["min_members"]:
            continue
        for j, (idm, desc) in enumerate(idioms_of(mem, variants, bcfg)):
            if j == 0:
                common[ci] = idm
            if len(idm) >= bcfg["min_events"] and idm not in cand:
                cand[idm] = (ci, desc)
    log("  이벤트 줄 종류 %d, 관용구 후보 %d" % (len(variants), len(cand)))
    log("[behavior 4/5] 주 관용구 지정")
    idioms = sorted(cand)
    for _ in range(20):  # 구성원이 min_members 미만으로 줄어든 관용구를 빼고 다시 지정, 안정될 때까지
        asg, support = assign(work, idioms, bcfg)
        cnt = Counter(k for k, _ in asg.values())
        keep = [idm for k, idm in enumerate(idioms) if cnt[k] >= bcfg["min_members"]]
        if len(keep) == len(idioms):
            break
        idioms = keep
    asg, support = assign(work, idioms, bcfg)
    by_idm = defaultdict(list)
    for u in work:
        if u["unit_id"] in asg:
            by_idm[asg[u["unit_id"]][0]].append(u)
    pats = []
    for k, idm in enumerate(idioms):
        us = sorted(by_idm[k], key=lambda u: u["unit_id"])
        areas = sorted({u["area"] for u in us})
        sig = hashlib.sha256(SEP.join(idm).encode("utf-8")).hexdigest()[:12]
        full = sum(blk_len.get(e, 1) for e in idm)
        scope = "M" if len(areas) >= cfg["pattern"]["min_areas"] else "S"
        pats.append({"k": k, "idiom": idm, "units": us, "areas": areas, "sig": sig, "scope": scope,
                     "full_len": full, "cluster": cand[idm][0], "branch": cand[idm][1],
                     "display": optional_slots(idm, [u["_core"] for u in us], bcfg),
                     "kind": "복사 의심" if full >= bcfg["copy_min_len"] and scope == "S" else "관용구"})
    for p in pats:
        p["n_opt"] = sum(1 for e in p["display"] if e.startswith(OPT))
    pats.sort(key=lambda p: (-len(p["units"]), p["sig"]))
    used, taken = set(), set()
    for p in pats:
        mids = {u["unit_id"] for u in p["units"]}
        best, bj = None, 0.0
        for oid in sorted(old):
            if oid in taken:
                continue
            j = len(mids & old[oid]) / len(mids | old[oid])
            if j > bj:
                best, bj = oid, j
        if best is not None and bj >= bcfg["id_inherit_min"]:
            pid, p["inherited"] = best, "%s (겹침 %.2f)" % (best, bj)
            taken.add(best)
        else:
            pid, p["inherited"] = "BP-%s-%s" % (p["scope"], p["sig"]), None
            n = 2
            while pid in used or pid in taken:
                pid = "BP-%s-%s-%d" % (p["scope"], p["sig"], n)
                n += 1
        used.add(pid)
        p["id"] = pid
    by_cl = defaultdict(list)
    for p in pats:
        by_cl[p["cluster"]].append(p["id"])
    for p in pats:
        p["siblings"] = [x for x in by_cl[p["cluster"]] if x != p["id"]]
    fam_no, fams = {}, []
    for p in pats:  # 단위 많은 순으로 이미 정렬됨: 처음 나온 묶음부터 번호
        if len(by_cl[p["cluster"]]) >= 2 and p["cluster"] not in fam_no:
            fam_no[p["cluster"]] = len(fam_no) + 1
            fams.append(p["cluster"])
    for p in pats:
        p["family"] = fam_no.get(p["cluster"])
    pid_of_k = {p["k"]: p["id"] for p in pats}
    bp_of = {uid: (pid_of_k[k], cv) for uid, (k, cv) in asg.items()}
    log("  행위 패턴 %d개, 들어간 단위 %d" % (len(pats), len(bp_of)))
    log("[behavior 5/5] SP 교차(병합·분할 후보)")
    T = {k: [] for k in SCHEMA}
    for u in sorted(units, key=lambda u: u["unit_id"]):
        pid, cv = bp_of.get(u["unit_id"], (None, None))
        T["bp_units"].append((u["unit_id"], u["type_fqn"], u["path"], u["line"], u["end"], u["area"], len(u["_ev"]),
                              len(u["_core"]), SEP.join(x["ev"] for x in u["_ev"]), SEP.join(u["_core"]),
                              sp_of.get(u["unit_id"]), pid, round(cv, 4) if cv is not None else None))
    for p in pats:
        spc = Counter(sp_of.get(u["unit_id"]) or "(SP 없음)" for u in p["units"])
        T["bp_patterns"].append((p["id"], p["scope"], len(p["units"]), len(p["areas"]),
                                 len({u["type_fqn"] for u in p["units"]}), len(p["idiom"]), SEP.join(p["idiom"]),
                                 "; ".join("%s %d" % kv for kv in sorted(spc.items(), key=lambda x: (-x[1], x[0]))),
                                 spc.get("(SP 없음)", 0), p["units"][0]["unit_id"], p["inherited"], p["kind"],
                                 p["full_len"], p["branch"], "; ".join(p["siblings"]), p["n_opt"],
                                 SEP.join(p["display"]), p["family"]))
    for ci in fams:
        ps = [p for p in pats if p["cluster"] == ci]
        cm = common.get(ci, ())
        T["bp_families"].append((fam_no[ci], len(ps), sum(len(p["units"]) for p in ps), len(cm), SEP.join(cm),
                                 "; ".join("%s %d" % (p["id"], len(p["units"])) for p in ps),
                                 " / ".join("%s: %s" % (p["id"], p["branch"] or "공통 관용구 그대로") for p in ps)))
    T["bp_blocks"] = [(b["id"], len(b["events"]), SEP.join(b["events"]), b["units"], round(b["units"] / max(len(units), 1), 4),
                       b["repeated"], b["occurrences"]) for b in blocks]
    T["bp_concerns"] = cc_rows
    sp_members = defaultdict(list)
    for u in units:
        if u["unit_id"] in sp_of:
            sp_members[sp_of[u["unit_id"]]].append(u)
    cross = []
    for sp in sorted(sp_members):
        us = sp_members[sp]
        c = Counter(bp_of[u["unit_id"]][0] for u in us if u["unit_id"] in bp_of)
        none = len(us) - sum(c.values())
        top = c.most_common(1)[0] if c else (None, 0)
        cross.append([sp, len(us), len(c), top[0], round(top[1] / len(us), 4), none, round(entropy(c), 4), False,
                      "; ".join("%s %d" % kv for kv in sorted(c.items(), key=lambda x: (-x[1], x[0])))
                      + ("; (관용구 없음) %d" % none if none else ""), c])
    need = lambda n: max(bcfg["split_min_share"] * n, bcfg["min_members"])
    for r in cross:
        r[7] = sum(1 for c in r[9].values() if c >= need(r[1])) >= 2
        del r[9]
    T["bp_sp_cross"] = [tuple(r) for r in cross]
    grp = defaultdict(list)
    for r in cross:
        if r[3] and r[4] >= bcfg["merge_share"]:
            grp[r[3]].append(r)
    gno = 0
    for bp in sorted(grp, key=lambda b: (-len(grp[b]), b)):
        rs = grp[bp]
        if len(rs) < 2:
            continue
        gno += 1
        T["bp_merge"].append((gno, bp, len(rs), sum(r[1] for r in rs),
                              "; ".join("%s (구성원 %d, %d%%)" % (r[0], r[1], round(r[4] * 100)) for r in rs)))
    n_units = len(units)
    in_bp = len(bp_of)
    new = sum(1 for uid in bp_of if uid not in sp_of)
    in_sp = sum(1 for u in units if u["unit_id"] in sp_of)
    sec = time.time() - t0
    M = [
        ("BP-0", "비교 단위 / 핵심 이벤트 %d개 이상인 단위" % bcfg["min_events"], "%d / %d" % (n_units, len(work)), "보고", "INFO"),
        ("BP-a", "행위 패턴 수 / 들어간 단위", "%d / %d (%.1f%%)" % (len(pats), in_bp, 100.0 * in_bp / n_units if n_units else 0),
         "보고", "INFO"),
        ("BP-b", "공통 관심사로 판정한 호출 종류", "%d" % len(cc), "보고", "INFO"),
        ("BP-4", "결과 통제: 관용구 수 / 처리 시간", "%d / %.1fs" % (len(pats), sec), "≤ 5,000", "PASS" if len(pats) <= 5000 else "FAIL"),
        ("BP-6", "참고: 1단계 패턴에 없던 단위가 행위 패턴에 든 비율", "%.2f%%p (%d개, 1단계 덮음 %d개)" % (
            100.0 * new / n_units if n_units else 0, new, in_sp), "≥ 3%p (참고)", "INFO"),
        ("BP-c", "SP 병합 후보 묶음 / 분할 후보", "%d / %d" % (len(T["bp_merge"]), sum(1 for r in cross if r[7])), "보고", "INFO"),
        ("BP-d", "반복 덩어리 / 갈래로 나뉜 관용구 / 복사 의심", "%d / %d / %d" % (
            len(blocks), sum(1 for p in pats if p["branch"]), sum(1 for p in pats if p["kind"] == "복사 의심")), "보고", "INFO"),
        ("BP-e", "형제 묶음 수(갈래로 나뉜 묶음) / 선택 칸이 있는 관용구", "%d / %d" % (
            len(fams), sum(1 for p in pats if p["n_opt"])), "보고", "INFO"),
        ("BP-1~3,5,8,9", "합성 정답 대조(행위 동일 귀속·순서 구분·공통 관심사·병합 정밀도·갈래 구분·선택 구간)", "jexpat behavior selftest", "별도", "별도"),
        ("BP-7", "사람 판정(상위 20개 관용구가 업무 흐름으로 의미 있는가)", "behavior/review_bp7.csv", "≥ 70%", "PENDING"),
    ]
    T["bp_metrics"] = M
    T["bp_run_info"] = [("tool_version", C.TOOL_VERSION), ("root", root),
                        ("config", json.dumps(bcfg, ensure_ascii=False, sort_keys=True)),
                        ("cluster", json.dumps(cst, ensure_ascii=False, sort_keys=True))]
    hashes = write_tables(T, SCHEMA, bdir, "behavior.duckdb", NO_HASH)
    with open(os.path.join(bdir, "table_hashes.json"), "w", encoding="utf-8") as fh:
        json.dump(hashes, fh, indent=1, sort_keys=True)
    with open(os.path.join(bdir, "rules.json"), "w", encoding="utf-8") as fh:
        json.dump({"tool_version": C.TOOL_VERSION, "rule_min_cover": bcfg["rule_min_cover"],
                   "concerns": sorted(cc),
                   "how": "단위의 핵심 이벤트(공통 관심사 제외) 안에 idiom이 순서대로 모두 있고, idiom 길이 / 핵심 이벤트 수 ≥ "
                          "rule_min_cover 이면 일치. 여럿이면 덮는 비율이 큰 것, 같으면 일치 단위가 많은 것. "
                          "핵심 이벤트는 blocks의 연속 이벤트를 '[K번호]' 한 칸으로 접은 것",
                   "blocks": {b["id"]: list(b["events"]) for b in blocks},
                   "rules": [{"pattern_id": p["id"], "idiom": list(p["idiom"])} for p in pats]},
                  fh, ensure_ascii=False, indent=1)
    from .report import write_report
    rp = write_report(bdir, T, pats, units, bcfg)
    from ..review import write_bp7
    write_bp7(bdir, pats, T)
    log("완료: %.1fs  보고서: %s" % (time.time() - t0, rp))
    return T, M
