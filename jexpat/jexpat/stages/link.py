"""3단계 연계 패턴: 진입 메서드에서 부르는 메서드·XML을 따라간 줄기, 같은 모양의 줄기 묶음, 작업 묶음, 영향 범위."""
import os

NAME = "link"
TITLE = "3단계 연계 패턴: 줄기(메서드→메서드→XML), 연계 패턴, 작업 묶음, 영향 범위"
READY = True
ORDER = 30


def _run(a, cfg):
    if getattr(a, "root", None):
        from ..pipeline import run as fnd_run
        fnd_run(a.root, a.out, cfg["fnd"], jobs=max(1, a.jobs), quiet=a.quiet)
    from ..lp.run import run
    _, M = run(a.out, cfg, quiet=a.quiet)
    for m in M:
        print("%-7s %-52s %-28s %s" % (m[0], m[1], m[2], m[4]))
    print("산출 폴더: %s" % os.path.abspath(os.path.join(a.out, "link")))
    from ..report_html import safe_build
    safe_build(a.out)


def run_all(root, out, cfg, a):
    from ..lp.run import run
    run(out, cfg, quiet=a.quiet)


def _selftest(a, cfg):
    from ..lp.verify import selftest
    r = selftest(cfg, workdir=a.keep, quiet=a.quiet, seed=a.seed)
    print(r["report_text"])
    return 0 if r["pass"] else 1


def _sens(a, cfg):
    from ..lp.run import sensitivity
    p, txt = sensitivity(a.out, cfg, quiet=a.quiet)
    print(txt)
    print("저장: %s" % os.path.abspath(p))


def _review(a, cfg):
    from ..review import score
    L, _ = score(a.files)
    print("\n".join(L))


def add_commands(sub, common):
    r = sub.add_parser("run", parents=[common], help="연계 패턴 추출 (소스 폴더를 주면 기본 단계부터 돌린다)")
    r.add_argument("root", nargs="?", help="소스 루트 폴더. 생략하면 OUT에 있는 기본 단계 결과를 쓴다(1·2단계 결과가 있으면 함께 적는다)")
    r.add_argument("-o", "--out", default="jexpat_out")
    r.add_argument("-j", "--jobs", type=int, default=1)
    r.set_defaults(func=_run)
    st = sub.add_parser("selftest", parents=[common], help="정답을 아는 합성 코드로 확인(LP-1~4, LP-6, LP-7)")
    st.add_argument("--keep", help="합성 코드·결과를 지우지 않고 이 폴더에 남긴다")
    st.add_argument("--seed", type=int)
    st.set_defaults(func=_selftest)
    se = sub.add_parser("sensitivity", parents=[common], help="기준값을 바꿔 결과가 얼마나 흔들리는지(OUT에 기본 단계 결과 필요)")
    se.add_argument("-o", "--out", default="jexpat_out")
    se.set_defaults(func=_sens)
    rv = sub.add_parser("review-score", parents=[common], help="채운 검수표(review_lp5.csv) 점수. 두 개 주면 일치도도")
    rv.add_argument("files", nargs="+")
    rv.set_defaults(func=_review)
