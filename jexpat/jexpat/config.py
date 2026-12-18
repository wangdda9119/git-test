"""설정: 단계별 구역(fnd, pattern …) + config.yaml + --set 덮어쓰기.

- config.yaml은 단계 이름을 구역으로 쓴다(fnd:, pattern:). 구역 없이 적은 키는 fnd로 본다(0.1 호환).
- --set은 'pattern.min_members=3' 형식. 점이 없으면 fnd 키로 본다.
"""
import copy

import yaml

TOOL_VERSION = "0.8.0"
SCHEMA_VERSION = "fnd-1.2"

FND = {
    # 수집(자바 빌드 표준 관례: src/test, *Test.java)
    "exclude_dirs": ["target", "build", "out", "bin", "classes", "node_modules", ".git", ".svn", ".idea",
                     ".gradle", ".settings"],
    "test_dirs": ["test", "tests"],
    "test_file_globs": ["*Test.java", "*Tests.java", "*IT.java", "*TestCase.java"],
    "exclude_globs": [],
    "xml_exts": [".xml"],
    "profiles": ["auto"],            # 프레임워크 프로필: auto(표지 점수로 고름) / none / 이름 목록
    "profile_dirs": [],              # 도구 밖 프로필 폴더(팀이 추가한 *.yaml)
    "xml_sniff": True,               # 확장자가 달라도 내용이 <?xml 로 시작하면 XML로 읽는다
    "xml_sniff_max_bytes": 20000000,
    "fallback_encoding": "cp949",
    # 소속
    "jdk_prefixes": ["java.", "javax.", "jdk.", "sun.", "com.sun.", "org.w3c.dom.", "org.xml.sax.",
                     "org.ietf.", "org.omg."],
    "com_top": 0.05,
    "com_min_fanin": 2,
    "wrapper_max_stmts": 3,
    # 값 연결
    "min_match": 0.8,
    "min_values": 20,
    "max_contexts": 50,
    "min_value_len": 3,
    "near_miss_match": 0.5,
    "near_miss_min_values": 5,
    # 역할
    "role_min_share": 0.01,
    "role_min_count": 2,
    "rule_min_support": 0.02,
    "rule_min_count": 5,
    "rule_min_conf": 0.8,
    # 동사
    "verb_top": 30,
    "suffix_top": 20,
    # 키 상자: 첫 인자가 문자열 값인 호출 비율, 최소 호출 수, 읽기/쓰기 구분(반환값 사용 여부)
    "key_literal_ratio": 0.9,
    "key_min_calls": 20,
    # 업무영역: 공유 근거 기반 모듈성
    "area_prefix_share": 0.95,
    "area_group_max": 30,
    "area_bootstrap": 30,
    "area_stable": 0.8,
    "area_min_distinct": 5,
    # 기타
    "long_method_stmts": 200,
    "seed": 20261205,
    "sample_top": 50,
    "sample_random": 50,
    "link_sample": 50,
}

PATTERN = {
    "trivial_min_stmts": 3,
    "min_members": 5,
    "min_areas": 2,
    "num_perm": 128,
    "lsh_threshold": 0.5,
    "apted_max": 0.2,
    "max_lines": 2000,
    "max_pairs": 200000,
    "required_ratio": 0.9,
    "s_min": 0.5,
    "h_max": 2,
    "generated_size": 30,
    "generated_identical": 0.95,
    "rule_min_cover": 0.5,
    "fp_sample": 1000,
    "id_inherit_min": 0.5,
    "catalog_top": 200,
    "examples": 3,
    "seed": 20261205,
    "folder_role_min_parents": 3,   # 업무 폴더: 이 수 이상의 서로 다른 부모 폴더 아래 되풀이되는 폴더 이름 = 역할 폴더
    "folder_similar": 0.7,          # 업무 폴더 묶기: 하위 폴더·정의 파일 배치 겹침 비율(Jaccard) 이 값 이상이면 같은 틀
    "folder_min_members": 2,        # 폴더 틀이 되는 최소 업무 폴더 수
    "thin_max_lines": 5,            # 틀 줄 수가 이 값 이하인 메서드 패턴 = 얇은 틀(단순 위임·감싸기). 보고서에서 따로 접어 보임
}

