"""FND 분석: 업무영역(R10) · 소속/COM(R4) · 역할(R7) · 동사(R8) · 키 컨테이너(R9) · 값 연결(R5) · 클래스↔XML(R6).
모든 판단은 통계와 값 일치로만 한다. 의미 사전은 쓰지 않는다."""
import math
import re
from collections import Counter, defaultdict

from .resolve import EXT

_CAMEL = re.compile(r"[A-Z]+(?=[A-Z][a-z0-9])|[A-Z]?[a-z0-9]+|[A-Z]+")
_IDENT = re.compile(r"^[A-Z][A-Za-z0-9_$]*$")
BOOLISH = {"true", "false", "y", "n", "yes", "no", "0", "1", "t", "f", "on", "off", "null", ""}


def camel(name):
    toks = []
    for part in re.split(r"[_$\d]+", name):
        toks.extend(_CAMEL.findall(part))
    return toks


def named(t):
    return not t["anon"] and not t["local_class"]


# ---------------- R10 업무영역(공유 근거 + 모듈성) ----------------
def _area_prefix(pkgs, share):
    """패키지 대다수(share 이상)가 공유하는 앞부분을 자동 계산."""
    if not pkgs:
        return []
    split = [p.split(".") for p in pkgs]
    pre = []
    for k in range(1, 32):
        cnt = Counter(tuple(s[:k]) for s in split if len(s) >= k and s[:k - 1] == pre)
        if not cnt:
            break
        best, n = sorted(cnt.items(), key=lambda x: (-x[1], x[0]))[0]
        if n >= share * len(split):
            pre = list(best)
        else:
            break
    return pre


def _modularity(edges, group, E, deg):
    intra = 0.0
    gd = defaultdict(float)
    for (a, b), w in edges.items():
        if group[a] == group[b]:
            intra += w
    for x, d in deg.items():
        gd[group[x]] += d
    return intra / E - sum((d / (2 * E)) ** 2 for d in gd.values())


