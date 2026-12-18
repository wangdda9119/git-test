"""pattern 단계 산출 문서: report.md, coverage.md, catalog.html.

원칙: 도구가 계산한 사실만 적는다. 패턴에 이름을 지어 붙이거나 의미를 해석하지 않는다.
묶이지 않은 것은 억지로 묶지 않고, 왜 안 묶였는지(계산 결과)와 함께 그대로 목록에 남긴다.
"""
import html
import os
import re
from collections import Counter, defaultdict

from .run import R_ALONE, R_FEW, R_LONG, R_SHORT, SIZE

HOLE_MEAN = {"XML참조": "XML에 있는 값(값 연결로 확인)", "KEY": "키 상자의 키", "문자열": "그 밖의 문자열 값",
             "숫자": "숫자 값", "내부클래스": "이 소스의 클래스 이름", "내부메서드": "이 소스의 메서드 이름",
             "내부필드": "이 소스의 필드 이름", "참거짓": "true/false", "기타": "종류를 못 정함",
             "사소(공백만 다름)": "공백만 다르고 나머지 글자는 같음(실질 차이 아님)"}
_MARK = re.compile(r"⟦H(\d+)⟧(.*?)⟦/⟧")


def _tbl(head, rows):
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in rows:
        out.append("| " + " | ".join("" if v is None else str(v).replace("|", "\\|").replace("\n", " ") for v in r) + " |")
    return "\n".join(out)


def _short(uid):
    parts = uid.split("#")
    return "%s#%s" % (parts[1].rsplit(".", 1)[-1], "#".join(parts[2:])) if len(parts) > 2 else uid


def _pct(x):
    return "%.1f%%" % (x * 100)


def _md_src(text):
    return _MARK.sub(lambda m: "⟦H%s %s⟧" % (m.group(1), m.group(2)), text)


def _reasons(pcfg):
    return [R_SHORT, R_FEW % pcfg["min_members"], R_ALONE, R_LONG]


MATCH_HEAD = ["완전 일치", "반복 횟수만 다름", "1줄 다름", "2줄 다름", "3줄 이상 다름"]


def match_explain(pcfg):
    k = pcfg["apted_max"]
    return [
        "**'패턴에 들어간(덮인) 클래스'의 뜻**: 그 클래스의 메서드 중 **하나 이상**이 패턴 대표 메서드와 비교해 "
        "**줄의 %.0f%% 이상이 같은** 것. 클래스 전체가 대표와 같다는 뜻이 아니다." % ((1 - k) * 100),
        "- 비교할 때 값(문자열·숫자)과 이름(변수·이 소스의 클래스·메서드·필드)은 빼고 본다. 이것들은 '빈칸'으로 따로 보여준다.",
        "- 일치 정도(메서드마다 셈): **완전 일치** = 줄이 모두 같고 빈칸 값만 다름 · **반복 횟수만 다름** = 같은 줄이 연달아 반복되는 횟수만 다름 · "
        "**N줄 다름** = 대표와 같게 만들려면 줄을 N번 바꾸거나 빼거나 더해야 함.",
        "- 같은 줄 비율 = 1 - 다른 줄 수 / (대표 줄 수와 그 메서드 줄 수 중 큰 쪽). 패턴 기준이 %.0f%% 이상이라, "
        "예를 들어 10줄짜리면 최대 2줄까지 다를 수 있다. 줄이 하나도 다르지 않은 것만 원하면 `--set pattern.apted_max=0`." % ((1 - k) * 100),
        "- 어느 줄이 어떻게 다른지는 `csv/sp_member_diff.csv`(메서드마다 '바뀜/빠짐/추가'와 원문)에 있다.",
    ]


def _match_row(r):
    return list(r[8:13])


def _hole_line(holes):
    real = Counter(x[4] for x in holes if not x[6])
    triv = sum(1 for x in holes if x[6])
    s = ", ".join("%s %d" % kv for kv in real.most_common()) or "없음(모두 같음)"
    if triv:
        s += " / 사소한 차이(공백만 다름) %d" % triv
    return s