BEHAVIOR = {
    "min_events": 3,
    "cc_min_share": 0.2,
    "cc_min_third": 0.15,
    "cc_stmt_min": 0.9,
    "cc_local_max": 0.1,
    "num_perm": 128,
    "lsh_threshold": 0.5,
    "apted_max": 0.2,
    "max_lines": 2000,
    "max_pairs": 200000,
    "required_ratio": 0.8,
    "min_members": 5,
    "rule_min_cover": 0.5,
    "merge_share": 0.8,
    "split_min_share": 0.2,
    "branch_min_share": 0.2,
    "block_min_len": 5,
    "block_max_len": 12,
    "block_min_share": 0.2,
    "block_repeat_min": 0.3,
    "max_blocks": 20,
    "copy_min_len": 50,
    "id_inherit_min": 0.5,
    "examples": 3,
    "seed": 20261205,
}

LINK = {
    "label_by": "common",
    "resource_diversity": 0.5,
    "min_sites": 3,
    "share_min_areas": 2,
    "screen_min_len": 4,
    "screen_max_entries": 3,
    "screen_max_bytes": 2000000,
    "max_depth": 8,
    "max_methods": 500,
    "min_members": 5,
    "examples": 3,
    "seed": 20261210,
}

ASSET = {
    # 약어 사전: 같은 조각이 든 식별자 중 이 수·비율 이상에서 같은 한글이 나와야 낱말로 본다
    "term_min_support": 3,
    "term_min_share": 0.6,
    "term_min_lift": 2.0,  # 전체 구절 대비 몇 배 이상 자주 나와야 하는지(조사·흔한 말 빼기)
    # 복잡도 등급(순환 복잡도): 이하 '하', 초과~cc_high '중', 초과 '상'
    "cc_mid": 10,
    "cc_high": 25,
    # 닿지 않는 코드에서 빼는 단순 접근자(get/set/is/has + 문장 수 이하)
    "accessor_max_stmts": 1,
    "properties_exts": [".properties"],
    "max_sql_text": 4000,
    "table_strip_schema": True,      # 테이블 이름 앞 소유자(스키마) 이름을 떼고 합쳐 센다(SCH.TB와 TB를 같은 테이블로)
}

CYCLE = {
    "similar": 0.7,      # 사이클 표지 집합이 대표와 이만큼(Jaccard) 겹치면 같은 사이클 틀
    "min_members": 2,    # 사이클 틀·폴더 틀이 되려면 이만큼 이상
    "res_dir_min_folders": 3,  # 자원 폴더 이름을 이만큼 이상의 업무 폴더가 함께 쓰면 그 이름을 자원 종류로 씀
}

DEFAULTS = {"fnd": FND, "pattern": PATTERN, "behavior": BEHAVIOR, "link": LINK, "asset": ASSET, "cycle": CYCLE}


def _coerce(old, s):
    if isinstance(old, bool):
        return s.lower() in ("1", "true", "yes", "y")
    if isinstance(old, int):
        return int(s)
    if isinstance(old, float):
        return float(s)
    if isinstance(old, list):
        return [x.strip() for x in s.split(",") if x.strip()]
    return s


def load(path=None, overrides=None):
    cfg = copy.deepcopy(DEFAULTS)
    if path:
        with open(path, encoding="utf-8") as fh:
            user = yaml.safe_load(fh) or {}
        for k, v in user.items():
            if k in cfg and isinstance(v, dict):
                for kk, vv in v.items():
                    if kk not in cfg[k]:
                        raise SystemExit("config: '%s' 구역에 알 수 없는 키 '%s'" % (k, kk))
                    cfg[k][kk] = vv
            elif k in cfg["fnd"]:
                cfg["fnd"][k] = v
            else:
                raise SystemExit("config: 알 수 없는 키 '%s'" % k)
    for kv in overrides or []:
        if "=" not in kv:
            raise SystemExit("--set 형식은 구역.키=값 입니다: %s" % kv)
        k, v = kv.split("=", 1)
        k = k.strip()
        sec, key = k.split(".", 1) if "." in k else ("fnd", k)
        if sec not in cfg or key not in cfg[sec]:
            raise SystemExit("--set: 알 수 없는 키 '%s'" % k)
        cfg[sec][key] = _coerce(cfg[sec][key], v.strip())
    return cfg


def dump_default(path):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("# jexpat 설정. 단계별 구역(fnd, pattern). 값은 단계 계획 기본값이다.\n")
        yaml.safe_dump(DEFAULTS, fh, allow_unicode=True, sort_keys=False)