def business_area(idx, cfg, vlinks, keys):
    """같은 업무의 클래스는 같은 것을 공유한다는 원리로 패키지 경로의 업무 구분 단위를 고른다.
    공유 근거: ① 같은 값 연결 대상 ② 같은 키 상자 키 ③ 내부 클래스 직접 참조. 프레임워크 지식 없음."""
    import random
    tops = sorted({_top(idx, t["fqn"]) for t in idx.all_types if named(t) and not t["dup"]})
    tops = [f for f in tops if f in idx.types]
    pkg = {f: idx.types[f]["pkg"] for f in tops}
    prefix = _area_prefix([p for p in pkg.values() if p], cfg["area_prefix_share"])
    np_ = len(prefix)

    def seg(f):
        s = pkg[f].split(".") if pkg[f] else []
        return tuple(s[np_:]) if s[:np_] == prefix else ("(밖)",) + tuple(s)

    segs = {f: seg(f) for f in tops}
    unit_top = {}
    for t in idx.all_types:
        for m in t["methods"]:
            unit_top[m["unit_key"]] = _top(idx, t["fqn"])
    # 근거 묶음: 같은 것을 공유하는 클래스 집합
    groups = defaultdict(set)
    for r in vlinks:
        tp = unit_top.get(r[0])
        if tp in segs:
            groups[("V", r[6], r[4])].add(tp)
    kc = {k[0]: set(k[1].split(";")) | set(k[2].split(";")) for k in keys}
    for t in idx.all_types:
        for m in t["methods"]:
            for ev in m["calls"]:
                if ev["recv_type"] in kc and ev["name"] in kc[ev["recv_type"]] and ev.get("svals"):
                    sv = ev["svals"][0]
                    tp = unit_top.get(m["unit_key"])
                    if sv is not None and tp in segs:
                        groups[("K", sv[0])].add(tp)
    items = []
    for k in sorted(groups):
        fs = sorted(groups[k])
        if 2 <= len(fs) <= cfg["area_group_max"]:
            w = 1.0 / (len(fs) - 1)
            items.append([(fs[i], fs[j], w) for i in range(len(fs)) for j in range(i + 1, len(fs))])
    refs = set()
    for t in idx.all_types:
        a = _top(idx, t["fqn"])
        if a not in segs:
            continue
        for m in t["methods"]:
            for ev in m["calls"]:
                b = idx.is_internal(ev["recv_type"]) if ev["recv_type"] and ev["recv_type"] != EXT else None
                if b:
                    b = _top(idx, b)
                    if b != a and b in segs:
                        refs.add(tuple(sorted((a, b))))
    items.extend([[(a, b, 1.0)] for a, b in sorted(refs)])

    def build(sel):
        edges = defaultdict(float)
        for it in sel:
            for a, b, w in it:
                edges[(a, b)] += w
        deg = defaultdict(float)
        for (a, b), w in edges.items():
            deg[a] += w
            deg[b] += w
        return edges, deg, sum(edges.values())

    edges, deg, E = build(items)
    maxd = max((len(s) for s in segs.values()), default=1)
    info = {"prefix": ".".join(prefix), "evidence_items": len(items), "edge_weight": round(E, 2),
            "classes_with_evidence": len(deg), "table": [], "stability": None, "margin": None}
    if E <= 0 or maxd == 0:
        # 근거가 없으면 이전 규칙(서로 다른 토큰 수)으로 대체
        depth = None
        for d in range(1, maxd + 1):
            n = len({s[:d] for s in segs.values() if len(s) >= d})
            info["table"].append((d, n, None))
            if depth is None and n >= cfg["area_min_distinct"]:
                depth = d
        depth = depth or 1
        final = {f: segs[f][:depth] for f in tops}
        info.update(depth=depth, how="근거 없음 → 토큰 수 규칙", groups=len(set(final.values())))
    else:
        def part(d):
            return {f: segs[f][:d] for f in deg}
        qs = []
        for d in range(1, maxd + 1):
            g = part(d)
            q = _modularity(edges, g, E, deg)
            qs.append((d, len(set(g.values())), round(q, 4)))
        info["table"] = qs
        best = max(qs, key=lambda x: (x[2], -x[0]))
        depth = best[0]
        srt = sorted(q[2] for q in qs)
        info["margin"] = round(srt[-1] - srt[-2], 4) if len(srt) > 1 else None
        rnd = random.Random(cfg["seed"])
        wins = 0
        for _ in range(cfg["area_bootstrap"]):
            smp = [items[rnd.randrange(len(items))] for _ in range(len(items))]
            e2, d2, E2 = build(smp)
            if E2 <= 0:
                continue
            b2 = max(range(1, maxd + 1), key=lambda d: (_modularity(e2, {f: segs[f][:d] for f in d2}, E2, d2), -d))
            wins += b2 == depth
        info["stability"] = round(wins / max(1, cfg["area_bootstrap"]), 3)
        # 가지별 세분: 더 쪼개서 모듈성이 오르는 묶음만 쪼갠다
        g = {f: segs[f][:depth] for f in deg}
        q = _modularity(edges, g, E, deg)
        changed = True
        while changed:
            changed = False
            for grp in sorted(set(g.values())):
                cand = dict(g)
                moved = False
                for f, gg in g.items():
                    if gg == grp and len(segs[f]) > len(grp):
                        cand[f] = segs[f][:len(grp) + 1]
                        moved = True
                if not moved:
                    continue
                q2 = _modularity(edges, cand, E, deg)
                if q2 > q + 1e-9:
                    g, q, changed = cand, q2, True
        leaves = set(g.values())
        final = {}
        for f in tops:
            s = segs[f]
            hit = [L for L in leaves if s[:len(L)] == L]
            final[f] = max(hit, key=len) if hit else s[:depth]
        stable = info["stability"] >= cfg["area_stable"]
        if len(qs) == 1:
            how = "선택지 하나뿐(패키지 칸이 1개)"
        elif best[2] <= 0:
            how = "근거가 패키지 구분과 맞지 않음(점수 ≤ 0)"
        else:
            how = "확정" if stable else "경계 불명확"
        info.update(depth=depth, how=how, groups=len(set(final.values())), refined_q=round(q, 4))
    for t in idx.all_types:
        top = _top(idx, t["fqn"])
        a = final.get(top)
        if a is None:
            s = t["pkg"].split(".") if t["pkg"] else []
            s = s[np_:] if s[:np_] == prefix else ["(밖)"] + s
            a = tuple(s[:info["depth"]])
        t["area"] = ".".join(a) if a else "(root)"
    return info


