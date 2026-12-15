"""jexpat 명령줄.

  jexpat stages                         단계 목록과 구현 여부
  jexpat fnd run 소스 -o OUT            기본 단계
  jexpat pattern run [소스] -o OUT      1단계 구조 패턴(소스를 주면 기본 단계부터)
  jexpat pattern selftest               합성 정답으로 정확도 확인
  jexpat behavior run [소스] -o OUT     2단계 행위 패턴(소스를 주면 기본·1단계부터)
  jexpat behavior selftest              2단계 합성 정답 확인
  jexpat link run [소스] -o OUT         3단계 연계 패턴(소스를 주면 기본 단계부터. 1·2단계 결과가 있으면 함께 적음)
  jexpat link selftest                  3단계 합성 정답 확인
  jexpat asset run [소스] -o OUT        추가 분석(SQL·CRUD, 라이브러리, 복잡도, 닿지 않는 코드, 외부 연동, 약어 사전)
  jexpat asset selftest                 추가 분석 합성 정답 확인
  jexpat all 소스 -o OUT                구현된 단계를 순서대로 전부
  jexpat report -o OUT                  통합 보고서 report.html 다시 만들기(있는 단계 결과로)
  jexpat bench fetch|run                공개 코드로 범용 테스트
  jexpat config init [경로]             기본 설정 파일 작성
  (호환) jexpat run 소스 = jexpat fnd run 소스
"""
import argparse
import os
import sys

from . import config as C
from .stages import STAGES


def _common():
    p = argparse.ArgumentParser(add_help=False)
    p.add_argument("-c", "--config", help="config.yaml 경로")
    p.add_argument("--set", action="append", default=[], metavar="구역.키=값",
                   help="설정 1개 덮어쓰기(반복 가능). 예: --set pattern.min_members=3 (구역 생략 시 fnd)")
    p.add_argument("-q", "--quiet", action="store_true", help="진행 표시 끄기")
    return p


def _stages(a, cfg):
    print("%-9s %-6s %s" % ("단계", "상태", "내용"))
    for s in STAGES:
        print("%-9s %-6s %s" % (s.NAME, "구현" if s.READY else "예정", s.TITLE))


def _all(a, cfg):
    done = []
    for s in STAGES:
        if not s.READY:
            continue
        print("== %s ==" % s.NAME, file=sys.stderr, flush=True)
        s.run_all(a.root, a.out, cfg, a)
        done.append(s.NAME)
    print("실행한 단계: %s\n산출 폴더: %s" % (", ".join(done), os.path.abspath(a.out)))
    from .report_html import safe_build
    safe_build(a.out)
    print("보고서: %s" % ", ".join(os.path.join(a.out, *x) for x in (("report.md",), ("pattern", "report.md"),
                                                                    ("behavior", "report.md"),
                                                                    ("link", "report.md"),
                                                                    ("asset", "report.md"))))


def _report(a, cfg):
    from .report_html import build
    p = build(a.out)
    if not p:
        print("단계 결과(fnd.duckdb 등)가 없습니다: %s" % os.path.abspath(a.out))
        return 1
    print("통합 보고서: %s" % os.path.abspath(p))
    return 0


def _bench(a, cfg):
    from . import benchmark
    if a.action == "fetch":
        benchmark.fetch(a.corpora, a.only)
    else:
        return benchmark.run_all(a.corpora, a.out, a.only, max(1, a.jobs), cfg)


def _config(a, cfg):
    C.dump_default(a.path)
    print("작성: %s" % a.path)


def build_parser():
    common = _common()
    ap = argparse.ArgumentParser(prog="jexpat", description="Java 소스 AS-IS 분석 도구 (단계별 명령)",
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument("--version", action="version", version="jexpat " + C.TOOL_VERSION)
    sub = ap.add_subparsers(dest="cmd", metavar="명령")
    sub.add_parser("stages", parents=[common], help="단계 목록").set_defaults(func=_stages)
    for s in STAGES:
        sp = sub.add_parser(s.NAME, help=s.TITLE + ("" if s.READY else " [미구현]"))
        ssub = sp.add_subparsers(dest="action", metavar="하위명령")
        ssub.required = True
        s.add_commands(ssub, common)
    al = sub.add_parser("all", parents=[common], help="구현된 단계를 순서대로 전부 실행")
    al.add_argument("root")
    al.add_argument("-o", "--out", default="jexpat_out")
    al.add_argument("-j", "--jobs", type=int, default=1)
    al.set_defaults(func=_all)
    rp = sub.add_parser("report", parents=[common], help="통합 보고서 report.html 다시 만들기")
    rp.add_argument("-o", "--out", default="jexpat_out")
    rp.set_defaults(func=_report)
    b = sub.add_parser("bench", parents=[common], help="공개 코드로 범용 테스트")
    b.add_argument("action", choices=["fetch", "run"])
    b.add_argument("--corpora", default="bench_corpora", help="코퍼스 폴더(기본 ./bench_corpora)")
    b.add_argument("--out", default="bench_out")
    b.add_argument("--only", nargs="*")
    b.add_argument("-j", "--jobs", type=int, default=2)
    b.set_defaults(func=_bench)
    cf = sub.add_parser("config", help="설정 파일")
    cfs = cf.add_subparsers(dest="action", metavar="하위명령")
    cfs.required = True
    ci = cfs.add_parser("init", help="기본 설정 파일 작성")
    ci.add_argument("path", nargs="?", default="config.yaml")
    ci.set_defaults(func=_config)
    # 0.1 호환 별칭
    r = sub.add_parser("run", parents=[common], help="(호환) = fnd run")
    r.add_argument("root")
    r.add_argument("-o", "--out", default="jexpat_out")
    r.add_argument("-j", "--jobs", type=int, default=1)
    r.add_argument("--no-cache", action="store_true")
    from .stages import fnd as _fnd
    r.set_defaults(func=_fnd._run)
    ic = sub.add_parser("init-config", help="(호환) = config init")
    ic.add_argument("path", nargs="?", default="config.yaml")
    ic.set_defaults(func=_config)
    return ap


def main(argv=None):
    for st in (sys.stdout, sys.stderr):  # 윈도 cp949 콘솔에서 출력 오류 방지
        try:
            st.reconfigure(errors="replace")
        except Exception:
            pass
    ap = build_parser()
    a = ap.parse_args(argv)
    if not getattr(a, "func", None):
        ap.print_help()
        return 0
    cfg = C.load(getattr(a, "config", None), getattr(a, "set", None))
    rc = a.func(a, cfg)
    return rc if isinstance(rc, int) else 0


if __name__ == "__main__":
    sys.exit(main())
