"""프레임워크 프로필: 코어(범용 분석)는 그대로 두고, 프레임워크마다 다른 '알려진 규약'만 설정 파일로 더한다.

- 프로필 파일: jexpat/profiles/*.yaml(도구에 포함) + 설정 fnd.profile_dirs 폴더의 *.yaml(팀이 추가).
- 판별(detect): 표지 점수. 확장자 표지마다 1점, import 접두어 표지마다 1점. min_score(기본 2) 이상이면 적용.
  설정 fnd.profiles: ["auto"](기본, 점수로 고름) / ["none"](안 씀) / ["이름", ...](강제).
- 적용: fnd 구역(제외 경로 추가 등), 리소스 정의(resources: 추가 분석에서 읽을 정의 파일), 클래스 역할 접두어(class_roles).
- 프로필에는 프레임워크의 공개된 규약(확장자·패키지·폴더 관례)만 적는다. 특정 프로젝트 데이터에 맞춘 값은 넣지 않는다.
템플릿: jexpat/profiles/TEMPLATE.yaml.txt"""
import fnmatch
import glob
import json
import os

import yaml

HERE = os.path.join(os.path.dirname(__file__), "profiles")
LIST_KEYS = {"exclude_globs", "xml_exts", "exclude_dirs"}


def available(extra_dirs=()):
    out = {}
    for d in [HERE] + list(extra_dirs or ()):
        for p in sorted(glob.glob(os.path.join(d, "*.yaml"))):
            try:
                with open(p, encoding="utf-8") as fh:
                    pr = yaml.safe_load(fh) or {}
            except Exception as e:
                raise SystemExit("프로필을 읽을 수 없습니다: %s (%s)" % (p, e))
            if pr.get("name"):
                pr["_file"] = p
                out[pr["name"]] = pr
    return out


def _import_hits(root, java, prefixes, limit=400, head=8192):
    hits = {p: 0 for p in prefixes}
    for rel in java[:limit]:
        try:
            with open(os.path.join(root, rel), "rb") as fh:
                b = fh.read(head).decode("utf-8", "ignore")
        except OSError:
            continue
        for p in prefixes:
            if ("import " + p) in b or ("import static " + p) in b:
                hits[p] += 1
    return hits


def detect(root, java, allfiles, cfg):
    """반환 [(프로필, 점수, 근거 목록)] — 적용할 것만, 점수 높은 순."""
    want = [w.strip() for w in (cfg.get("profiles") or ["auto"]) if w.strip()]
    if want == ["none"]:
        return []
    av = available(cfg.get("profile_dirs") or [])
    forced = [w for w in want if w != "auto"]
    for w in forced:
        if w not in av:
            raise SystemExit("알 수 없는 프로필: %s (있는 것: %s)" % (w, ", ".join(sorted(av)) or "없음"))
    exts = {}
    for rel in allfiles:
        b = rel.rsplit("/", 1)[-1]
        if "." in b:
            e = "." + b.rsplit(".", 1)[-1].lower()
            exts[e] = exts.get(e, 0) + 1
    out = []
    for name, pr in sorted(av.items()):
        d = pr.get("detect") or {}
        score, ev = 0, []
        for e in d.get("file_exts") or []:
            n = exts.get(e.lower(), 0)
            if n:
                score += 1
                ev.append("확장자 %s %d개" % (e, n))
        pre = d.get("imports") or []
        if pre:
            for p, n in _import_hits(root, java, pre).items():
                if n:
                    score += 1
                    ev.append("import %s… %d개 파일" % (p, n))
        if name in forced or ("auto" in want and score >= d.get("min_score", 2)):
            out.append((pr, score, ev if ev else ["설정으로 지정"]))
    out.sort(key=lambda x: (-x[1], x[0]["name"]))
    return out


def apply_fnd(cfg, chosen):
    """프로필의 fnd 구역을 설정에 더한다(목록은 뒤에 붙이고, 값은 덮어씀). 반환 바뀐 키 목록."""
    changed = []
    for pr, _s, _e in chosen:
        for k, v in (pr.get("fnd") or {}).items():
            if k not in cfg:
                raise SystemExit("프로필 %s: fnd 구역에 알 수 없는 키 %s" % (pr["name"], k))
            if k in LIST_KEYS and isinstance(v, list):
                cfg[k] = list(cfg[k]) + [x for x in v if x not in cfg[k]]
            else:
                cfg[k] = v
            changed.append(k)
    return changed


def refilter(java, xml, allfiles, cfg):
    ex = cfg.get("exclude_globs") or []
    if not ex:
        return java, xml, allfiles
    keep = lambda r: not any(fnmatch.fnmatch(r, g) for g in ex)
    return [r for r in java if keep(r)], [r for r in xml if keep(r)], [r for r in allfiles if keep(r)]


def summary(chosen):
    return json.dumps([{"name": pr["name"], "title": pr.get("title", pr["name"]), "score": s, "evidence": ev}
                       for pr, s, ev in chosen], ensure_ascii=False)


def selected(out, cfg=None):
    """기본 단계 결과(run_info.profiles)에 적힌 프로필 정의들."""
    import duckdb
    p = os.path.join(out, "fnd.duckdb")
    if not os.path.exists(p):
        return []
    con = duckdb.connect(p, read_only=True)
    try:
        r = dict(con.execute("select key, value from run_info").fetchall()).get("profiles")
    finally:
        con.close()
    names = [x["name"] for x in json.loads(r)] if r else []
    av = available(((cfg or {}).get("fnd") or {}).get("profile_dirs") or [])
    return [av[n] for n in names if n in av]


def class_role(simple, profiles):
    """프로필의 클래스 역할 접두어(class_roles)로 본 역할 이름. 없으면 None."""
    for pr in profiles:
        for pre, label in sorted((pr.get("class_roles") or {}).items(), key=lambda x: -len(x[0])):
            if simple.startswith(pre) and len(simple) > len(pre):
                return label
    return None
