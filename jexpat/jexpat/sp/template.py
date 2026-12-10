"""SP 3단계: 묶음 → 템플릿(필수 줄·선택 줄·빈칸) + 빈칸 종류 + 구체도 + 패턴 ID + 기계적 요약.

요약은 해석하지 않는다. 틀에 실제로 적힌 것(호출 이름 순서, 분기·반복 수, 빈칸 수)만 센다.
"""
import difflib
import hashlib
import re
from collections import Counter

from .units import raw_text

HOLE_BY_L2 = {"NUM": "숫자", "BOOL": "참거짓", "CHR": "문자열"}
TRIVIAL = "사소(공백만 다름)"
KW = {"if", "else", "for", "while", "do", "try", "catch", "finally", "switch", "case", "return", "new", "throw",
      "synchronized", "super", "this"}
_NAME = re.compile(r"^[A-Za-z_$][A-Za-z0-9_$]*$")
_INTERNAL = re.compile(r"^(IT|IM|v|f)\d+$")
_VAR = re.compile(r"^v\d+$")
_NOISE = re.compile(r"\s+", re.UNICODE)


def _strip(v):
    if v.startswith('"""') and v.endswith('"""'):
        return v[3:-3]
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        return v[1:-1]
    return v


def _align(a, b):
    """대표 줄 a ↔ 구성원 줄 b 맞추기. 반환: (같은 줄 대응 {i: j}, 다른 모양으로 바뀐 줄 {i: (j1, j2)})."""
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    m = {}
    alt = {}
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            for k in range(i2 - i1):
                m[i1 + k] = j1 + k
        elif op == "replace":
            same_len = (i2 - i1) == (j2 - j1)
            for k, i in enumerate(range(i1, i2)):
                alt[i] = (j1 + k, j1 + k + 1) if same_len else (j1, j2)  # 줄 수가 같으면 한 줄씩 짝짓는다
    return m, alt


def summary(lines):
    """필수 줄에서 기계적으로 뽑는 요약: 호출 이름 순서, 분기·반복·예외처리 줄 수."""
    calls = []
    cnt = Counter()
    for t in lines:
        if not t["required"]:
            continue
        toks = t["l2"].partition("|")[2].split(" ")
        first = toks[0] if toks else ""
        if first in ("if", "for", "while", "do", "switch"):
            cnt["if" if first in ("if", "switch") else "loop"] += 1
        elif first in ("try", "catch"):
            cnt[first] += 1
        for i, tk in enumerate(toks[:-1]):
            if toks[i + 1] != "(" or tk in KW or not _NAME.match(tk):
                continue
            nm = ("내부메서드" if tk.startswith("IM") else "내부클래스 생성") if _INTERNAL.match(tk) else tk
            if i and toks[i - 1] == "new" and not _INTERNAL.match(tk):
                nm = "new " + tk
            if not calls or calls[-1] != nm:
                calls.append(nm)
    return {"calls": calls, "if": cnt["if"], "loop": cnt["loop"], "try": cnt["try"]}