# ---------------- R4 소속 + COM 점수 ----------------
def _pct_rank(values):
    """평균 순위 기반 백분위(0~1). 동점은 평균 순위."""
    n = len(values)
    order = sorted(range(n), key=lambda i: values[i])
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and values[order[j + 1]] == values[order[i]]:
            j += 1
        r = (i + j) / 2.0
        for k in range(i, j + 1):
            ranks[order[k]] = r
        i = j + 1
    return [r / (n - 1) if n > 1 else 0.0 for r in ranks]


def origin_and_com(idx, cfg):
    types = idx.types
    # 참조 영역 수(fan-in): 호출·생성·상속·필드타입으로 이 클래스를 참조하는 '다른 클래스'의 업무영역 수
    ref_areas = defaultdict(set)
    ref_classes = defaultdict(set)

    def ref(target, src_t):
        tgt = idx.is_internal(target)
        if not tgt:
            return
        top = _top(idx, tgt)
        src = _top(idx, src_t["fqn"])
        if top == src:
            return
        ref_areas[top].add(src_t["area"])
        ref_classes[top].add(src)

    for t in idx.all_types:
        if t["super_fqn"]:
            ref(t["super_fqn"], t)
        for i in t["iface_fqns"]:
            ref(i, t)
        for fd in t["fields"]:
            ref(fd.get("type_fqn"), t)
        for m in t["methods"]:
            for ev in m["calls"]:
                if ev["recv_type"] and ev["recv_type"] != EXT:
                    ref(ev["recv_type"], t)
    # 래퍼 비율: 짧은 메서드(문장 ≤ N)가 외부(FW/JDK) 호출을 감싸는 비율
    cand = sorted(f for f, t in types.items() if named(t) and t["outer_fqn"] is None)
    fanin, wrap = [], []
    for f in cand:
        t = types[f]
        ms = [m for m in t["methods"] if not m["abstract"] and not m["pseudo"]]
        w = 0
        for m in ms:
            if m["stmts"] <= cfg["wrapper_max_stmts"] and any(
                    ev["recv_type"] and ev["recv_type"] != EXT and not idx.is_internal(ev["recv_type"])
                    and idx.ext_origin(ev["recv_type"], ev.get("recv_how")) in ("FW", "JDK")
                    for ev in m["calls"]):
                w += 1
        t["fanin_areas"] = len(ref_areas.get(f, ()))
        t["fanin_classes"] = len(ref_classes.get(f, ()))
        t["wrapper_ratio"] = round(w / len(ms), 4) if ms else 0.0
        fanin.append(t["fanin_areas"])
        wrap.append(t["wrapper_ratio"])
    r1, r2 = _pct_rank(fanin), _pct_rank(wrap)
    for f, a, b in zip(cand, r1, r2):
        types[f]["com_score"] = round((a + b) / 2.0, 6)
    k = int(math.ceil(cfg["com_top"] * len(cand))) if cand else 0
    eligible = [f for f in cand if types[f]["fanin_areas"] >= cfg["com_min_fanin"]]
    eligible.sort(key=lambda f: (-types[f]["com_score"], -types[f]["fanin_areas"], f))
    com = set(eligible[:k])
    for t in idx.all_types:
        top = _top(idx, t["fqn"])
        tt = types.get(top, t)
        t["origin"] = "COM" if top in com else "BIZ"
        t.setdefault("fanin_areas", tt.get("fanin_areas", 0) if t is not tt else 0)
        t.setdefault("fanin_classes", tt.get("fanin_classes", 0) if t is not tt else 0)
        t.setdefault("wrapper_ratio", 0.0)
        t.setdefault("com_score", None)
    return {"candidates": len(cand), "com_k": k, "com_count": len(com), "eligible": len(eligible)}


