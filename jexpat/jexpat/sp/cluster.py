"""SP 2단계: 같은 모양 단위 묶기.

1) 완전히 같은 모양(L3 해시 동일)은 한 '변형'으로 합친다(가중치 = 단위 수).
2) 비슷한 변형 후보 찾기: MinHash(줄·연속 두 줄 집합의 서명) + LSH(서명 일부가 같은 것끼리 후보).
3) 후보 확인: 문장 줄 나무 편집 거리(APTED) / 큰 쪽 줄 수 ≤ apted_max.
4) 묶기: 단위가 많은 변형부터 중심으로 삼고, 확인된 이웃을 붙인다(결정적 순서).
"""
import hashlib
from collections import defaultdict

import numpy as np

M64 = np.uint64(0xFFFFFFFFFFFFFFFF)


def _mix(z):
    z = z + np.uint64(0x9E3779B97F4A7C15)
    z = (z ^ (z >> np.uint64(30))) * np.uint64(0xBF58476D1CE4E5B9)
    z = (z ^ (z >> np.uint64(27))) * np.uint64(0x94D049BB133111EB)
    return z ^ (z >> np.uint64(31))


def _h64(s):
    return int.from_bytes(hashlib.blake2b(s.encode("utf-8"), digest_size=8).digest(), "little")


def shingles(lines):
    s = set(lines)
    s.update(a + "\n" + b for a, b in zip(lines, lines[1:]))
    return s


def lsh_params(num_perm, threshold):
    best = None
    for r in range(1, num_perm + 1):
        if num_perm % r:
            continue
        b = num_perm // r
        t = (1.0 / b) ** (1.0 / r)
        if t <= threshold and (best is None or t > best[2]):
            best = (b, r, t)
    return best or (num_perm, 1, 1.0 / num_perm)


def minhash(sets, num_perm, seed):
    rng = np.random.default_rng(seed)
    seeds = rng.integers(0, 2 ** 63, size=num_perm, dtype=np.uint64)
    sig = np.empty((len(sets), num_perm), dtype=np.uint64)
    with np.errstate(over="ignore"):
        for i, s in enumerate(sets):
            x = np.fromiter((_h64(v) for v in sorted(s)), dtype=np.uint64, count=len(s))
            if len(x) == 0:
                sig[i] = M64
                continue
            sig[i] = _mix(x[None, :] ^ seeds[:, None]).min(axis=1)
    return sig


def candidates(sig, b, r):
    buckets = defaultdict(list)
    for i in range(sig.shape[0]):
        row = sig[i]
        for band in range(b):
            key = (band, row[band * r:(band + 1) * r].tobytes())
            buckets[key].append(i)
    pairs = defaultdict(set)
    for key in sorted(buckets, key=lambda k: (k[0], k[1])):
        ids = buckets[key]
        if len(ids) < 2 or len(ids) > 2000:
            continue
        for i in ids:
            for j in ids:
                if i != j:
                    pairs[i].add(j)
    return pairs


class _Node:
    __slots__ = ("name", "children", "idx")

    def __init__(self, name, idx=-1):
        self.name = name
        self.children = []
        self.idx = idx


def line_tree(lines):
    """'depth|text' 줄 목록 → 나무(들여쓰기 깊이로 부모 결정)."""
    root = _Node("ROOT")
    stack = [(-1, root)]
    for i, ln in enumerate(lines):
        d, _, txt = ln.partition("|")
        d = int(d)
        node = _Node(txt, i)
        while stack[-1][0] >= d:
            stack.pop()
        stack[-1][1].children.append(node)
        stack.append((d, node))
    return root


def _cfg():
    from apted import Config

    class C(Config):
        def rename(self, x, y):
            return 0 if x.name == y.name else 1

        def children(self, x):
            return x.children
    return C()


def tree_dist(a, b):
    from apted import APTED
    return APTED(a, b, _cfg()).compute_edit_distance()


def tree_edits(a, b):
    """a→b로 바꾸는 최소 편집: [('바뀜', i, j) | ('빠짐', i, None) | ('추가', None, j)] (i, j = 줄 번호)."""
    from apted import APTED
    out = []
    for x, y in APTED(a, b, _cfg()).compute_edit_mapping():
        if x is not None and x.idx < 0:
            continue
        if x is None:
            out.append(("추가", None, y.idx))
        elif y is None:
            out.append(("빠짐", x.idx, None))
        elif x.name != y.name:
            out.append(("바뀜", x.idx, y.idx))
    out.sort(key=lambda e: (e[1] if e[1] is not None else e[2], e[0]))
    return out


def cluster(variants, pcfg, log=print):
    """variants: [{'h3','l3','weight'}] 정렬된 목록. 반환: (묶음 목록[[변형 번호…]], 거리 dict, 통계)."""
    n = len(variants)
    order = sorted(range(n), key=lambda i: (-variants[i]["weight"], -len(variants[i]["l3"]), variants[i]["h3"]))
    elig = [i for i in range(n) if len(variants[i]["l3"]) <= pcfg["max_lines"]]
    b, r, t = lsh_params(pcfg["num_perm"], pcfg["lsh_threshold"])
    sig = minhash([shingles(variants[i]["l3"]) for i in elig], pcfg["num_perm"], pcfg["seed"])
    cand_local = candidates(sig, b, r)
    cand = {elig[i]: {elig[j] for j in js} for i, js in cand_local.items()}
    trees = {}
    dist = {}
    pairs_done = 0
    assigned = {}
    clusters = []
    amax = pcfg["apted_max"]
    for c in order:
        if c in assigned:
            continue
        members = [c]
        assigned[c] = c
        dist[c] = 0.0
        lc = len(variants[c]["l3"])
        for j in sorted(cand.get(c, ()), key=lambda j: (-variants[j]["weight"], variants[j]["h3"])):
            if j in assigned:
                continue
            lj = len(variants[j]["l3"])
            big = max(lc, lj)
            if abs(lc - lj) > amax * big:
                continue
            if pairs_done >= pcfg["max_pairs"]:
                break
            pairs_done += 1
            if c not in trees:
                trees[c] = line_tree(variants[c]["l3"])
            if j not in trees:
                trees[j] = line_tree(variants[j]["l3"])
            d = tree_dist(trees[c], trees[j]) / big
            if d <= amax:
                members.append(j)
                assigned[j] = c
                dist[j] = round(d, 4)
        clusters.append(members)
    stats = {"variants": n, "lsh_bands": b, "lsh_rows": r, "lsh_threshold": round(t, 3),
             "candidate_variants": len(cand), "pairs_checked": pairs_done,
             "pairs_limit_hit": pairs_done >= pcfg["max_pairs"]}
    return clusters, dist, stats
