"""사람 검수표(BP-7, LP-5) 만들기와 채운 표 점수 내기.

검수표는 CSV(utf-8-sig, 엑셀에서 열림)다. '판정' 칸에 예 / 아니오 / 모름 중 하나를 적고 '메모'는 자유롭게 적는다.
두 사람이 따로 채운 표를 주면 서로 얼마나 같은지(일치율, 코헨 카파)도 낸다. 합격 기준은 정하지 않았다(값만 보고).
"""
import csv
import os
from collections import Counter

HEAD = ["번호", "구분", "ID", "크기", "설명", "예시", "판정(예/아니오/모름)", "메모"]
YES, NO, DK = "예", "아니오", "모름"


def _write(path, rows, note):
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["# " + note])
        w.writerow(HEAD)
        for i, r in enumerate(rows, 1):
            w.writerow([i] + list(r) + ["", ""])
    return path


def write_bp7(bdir, pats, T, top=20):
    rows = []
    for p, r in list(zip(pats, T["bp_patterns"]))[:top]:
        ex = " / ".join("%s (%s:%d)" % (u["unit_id"].split("#", 1)[-1], u["path"], u["line"]) for u in p["units"][:3])
        rows.append(("행위 패턴", r[0], r[2], " → ".join(p.get("display") or p["idiom"]), ex))
    return _write(os.path.join(bdir, "review_bp7.csv"), rows,
                  "BP-7 사람 검수: 이 관용구가 업무 흐름으로 의미 있는 묶음인가? 판정 칸에 예/아니오/모름. 두 사람이 따로 채우면 일치도도 낸다")


def write_lp5(ldir, pats, chains, T, lcfg, top=20):
    rows = []
    for p, r in list(zip(pats, T["lp_patterns"]))[:top]:
        ex = " / ".join(c["entry"].split("#", 1)[-1] for c in p["chains"][:3])
        rows.append(("연계 패턴", r[0], r[2], r[5], ex))
    by_wu = {}
    for c in chains:
        by_wu.setdefault(c["wu"], []).append(c)
    for r in [x for x in T["lp_work_units"] if x[1] >= 2][:top]:
        cs = sorted(by_wu.get(r[0], []), key=lambda c: c["entry"])
        ex = " / ".join(c["entry"].split("#", 1)[-1] for c in cs[:3])
        rows.append(("작업 묶음", "WU-%d" % r[0], r[1], "클래스 %d · XML %d · 영역 %s · 잇는 것: %s" % (r[2], r[3], r[5], r[6]), ex))
    return _write(os.path.join(ldir, "review_lp5.csv"), rows,
                  "LP-5 사람 검수: 연계 패턴은 '같은 방식으로 옮길 수 있는 줄기 묶음'인가, 작업 묶음은 '같이 옮겨야 하는 묶음'인가? "
                  "판정 칸에 예/아니오/모름")


def _read(path):
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "cp949", "latin-1"):
        try:
            txt = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    out = {}
    rd = csv.reader(txt.splitlines())
    head = None
    for row in rd:
        if not row or row[0].startswith("#"):
            continue
        if head is None:
            head = row
            continue
        d = dict(zip(head, row))
        key = (d.get("구분", ""), d.get("ID", ""))
        v = (d.get("판정(예/아니오/모름)") or "").strip()
        v = {"y": YES, "yes": YES, "o": YES, "n": NO, "no": NO, "x": NO}.get(v.lower(), v)
        out[key] = v if v in (YES, NO, DK) else ""
    return out


def score(paths):
    """반환 (표 문자열 줄 목록, 값 dict)."""
    sheets = [_read(p) for p in paths]
    L = ["| 파일 | 항목 | 판정함 | 예 | 아니오 | 모름 | 예 비율(판정한 것 중, 모름 제외) |", "|---|---|---|---|---|---|---|"]
    res = {}
    for p, s in zip(paths, sheets):
        by = Counter()
        for (kind, _), v in s.items():
            by[(kind, v)] += 1
        for kind in sorted({k for k, _ in s}):
            y, n, d = by[(kind, YES)], by[(kind, NO)], by[(kind, DK)]
            tot = sum(c for (k, _), c in by.items() if k == kind)
            rate = y / (y + n) if y + n else None
            res[(os.path.basename(p), kind)] = rate
            L.append("| %s | %s | %d/%d | %d | %d | %d | %s |" % (os.path.basename(p), kind, y + n + d, tot, y, n, d,
                                                                 "-" if rate is None else "%.2f" % rate))
    if len(sheets) == 2:
        a, b = sheets
        keys = sorted(k for k in a if k in b and a[k] and b[k])
        if keys:
            agree = sum(1 for k in keys if a[k] == b[k]) / len(keys)
            labs = (YES, NO, DK)
            pa = Counter(a[k] for k in keys)
            pb = Counter(b[k] for k in keys)
            pe = sum(pa[x] / len(keys) * pb[x] / len(keys) for x in labs)
            kappa = (agree - pe) / (1 - pe) if pe < 1 else 1.0
            res["agree"], res["kappa"] = agree, kappa
            L.append("\n두 사람 모두 판정한 항목 %d개: 일치율 %.2f, 코헨 카파 %.2f" % (len(keys), agree, kappa))
        else:
            L.append("\n두 사람이 함께 판정한 항목이 없다")
    L.append("\n합격 기준은 정하지 않았다(값만 보고).")
    return L, res
