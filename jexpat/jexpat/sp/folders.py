"""1단계 폴더(업무) 단위 보기: 메서드 대신 '업무 폴더'를 한 덩어리로 보고, 폴더 구성이 같은 것끼리 묶는다.

업무 폴더 찾기(프로젝트 데이터에 맞춘 이름 목록 없이, 폴더 트리 모양만 씀):
  1) 역할 폴더 이름 R = 이름이 서로 다른 부모 폴더 folder_role_min_parents개 이상 아래에 되풀이되고,
     다른 R 후보와 같은 부모 아래 함께 나오는 일이 그만큼(부모 이름 기준) 되풀이되는 폴더 이름
     (예: 업무마다 biz·uio·xsql, service·web 을 함께 두면 R에 든다. 업무 이름이 따로따로 되풀이되는 것은 안 든다).
  2) 폴더 d가 역할 폴더 = d의 이름이 R에 있거나, 옆(같은 부모)에 R 이름 폴더가 2개 이상이거나,
     옆에 1개 있고 d 아래에는 R 이름 폴더가 없을 때(예: 업무 폴더 아래 batch 옆에 xsql).
     역할 폴더 안의 폴더(service/impl 등)도 역할 쪽으로 본다. 다른 역할 폴더를 아래에 품는 이름(모듈마다 있는 src)은 뺀다.
  3) 파일 폴더에서 위로 올라가며 역할 폴더를 건너뛰고, 처음 만나는 역할 아닌 폴더 = 업무 폴더.
  하위 폴더를 나누지 않는 소스(한 폴더에 다 둠)는 파일 폴더 그대로가 업무 폴더가 된다.

폴더 구성 표지(비교에 쓰는 것):
  dir:하위 역할 폴더 경로, role:클래스 역할(프로필 class_roles 우선, 없으면 기본 단계 역할),
  ext:자바 아닌 파일 확장자, edge:같은 폴더 안 역할→역할 호출, pair:역할→같은 이름 파일 확장자.
묶기: 하위 역할 폴더가 있는 폴더는 배치 표지(dir·ext)로, 없는 평평한 폴더는 든 메서드 세부 틀(얇은 틀 제외)의
  구성으로 묶는다(basis 칸). 흔한 구성부터 대표로 삼고, 대표와 겹침 비율(Jaccard) folder_similar 이상이면
  그 틀에 붙인다(더 가지거나 덜 가진 것은 '일부'로 보임). similarity 칸 = 대표와의 Jaccard.
  역할·호출·같은 이름 파일은 묶는 데 쓰지 않고, 틀 안에서 공통/일부로 나눠 보여 준다."""
import json
import os
from collections import Counter, defaultdict

from .units import h

V, I, D = "VARCHAR", "BIGINT", "DOUBLE"
SCHEMA = {
    "sp_folders": [("folder", V), ("folder_pattern", V), ("similarity", D), ("java_files", I), ("other_files", I),
                   ("classes", I), ("units", I), ("units_in_pattern", I), ("lines", I), ("sub_dirs", V),
                   ("roles", V), ("exts", V), ("edges", V), ("calls_out", I), ("call_targets", V), ("shapes", V),
                   ("main_patterns", V)],
    "sp_folder_patterns": [("folder_pattern", V), ("folders", I), ("same", I), ("classes", I), ("units", I),
                           ("common", V), ("partial", V), ("rep_folder", V), ("examples", V),
                           ("common_patterns", V), ("member_list", V), ("basis", V)],
    "sp_folder_classes": [("folder", V), ("type_fqn", V), ("role", V), ("shape_id", V), ("units", I),
                          ("units_in_pattern", I), ("patterns", V), ("thin_units", I)],
}
KINDS = (("dir", "하위 폴더"), ("role", "클래스 역할"), ("ext", "정의 파일"), ("edge", "역할 간 호출"),
         ("pair", "같은 이름 파일"), ("pat", "세부 틀"))


def _parent(d):
    return d.rsplit("/", 1)[0] if "/" in d else ""


def _base(d):
    return d.rsplit("/", 1)[-1]