def _top(idx, fqn):
    t = idx.types.get(fqn)
    while t is not None and t["outer_fqn"]:
        nt = idx.types.get(t["outer_fqn"])
        if nt is None:
            break
        t = nt
    return t["fqn"] if t is not None else fqn


def origin_of(idx, fqn, how=None):
    if not fqn or fqn == EXT:
        return "UNK"
    tgt = idx.is_internal(fqn)
    if tgt:
        return idx.types[tgt]["origin"]
    return idx.ext_origin(fqn, how)


# ---------------- R7 역할 ----------------
def roles(idx, cfg):
    ts = [t for t in idx.all_types if named(t) and not t["dup"]]
    last = Counter()
    for t in ts:
        tk = camel(t["simple"])
        t["_last"] = tk[-1] if tk else ""
        last[t["_last"]] += 1
    n = len(ts) or 1
    vocab = {k: v for k, v in last.items()
             if k and v / n >= cfg["role_min_share"] and v >= cfg["role_min_count"]}
    memo = {}

    def role_of(fqn, depth=0):
        if fqn in memo:
            return memo[fqn]
        t = idx.types.get(fqn)
        if t is None or depth > 20:
            return None, None
        if t.get("_last") in vocab:
            memo[fqn] = (t["_last"], "name")
            return memo[fqn]
        for sup in [t["super_fqn"]] + list(t["iface_fqns"]):
            if sup and sup in idx.types:
                r, _ = role_of(sup, depth + 1)
                if r:
                    memo[fqn] = (r, "inherit")
                    return memo[fqn]
        memo[fqn] = (None, None)
        return memo[fqn]

    for t in idx.all_types:
        if t["anon"]:
            t["role"], t["role_src"] = "ANON", "anon"
            continue
        if "_last" not in t:
            tk = camel(t["simple"].split("$")[-1].lstrip("0123456789"))
            t["_last"] = tk[-1] if tk else ""
        r, src = role_of(t["fqn"]) if not t["dup"] else (None, None)
        if r is None and t["_last"] in vocab:
            r, src = t["_last"], "name"
        t["role"], t["role_src"] = (r, src) if r else ("OTHER", "none")
    return sorted(((k, v, round(v / n, 4)) for k, v in vocab.items()), key=lambda x: (-x[1], x[0])), n


def convention_rules(idx, cfg):
    """단일 전건 규칙 X→Y (보고 전용). 특징: 역할·어노테이션·상위타입·구현IF·필드역할."""
    ts = [t for t in idx.all_types if named(t) and not t["dup"]]
    feats = []
    for t in ts:
        f = {"role:" + t["role"]}
        f |= {"ann:@" + a for a in t["annotations"]}
        if t["super_fqn"]:
            f.add("ext:" + t["super_fqn"].rsplit(".", 1)[-1])
        f |= {"impl:" + i.rsplit(".", 1)[-1] for i in t["iface_fqns"]}
        for fd in t["fields"]:
            ft = idx.types.get(fd.get("type_fqn") or "")
            if ft is not None and ft.get("role") not in (None, "OTHER", "ANON"):
                f.add("field_role:" + ft["role"])
        feats.append(f)
    n = len(feats)
    if not n:
        return []
    cnt = Counter(x for f in feats for x in f)
    minc = max(cfg["rule_min_count"], int(math.ceil(cfg["rule_min_support"] * n)))
    freq = {x for x, c in cnt.items() if c >= minc}
    pair = Counter()
    for f in feats:
        fs = sorted(f & freq)
        for i, a in enumerate(fs):
            for b in fs[i + 1:]:
                pair[(a, b)] += 1
    rules = []
    for (a, b), c in pair.items():
        if c < minc:
            continue
        for x, y in ((a, b), (b, a)):
            conf = c / cnt[x]
            if conf >= cfg["rule_min_conf"]:
                lift = conf / (cnt[y] / n)
                if lift > 1.0:
                    rules.append((x, y, c, round(c / n, 4), round(conf, 4), round(lift, 3)))
    rules.sort(key=lambda r: (-r[4], -r[2], r[0], r[1]))
    return rules