def write_all(pdir, T, pats, cov, cst, sc, pcfg, units, root, hashes):
    ov = cov["overview"]
    lines_of = defaultdict(list)
    for r in T["sp_template_lines"]:
        lines_of[r[0]].append(r)
    holes_of = defaultdict(list)
    for r in T["sp_holes"]:
        holes_of[r[0]].append(r)
    L = []
    a = L.append
    a("# 1단계 구조 패턴 보고서\n")
    a("- 대상: `%s`" % root)
    a("- 하는 일: 모양이 같고 이름·값만 다른 메서드를 묶어, 공통 틀과 '클래스마다 다른 곳(빈칸)'을 보여준다.")
    a("- 도구는 계산한 사실만 적는다. 패턴에 이름을 붙이거나 의미를 해석하지 않는다. 묶이지 않은 것은 억지로 묶지 않고 5번 목록에 남긴다.\n")

    fo = cov.get("folders") or {}
    if T.get("sp_folders"):
        a("## 업무 폴더 단위(먼저 보기)\n")
        a("- 업무 폴더: 여러 폴더 아래 되풀이되는 하위 폴더 이름(역할 폴더: %s)을 건너뛰고 올라가 처음 만나는 폴더."
          % (", ".join(fo.get("role_dir_names") or []) or "없음 → 파일 폴더 그대로"))
        a("- 폴더 틀: 하위 폴더·정의 파일 확장자 배치가 비슷한(가장 흔한 배치와 겹침 비율 %.2f 이상) 업무 폴더 묶음. 역할·호출은 틀 안의 공통/일부로 보임. "
          "하위 폴더·정의 파일이 없는 업무 폴더는 안에 든 메서드 세부 틀(얇은 틀 제외) 구성으로 같은 기준을 써서 묶는다."
          % pcfg.get("folder_similar", 0.7))
        a("- 업무 폴더 %d개, 폴더 틀 %d개, 틀에 든 폴더 %d개\n" % (fo.get("folders", 0), fo.get("patterns", 0), fo.get("in_pattern", 0)))
        if T["sp_folder_patterns"]:
            a(_tbl(["폴더 틀", "묶은 기준", "폴더", "구성 완전 같음", "클래스", "비교 단위", "공통", "일부(가진 폴더 수)", "공통 세부 틀(가진 폴더 수)", "예"],
                   [(r[0], r[11], r[1], r[2], r[3], r[4], r[5].replace("|", "/"), r[6].replace("|", "/"), r[9] or "-", r[8])
                    for r in T["sp_folder_patterns"][:30]]))
            a("\n- 공통 세부 틀: 틀 안 폴더 절반 이상에 나오는 메서드 패턴(아래 2절). 얇은 틀(틀 %d줄 이하)은 뺐다." % pcfg.get("thin_max_lines", 5))
        a("\n업무 폴더 목록(상위 50, 전체: `csv/sp_folders.csv`)\n")
        rows = sorted(T["sp_folders"], key=lambda r: (-r[5], r[0]))[:50]
        a(_tbl(["업무 폴더", "폴더 틀", "자바", "기타 파일", "클래스", "비교 단위", "패턴에 든 단위", "하위 폴더", "역할", "정의 파일", "다른 폴더 호출", "주요 세부 틀"],
               [(r[0], r[1] or "-", r[3], r[4], r[5], r[6], r[7], r[9], r[10], r[11], r[13], r[16] or "-") for r in rows]))
        a("\n폴더별 클래스(클래스 모양·메서드 패턴): `csv/sp_folder_classes.csv`")
        a("")

    a("## 0. 한눈에 보기(메서드 단위)\n")
    a(_tbl(["기준", "전체", "패턴에 들어감", "비율"], [(r[0], r[1], r[2], _pct(r[3])) for r in T["sp_overview"]]))
    a("\n- 클래스는 메서드 하나라도 패턴에 들어가면 '들어감'으로 센다.")
    a("- 코드 줄 비율이 클래스 비율보다 낮으면, 길고 복잡한 코드일수록 서로 모양이 달라 묶이지 않았다는 뜻이다.\n")
    for x in match_explain(pcfg):
        a(x)
    mq = cov["match"]
    a("")
    a("덮인 클래스 %d개가 실제로 얼마나 같은가(클래스마다, 패턴에 든 메서드 중 대표와 **가장 많이 다른** 것 기준)\n" % len(T["sp_class_match"]))
    cc = mq["class_cnt"]
    n_cm = len(T["sp_class_match"]) or 1
    a(_tbl(["일치 정도"] + MATCH_HEAD, [["클래스 수"] + [cc.get(x, 0) for x in MATCH_HEAD],
                                     ["비율"] + [_pct(cc.get(x, 0) / n_cm) for x in MATCH_HEAD]]))
    a("\n- 비교한 메서드가 **모두** 패턴에 들어간 클래스: %d개 / 일부만 들어간 클래스: %d개 (클래스별 목록: `csv/sp_class_match.csv`)" % (
        mq["class_full"], len(T["sp_class_match"]) - mq["class_full"]))
    md = Counter(r[3] for r in T["sp_member_diff"])
    a("- 메서드 기준(패턴에 든 메서드 %d개): %s\n" % (len(T["sp_member_diff"]),
                                              ", ".join("%s %d" % (x, md.get(x, 0)) for x in MATCH_HEAD)))
    pc = T["sp_pattern_coverage"]
    a("패턴별로 몇 클래스를 덮나 (아직 안 덮인 클래스를 가장 많이 더 덮는 패턴부터 순서대로, 상위 30. 전체: `csv/sp_pattern_coverage.csv`)\n")
    a(_tbl(["순위", "패턴", "덮는 클래스", "전체 대비", "새로 더 덮음", "누적 클래스", "누적 비율", "메서드 수"] + MATCH_HEAD + ["최저 같은 줄 비율"],
           [(r[0], r[1], r[2], _pct(r[3]), r[4], r[5], _pct(r[6]), r[7]) + tuple(_match_row(r)) + (_pct(r[13]),) for r in pc[:30]]))
    a("\n- '덮는 클래스'는 패턴끼리 겹칠 수 있다(한 클래스의 메서드가 여러 패턴에 들어감). 그래서 겹침을 뺀 '새로 더 덮음'과 '누적'을 같이 적었다.")
    unc = T["sp_uncovered"]
    a("\n묶이지 않은 클래스 %d개 — 이유(계산 결과) × 크기\n" % len(unc))
    sizes = [lbl for _, lbl in SIZE]
    cnt = Counter((r[6], r[5]) for r in unc)
    a(_tbl(["이유"] + sizes + ["합계"],
           [[rs] + [cnt[(rs, sz)] for sz in sizes] + [sum(cnt[(rs, sz)] for sz in sizes)] for rs in _reasons(pcfg)]))
    a("")

    a("## 1. 지표\n")
    a(_tbl(["ID", "내용", "값", "기준", "판정"], T["sp_metrics"]))

    a("\n## 2. 패턴별 상세\n")
    a("읽는 법: 아래 코드는 **대표 클래스의 실제 원문**이다. `⟦H1 값⟧`은 클래스마다 다른 자리(빈칸)이고 지금 보이는 값은 대표 클래스의 값이다.")
    a("`[선택 71%]`이 붙은 줄은 구성원 중 71%만 가진 줄이다. 나머지 줄은 90% 이상이 똑같이 가진 줄이다.")
    a("'호출 순서'는 틀에 적힌 메서드 호출 이름을 위에서부터 그대로 늘어놓은 것이다.")
    a("'(얇은 틀)'은 틀이 %d줄 이하인 패턴이다(감싸기·단순 위임 등). 구성원은 많아도 전환 규칙으로는 단순한 편이라 따로 표시한다.\n"
      % pcfg.get("thin_max_lines", 5))
    for p, row in list(zip(pats, T["sp_patterns"]))[:pcfg["catalog_top"]]:
        pid = row[0]
        sm = p["summary"]
        a("### %s%s\n" % (pid, " (얇은 틀)" if p.get("thin") else ""))
        a("- 구성원 %d개(클래스 %d개), 업무영역 %d개: %s%s" % (row[2], row[6], row[4], row[5][:150],
                                                     " · 생성 코드 의심" if row[14] else ""))
        a("- 호출 순서: %s" % (" → ".join(sm["calls"]) or "(호출 없음)"))
        a("- 분기 %d줄, 반복 %d줄, 예외 처리 %d곳" % (sm["if"], sm["loop"], sm["try"]))
        a("- 클래스마다 다른 곳: %s" % _hole_line(holes_of[pid]))
        dc = Counter(r[3] for r in p["diff"])
        a("- 대표와 같은 정도(메서드 %d개): %s · 최저 같은 줄 비율 %s" % (
            len(p["diff"]), ", ".join("%s %d" % (x, dc[x]) for x in MATCH_HEAD if dc[x]),
            _pct(min(r[5] for r in p["diff"]))))
        a("\n```java")
        for t in lines_of[pid]:
            if t[3]:
                a("  " * t[2] + _md_src(t[6]))
                continue
            a("  " * t[2] + _md_src(t[6]) + "    // [선택] 같음 %d%% · 다른 모양 %d%% · 없음 %d%%" % (
                round(t[4] * 100), round(t[7] * 100), round(t[8] * 100)))
            for x in (t[9] or "").split("\n"):
                if x:
                    a("  " * t[2] + "//   ↳ 다른 모양 " + x)
        a("```")
        hs = holes_of[pid]
        if hs:
            a("")
            a(_tbl(["빈칸", "종류", "서로 다른 값 수", "값 예"], [("H%d" % r[1], r[4], r[7], r[8]) for r in hs]))
        dif = [r for r in p["diff"] if r[4] > 0]
        if dif:
            a("\n대표와 줄이 다른 메서드 (많이 다른 순 상위 5, 전체 %d개는 csv/sp_member_diff.csv)\n" % len(dif))
            for r in sorted(dif, key=lambda r: (-r[4], r[1]))[:5]:
                a("- `%s` — %s, 같은 줄 %s (대표 %d줄 / 이 메서드 %d줄)" % (_short(r[1]), r[3], _pct(r[5]), r[6], r[7]))
                for d in r[9].split("\n"):
                    a("  - %s" % d.replace("|", "\\|"))
        a("")

    a("## 3. 클래스 모양(메서드 패턴 조합이 같은 클래스 묶음, 상위 20)\n")
    a(_tbl(["모양 ID", "클래스 수", "메서드 수", "구성(패턴 ID, - = 패턴 아님)", "예"], T["sp_shapes"][:20]))

    a("\n## 4. 빈칸 종류 분포\n")
    hc = Counter(r[4] for r in T["sp_holes"])
    a(_tbl(["종류", "개수", "뜻"], [(k, v, HOLE_MEAN.get(k, "")) for k, v in hc.most_common()]))

    a("\n## 5. 묶이지 않은 클래스\n")
    a("전체 목록: `csv/sp_uncovered.csv` (클래스, 경로, 메서드 수, 줄 수, 이유, 같은 모양 묶음 크기, 그 묶음의 예).\n")
    a("이유 판정(계산 결과 그대로):\n")
    a("- %s: 비교 대상이 될 메서드가 없음" % R_SHORT)
    a("- %s: 다른 클래스와 줄의 80%% 이상이 같은 묶음은 있으나, 그 묶음 크기가 %d개 미만" % (R_FEW % pcfg["min_members"], pcfg["min_members"]))
    a("- %s: 줄의 80%% 이상이 같은 다른 메서드를 찾지 못함" % R_ALONE)
    a("- %s: 문장 %d개 초과 메서드를 덩어리로 나눴지만 어느 덩어리도 묶이지 않음\n" % (R_LONG, pcfg["_long"]))
    few = sorted((r for r in unc if r[7] > 1), key=lambda r: (-r[7], r[0]))
    if few:
        groups = {}
        for r in few:
            groups.setdefault(r[8], []).append(r)
        a("같은 모양 묶음이 있으나 %d개 미만인 것(상위 30 묶음). 기준(`pattern.min_members`)을 낮추면 패턴이 될 수 있는 후보다.\n" % pcfg["min_members"])
        rows = sorted(groups.items(), key=lambda kv: (-kv[1][0][7], kv[0]))[:30]
        a(_tbl(["묶음 크기(자신 포함)", "해당 클래스", "묶음 대표"], [(g[0][7], ", ".join(x[0].rsplit(".", 1)[-1] for x in g[:6]), ex.split("#")[1] if "#" in ex else ex)
                                                for ex, g in rows]))
    big = sorted((r for r in unc if r[6] != R_SHORT), key=lambda r: -r[4])[:20]
    if big:
        a("\n가장 긴 미분류 클래스(상위 20)\n")
        a(_tbl(["클래스", "줄 수", "메서드 수", "이유"], [(r[0], r[4], r[2], r[6]) for r in big]))

    a("\n## 6. 어떻게 묶었나\n")
    st = Counter(u["status"] for u in units)
    a("- 메서드 %d개 중 문장 %d개 미만 짧은 메서드 %d개는 제외, 문장 %d개 넘는 긴 메서드 %d개는 덩어리(블록)로 나눠 비교" % (
        sum(u["kind"] == "method" for u in units), pcfg["trivial_min_stmts"], st["TRIVIAL"], pcfg["_long"], st["LONG"]))
    a("- 비교 단위 %d개 → 완전히 같은 모양 종류 %d개" % (sum(u["status"] == "UNIT" for u in units), cst["variants"]))
    a("- 비교할 때는 변수 이름·값, 이 소스에 선언된 클래스·메서드·필드 이름을 기호로 바꾼다(외부 라이브러리 이름은 유지). "
      "기호로 바꾼 형태는 `csv/sp_template_lines.csv`의 text 열과 catalog.html의 '비교에 쓴 형태'에 있다.")
    a("- 같다고 보는 기준: 줄 구조를 고치는 횟수 / 큰 쪽 줄 수 ≤ %.2f (줄의 %.0f%% 이하만 다름). 구성원 %d개 이상이면 패턴." % (
        pcfg["apted_max"], pcfg["apted_max"] * 100, pcfg["min_members"]))
    a("- 업무영역 %d개 이상에 퍼지면 SP-M(공통형), 한 영역이면 SP-S(영역형)" % pcfg["min_areas"])
    a("- 비슷한 후보 확인 %d쌍%s" % (cst["pairs_checked"], " (확인 한도에 걸림: pattern.max_pairs를 늘려 재실행 권장)"
                                   if cst["pairs_limit_hit"] else ""))

    a("\n## 7. 산출 파일\n")
    a(_tbl(["파일", "내용"], [("catalog.html", "패턴별 대표 원문(빈칸 강조), 빈칸 값, 실제 코드 예시, 한눈에 보기"),
                            ("coverage.md", "패턴별 덮는 클래스·일치 정도, 업무영역별 덮는 비율"),
                            ("pattern.duckdb / csv/", "표: sp_overview, sp_units, sp_patterns, sp_template_lines, sp_holes, sp_uncovered, sp_pattern_coverage(패턴별 덮는 클래스·누적·일치 정도), sp_member_diff(메서드마다 대표와 다른 줄), sp_class_match(클래스마다 일치 정도), sp_shapes, sp_class_shapes, sp_selfcheck"),
                            ("rules.json", "패턴 판별 규칙(`jexpat pattern detect`로 다른 소스에 적용)"),
                            ("table_hashes.json", "결정성 확인용 표 해시")]))
    a("\n## 8. 표 해시\n")
    a(_tbl(["표", "SHA-256 앞 16자"], [(k, v[:16]) for k, v in sorted(hashes.items())]))
    rp = os.path.join(pdir, "report.md")
    with open(rp, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")

    C = ["# 덮는 비율(SP-4)\n"]
    C.append(_tbl(["기준", "전체", "패턴에 들어감", "비율"], [(r[0], r[1], r[2], _pct(r[3])) for r in T["sp_overview"]]))
    C.append("\n- 정합성: %s\n" % ("OK" if cov["integrity"] else "오류"))
    C.extend(match_explain(pcfg))
    C.append("")
    C.append("패턴별 덮는 클래스와 일치 정도(전체)\n")
    C.append(_tbl(["순위", "패턴", "덮는 클래스", "전체 대비", "새로 더 덮음", "누적 클래스", "누적 비율", "메서드 수"] + MATCH_HEAD + ["최저 같은 줄 비율", "호출 순서"],
                  [(r[0], r[1], r[2], _pct(r[3]), r[4], r[5], _pct(r[6]), r[7]) + tuple(_match_row(r)) + (_pct(r[13]), r[14])
                   for r in T["sp_pattern_coverage"]]))
    C.append("")
    by_area = {}
    for r in T["sp_units"]:
        if r[4] == "method":
            by_area.setdefault(r[9], [0, 0])[0] += r[7]
    for r in T["sp_units"]:
        if r[15]:
            by_area.setdefault(r[9], [0, 0])[1] += r[7]
    C.append("업무영역별(코드 줄 기준)\n")
    C.append(_tbl(["업무영역", "전체 줄", "덮은 줄", "비율"],
                  [(k, v[0], v[1], _pct(v[1] / v[0]) if v[0] else "-")
                   for k, v in sorted(by_area.items(), key=lambda x: -x[1][0])[:80]]))
    with open(os.path.join(pdir, "coverage.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(C) + "\n")
    catalog(pdir, T, pats, pcfg, root, lines_of, holes_of, cov)
    return rp


CSS = """
:root{--bg:#fafaf9;--fg:#1c1917;--mut:#57534e;--card:#fff;--line:#e7e5e4;--code:#f5f5f4;--hole:#fde68a;--triv:#e7e5e4;--opt:#a8a29e;--acc:#0f766e}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--bg:#1c1917;--fg:#f5f5f4;--mut:#a8a29e;--card:#292524;--line:#44403c;--code:#1f1d1b;--hole:#854d0e;--triv:#44403c;--opt:#78716c;--acc:#5eead4}}
:root[data-theme=dark]{--bg:#1c1917;--fg:#f5f5f4;--mut:#a8a29e;--card:#292524;--line:#44403c;--code:#1f1d1b;--hole:#854d0e;--triv:#44403c;--opt:#78716c;--acc:#5eead4}
body{background:var(--bg);color:var(--fg);font:14px/1.55 system-ui,sans-serif;margin:0 auto;padding:16px;max-width:1150px}
h1{font-size:20px}h2{font-size:16px;margin:0 0 6px}h3{font-size:14px;margin:12px 0 4px}
.card{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:12px;margin:12px 0}
.meta{color:var(--mut);font-size:12px}.sum{margin:6px 0;font-size:13px}.sum b{font-weight:600}
pre{background:var(--code);padding:8px;border-radius:6px;overflow-x:auto;font:12px/1.5 ui-monospace,Consolas,monospace;margin:6px 0}
.h{background:var(--hole);border-radius:3px;padding:0 2px}.h sup{font-size:9px;margin-right:2px}
.t{background:var(--triv);border-radius:3px;padding:0 2px}.o{color:var(--opt)}
table{border-collapse:collapse;font-size:12px;margin:4px 0}td,th{border:1px solid var(--line);padding:2px 6px;text-align:left;vertical-align:top}
details summary{cursor:pointer;color:var(--acc);margin:4px 0}
input{padding:6px;width:100%;max-width:400px;box-sizing:border-box;background:var(--card);color:var(--fg);border:1px solid var(--line);border-radius:6px}
"""


def _src_html(text, triv):
    t = html.escape(text)
    return re.sub(r"⟦H(\d+)⟧(.*?)⟦/⟧",
                  lambda m: "<span class=%s title='빈칸 H%s'><sup>H%s</sup>%s</span>" % (
                      "t" if int(m.group(1)) in triv else "h", m.group(1), m.group(1), m.group(2)), t)


def _md_html(t):
    t = html.escape(t)
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", re.sub(r"`(.+?)`", r"<code>\1</code>", t))


def catalog(pdir, T, pats, pcfg, root, lines_of, holes_of, cov):
    ov = T["sp_overview"]
    unc = T["sp_uncovered"]
    rc = Counter(r[6] for r in unc)
    H = ["<!doctype html><html lang=ko><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>",
         "<title>구조 패턴 카탈로그</title><style>%s</style></head><body>" % CSS,
         "<h1>구조 패턴 카탈로그</h1><p class=meta>대상: %s · 패턴 %d개</p>" % (html.escape(root), len(pats)),
         "<div class=card><h2>한눈에 보기</h2><table><tr><th>기준</th><th>전체</th><th>패턴에 들어감</th><th>비율</th></tr>%s</table>"
         % "".join("<tr><td>%s</td><td>%d</td><td>%d</td><td>%s</td></tr>" % (html.escape(r[0]), r[1], r[2], _pct(r[3])) for r in ov),
         "<h3>'덮인 클래스'는 얼마나 같은가</h3>%s" % "".join("<p class=sum>%s</p>" % _md_html(x.lstrip("- ")) for x in match_explain(pcfg)),
         "<table><tr><th>클래스 수(가장 많이 다른 메서드 기준)</th>%s</tr><tr><td>%d개 중</td>%s</tr></table>" % (
             "".join("<th>%s</th>" % x for x in MATCH_HEAD), len(T["sp_class_match"]),
             "".join("<td>%d</td>" % cov["match"]["class_cnt"].get(x, 0) for x in MATCH_HEAD)),
         "<h3>패턴별 덮는 클래스(상위 50, 전체: csv/sp_pattern_coverage.csv)</h3><div style='overflow-x:auto'><table><tr>%s</tr>%s</table></div>" % (
             "".join("<th>%s</th>" % x for x in ["순위", "패턴", "덮는 클래스", "전체 대비", "새로 더", "누적", "누적 비율", "메서드"] + MATCH_HEAD + ["최저 같은 줄"]),
             "".join("<tr><td>%d</td><td><a href='#%s'>%s</a></td><td>%d</td><td>%s</td><td>%d</td><td>%d</td><td>%s</td><td>%d</td>%s<td>%s</td></tr>" % (
                 r[0], r[1], r[1], r[2], _pct(r[3]), r[4], r[5], _pct(r[6]), r[7], "".join("<td>%d</td>" % x for x in _match_row(r)), _pct(r[13]))
                 for r in T["sp_pattern_coverage"][:50])),
         "<h3>묶이지 않은 클래스 %d개 (전체 목록: csv/sp_uncovered.csv, report.md 5번)</h3><table>%s</table>"
         % (len(unc), "".join("<tr><td>%s</td><td>%d</td></tr>" % (html.escape(k), v) for k, v in rc.most_common())),
         "<p class=meta>읽는 법: 각 패턴의 코드는 <b>대표 클래스의 실제 원문</b>이다. <span class=h><sup>H1</sup>노란 칸</span>은 클래스마다 다른 자리(지금 값은 대표 클래스 값), "
         "<span class=t><sup>H2</sup>회색 칸</span>은 공백만 다른 사소한 차이, <span class=o>흐린 줄</span>은 일부 구성원만 가진 줄이다(같음·다른 모양·없음 비율과, 다른 모양이면 그 모양의 원문 예를 함께 적는다). "
         "'호출 순서'는 틀에 적힌 호출 이름을 위에서부터 그대로 나열한 것이고, 도구가 의미를 해석한 것이 아니다.</p></div>",
         "<input id=q placeholder='ID·클래스·영역·호출 이름 검색'>"]
    for p, row in list(zip(pats, T["sp_patterns"]))[:pcfg["catalog_top"]]:
        pid = row[0]
        hs = holes_of[pid]
        triv = {r[1] for r in hs if r[6]}
        code = []
        for r in lines_of[pid]:
            txt = "  " * r[2] + _src_html(r[6], triv)
            if r[3]:
                code.append(txt)
                continue
            code.append("<span class=o>%s    // 같음 %d%% · 다른 모양 %d%% · 없음 %d%%</span>" % (
                txt, round(r[4] * 100), round(r[7] * 100), round(r[8] * 100)))
            for a in (r[9] or "").split("\n"):
                if a:
                    code.append("<span class=o>%s    //   ↳ 다른 모양 %s</span>" % ("  " * r[2], html.escape(a)))
        sym = "\n".join(html.escape("  " * r[2] + r[5]) for r in lines_of[pid])
        hrows = "".join("<tr><td>H%d</td><td>%s</td><td>%d</td><td>%s</td></tr>" % (
            r[1], html.escape(r[4]), r[7], html.escape(r[8])) for r in hs)
        ex = []
        for u in p["units"][:pcfg["examples"]]:
            seg = "\n".join(u["src"][u["line"] - 1:min(u["end"], u["line"] + 59)])
            ex.append("<details><summary>원문 예: %s (%s:%d)</summary><pre>%s</pre></details>" % (
                html.escape(u["type_fqn"]), html.escape(u["path"]), u["line"], html.escape(seg)))
        dc = Counter(r[3] for r in p["diff"])
        dif = sorted((r for r in p["diff"] if r[4] > 0), key=lambda r: (-r[4], r[1]))
        dl = "".join("<tr><td>%s</td><td>%s</td><td>%s</td><td><pre>%s</pre></td></tr>" % (
            html.escape(_short(r[1])), r[3], _pct(r[5]), html.escape(r[9])) for r in dif[:20])
        dtxt = ("<details><summary>대표와 줄이 다른 메서드 %d개 보기 (많이 다른 순 상위 20)</summary><table><tr><th>메서드</th><th>정도</th><th>같은 줄</th><th>다른 줄(원문)</th></tr>%s</table></details>"
                % (len(dif), dl)) if dif else ""
        mline = "<b>대표와 같은 정도</b>: %s · 최저 같은 줄 비율 %s" % (
            ", ".join("%s %d" % (x, dc[x]) for x in MATCH_HEAD if dc[x]), _pct(min(r[5] for r in p["diff"])))
        sm = p["summary"]
        key = " ".join([pid, row[5]] + sm["calls"] + [u["type_fqn"] for u in p["units"][:300]]).lower()
        H.append(
            "<div class=card id='%s' data-k='%s'><h2>%s</h2>"
            "<div class=meta>구성원 %d · 클래스 %d · 업무영역 %d(%s)%s</div>"
            "<div class=sum><b>호출 순서</b>: %s<br><b>구조</b>: 분기 %d줄, 반복 %d줄, 예외 처리 %d곳<br><b>클래스마다 다른 곳</b>: %s<br>%s</div>"
            "<pre>%s</pre>%s%s<details><summary>비교에 쓴 형태(기호)</summary><pre>%s</pre></details>%s</div>" % (
                pid, html.escape(key, quote=True), pid, row[2], row[6], row[4], html.escape(row[5][:120]),
                " · 생성 코드 의심" if row[14] else "",
                html.escape(" → ".join(sm["calls"]) or "(호출 없음)"), sm["if"], sm["loop"], sm["try"],
                html.escape(_hole_line(hs)), mline, "\n".join(code),
                ("<table><tr><th>빈칸</th><th>종류</th><th>서로 다른 값 수</th><th>값 예</th></tr>%s</table>" % hrows) if hrows else "",
                dtxt, sym, "".join(ex)))
    H.append("<script>document.getElementById('q').addEventListener('input',e=>{const v=e.target.value.toLowerCase();"
             "document.querySelectorAll('.card[data-k]').forEach(c=>{c.style.display=!v||c.dataset.k.includes(v)?'':'none'})})</script></body></html>")
    with open(os.path.join(pdir, "catalog.html"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(H))