def build(members, variants, units_of, vl_set, key_set, pcfg):
    """members: 변형 번호 목록(첫째가 중심). units_of[v]: 그 변형의 단위들(정렬)."""
    c = members[0]
    rep_l3 = variants[c]["l3"]
    total_w = sum(variants[v]["weight"] for v in members)
    pres = [0] * len(rep_l3)
    other = [0] * len(rep_l3)
    alts = [Counter() for _ in rep_l3]
    alt_raw = [{} for _ in rep_l3]
    aligned = {}
    for v in members:
        if v == c:
            mp, al = {i: i for i in range(len(rep_l3))}, {}
        else:
            mp, al = _align(rep_l3, variants[v]["l3"])
        aligned[v] = mp
        w = variants[v]["weight"]
        for i in mp:
            pres[i] += w
        for i, (j1, j2) in al.items():
            other[i] += w
            key = " ⏎ ".join(variants[v]["l3"][j1:j2])
            alts[i][key] += w
            if key not in alt_raw[i]:
                rp = units_of[v][0]["rep"]
                alt_raw[i][key] = " ⏎ ".join(raw_text(rp["lines"][rp["l3_idx"][j]][1]).strip() for j in range(j1, j2))
    presence = [p / total_w for p in pres]
    required = [p >= pcfg["required_ratio"] for p in presence]
    holes = []
    hole_at = {}
    rep_unit = units_of[c][0]
    rp0 = rep_unit["rep"]
    for i in range(len(rep_l3)):
        occ = []
        for v in members:
            j = aligned[v].get(i)
            if j is None:
                continue
            for u in units_of[v]:
                rp = u["rep"]
                occ.append((u, rp["lines"][rp["l3_idx"][j]][1]))
        base = rp0["lines"][rp0["l3_idx"][i]][1]
        for p, tok in enumerate(base):
            ok = [(u, t) for u, t in occ if len(t) == len(base)]
            vals = [t[p][0] for _, t in ok]
            if len(set(vals)) <= 1 or all(_VAR.match(x) for x in vals):
                continue  # 변수는 번호만 다를 뿐 이름을 지운 자리라 빈칸이 아니다
            l2 = tok[2]
            trivial = False
            if l2 in ("STR", "CHR"):
                if len({_NOISE.sub("", _strip(x)) for x in vals}) <= 1:
                    typ, trivial = TRIVIAL, True
                else:
                    n = len(vals)
                    hx = sum(1 for (u, t) in ok if (u["unit_key"], _strip(t[p][0])) in vl_set)
                    hk = sum(1 for (u, t) in ok if (u["unit_key"], _strip(t[p][0])) in key_set)
                    typ = "XML참조" if hx >= 0.5 * n else "KEY" if hk >= 0.5 * n else "문자열"
            elif l2 in HOLE_BY_L2:
                typ = HOLE_BY_L2[l2]
            elif l2.startswith("IT") and l2[2:].isdigit():
                typ = "내부클래스"
            elif l2.startswith("IM") and l2[2:].isdigit():
                typ = "내부메서드"
            elif l2.startswith("f") and l2[1:].isdigit():
                typ = "내부필드"
            else:
                typ = "기타"
            cnt = Counter(vals)
            hn = len(holes) + 1
            holes.append({"no": hn, "line": i, "pos": p, "type": typ, "distinct": len(cnt), "trivial": trivial,
                          "samples": [k for k, _ in sorted(cnt.items(), key=lambda x: (-x[1], x[0]))[:5]],
                          "required": required[i]})
            hole_at[(i, p)] = hn
    tlines = []
    fixed = tot = 0
    for i, ln in enumerate(rep_l3):
        d = int(ln.partition("|")[0])
        base = rp0["lines"][rp0["l3_idx"][i]][1]
        parts = []
        mark = {}
        for p, tok in enumerate(base):
            if (i, p) in hole_at:
                hh = holes[hole_at[(i, p)] - 1]
                parts.append("<H%d:%s>" % (hh["no"], "사소" if hh["trivial"] else hh["type"]))
                mark[p] = ("⟦H%d⟧" % hh["no"], "⟦/⟧")
            else:
                parts.append(tok[2])
            if required[i]:
                tot += 1
                fixed += (i, p) not in hole_at or holes[hole_at[(i, p)] - 1]["trivial"]
        oth = other[i] / total_w
        tlines.append({"no": i + 1, "depth": d, "required": required[i], "presence": round(presence[i], 3),
                       "other": round(oth, 3), "absent": round(max(0.0, 1 - presence[i] - oth), 3),
                       "alts": [{"text": k, "share": round(n / total_w, 3), "raw": alt_raw[i][k]}
                                for k, n in sorted(alts[i].items(), key=lambda x: (-x[1], x[0]))[:3]],
                       "text": " ".join(parts), "raw": raw_text(base, mark), "l2": ln})
    spec = fixed / tot if tot else 0.0
    real = [x for x in holes if not x["trivial"]]
    untyped = sum(1 for x in real if x["type"] == "기타")
    req_txt = "\n".join("%d|%s" % (t["depth"], t["text"]) for t in tlines if t["required"])
    return {"lines": tlines, "holes": holes, "specificity": round(spec, 4), "untyped": untyped,
            "low": spec < pcfg["s_min"] or untyped > pcfg["h_max"],
            "sig": hashlib.sha256(req_txt.encode("utf-8")).hexdigest()[:12],
            "rule": [t["l2"] for t in tlines if t["required"]], "summary": summary(tlines)}


def match_rule(rule, l3):
    """필수 줄이 순서대로 다 있고, 필수 줄이 단위 줄의 rule_min_cover 이상을 차지하면 일치. 반환: 덮는 비율 또는 None."""
    if not rule or not l3:
        return None
    k = 0
    for ln in l3:
        if k < len(rule) and ln == rule[k]:
            k += 1
    if k < len(rule):
        return None
    return len(rule) / len(l3)