# ---------------- R8 동사 ----------------
def verbs(idx, cfg):
    first, second = Counter(), Counter()
    ms = []
    for t in idx.all_types:
        for m in t["methods"]:
            if m["ctor"] or m["pseudo"]:
                continue
            tk = camel(m["name"])
            ms.append((m, tk))
            if tk:
                first[tk[0].lower()] += 1
            if len(tk) > 1:
                second[tk[1]] += 1
    vtop = [k for k, _ in sorted(first.items(), key=lambda x: (-x[1], x[0]))[:cfg["verb_top"]]]
    stop = [k for k, _ in sorted(second.items(), key=lambda x: (-x[1], x[0]))[:cfg["suffix_top"]]]
    vs, ss = set(vtop), set(stop)
    for m, tk in ms:
        v = tk[0].lower() if tk else ""
        if v not in vs:
            m["verb"] = "OTHER"
        elif len(tk) > 1 and tk[1] in ss:
            m["verb"] = v + "_" + tk[1]
        else:
            m["verb"] = v
    for t in idx.all_types:
        for m in t["methods"]:
            m.setdefault("verb", "<init>" if m["ctor"] else m["name"] if m["pseudo"] else "OTHER")
    return ([(k, first[k], i + 1) for i, k in enumerate(vtop)],
            [(k, second[k], i + 1) for i, k in enumerate(stop)])


# ---------------- 인자 상수 해석 ----------------
def const_args(idx):
    """('id'|'fa') 인자를 static final 문자열 상수로 풀어 ('const', 값)으로 바꾼다."""
    for t in idx.all_types:
        ctx = idx.ctx[t["path"]]
        chain = idx.owner_chain(t) if not t["dup"] else [t["fqn"]]
        for m in t["methods"]:
            for ev in m["calls"]:
                vals = []
                for a in ev["args"]:
                    v = None
                    if a and a[0] == "lit":
                        v = (a[1], "lit")
                    elif a and a[0] == "id":
                        for o in chain:
                            st, d, fd = idx.find_member(o, "field", a[1])
                            if st == "src":
                                if fd.get("const") is not None:
                                    v = (fd["const"], "const")
                                break
                        if v is None and a[1] in ctx.static_single:
                            st, d, fd = idx.find_member(ctx.static_single[a[1]], "field", a[1])
                            if st == "src" and fd.get("const") is not None:
                                v = (fd["const"], "const")
                    elif a and a[0] == "fa":
                        cls, _, fld = a[1].rpartition(".")
                        fq, how = idx.resolve_type(cls, ctx, t["fqn"])
                        if fq and fq in idx.types:
                            st, d, fd = idx.find_member(fq, "field", fld)
                            if st == "src" and fd.get("const") is not None:
                                v = (fd["const"], "const")
                    vals.append(v)
                ev["svals"] = vals


