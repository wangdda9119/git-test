"""rules.json(이미 만든 패턴 규칙)을 다른 소스에 적용해 어떤 메서드가 어떤 패턴인지 판별한다."""
import csv
import json
import os
from collections import Counter, defaultdict

from . import template as TP
from .run import load_fnd
from .units import build_units


def detect(out, rules_path, cfg, quiet=False):
    if not os.path.exists(rules_path):
        raise SystemExit("규칙 파일이 없습니다: %s (pattern run 산출 폴더의 pattern/rules.json)" % rules_path)
    with open(rules_path, encoding="utf-8") as fh:
        R = json.load(fh)
    rules = R["rules"]
    min_cover = R.get("rule_min_cover", cfg["pattern"]["rule_min_cover"])
    fnd = load_fnd(out)
    units = [u for u in build_units(fnd["info"]["root"], fnd, cfg["pattern"], fnd["fcfg"]) if u["status"] == "UNIT"]
    idx = defaultdict(list)
    for k, r in enumerate(rules):
        if r["required"]:
            idx[r["required"][0]].append(k)
    rows = []
    for u in sorted(units, key=lambda u: u["unit_id"]):
        l3 = u["rep"]["c3"] if R.get("compare") == "v-anon" else u["rep"]["l3"]
        best = None
        for k in sorted({k for ln in set(l3) for k in idx.get(ln, ())}):
            cv = TP.match_rule(rules[k]["required"], l3)
            if cv is None or cv < min_cover:
                continue
            if best is None or cv > best[1] or (cv == best[1] and rules[k]["pattern_id"] < best[0]):
                best = (rules[k]["pattern_id"], cv)
        rows.append((u["unit_id"], u["type_fqn"], u["path"], u["line"], best[0] if best else "", round(best[1], 4) if best else ""))
    ddir = os.path.join(out, "detect")
    os.makedirs(ddir, exist_ok=True)
    with open(os.path.join(ddir, "detect.csv"), "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["unit_id", "type_fqn", "path", "line", "pattern_id", "cover"])
        w.writerows(rows)
    c = Counter(r[4] for r in rows if r[4])
    hit = sum(c.values())
    L = ["# 패턴 판별 결과\n", "- 규칙 파일: `%s` (패턴 %d개)" % (rules_path, len(rules)),
         "- 대상: `%s`" % fnd["info"]["root"],
         "- 비교 단위 %d개 중 패턴에 맞은 것 %d개 (%.1f%%)\n" % (len(rows), hit, 100.0 * hit / len(rows) if rows else 0),
         "| 패턴 ID | 맞은 단위 수 |", "|---|---|"]
    L += ["| %s | %d |" % kv for kv in c.most_common()]
    p = os.path.join(ddir, "detect.md")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    if not quiet:
        print("\n".join(L[:4]))
        print("결과: %s" % ddir)
    return rows
