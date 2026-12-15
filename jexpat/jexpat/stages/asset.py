"""추가 분석: SQL·테이블 CRUD, 라이브러리, 복잡도, 닿지 않는 코드, 외부 연동, 약어 사전."""
import os

NAME = "asset"
TITLE = "추가 분석: SQL·테이블 CRUD, 라이브러리, 복잡도, 닿지 않는 코드, 외부 연동, 약어 사전"
READY = True
ORDER = 40


def _run(a, cfg):
    if getattr(a, "root", None):
        from ..pipeline import run as fnd_run
        fnd_run(a.root, a.out, cfg["fnd"], jobs=max(1, a.jobs), quiet=a.quiet)
    from ..asset.run import run
    _, M = run(a.out, cfg, quiet=a.quiet)
    for m in M:
        print("%-6s %-50s %s" % (m[0], m[1], m[2]))
    print("산출 폴더: %s" % os.path.abspath(os.path.join(a.out, "asset")))
    from ..report_html import safe_build
    safe_build(a.out)


def run_all(root, out, cfg, a):
    from ..asset.run import run
    run(out, cfg, quiet=a.quiet)


def _selftest(a, cfg):
    from ..asset.verify import selftest
    r = selftest(cfg, workdir=a.keep, quiet=a.quiet)
    print(r["report_text"])
    return 0 if r["pass"] else 1


def add_commands(sub, common):
    r = sub.add_parser("run", parents=[common], help="추가 분석 (소스 폴더를 주면 기본 단계부터 돌린다)")
    r.add_argument("root", nargs="?", help="소스 루트 폴더. 생략하면 OUT의 기본 단계 결과와 그때 소스 폴더를 쓴다")
    r.add_argument("-o", "--out", default="jexpat_out")
    r.add_argument("-j", "--jobs", type=int, default=1)
    r.set_defaults(func=_run)
    st = sub.add_parser("selftest", parents=[common], help="정답을 아는 합성 코드로 확인(AS-T1~T8)")
    st.add_argument("--keep", help="합성 코드·결과를 지우지 않고 이 폴더에 남긴다")
    st.set_defaults(func=_selftest)
