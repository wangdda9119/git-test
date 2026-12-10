"""report.md 작성(개조식)."""
import os
from collections import Counter


def _tbl(head, rows):
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in rows:
        out.append("| " + " | ".join(("" if v is None else str(v)).replace("|", "\\|").replace("\n", " ")
                                     for v in r) + " |")
    return "\n".join(out)


def write_report(out, T, res, cfg, M, hashes, wstats, root):
    L = []
    a = L.append
    files = T["files"]
    jf = [r for r in files if r[1] == "java"]
    xf = [r for r in files if r[1] == "xml"]
    types = T["types"]
    named = [r for r in types if not r[12] and not r[13]]
    a("# FND(공통 기반) 실행 보고서\n")
    a("- 루트: `%s`" % root)
    a("- 도구 %s / 스키마 %s" % (dict(T["run_info"])["tool_version"], dict(T["run_info"])["schema_version"]))
    a("- 산출: `fnd.duckdb`, `csv/*.csv`(엑셀용 UTF-8 BOM), `table_hashes.json`\n")

    a("## 1. 성공 기준 지표\n")
    a(_tbl(["ID", "지표", "값", "기준", "판정"], M))
    a("\n- FND-2/3/4는 `label-sample`로 표본을 뽑아 사람이 라벨을 채운 뒤 `score`로 계산한다.")
    a("- FND-8은 같은 입력으로 2회 실행해 `table_hashes.json`이 같은지 비교한다(`--no-cache`로 재파싱 권장).\n")

    a("## 2. 입력 개요\n")
    enc = Counter(r[2] for r in jf)
    a("- Java %d개, XML %d개, 테스트 소스 제외 %d개" % (len(jf), len(xf), wstats["test_files_excluded"]))
    a("- Java 인코딩 분포: " + ", ".join("%s %d" % kv for kv in enc.most_common()))
    a("- 타입 %d개(이름 있는 타입 %d, 익명 %d, 지역 %d), 중복 FQN %d건" % (
        len(types), len(named), sum(1 for r in types if r[12]), sum(1 for r in types if r[13]),
        len(T["dup_types"])))
    units = [r for r in T["methods"] if r[17]]
    a("- 단위(본문 있는 메서드·생성자) %d개, 긴 메서드(문장 > %d) %d개, 호출 이벤트 %d건" % (
        len(units), cfg["long_method_stmts"], sum(1 for r in units if r[10]), len(T["calls"])))
    a("- 생성 코드 표시 파일 %d개(제외하지 않음, FND-R2)" % sum(1 for r in jf if r[10]))
    bad = [r for r in jf if not r[6]]
    if bad:
        a("\n파싱 오류 파일(상위 20)\n")
        a(_tbl(["파일", "오류노드", "누락노드", "첫 오류 줄", "비고"],
               [(r[0], r[7], r[8], r[9], r[13]) for r in sorted(bad, key=lambda r: -(r[7] + r[8]))[:20]]))
    xbad = [r for r in xf if not r[6]]
    if xbad:
        a("\nXML 파싱 실패(상위 20)\n")
        a(_tbl(["파일", "비고"], [(r[0], r[13]) for r in xbad[:20]]))
    a("")

    a("## 3. 업무영역(FND-R10)\n")
    ar = res["area"]
    a("원리: 같은 업무의 클래스끼리는 같은 XML 항목·같은 키·서로의 클래스를 함께 쓴다. 이 '함께 쓰는 관계'가")
    a("패키지 경로의 몇 번째 칸에서 끊어 묶을 때 가장 묶음 안쪽에 몰리는지(모듈성 점수, 클수록 좋음)를 계산해 고른다.\n")
    a("- 모든 패키지가 공유하는 앞부분(자동 계산, 업무 구분에서 제외): `%s`" % (ar["prefix"] or "(없음)"))
    a("- 근거: 함께 쓰는 묶음 %d개, 근거가 있는 최상위 클래스 %d개" % (ar["evidence_items"], ar["classes_with_evidence"]))
    a("- 채택 깊이: **%s** → 업무영역 %d개, 판정: **%s**" % (ar["depth"], ar["groups"], ar["how"]))
    if ar.get("stability") is not None:
        a("- 안정성: 근거를 무작위로 다시 뽑아 %d번 계산했을 때 같은 깊이가 나온 비율 %.2f (기준 %.2f 이상이면 확정)" % (
            cfg["area_bootstrap"], ar["stability"], cfg["area_stable"]))
        a("- 1위와 2위 깊이의 점수 차: %s (작으면 깊이 구분이 뚜렷하지 않다는 뜻)" % ar["margin"])
        a("- 묶음별로 한 칸 더 쪼개서 점수가 오르면 그 묶음만 더 쪼갰다(최종 점수 %s)" % ar.get("refined_q"))
    a("")
    a(_tbl(["깊이", "묶음 수", "모듈성 점수"], ar["table"]))
    ac = Counter(r[8] for r in named)
    a("\n- 영역별 타입 수(상위 20): " + ", ".join("%s %d" % kv for kv in ac.most_common(20)) + "\n")

    a("## 4. 소속(FND-R4)\n")
    oc = Counter(r[9] for r in named)
    a("- 내부 타입: COM %d, BIZ %d (COM = 점수 상위 %.0f%%, 참조 영역 ≥ %d)" % (
        oc.get("COM", 0), oc.get("BIZ", 0), cfg["com_top"] * 100, cfg["com_min_fanin"]))
    cs = res["com"]
    a("- 후보(최상위 이름 있는 타입) %d개 → 상위 %d개 자리, 참조 영역 기준 충족 %d개%s" % (
        cs["candidates"], cs["com_k"], cs["eligible"],
        " → 기준 충족 수가 자리보다 적어 COM 수가 줄었다" if cs["eligible"] < cs["com_k"] else ""))
    co = Counter(r[10] for r in T["calls"])
    a("- 호출 수신자 소속 분포: " + ", ".join("%s %d" % kv for kv in co.most_common()))
    com = sorted([r for r in named if r[9] == "COM"], key=lambda r: -(r[26] or 0))
    a("\nCOM 판정 클래스(상위 40)\n")
    a(_tbl(["FQN", "참조 영역", "참조 클래스", "래퍼 비율", "점수"],
           [(r[0], r[23], r[24], r[25], r[26]) for r in com[:40]]))
    a("")

    a("## 5. 역할(FND-R7)\n")
    a("- 어휘 기준: 클래스명 마지막 토큰 점유율 ≥ %.2f, 최소 %d개" % (cfg["role_min_share"], cfg["role_min_count"]))
    a(_tbl(["토큰", "개수", "점유율"], T["vocab_role"][:40]))
    rs = Counter(r[11] for r in named)
    a("\n- 라벨 근거: 이름 %d, 상속 %d, 미부여(OTHER) %d" % (rs.get("name", 0), rs.get("inherit", 0), rs.get("none", 0)))
    if T["conv_rules"]:
        a("\n관례 규칙(보고 전용, 상위 30)\n")
        a(_tbl(["전건", "후건", "건수", "지지도", "신뢰도", "향상도"], T["conv_rules"][:30]))
    a("")

    a("## 6. 동사(FND-R8)\n")
    vv = [r for r in T["vocab_verb"] if r[0] == "verb"]
    sv = [r for r in T["vocab_verb"] if r[0] == "suffix"]
    a("- 동사 상위 %d: " % cfg["verb_top"] + ", ".join("%s(%d)" % (r[1], r[2]) for r in vv))
    a("- 접미 상위 %d: " % cfg["suffix_top"] + ", ".join("%s(%d)" % (r[1], r[2]) for r in sv) + "\n")

    a("## 7. 키 컨테이너(FND-R9)\n")
    if T["key_containers"]:
        a("판정: 첫 인자가 거의 항상 문자열 값인 메서드 중, 반환값을 쓰는 것(읽기)과 문장으로 불러 값을 넣는 것(쓰기)이")
        a("같은 타입에 함께 있고 두 쪽이 쓰는 키가 겹치면 키 상자로 본다. 메서드 이름은 보지 않는다.\n")
        a(_tbl(["타입", "읽기 메서드", "쓰기 메서드", "호출", "문자열 첫 인자 비율", "키 수", "상위 키"], T["key_containers"][:30]))
    else:
        a("- 기준(리터럴 첫 인자 ≥ %.0f%%, 호출 ≥ %d)을 넘는 타입 없음" % (cfg["key_literal_ratio"] * 100,
                                                          cfg["key_min_calls"]))
    a("")

    a("## 8. 값 연결(FND-R5)\n")
    ad = [r for r in T["link_rules"] if r[5] == "ADOPTED"]
    nm = [r for r in T["link_rules"] if r[5] == "NEAR_MISS"]
    a("- 채택 %d개 규칙, 근접 후보 %d개, 연결 행 %d건 (기준: 일치율 ≥ %.2f, 서로 다른 값 ≥ %d)" % (
        len(ad), len(nm), len(T["value_links"]), cfg["min_match"], cfg["min_values"]))
    if ad:
        a("\n채택 규칙\n")
        a(_tbl(["Java 문맥(타입.메서드#인자)", "값 수", "일치", "대상", "일치율", "차순위"],
               [(r[0], r[1], r[2], r[3], r[4], r[6]) for r in ad[:40]]))
    if nm:
        a("\n근접 후보(채택 안 됨, 검토용)\n")
        a(_tbl(["Java 문맥", "값 수", "일치", "대상", "일치율"], [(r[0], r[1], r[2], r[3], r[4]) for r in nm[:40]]))
        a("\n- 예시 코드처럼 규모가 작으면 값 수 기준에 못 미칠 수 있다. `--set min_values=5`로 낮춰 재실행해 비교한다.")
    a("")

    a("## 9. 클래스↔XML 연결(FND-R6)\n")
    cx = T["class_xml_links"]
    kc = Counter((r[2], r[3]) for r in cx)
    a("- 연결 %d건: " % len(cx) + ", ".join("%s/%s %d" % (k[0], k[1], v) for k, v in sorted(kc.items())))
    tc = Counter("%s@%s" % (r[6], r[7]) for r in cx)
    a("- 많이 나온 XML 위치: " + ", ".join("%s %d" % kv for kv in tc.most_common(10)) + "\n")

    a("## 10. 미해석 수신자(EXT?) 상위 30\n")
    a("- 해석 실패 원인을 고르는 용도. `chain`은 외부 메서드 반환값에 이어 부른 호출이다.\n")
    a(_tbl(["실패 지점", "수신자", "호출 수"], T["unresolved_top"][:30]))
    a("")

    a("## 11. 표 해시(FND-8 결정성)\n")
    a(_tbl(["표", "SHA-256 앞 16자"], [(k, v[:16]) for k, v in sorted(hashes.items())]))
    p = os.path.join(out, "report.md")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    return p