# ---------------- R9 키 상자 ----------------
def key_containers(idx, cfg):
    """문자열 키로 값을 넣고 빼는 타입. 이름(get/set)을 보지 않고 쓰임새로 판정한다.
    읽기 메서드: 첫 인자가 문자열 값이고 반환값을 쓴다. 쓰기 메서드: 첫 인자가 문자열 값, 인자 2개 이상,
    반환값을 버린다(문장으로 호출). 같은 타입에 둘 다 있고 키가 겹치면 키 상자."""
    by = defaultdict(lambda: defaultdict(lambda: [0, 0, 0, 0, Counter()]))  # calls, lit, as_stmt, argc>=2, keys
    for t in idx.all_types:
        for m in t["methods"]:
            for ev in m["calls"]:
                rt = ev["recv_type"]
                if not rt or rt == EXT or ev["kind"] != "call" or ev["argc"] < 1:
                    continue
                rec = by[rt][ev["name"]]
                rec[0] += 1
                rec[2] += 1 if ev["as_stmt"] else 0
                rec[3] += 1 if ev["argc"] >= 2 else 0
                sv = ev["svals"][0] if ev.get("svals") else None
                if sv is not None:
                    rec[1] += 1
                    rec[4][sv[0]] += 1
    out = []
    thr = cfg["key_literal_ratio"]
    for rt in sorted(by):
        rd, wr = [], []
        for name in sorted(by[rt]):
            c, lit, st, a2, keys = by[rt][name]
            if lit / c < thr:
                continue
            if st / c < 0.5:
                rd.append(name)
            elif a2 / c >= 0.5:
                wr.append(name)
        if not rd or not wr:
            continue
        kr = sum((by[rt][n][4] for n in rd), Counter())
        kw = sum((by[rt][n][4] for n in wr), Counter())
        calls = sum(by[rt][n][0] for n in rd + wr)
        lit = sum(by[rt][n][1] for n in rd + wr)
        if calls < cfg["key_min_calls"] or not (set(kr) & set(kw)):
            continue
        keys = kr + kw
        out.append((rt, ";".join(rd), ";".join(wr), calls, round(lit / calls, 4), len(keys),
                    ", ".join(k for k, _ in keys.most_common(10))))
    return out


# ---------------- R5 값 연결 / R6 클래스↔XML ----------------
def _norm_file(v):
    v = v.strip().lstrip("/").replace("\\", "/")
    base = v.rsplit("/", 1)[-1]
    if "." in base:
        v = v[: len(v) - len(base)] + base.rsplit(".", 1)[0]
    return v


WHERE_MAX = 200  # 같은 값이 나오는 XML 위치를 이만큼까지 모아 두고, 연결할 때 가까운 곳을 고른다
LINK_MAX = 5


def _base(path):
    b = path.replace("\\", "/").rsplit("/", 1)[-1]
    return b.rsplit(".", 1)[0] if "." in b else b


def _dir(path):
    return path.replace("\\", "/").rsplit("/", 1)[0] if "/" in path else ""


def _common_dir(a, b):
    pa, pb = _dir(a).split("/"), _dir(b).split("/")
    n = 0
    for x, y in zip(pa, pb):
        if x != y:
            break
        n += 1
    return n


def nearest(locs, java_path, names):
    """같은 값이 여러 XML 위치에 있을 때: ① 파일 이름이 호출한 클래스 이름과 같은 곳
    ② 없으면 자바 파일과 폴더 경로가 가장 많이 겹치는 곳(다른 곳보다 깊게 겹칠 때만). 반환 (위치들, 방법)."""
    if len(locs) <= 1:
        return locs, None
    same = [l for l in locs if l[0] and _base(l[0]) in names]
    if same:
        return same[:LINK_MAX], "같은 이름 파일"
    sc = [(_common_dir(l[0], java_path), l) for l in locs]
    best = max(c for c, _ in sc)
    top = [l for c, l in sc if c == best]
    if best > 0 and len(top) < len(locs):
        return top[:LINK_MAX], "가까운 폴더"
    return locs[:LINK_MAX], None


def build_targets(xfacts, allfiles):
    """대상 집합: XML (태그@속성), XML 복합(루트속성값.요소id/name), 파일 경로 접미."""
    targets = defaultdict(set)
    where = defaultdict(list)  # (target, value) -> [(path, line, tag, attr)]
    for x in xfacts:
        if not x["ok"]:
            continue
        root_vals = [(k, v) for k, v in (x.get("root_attrs") or {}).items()
                     if " " not in v and "/" not in v and ":" not in v and not k.startswith("xmlns")]
        for nd in x["nodes"]:
            line, tag, attr, val = nd[:4]
            key = "xml:%s@%s" % (tag, attr)
            targets[key].add(val)
            if len(where[(key, val)]) < WHERE_MAX:
                where[(key, val)].append((x["path"], line, tag, attr))
            if attr != "#text" and root_vals:
                for rk, rv in root_vals:
                    ck = "xml:%s@%s+%s@%s" % (x["root"], rk, tag, attr)
                    cv = rv + "." + val
                    targets[ck].add(cv)
                    if len(where[(ck, cv)]) < WHERE_MAX:
                        where[(ck, cv)].append((x["path"], line, tag, attr))
    for rel in allfiles:
        nf = _norm_file(rel)
        parts = nf.split("/")
        for i in range(len(parts)):
            suf = "/".join(parts[i:])
            targets["file:path"].add(suf)
            if len(where[("file:path", suf)]) < 5:
                where[("file:path", suf)].append((rel, 0, "", ""))
    return targets, where