def business_folders(dirs, java_dirs, min_parents=3):
    """반환 (폴더→업무 폴더 함수, 역할 폴더 이름 목록).
    dirs: 모든 파일 폴더, java_dirs: 분석한 자바 파일 폴더. 판단에는 자바 폴더와 그 조상, 그 조상 바로 아래 폴더만 쓴다
    (resources·webapp 안 깊은 폴더에 패키지 경로가 되풀이되는 것을 역할로 잘못 보지 않게)."""
    anc = set()
    for d in java_dirs:
        while d:
            anc.add(d)
            d = _parent(d)
    alld = set(anc)
    for d in dirs:
        while d:
            if _parent(d) in anc or not _parent(d):
                alld.add(d)
            d = _parent(d)
    parents = defaultdict(set)
    kids = defaultdict(set)
    occ = defaultdict(list)
    for d in alld:  # 부모 '이름' 수: 모듈마다 같은 패키지 경로가 되풀이되는 것(com/acme…)은 역할로 보지 않음
        parents[_base(d)].add(_base(_parent(d)))
        kids[_parent(d)].add(_base(d))
        occ[_base(d)].append(d)
    R = {b for b, ps in parents.items() if len(ps) >= min_parents}
    # 역할 폴더는 '함께 나오는 묶음'으로 되풀이된다(biz·uio·xsql, service·web).
    # 다른 후보 이름과 같은 부모 아래 함께 있는 경우가 이름이 다른 부모 min_parents곳 이상이어야 역할로 본다.
    # (업무 이름이 여기저기 따로 되풀이되는 것 — loan, card 등 — 은 역할로 보지 않음)
    together = defaultdict(set)
    for p, ks in kids.items():
        ks = sorted(k for k in ks if k in R)
        for i, a in enumerate(ks):
            for b in ks[i + 1:]:
                together[(a, b)].add(_base(p))
    keep = set()
    for (a, b), ps in together.items():
        if len(ps) >= min_parents:
            keep |= {a, b}
    R &= keep
    # 다른 역할 폴더를 아래에 품는 이름(모듈마다 있는 src 등)은 역할이 아님: 나온 곳의 절반 이상이 그러면 뺀다
    below = defaultdict(int)
    for d in alld:
        x = _parent(d)
        if _base(d) in R:
            seen = set()
            while x:
                if _base(x) in R and x not in seen:
                    seen.add(x)
                    below[x] = 1
                x = _parent(x)
    R = {b for b in R if sum(below.get(d, 0) for d in occ[b]) * 2 < len(occ[b])}
    memo = {}

    def is_role(d):
        if not d:
            return False
        if d in memo:
            return memo[d]
        r = _base(d) in R
        if not r:
            sib = sum(1 for k in kids[_parent(d)] if k in R)
            # 옆에 역할 폴더가 2개 이상이거나, 옆에 1개 있고 자기 아래에는 역할 폴더가 없는 코드 폴더
            r = sib >= 2 or (sib >= 1 and not any(k in R for k in kids[d]))
        if not r:  # 역할 폴더 안의 폴더(service/impl 등)도 역할 쪽
            r = _base(_parent(d)) in R and is_role(_parent(d))
        memo[d] = r
        return r

    def biz(d):
        x = d
        while x and is_role(x):
            x = _parent(x)
        return x
    return biz, sorted(R)


def _jac(a, b):
    return len(a & b) / len(a | b) if a or b else 1.0


def _fmt(feats, kind):
    return ", ".join(sorted(f.split(":", 1)[1] for f in feats if f.startswith(kind + ":")))


def _desc(feats, cnt=None, n=0):
    out = []
    for k, t in KINDS:
        xs = sorted(f for f in feats if f.startswith(k + ":"))
        if xs:
            out.append("%s: %s" % (t, ", ".join(x.split(":", 1)[1] + ("(%d/%d)" % (cnt[x], n) if cnt else "")
                                                for x in xs)))
    return " | ".join(out)


