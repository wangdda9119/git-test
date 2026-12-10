"""2단계 보고서(report.md). 계산한 사실만 적고 해석하지 않는다."""
import os

SEP = " → "


def _tbl(head, rows):
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in rows:
        out.append("| " + " | ".join(str("" if v is None else v).replace("|", "\\|").replace("\n", " ") for v in r) + " |")
    return "\n".join(out)


def _pct(x):
    return "%d%%" % round(x * 100)


def write_report(bdir, T, pats, units, bcfg, top=30):
    L = []
    a = L.append
    a("# 2단계 행위 패턴 보고서\n")
    a("메서드 안에서 **무엇을 어떤 순서로 부르는가**(이벤트 줄)로 묶은 결과다. 코드 모양(1단계)이 달라도 부르는 순서가 같으면 같은 묶음이 된다.\n")
    a("## 1. 요약\n")
    a(_tbl(["ID", "항목", "값", "기준", "판정"], T["bp_metrics"]))
    a("\n## 2. 이벤트 읽는 법\n")
    a(_tbl(["표기", "뜻"], [
        ("FW:타입.메서드 / JDK:타입.메서드", "외부 라이브러리(FW)·자바 기본(JDK) 호출. 이름 그대로"),
        ("EXT:?.메서드", "외부 호출인데 수신 타입을 모름(FW·JDK 구분 불가)"),
        ("COM:클래스.메서드", "여러 업무영역이 함께 쓰는 내부 공통 클래스 호출"),
        ("BIZ:역할.동사", "업무 클래스 호출. 업무마다 다른 이름 대신 역할(클래스 이름 끝 단어)과 동사(메서드 이름 앞 단어)"),
        ("NEW 소속:타입", "객체 생성"),
        ("IF / LOOP / TRY / CATCH 예외 / FINALLY / THROW / RETURN", "제어 구조(들어가는 지점만)"),
    ]))
    a("\n- 1단계에서 지운 것(변수 이름·값)은 여기서도 보지 않는다. 대신 1단계가 보던 줄 모양(대입·괄호·식 모양)도 보지 않는다.")
    a("- 관용구 = 한 묶음 구성원의 %s 이상이 가진 이벤트를 순서대로 이은 것. 단위의 핵심 이벤트 안에 관용구가 **순서대로** 다 있고 "
      "핵심 이벤트의 %s 이상을 차지하면 그 관용구에 든다. 순서가 바뀌면 들지 않는다." % (
          _pct(bcfg["required_ratio"]), _pct(bcfg["rule_min_cover"])))
    a("\n## 3. 공통 관심사\n")
    a("단위의 %s 이상에 나오는 호출을 네 조건으로 판정했다: ① 앞·중간·끝에 고르게(각 %s 이상) ② 반환값을 쓰지 않음(문장 호출 %s 이상) "
      "③ 지역 변수·파라미터에 대고 부르지 않음(%s 이하) — 데이터를 받아 넘기는 호출이 아님. 모두 만족하면 공통 관심사로 표시하고 "
      "묶기에서만 뺀다(이벤트 줄에는 남아 있다).\n" % (_pct(bcfg["cc_min_share"]), _pct(bcfg["cc_min_third"]),
                                                   _pct(bcfg["cc_stmt_min"]), _pct(bcfg["cc_local_max"])))
    rows = [(r[0], "%d (%s)" % (r[1], _pct(r[2])), "%s / %s / %s" % (_pct(r[4]), _pct(r[5]), _pct(r[6])), _pct(r[7]),
             _pct(r[8]), r[9], r[10]) for r in T["bp_concerns"]]
    a(_tbl(["호출", "단위 수", "앞/중간/끝", "문장 호출", "지역변수 수신", "판정", "근거"], rows) if rows else "해당 없음")
    a("\n## 4. 행위 패턴 (단위 많은 순 상위 %d, 전체: csv/bp_patterns.csv)\n" % top)
    for p, r in list(zip(pats, T["bp_patterns"]))[:top]:
        a("### %s — 단위 %d · 업무영역 %d · 클래스 %d" % (r[0], r[2], r[3], r[4]))
        if r[10]:
            a("- ID 승계: %s" % r[10])
        a("- 1단계 패턴 분포: %s" % r[7])
        a("\n```")
        for i, ev in enumerate(p["idiom"], 1):
            a("%2d. %s" % (i, ev))
        a("```")
        for u in p["units"][:bcfg["examples"]]:
            a("- 예: `%s` (%s:%d)" % (u["unit_id"].split("#", 1)[-1], u["path"], u["line"]))
        a("")
    a("## 5. 1단계 분할 후보 (한 SP 패턴 안에서 주 관용구가 고르게 갈린 상위 %s)\n" % _pct(bcfg["split_top"]))
    sp = [r for r in T["bp_sp_cross"] if r[7]]
    a(_tbl(["SP 패턴", "구성원", "관용구 종류", "분포", "엔트로피"], [(r[0], r[1], r[2], r[8], r[6]) for r in sp]) if sp else "해당 없음")
    a("\n## 6. 1단계 병합 후보 (서로 다른 SP 패턴인데 구성원 %s 이상이 같은 주 관용구)\n" % _pct(bcfg["merge_share"]))
    a(_tbl(["SP 패턴 A", "SP 패턴 B", "공유 행위 패턴", "A 비율", "B 비율"],
           [(r[0], r[1], r[2], _pct(r[3]), _pct(r[4])) for r in T["bp_merge"]]) if T["bp_merge"] else "해당 없음")
    a("\n후보는 제시만 한다. 실제 병합·분할은 검수에서 정한다.")
    a("\n## 7. 산출물\n")
    a(_tbl(["파일", "내용"], [
        ("behavior.duckdb / csv/", "bp_units(단위별 전체·핵심 이벤트, SP·BP 소속), bp_patterns, bp_concerns, bp_sp_cross, bp_merge, bp_metrics"),
        ("rules.json", "관용구 판별 규칙(공통 관심사 목록 포함)"),
        ("table_hashes.json", "결정성 확인용 표 해시"),
    ]))
    a("\n## 8. 한계\n")
    a("- 데이터 흐름 요약(BP-R7: 지역 변수 정의 → 사용 추적)은 아직 없다.")
    a("- 익명 클래스 몸체 안의 호출은 이벤트에 넣지 않는다(1단계와 같이 한 덩어리로 본다).")
    a("- 한 줄 안의 호출은 괄호가 닫히는 순서(인자 안 호출 먼저)로 놓는다. `a && b()`처럼 조건에 따라 실행되지 않는 호출도 이벤트에 들어간다.")
    a("- 계획서의 closed 순차 패턴 마이닝(BIDE) 대신 1단계와 같은 묶기 방식을 썼다. 관용구는 '묶음 구성원 대부분이 가진 이벤트 순서'다.")
    p = os.path.join(bdir, "report.md")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    return p
