"""FND(기본) 단계: 파싱·해석·소속·역할·연결 사실 표."""
import os
import shutil

NAME = "fnd"
TITLE = "기본: 소스 사실 표(파일·클래스·메서드·호출·XML), 소속·업무영역·역할·값 연결"
READY = True
ORDER = 0


def _run(a, cfg):
    if getattr(a, "no_cache", False):
        shutil.rmtree(os.path.join(a.out, "cache"), ignore_errors=True)
    from ..pipeline import run
    _, _, M = run(a.root, a.out, cfg["fnd"], jobs=max(1, a.jobs), quiet=a.quiet)
    for m in M:
        print("%-6s %-40s %-36s %s" % (m[0], m[1], m[2], m[4]))
    print("산출 폴더: %s" % os.path.abspath(a.out))
    from ..report_html import safe_build
    safe_build(a.out)


def run_all(root, out, cfg, a):
    from ..pipeline import run
    run(root, out, cfg["fnd"], jobs=max(1, a.jobs), quiet=a.quiet)


def add_commands(sub, common):
    r = sub.add_parser("run", parents=[common], help="소스 폴더를 분석해 기본 표를 만든다")
    r.add_argument("root", help="분석할 소스 루트 폴더")
    r.add_argument("-o", "--out", default="jexpat_out", help="산출 폴더 (기본: ./jexpat_out)")
    r.add_argument("-j", "--jobs", type=int, default=1, help="병렬 프로세스 수")
    r.add_argument("--no-cache", action="store_true", help="파싱 캐시를 지우고 전부 다시 파싱")
    r.set_defaults(func=_run)

    s = sub.add_parser("label-sample", parents=[common], help="사람 채점용 표본 만들기(도구 정확도 확인용)")
    s.add_argument("out", nargs="?", default="jexpat_out")
    s.set_defaults(func=lambda a, cfg: __import__("jexpat.judge", fromlist=["x"]).label_sample(a.out))

    sc = sub.add_parser("score", parents=[common], help="채운 표본으로 정확도 계산(FND-2/3/4)")
    sc.add_argument("out", nargs="?", default="jexpat_out")
    sc.add_argument("--labels")
    sc.add_argument("--labels2")
    sc.add_argument("--links")
    sc.set_defaults(func=lambda a, cfg: __import__("jexpat.judge", fromlist=["x"]).score(a.out, a.labels, a.labels2, a.links))

    se = sub.add_parser("sensitivity", parents=[common], help="기준값을 바꿔 결과가 얼마나 흔들리는지(FND-6)")
    se.add_argument("out", nargs="?", default="jexpat_out")
    se.set_defaults(func=lambda a, cfg: __import__("jexpat.judge", fromlist=["x"]).sensitivity(a.out))