def value_links(idx, xfacts, allfiles, cfg, pairs=()):
    targets, where = build_targets(xfacts, allfiles)
    # Java 문맥: (수신타입|?, 메서드, 인자위치)
    ctx_vals = defaultdict(set)
    ctx_calls = defaultdict(list)
    uinfo = {}
    for t in idx.all_types:
        names = {t["simple"]}
        o = t
        while o.get("outer_fqn") and o["outer_fqn"] in idx.types:
            o = idx.types[o["outer_fqn"]]
            names.add(o["simple"])
        for m in t["methods"]:
            uinfo[m["unit_key"]] = (t["path"], names)
            for ev in m["calls"]:
                if ev["kind"] not in ("call", "new"):
                    continue
                rt = ev["recv_type"] if ev["recv_type"] and ev["recv_type"] != EXT else "?"
                for pos, sv in enumerate(ev.get("svals") or []):
                    if sv is None:
                        continue
                    c = "%s.%s#%d" % (rt, ev["name"], pos)
                    ctx_vals[c].add(sv[0])
                    ctx_calls[c].append((m["unit_key"], ev["seq"], ev["line"], sv[0], sv[1]))
    # 값별 문맥 수(Java 문맥 + XML 키)
    vctx = Counter()
    for c, vs in ctx_vals.items():
        for v in vs:
            vctx[v] += 1
    for k, vs in targets.items():
        if k.startswith("xml:"):
            for v in vs:
                vctx[v] += 1

    def ok(v):
        return (len(v) >= cfg["min_value_len"] and v.strip().lower() not in BOOLISH
                and vctx[v] <= cfg["max_contexts"])

    inv = defaultdict(set)
    for k, vs in targets.items():
        for v in vs:
            inv[v].add(k)
    rules, links = [], []
    for c in sorted(ctx_vals):
        vs = {v for v in ctx_vals[c] if ok(v)}
        if not vs:
            continue
        hit = Counter()
        for v in vs:
            ks = set(inv.get(v, ()))
            fv = _norm_file(v)
            if fv in targets["file:path"]:
                ks.add("file:path")
            for k in ks:
                hit[k] += 1
        if not hit:
            continue
        best_k, best_n = sorted(hit.items(), key=lambda x: (-x[1], x[0]))[0]
        ratio = best_n / len(vs)
        adopted = len(vs) >= cfg["min_values"] and ratio >= cfg["min_match"]
        near = (not adopted) and (ratio >= cfg["near_miss_match"]) and len(vs) >= cfg["near_miss_min_values"]
        if adopted or near:
            rt, rest = c.rsplit(".", 1)[0], c.rsplit(".", 1)[1]
            rules.append({"context": c, "values": len(vs), "matched": best_n, "target": best_k,
                          "ratio": round(ratio, 4), "status": "ADOPTED" if adopted else "NEAR_MISS",
                          "second": ";".join("%s=%d" % kv for kv in sorted(hit.items(), key=lambda x: (-x[1], x[0]))[1:3])})
        if adopted:
            for uk, seq, line, v, via in ctx_calls[c]:
                key = v if best_k != "file:path" else _norm_file(v)
                if not ok(v) or key not in targets[best_k]:
                    continue
                locs = where.get((best_k, key), [("", 0, "", "")])
                jp, nm = uinfo.get(uk, ("", set()))
                locs, _how = nearest(locs, jp, nm)
                for (p, l, tg, at) in locs:
                    links.append((uk, seq, line, c, v, via, best_k, p, l, tg, at))
    # 같은 이름 짝 근거: 호출한 클래스와 이름이 같은 XML 파일 안에 그 값이 속성값으로 있으면 잇는다
    # (같은 값을 여러 클래스가 되풀이해 써서 위 통계 규칙에 안 걸리는 경우. 근거가 파일 짝이라 값 종류 수와 상관없다).
    pf = defaultdict(set)
    for fqn, path, _e, _h in pairs:
        pf[fqn].add(path)
    if pf:
        xi = defaultdict(list)
        want = {p for ps in pf.values() for p in ps}
        for x in xfacts:
            if x["path"] in want and x.get("ok"):
                for nd in x["nodes"]:
                    if nd[2] != "#text":
                        xi[(x["path"], nd[3])].append((nd[0], nd[1], nd[2]))
        done = {(l[0], l[1]) for l in links}
        top = {}
        for t in idx.all_types:
            o = t
            while o.get("outer_fqn") and o["outer_fqn"] in idx.types:
                o = idx.types[o["outer_fqn"]]
            for m in t["methods"]:
                top[m["unit_key"]] = o["fqn"]
        for c in sorted(ctx_calls):
            for uk, seq, line, v, via in ctx_calls[c]:
                if (uk, seq) in done or len(v) < cfg["min_value_len"] or v.strip().lower() in BOOLISH:
                    continue
                for path in sorted(pf.get(top.get(uk), ())):
                    for (l, tg, at) in xi.get((path, v), ())[:LINK_MAX]:
                        links.append((uk, seq, line, c, v, via, "pair:%s@%s" % (tg, at), path, l, tg, at))
    links.sort()
    return rules, links


