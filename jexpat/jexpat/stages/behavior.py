"""2단계 행위 패턴: 메서드가 무엇을 어떤 순서로 부르는가로 묶기 → 주 관용구·공통 관심사·1단계 병합/분할 후보."""
import os

NAME = "behavior"
TITLE = "2단계 행위 패턴: 호출·제어 순서 묶음, 주 관용구, 공통 관심사, 1단계 병합·분할 후보"
READY = True
ORDER = 20


def _run(a, cfg):
    if getattr(a, "root", None):
        from ..pipeline import run as fnd_run
        from ..sp.run import run as sp_run
        fnd_run(a.root, a.out, cfg["fnd"], jobs=max(1, a.jobs), quiet=a.quiet)
        sp_run(a.out, cfg, quiet=a.quiet)
    from ..bp.run import run
    _, M = run(a.out, cfg, quiet=a.quiet)
    for m in M:
        print("%-9s %-48s %-30s %s" % (m[0], m[1], m[2], m[4]))
    print("산출 폴더: %s" % os.path.abspath(os.path.join(a.out, "behavior")))
    from ..report_html import safe_build
    safe_build(a.out)


def run_all(root, out, cfg, a):
    from ..bp.run import run
    run(out, cfg, quiet=a.quiet)


def _selftest(a, cfg):
    from ..bp.verify import selftest
    r = selftest(cfg, workdir=a.keep, quiet=a.quiet, seed=a.seed)
    print(r["report_text"])
    return 0 if r["pass"] else 1


def _review(a, cfg):
    from ..review import score
    L, _ = score(a.files)
    print("\n".join(L))
    print("계획서의 BP-7 기준: 예 비율 ≥ 70%")


def add_commands(sub, common):
    r = sub.add_parser("run", parents=[common], help="행위 패턴 추출 (소스 폴더를 주면 기본·1단계부터 돌린다)")
    r.add_argument("root", nargs="?", help="소스 루트 폴더. 생략하면 OUT에 있는 기본·1단계 결과를 쓴다")
    r.add_argument("-o", "--out", default="jexpat_out")
    r.add_argument("-j", "--jobs", type=int, default=1)
    r.set_defaults(func=_run)
    st = sub.add_parser("selftest", parents=[common], help="정답을 아는 합성 코드로 확인(BP-1/2/3/5)")
    st.add_argument("--keep", help="합성 코드·결과를 지우지 않고 이 폴더에 남긴다")
    st.add_argument("--seed", type=int)
    st.set_defaults(func=_selftest)
    rv = sub.add_parser("review-score", parents=[common], help="채운 검수표(review_bp7.csv) 점수. 두 개 주면 일치도도")
    rv.add_argument("files", nargs="+")
    rv.set_defaults(func=_review)
