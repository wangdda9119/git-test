"""단계 등록부. 새 단계는 이 폴더에 모듈을 만들고 STAGES에 추가하면 CLI에 `jexpat <단계> <명령>`으로 붙는다.

각 단계 모듈이 갖출 것:
  NAME, TITLE, READY(구현 여부), ORDER(실행 순서)
  add_commands(subparsers, common): 하위 명령 등록. 각 명령은 set_defaults(func=...)로 실행 함수를 건다.
  run_all(root, out, cfg, args): `jexpat all`에서 이 단계를 돌리는 함수(READY일 때만 호출)
"""
from . import asset, behavior, cycle, fnd, link, pattern

STAGES = sorted([fnd, pattern, behavior, link, asset, cycle], key=lambda m: m.ORDER)
