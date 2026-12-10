"""3단계 연계 패턴(예정) — 아직 구현하지 않았다. 자리만 잡아 두어 CLI·all 실행 순서가 정해져 있다."""
NAME = "link"
TITLE = "3단계 연계 패턴(예정)"
READY = False
ORDER = 30


def add_commands(sub, common):
    r = sub.add_parser("run", parents=[common], help="(미구현)")
    r.set_defaults(func=lambda a, cfg: print("'%s' 단계는 아직 구현되지 않았습니다." % NAME) or 2)


def run_all(root, out, cfg, a):
    pass