def analyze(out, units, assign, shape_of_cls, pcfg, profiles=(), thin=frozenset()):
    """units: 1단계 단위 목록, assign: unit_id→(패턴, 거리), shape_of_cls: 클래스→모양 id, thin: 얇은 틀 패턴 id."""
    import duckdb
    from ..profile import class_role
    T = {k: [] for k in SCHEMA}
    con = duckdb.connect(os.path.join(out, "fnd.duckdb"), read_only=True)
    tabs = {r[0] for r in con.execute("show tables").fetchall()}
    if "all_files" in tabs:
        files = [(p, d or "", e or "") for p, d, e in con.execute("select path, dir, ext from all_files").fetchall()]
    else:
        files = [(p, _parent(p), ("." + _base(p).rsplit(".", 1)[-1].lower()) if "." in _base(p) else "")
                 for p, in con.execute("select path from files").fetchall()]
    lines = dict(con.execute("select path, coalesce(lines, 0) from files where kind = 'java'").fetchall())
    fc = json.loads(dict(con.execute("select key, value from run_info").fetchall()).get("config") or "{}")
    tdirs = set(fc.get("test_dirs") or ["test", "tests"])
    # 분석에서 뺀 파일(테스트 폴더, 분석하지 않은 자바)은 폴더 판단에도 쓰지 않는다
    files = [f for f in files if not any(p in tdirs for p in f[1].split("/"))
             and (f[2] != ".java" or f[0] in lines)]
    types = {}
    for fqn, path, simple, role, outer, anon, local in con.execute(
            'select fqn, path, simple, role, "outer", is_anon, is_local from types where not is_dup').fetchall():
        types[fqn] = (path, simple, role, outer, anon or local)
    owner = dict(con.execute("select unit_key, type_fqn from methods").fetchall())
    calls = con.execute("select unit_key, recv_type from calls where recv_type is not null and recv_type <> ''"
                        ).fetchall()
    pairs = con.execute("select type_fqn, ext from file_pairs").fetchall() if "file_pairs" in tabs else []
    con.close()

    def top(f):
        seen = set()
        while f in types and types[f][3] and f not in seen:
            seen.add(f)
            f = types[f][3]
        return f

    biz, R = business_folders([f[1] for f in files], [f[1] for f in files if f[2] == ".java"],
                              pcfg.get("folder_role_min_parents", 3))
    role_memo = {}

    def role(fqn):
        if fqn not in role_memo:
            t = types.get(fqn)
            role_memo[fqn] = (class_role(t[1], profiles) or t[2] or "기타") if t else None
        return role_memo[fqn]

    F = defaultdict(lambda: {"java": 0, "other": 0, "lines": 0, "feats": set(), "roles": Counter(), "classes": set(),
                             "units": 0, "inpat": 0, "out": 0, "targets": Counter(), "shapes": Counter(),
                             "pats": Counter()})
    C = defaultdict(lambda: {"units": 0, "inpat": 0, "thin": 0, "pats": Counter()})
    for path, d, ext in files:
        if ext == ".java":
            f = F[biz(d)]
            f["java"] += 1
            f["lines"] += lines.get(path, 0)
    for path, d, ext in files:  # 자바 없는 폴더는 업무 폴더로 세지 않음
        b = biz(d)
        if b not in F:
            continue
        if d != b:
            F[b]["feats"].add("dir:" + d[len(b):].lstrip("/"))
        if ext != ".java" and not _base(path).startswith("."):
            F[b]["other"] += 1
            if ext:
                F[b]["feats"].add("ext:" + ext)
    folder_of = {}
    for fqn, (path, simple, rl, outer, anon) in types.items():
        b = biz(_parent(path))
        if b not in F:
            continue
        folder_of[fqn] = b
        if not outer and not anon:
            r = role(fqn)
            F[b]["roles"][r] += 1
            F[b]["feats"].add("role:" + r)
            F[b]["classes"].add(fqn)
            if fqn in shape_of_cls:
                F[b]["shapes"][shape_of_cls[fqn]] += 1
    for uk, rt in calls:
        src = top(owner.get(uk, ""))
        dst = top(rt)
        if src not in folder_of or dst not in folder_of or src == dst:
            continue
        a, b = folder_of[src], folder_of[dst]
        if a == b:
            F[a]["feats"].add("edge:%s>%s" % (role(src), role(dst)))
        else:
            F[a]["out"] += 1
            F[a]["targets"][b] += 1
    for fqn, ext in pairs:
        t = top(fqn)
        if t in folder_of:
            F[folder_of[t]]["feats"].add("pair:%s>.%s" % (role(t), ext))
    for u in units:
        b = folder_of.get(top(u["type_fqn"]))
        if b is None or u["status"] != "UNIT":
            continue
        F[b]["units"] += 1
        F[b]["inpat"] += u["unit_id"] in assign
        c = C[top(u["type_fqn"])]
        c["units"] += 1
        if u["unit_id"] in assign:
            pid = assign[u["unit_id"]][0]
            c["inpat"] += 1
            c["pats"][pid] += 1
            if pid in thin:
                c["thin"] += 1
            else:
                F[b]["pats"][pid] += 1
    # 묶기. 하위 폴더·정의 파일 배치가 있는 폴더는 배치로, 없는 폴더(평평한 업무 폴더)는 든 메서드 세부 틀 구성으로.
    th = pcfg.get("folder_similar", 0.7)
    lay = {b: frozenset(x for x in F[b]["feats"] if x.startswith(("dir:", "ext:"))) for b in F}
    comp = {b: frozenset("pat:" + x for x in F[b]["pats"]) for b in F}
    # 배치 기준은 하위 역할 폴더가 있을 때만(정의 파일 확장자만 같은 것으로는 묶지 않음)
    has_dir = {b: any(x.startswith("dir:") for x in lay[b]) for b in F}
    basis = {b: ("배치" if has_dir[b] else "세부 틀 구성" if comp[b] else None) for b in F}
    key = {b: (lay[b] if has_dir[b] else comp[b]) for b in F}
    groups = []
    member = {}
    for bs in ("배치", "세부 틀 구성"):
        fs_ = [b for b in F if basis[b] == bs]
        freq = Counter(key[b] for b in fs_)
        order = sorted(fs_, key=lambda b: (-freq[key[b]], -len(F[b]["classes"]), b))  # 흔한 구성을 먼저 대표로
        start = len(groups)
        for b in order:
            fs = key[b]
            best, bk = None, (-1.0, 0)
            for gi in range(start, len(groups)):
                j = _jac(fs, key[groups[gi][0]])
                if j >= th and (j, -gi) > bk:
                    best, bk = gi, (j, -gi)
            if best is not None:
                groups[best].append(b)
                member[b] = (best, bk[0])
            else:
                groups.append([b])
                member[b] = (len(groups) - 1, 1.0)
    for b in F:
        member.setdefault(b, (None, None))
    gid = {}
    used = set()
    for gi, g in enumerate(groups):
        if len(g) < pcfg.get("folder_min_members", 2):
            continue
        bs = basis[g[0]]
        sig = h(bs + "\n" + "\n".join(sorted(key[g[0]])))[:8]
        pid, k = "FP-" + sig, 2
        while pid in used:
            pid = "FP-%s-%d" % (sig, k)
            k += 1
        used.add(pid)
        gid[gi] = pid
        allf = [F[b]["feats"] | comp[b] for b in g]
        common = set.intersection(*allf) if allf else set()
        partial = set.union(*allf) - common
        # 틀 안 폴더 절반 이상이 가진 메서드 패턴(얇은 틀 제외) = 공통 세부 틀
        pc = Counter(x for b in g for x in F[b]["pats"])
        cp = sorted((x for x, n in pc.items() if n * 2 >= len(g)), key=lambda x: (-pc[x], x))
        T["sp_folder_patterns"].append((pid, len(g), sum(1 for b in g if key[b] == key[g[0]]),
                                        sum(len(F[b]["classes"]) for b in g), sum(F[b]["units"] for b in g),
                                        _desc(common), _desc(partial, Counter(x for a in allf for x in a), len(g)), g[0],
                                        ", ".join(sorted(g)[:5]), ", ".join("%s(%d/%d)" % (x, pc[x], len(g)) for x in cp[:10]),
                                        "\n".join(sorted(b or "(최상위)" for b in g)), bs))
    T["sp_folder_patterns"].sort(key=lambda r: (-r[1], -r[3], r[0]))
    for b in sorted(F):
        f = F[b]
        gi, j = member[b]
        T["sp_folders"].append((b or "(최상위)", gid.get(gi), round(j, 3) if gi in gid else None, f["java"], f["other"],
                                len(f["classes"]), f["units"], f["inpat"], f["lines"], _fmt(f["feats"], "dir"),
                                ", ".join("%s %d" % (r, n) for r, n in sorted(f["roles"].items(), key=lambda x: (-x[1], x[0]))),
                                _fmt(f["feats"], "ext"), _fmt(f["feats"], "edge"), f["out"],
                                ", ".join("%s(%d)" % (t or "(최상위)", n) for t, n in f["targets"].most_common(3)),
                                ", ".join("%s(%d)" % (s, n) for s, n in f["shapes"].most_common(3)),
                                ", ".join("%s(%d)" % (x, n) for x, n in f["pats"].most_common(3))))
        for t in sorted(f["classes"]):
            c = C.get(t) or {"units": 0, "inpat": 0, "thin": 0, "pats": Counter()}
            T["sp_folder_classes"].append((b or "(최상위)", t, role(t), shape_of_cls.get(t), c["units"], c["inpat"],
                                           ", ".join("%s(%d)" % (x, n) for x, n in sorted(c["pats"].items(), key=lambda x: (-x[1], x[0]))),
                                           c["thin"]))
    stats = {"role_dir_names": R, "folders": len(F), "patterns": len(gid),
             "by_basis": dict(Counter(basis[groups[gi][0]] for gi in gid)),
             "in_pattern": sum(1 for b in F if member[b][0] in gid)}
    return T, stats
