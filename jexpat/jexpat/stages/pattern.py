"""1단계 구조 패턴: 같은 모양 메서드 묶기 → 틀·빈칸·카탈로그·규칙."""
import os

NAME = "pattern"
TITLE = "1단계 구조 패턴: 같은 모양 코드 묶음, 틀(템플릿)·빈칸, 클래스 모양, 판별 규칙"
READY = True
ORDER = 10


def _need_fnd(a, cfg):
    if getattr(a, "root", None):
        from ..pipeline import run
        run(a.root, a.out, cfg["fnd"], jobs=max(1, getattr(a, "jobs", 1)), quiet=a.quiet)


def _run(a, cfg):
    _need_fnd(a, cfg)
    from ..sp.run import run
    _, M = run(a.out, cfg, quiet=a.quiet)
    for m in M:
        print("%-7s %-44s %-28s %s" % (m[0], m[1], m[2], m[4]))
    print("산출 폴더: %s" % os.path.abspath(os.path.join(a.out, "pattern")))
    from ..report_html import safe_build
    safe_build(a.out)


def run_all(root, out, cfg, a):
    from ..sp.run import run
    run(out, cfg, quiet=a.quiet)


def _selftest(a, cfg):
    from ..sp.verify import selftest
    r = selftest(cfg, workdir=a.keep, quiet=a.quiet, seed=a.seed)
    print(r.get("report_text") or open(r["report"], encoding="utf-8").read())
    if a.keep:
        print("작업 폴더: %s" % os.path.abspath(a.keep))
    return 0 if r["pass"] else 1


def _inject(a, cfg):
    from ..sp.inject import generate
    _, sha = generate(a.dest, a.answer, seed=a.seed or cfg["pattern"]["seed"])
    print("합성 코퍼스: %s\n정답표: %s (봉인 해시 %s)" % (a.dest, a.answer, sha[:16]))


def _verify(a, cfg):
    from ..sp.verify import verify
    r = verify(a.out, a.answer)
    print(open(r["report"], encoding="utf-8").read())
    return 0 if r["pass"] else 1


def _detect(a, cfg):
    _need_fnd(a, cfg)
    from ..sp.detect import detect
    detect(a.out, a.rules, cfg, quiet=a.quiet)


def add_commands(sub, common):
    r = sub.add_parser("run", parents=[common], help="구조 패턴 추출 (소스 폴더를 주면 기본 단계부터 돌린다)")
    r.add_argument("root", nargs="?", help="소스 루트 폴더. 생략하면 OUT에 있는 기본 단계 결과를 쓴다")
    r.add_argument("-o", "--out", default="jexpat_out")
    r.add_argument("-j", "--jobs", type=int, default=1)
    r.set_defaults(func=_run)

    st = sub.add_parser("selftest", parents=[common], help="정답을 아는 합성 코드로 정확도 확인(SP-1/2/3/7)")
    st.add_argument("--keep", metavar="DIR", help="합성 코드·결과를 지우지 않고 이 폴더에 남긴다")
    st.add_argument("--seed", type=int)
    st.set_defaults(func=_selftest)

    ij = sub.add_parser("inject", parents=[common], help="합성 코퍼스와 정답표만 만든다")
    ij.add_argument("dest")
    ij.add_argument("--answer", required=True, help="정답표 경로(코퍼스 폴더 밖에 두십시오)")
    ij.add_argument("--seed", type=int)
    ij.set_defaults(func=_inject)

    vf = sub.add_parser("verify", parents=[common], help="결과를 정답표와 대조")
    vf.add_argument("out")
    vf.add_argument("--answer", required=True)
    vf.set_defaults(func=_verify)

    dt = sub.add_parser("detect", parents=[common], help="rules.json을 다른 소스에 적용해 패턴 판별")
    dt.add_argument("root", help="판별할 소스 루트 폴더")
    dt.add_argument("--rules", required=True, help="pattern run이 만든 rules.json")
    dt.add_argument("-o", "--out", default="jexpat_detect")
    dt.add_argument("-j", "--jobs", type=int, default=1)
    dt.set_defaults(func=_detect)