def file_pairs(idx, allfiles, min_len=3):
    """같은 이름 짝: 최상위 클래스 이름과 확장자를 뺀 파일 이름이 같은 자바 외 파일(정의·설정·스크립트 등).
    같은 이름 클래스가 여럿이면 폴더 경로가 가장 많이 겹치는 하나(동점이면 잇지 않음)."""
    by_simple = defaultdict(list)
    for f, t in idx.types.items():
        if named(t) and not t.get("outer_fqn") and not t.get("dup"):
            by_simple[t["simple"]].append(t)
    out = []
    for rel in allfiles:
        if rel.lower().endswith(".java"):
            continue
        b = _base(rel)
        cands = by_simple.get(b)
        if not cands or len(b) < min_len:
            continue
        ext = rel.rsplit(".", 1)[-1].lower() if "." in rel.rsplit("/", 1)[-1] else ""
        if len(cands) == 1:
            out.append((cands[0]["fqn"], rel, ext, "같은 이름"))
            continue
        sc = sorted(((_common_dir(rel, t["path"]), t["fqn"]) for t in cands), reverse=True)
        if sc[0][0] > sc[1][0]:
            out.append((sc[0][1], rel, ext, "같은 이름(가까운 폴더)"))
    out.sort()
    return out


def class_xml_links(idx, xfacts):
    fq = {f: t for f, t in idx.types.items()}
    by_simple = defaultdict(list)
    for f, t in fq.items():
        if named(t):
            by_simple[t["simple"]].append(f)
    out = []
    for x in xfacts:
        if not x["ok"]:
            continue
        for nd in x["nodes"]:
            line, tag, attr, val = nd[:4]
            v = val.strip()
            v2 = v.replace("$", ".")
            hit, how = None, None
            if v2 in fq:
                hit, how = v2, "fqn"
            elif _IDENT.match(v) and len(v) >= 3 and len(by_simple.get(v, ())) == 1:
                hit, how = by_simple[v][0], "simple"
            if hit:
                t = fq[hit]
                out.append((hit, t["kind"], "interface" if t["kind"] == "interface" else "class", how,
                            x["path"], line, tag, attr, v))
    out.sort()
    return out
