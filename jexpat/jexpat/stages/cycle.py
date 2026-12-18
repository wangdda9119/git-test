"""업무 사이클: 진입점 하나(업무 한 건)의 한 바퀴를 업무 폴더 단위로 모아 같은 모양끼리 묶는다."""
import os

NAME = "cycle"
TITLE = "업무 사이클: 진입점 → 연결 클래스·메서드 틀 → 자원 → SQL, 업무 폴더 단위"
READY = True
ORDER = 50


def _run(a, cfg):
    if getattr(a, "root", None):
        from ..pipeline import run as fnd_run
        fnd_run(a.root, a.out, cfg["fnd"], jobs=max(1, a.jobs), quiet=a.quiet)
    from ..cy.run import run
    _, M = run(a.out, cfg, quiet=a.quiet)
    for m in M:
        print("%-7s %-52s %s" % (m[0], m[1], m[2]))
    print("산출 폴더: %s" % os.path.abspath(os.path.join(a.out, "cycle")))
    from ..report_html import safe_build
    safe_build(a.out)


def run_all(root, out, cfg, a):
    from ..cy.run import run
    run(out, cfg, quiet=a.quiet)


def _selftest(a, cfg):
    from ..cy.verify import selftest
    r = selftest(cfg, workdir=a.keep, quiet=a.quiet)
    print(r["report_text"])
    return 0 if r["pass"] else 1


def add_commands(sub, common):
    r = sub.add_parser("run", parents=[common], help="업무 사이클 (OUT에 앞 단계 결과 필요. 소스를 주면 기본 단계부터)")
    r.add_argument("root", nargs="?", help="소스 루트 폴더. 생략하면 OUT의 앞 단계 결과를 쓴다")
    r.add_argument("-o", "--out", default="jexpat_out")
    r.add_argument("-j", "--jobs", type=int, default=1)
    r.set_defaults(func=_run)
    st = sub.add_parser("selftest", parents=[common], help="정답을 아는 합성 코드로 확인(CY-1~4)")
    st.add_argument("--keep", help="합성 코드·결과를 남길 폴더")
    st.set_defaults(func=_selftest)
