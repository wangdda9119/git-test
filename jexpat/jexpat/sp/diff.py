"""패턴 구성원이 대표와 얼마나 같은지: 구성원마다 대표 틀과 다른 줄을 센다.

- 비교는 묶을 때와 같은 형태(값·이름을 기호로 바꾸고, 변수 번호 v1·v2…는 모두 v로 본 줄)로 한다. 그래서 빈칸(값·이름) 차이는 '다른 줄'로 세지 않는다.
- 다른 줄 수 = 줄 나무를 대표와 같게 만드는 최소 편집 수(바뀐 줄 + 빠진 줄 + 더해진 줄). 묶을 때 쓴 기준과 같은 계산이다.
- 같은 줄 비율 = 1 - 다른 줄 수 / (대표 줄 수와 이 구성원 줄 수 중 큰 쪽)
- 바로 이어 반복되는 같은 줄은 1줄로 접어 비교한다. 반복 횟수만 다른 구성원은 '반복 횟수만 다름'으로 따로 센다.
"""
from .cluster import line_tree, tree_edits
from .units import raw_text

CATS = ["완전 일치", "반복 횟수만 다름", "1줄 다름", "2줄 다름", "3줄 이상 다름"]


def _raw(u, j):
    rp = u["rep"]
    return raw_text(rp["lines"][rp["l3_idx"][j]][1]).strip()


def member_diffs(p, variants, units_of, top_of):
    c = p["members"][0]
    ru = units_of[c][0]
    rep_tree = line_tree(variants[c]["l3"])
    nrep = len(variants[c]["l3"])
    rows = []
    for v in p["members"]:
        edits = [] if v == c else tree_edits(rep_tree, line_tree(variants[v]["l3"]))
        nmem = len(variants[v]["l3"])
        n = len(edits)
        ratio = 1.0 - n / max(nrep, nmem, 1)
        for u in units_of[v]:
            if n == 0:
                cat = CATS[0] if u["rep"]["hc2"] == ru["rep"]["hc2"] else CATS[1]
            else:
                cat = CATS[min(n, 3) + 1]
            det = []
            for kind, i, j in edits:
                if kind == "바뀜":
                    det.append("바뀜 대표 %d행: %s  →  %s" % (i + 1, _raw(ru, i), _raw(u, j)))
                elif kind == "빠짐":
                    det.append("빠짐 대표 %d행: %s" % (i + 1, _raw(ru, i)))
                else:
                    det.append("추가 (이 구성원 %d행): %s" % (j + 1, _raw(u, j)))
            rows.append((p["id"], u["unit_id"], top_of(u["type_fqn"]), cat, n, round(ratio, 4), nrep, nmem,
                         u["unit_id"] == ru["unit_id"], "\n".join(det)))
    rows.sort(key=lambda r: (r[4], r[1]))
    return rows
