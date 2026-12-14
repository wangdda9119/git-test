"""3단계 보고서(report.md). 계산한 사실만 적고 해석하지 않는다."""
import os
from collections import Counter


def _tbl(head, rows):
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in rows:
        out.append("| " + " | ".join(str("" if v is None else v).replace("|", "\\|").replace("\n", " ") for v in r) + " |")
    return "\n".join(out)


def _pct(x):
    return "%d%%" % round(x * 100)


def _short(fqn):
    return fqn.rsplit(".", 1)[-1]


def write_report(ldir, T, pats, chains, lcfg, joined, top=20):
    L = []
    a = L.append
    a("# 3단계 연계 패턴 보고서\n")
    a("메서드 하나가 아니라, 진입 메서드에서 출발해 **부르는 메서드와 쓰는 XML을 따라간 줄기**를 단위로 본다.\n")
    a("## 1. 요약\n")
    a(_tbl(["ID", "항목", "값", "기준", "판정"], T["lp_metrics"]))
    a("\n## 2. 읽는 법\n")
    a(_tbl(["용어", "뜻"], [
        ("진입점", "다른 메서드가 부르지 않는 업무(BIZ) 메서드 중, 부르는 메서드나 자원 XML(값 연결)이 하나 이상 있는 것. 선언만 있는 것은 제외"),
        ("줄기", "진입점에서 호출·구현·값·선언 연결을 따라간 메서드·클래스·XML 전체. 공통(COM) 클래스는 넣되 그 안으로는 더 따라가지 않음"),
        ("호출 연결", "기본 단계가 대상 메서드를 찾은 호출. 대상이 추상·인터페이스 메서드면 같은 이름·파라미터의 구현 메서드로도 이음"),
        ("값 연결", "호출 인자 문자열이 XML 값과 같은 곳. 그 호출 위치에서 값이 부를 때마다 대부분 다르면 '자원 지정'으로 보고 이음"),
        ("선언 연결", "XML 안에 진입 클래스 이름이 적혀 있으면 그 XML → 진입 클래스(거쳐 가는 클래스의 선언 XML은 넣지 않음)"),
        ("줄기 모양", "연결마다 '깊이 출발표지 → 도착표지'. 표지는 클래스 표지 또는 XML 종류. 같은 연결이 여러 번 나와도 한 번으로 센다"),
        ("클래스 표지", ("클래스 역할(이름 끝 단어)과 소스 밖 상위 타입 중 소스 안에서 더 많은 클래스가 함께 가진 쪽(같으면 역할). "
                     "역할이 OTHER면 상위 타입" if lcfg.get("label_by", "common") == "common" else
                     "클래스 역할(이름 끝 단어). 역할이 OTHER면 소스 밖 상위 타입")),
        ("세부 모양", "표지를 역할로만 적은 모양. 한 연계 패턴 안에 세부 모양이 여럿이면 구조는 같고 클래스 이름 끝 단어만 다른 것"),
        ("데이터 항목", "키 접근(같은 항목 이름을 되풀이해 쓰는 인자)으로 판정한 값을 줄기별로 모은 것. 거래가 읽고 쓰는 항목 이름 목록"),
        ("연계 패턴", "모양이 같은 줄기 %d개 이상. LP-M 여러 업무영역 / LP-S 한 업무영역. ID는 모양의 해시" % lcfg["min_members"]),
        ("작업 묶음", "같은 클래스·XML을 쓰는 줄기끼리 이은 덩어리(같이 옮겨야 할 후보). 여러 업무영역이 함께 쓰는 것(공유 자원)으로는 잇지 않음"),
        ("진입점 근거", "선언(클래스 이름이 XML에 있음) / 애너테이션(java.lang 외) / 클래스 애너테이션 / 외부 재정의(@Override + 소스 밖 상위 타입) / "
                    "화면(화면 파일 문자열이 메서드 애너테이션 경로나 단독 선언 XML의 식별 값과 같음). 하나도 없으면 '근거 없음'(쓰이지 않는 코드일 수 있음)"),
        ("구현 여럿", "추상 메서드 호출이 구현 2개 이상으로 갈려 모두 이은 수. 실제로 어느 구현을 쓰는지는 설정에 달려 있을 수 있음"),
        ("끊긴 호출", "수신자를 못 찾은 호출(소속 UNK) 수. 줄기가 그 너머로 이어지지 않았을 수 있음"),
        ("상위:이름", "소스 밖 상위 타입 이름을 표지로 쓴 것"),
    ]))
    a("\n## 3. 값 연결 문맥 판정\n")
    a("한 호출 위치(예: 어떤 메서드의 첫째 인자)에서 값 종류 수 / 호출 위치 수 ≥ %s 이면 자원 지정(예: 호출마다 다른 쿼리·전문 ID), "
      "아니면 키 접근(예: 같은 항목 이름을 되풀이). 호출 위치가 %d곳 미만이면 판단하지 않고 잇지 않는다.\n" % (
          _pct(lcfg["resource_diversity"]), lcfg["min_sites"]))
    rows = T["lp_link_contexts"]
    a(_tbl(["문맥", "XML 쪽", "호출 위치", "값 종류", "다양도", "XML 파일", "판정"], rows[:30]) if rows else "해당 없음")
    if len(rows) > 30:
        a("\n(상위 30개. 전체: csv/lp_link_contexts.csv)")
    a("\n## 4. 연계 패턴 (줄기 많은 순 상위 %d, 전체: csv/lp_patterns.csv)\n" % top)
    if not pats:
        a("해당 없음")
    for p, r in list(zip(pats, T["lp_patterns"]))[:top]:
        a("### %s — 줄기 %d · 업무영역 %d · 진입점 근거 없음 %d" % (r[0], r[2], r[3], r[10]))
        a("- 거치는 클래스 역할: %s" % r[6])
        if r[11] > 1:
            a("- 세부 모양 %d종 (진입 클래스 역할: %s)" % (r[11], r[12]))
        if joined:
            a("- 진입 메서드의 1단계 패턴: %s" % (r[7] or "-"))
            a("- 진입 메서드의 2단계 패턴: %s" % (r[8] or "-"))
        a("\n```")
        for s in sorted(p["shape"]):
            a("%s%s → %s" % ("  " * s[0], s[1], s[2]))
        a("```")
        for c in p["chains"][:lcfg["examples"]]:
            a("- 예: `%s` (클래스 %d · XML %d)" % (c["entry"].split("#", 1)[-1], len(c["classes"]), len(c["xml"])))
        a("")
    a("## 4-1. 진입점 근거\n")
    ev = [r for r in T["lp_chains"]]
    kinds = {}
    for r in ev:
        for e in (r[17] or "").split("; "):
            k = e.split("(", 1)[0]
            kinds[k] = kinds.get(k, 0) + 1
    a(_tbl(["근거", "진입점 수"], sorted(kinds.items(), key=lambda x: (-x[1], x[0]))) if kinds else "해당 없음")
    none = [r for r in ev if r[17] == "근거 없음"]
    a("\n근거 없음 %d개 (상위 %d, 전체: csv/lp_chains.csv의 evidence 열):\n" % (len(none), min(top, len(none))))
    if none:
        a(_tbl(["진입 메서드", "메서드 수", "XML", "끊긴 호출"], [(r[0].split("#", 1)[-1], r[5], r[7], r[21]) for r in
                                                       sorted(none, key=lambda r: (-r[5], r[0]))[:top]]))
    sl = T.get("lp_screen_links", [])
    a("\n화면 연결 %d건 (화면 파일 %d개 → 진입점 %d개, 전체: csv/lp_screen_links.csv)\n" % (
        len(sl), len({r[0] for r in sl}), len({r[2] for r in sl})))
    if sl:
        a(_tbl(["화면 파일", "값", "진입 메서드", "방법"], [(r[0], r[1], r[2].split("#", 1)[-1], r[3]) for r in sl[:10]]))
    a("\n## 5. 작업 묶음\n")
    wu = T["lp_work_units"]
    if wu:
        sz = Counter(r[1] for r in wu)
        a("묶음 크기(줄기 수) 분포: " + ", ".join("%d개짜리 %d" % (k, sz[k]) for k in sorted(sz)) + "\n")
        a(_tbl(["묶음", "줄기", "클래스", "XML", "업무영역", "영역", "잇는 데 쓰인 클래스·XML(줄기 수, 상위 10)"],
               [r for r in wu if r[1] >= 2][:top]))
    else:
        a("해당 없음")
    a("\n## 6. 영향 범위 (거치는 줄기 많은 순 상위 %d, 전체: csv/lp_impact.csv)\n" % top)
    a("공유 = 여러 업무영역의 진입점이 거침(작업 묶음을 잇는 데 쓰지 않음).\n")
    imp = T["lp_impact"][:top]
    a(_tbl(["클래스·XML", "종류", "업무영역", "줄기", "진입 업무영역 수", "작업 묶음 수", "공유"],
           [(_short(r[0]) if r[1] == "클래스" else r[0], r[1], r[2], r[3], r[4], r[5], "예" if r[6] else "")
            for r in imp]) if imp else "해당 없음")
    a("\n## 7. 데이터 항목 (키 접근 값)\n")
    it = T.get("lp_items", [])
    if it:
        per = Counter(r[23] for r in T["lp_chains"])
        a("줄기당 항목 수 분포: " + ", ".join("%d개 %d" % (k, per[k]) for k in sorted(per)[:15]) + (" …" if len(per) > 15 else "") + "\n")
        a("여러 줄기가 함께 쓰는 항목 상위 %d (전체: csv/lp_items.csv, 줄기별: csv/lp_data_items.csv)\n" % top)
        a(_tbl(["항목", "줄기", "업무영역", "작업 묶음", "쓰인 호출 문맥"], it[:top]))
    else:
        a("해당 없음(키 접근으로 판정한 문맥이 없음)")
    a("\n## 8. 산출물\n")
    a(_tbl(["파일", "내용"], [
        ("link.duckdb / csv/", "lp_chains(진입점별 줄기·모양·세부 모양·작업 묶음·SP/BP·근거·화면·구현 여럿·끊긴 호출·항목 수), lp_patterns, "
                               "lp_data_items(줄기별 데이터 항목), lp_items(항목별 줄기 수), "
                               "lp_work_units, lp_impact, lp_screen_links, lp_edges(모든 연결), lp_link_contexts(값 연결 문맥 판정), lp_metrics"),
        ("review_lp5.csv", "LP-5 사람 검수표(상위 연계 패턴·작업 묶음). 채운 뒤 `jexpat link review-score 파일`"),
        ("sensitivity.md", "`jexpat link sensitivity`를 돌리면 생김: 기준값을 바꿨을 때 결과가 흔들리는 정도"),
        ("table_hashes.json", "결정성 확인용 표 해시"),
    ]))
    a("\n## 9. 한계\n")
    a("- 기본 단계가 대상을 찾은 호출만 잇는다. 대상을 못 찾은 호출(외부 라이브러리 반환값에 이어 부른 것 등) 너머는 줄기에 없다.")
    a("- 설정 파일·애너테이션으로 주입되는 연결(어느 구현을 쓸지 설정에서 고르는 것)은 보지 않는다. 구현이 여럿이면 모두 잇고 '구현 여럿'으로 센다.")
    a("- 화면 연결은 화면 파일의 따옴표 안 문자열이 그대로 같을 때만 잡힌다. 스크립트에서 조립한 주소, 서버 설정으로 바뀌는 주소는 못 잡는다.")
    a("- 진입점 근거는 '입구일 수 있다'는 단서일 뿐 확인은 아니다. 근거 없음도 '쓰이지 않는다'는 확인이 아니다(리플렉션·외부 설정으로 불릴 수 있음).")
    a("- 값 연결은 인자가 문자열 그대로일 때만 잡힌다(상수·조립한 문자열은 기본 단계의 값 연결 규칙을 따른다).")
    a("- 줄기 모양은 클래스 이름 끝 단어·상위 타입에 기댄다. 둘 다 없는 코드에서는 대부분 OTHER가 되어 깊이·XML 종류로만 갈린다.")
    a("- 표지를 상위 타입으로 쓰면 역할 차이(이름이 말해 주던 차이)가 모양에서 사라진다. 세부 모양 열로 따로 확인한다.")
    a("- 데이터 항목은 XML에 정의된 값과 같은 문자열 인자만 잡힌다. 상수·조립한 이름, 읽기/쓰기 구분은 없다(호출 문맥 이름으로만 짐작).")
    p = os.path.join(ldir, "report.md")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    return p
