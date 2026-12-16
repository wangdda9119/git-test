"""run 명령: 수집 → 추출(캐시·병렬) → 해석 → 분석 → 산출(CSV·DuckDB·보고서)."""
import csv
import hashlib
import json
import os
import pickle
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

from . import analyze as A
from . import config as C
from . import java_facts, scan, xml_facts
from .resolve import EXT, Index

V = "VARCHAR"
I = "BIGINT"
D = "DOUBLE"
B = "BOOLEAN"

SCHEMA = {
    "files": [("path", V), ("kind", V), ("encoding", V), ("bytes", I), ("lines", I), ("sha256", V),
              ("parse_ok", B), ("error_nodes", I), ("missing_nodes", I), ("first_error_line", I),
              ("generated", B), ("types", I), ("xml_root", V), ("note", V)],
    "types": [("fqn", V), ("path", V), ("line", I), ("end_line", I), ("simple", V), ("kind", V), ("outer", V),
              ("package", V), ("area", V), ("origin", V), ("role", V), ("role_src", V), ("is_anon", B),
              ("is_local", B), ("is_abstract", B), ("is_dup", B), ("generated", B), ("superclass_raw", V),
              ("super_fqn", V), ("super_origin", V), ("interfaces", V), ("annotations", V), ("ann_values", V),
              ("fanin_areas", I), ("fanin_classes", I), ("wrapper_ratio", D), ("com_score", D),
              ("n_methods", I), ("n_fields", I)],
    "fields": [("type_fqn", V), ("path", V), ("name", V), ("type_raw", V), ("type_res", V), ("type_origin", V),
               ("is_static", B), ("is_final", B), ("const_value", V), ("line", I)],
    "methods": [("unit_key", V), ("type_fqn", V), ("path", V), ("name", V), ("params", V), ("ret", V),
                ("verb", V), ("line", I), ("end_line", I), ("stmts", I), ("is_long", B), ("lambdas", I),
                ("n_calls", I), ("is_ctor", B), ("is_abstract", B), ("is_pseudo", B), ("is_static", B),
                ("is_unit", B), ("annotations", V), ("ann_values", V)],
    "calls": [("unit_key", V), ("seq", I), ("line", I), ("kind", V), ("method", V), ("argc", I),
              ("recv_kind", V), ("recv_text", V), ("recv_type", V), ("recv_how", V), ("recv_origin", V),
              ("target_unit", V), ("in_lambda", B), ("as_stmt", B), ("str_args", V)],
    "xml_nodes": [("path", V), ("line", I), ("tag", V), ("attr", V), ("value", V), ("elem", I)],
    "xml_elements": [("path", V), ("elem", I), ("parent", I), ("depth", I), ("line", I), ("tag", V), ("ns", V),
                     ("elem_path", V), ("attrs", I), ("text_len", I), ("children", I)],
    "xml_kinds": [("kind", V), ("files", I), ("partial_files", I), ("common_paths", V), ("example", V)],
    "vocab_role": [("token", V), ("count", I), ("share", D)],
    "vocab_verb": [("kind", V), ("token", V), ("count", I), ("rank", I)],
    "key_containers": [("type", V), ("readers", V), ("writers", V), ("calls", I), ("literal_ratio", D),
                       ("distinct_keys", I), ("top_keys", V)],
    "link_rules": [("context", V), ("values", I), ("matched", I), ("target", V), ("ratio", D), ("status", V),
                   ("runner_up", V)],
    "value_links": [("unit_key", V), ("seq", I), ("line", I), ("context", V), ("value", V), ("via", V),
                    ("target", V), ("xml_path", V), ("xml_line", I), ("tag", V), ("attr", V)],
    "class_xml_links": [("type_fqn", V), ("type_kind", V), ("link_kind", V), ("match", V), ("xml_path", V),
                        ("line", I), ("tag", V), ("attr", V), ("value", V)],
    "file_pairs": [("type_fqn", V), ("path", V), ("ext", V), ("how", V)],
    "all_files": [("path", V), ("dir", V), ("ext", V)],
    "area_depths": [("depth", I), ("groups", I), ("modularity", D)],
    "area_groups": [("area", V), ("types", I), ("top_level", I)],
    "conv_rules": [("antecedent", V), ("consequent", V), ("count", I), ("support", D), ("confidence", D),
                   ("lift", D)],
    "dup_types": [("fqn", V), ("kept_path", V), ("dup_path", V)],
    "unresolved_top": [("recv_how", V), ("recv_text", V), ("calls", I)],
    "metrics": [("id", V), ("name", V), ("value", V), ("target", V), ("verdict", V)],
    "run_info": [("key", V), ("value", V)],
}
NO_HASH = {"metrics", "run_info"}


def _work(item):
    rel, kind, data, fallback = item
    try:
        if kind == "java":
            text, enc = scan.decode(data, fallback)
            f = java_facts.extract(rel, text.encode("utf-8"))
            f["encoding"] = enc
        else:
            f = xml_facts.extract(rel, data, fallback=fallback)
        f["fatal"] = None
    except Exception as e:  # 파일 하나의 실패가 전체를 멈추지 않게
        f = {"path": rel, "fatal": "%s: %s" % (type(e).__name__, str(e)[:200]), "types": [], "imports": [],
             "package": "", "errors": 1, "missing": 0, "first_error_line": None, "generated": False,
             "lines": 0, "ok": False, "nodes": [], "elements": [], "root": None, "encoding": "?"}
    f["kind"] = kind
    return f


def extract_all(root, files, out, cfg, jobs, log):
    cache_path = os.path.join(out, "cache", "facts.pkl")
    cache = {}
    key = C.TOOL_VERSION + "|" + C.SCHEMA_VERSION
    if os.path.exists(cache_path):
        try:
            with open(cache_path, "rb") as fh:
                d = pickle.load(fh)
            if d.get("key") == key:
                cache = d["files"]
        except Exception:
            cache = {}
    results, todo, meta = {}, [], {}
    for rel, kind in files:
        with open(os.path.join(root, rel), "rb") as fh:
            data = fh.read()
        h = hashlib.sha256(data).hexdigest()
        meta[rel] = (h, len(data))
        c = cache.get(rel)
        if c and c[0] == h:
            results[rel] = c[1]
        else:
            todo.append((rel, kind, data, cfg["fallback_encoding"]))
    log("  추출: 전체 %d, 캐시 재사용 %d, 새로 파싱 %d" % (len(files), len(results), len(todo)))
    t0 = time.time()
    if jobs > 1 and len(todo) > 50:
        with ProcessPoolExecutor(max_workers=jobs) as ex:
            for i, f in enumerate(ex.map(_work, todo, chunksize=32)):
                results[f["path"]] = f
                if (i + 1) % 2000 == 0:
                    log("    %d/%d" % (i + 1, len(todo)))
    else:
        for i, it in enumerate(todo):
            f = _work(it)
            results[f["path"]] = f
            if (i + 1) % 2000 == 0:
                log("    %d/%d" % (i + 1, len(todo)))
    parse_sec = time.time() - t0
    for rel, (h, n) in meta.items():
        results[rel]["sha256"], results[rel]["bytes"] = h, n
    os.makedirs(os.path.dirname(cache_path), exist_ok=True)
    with open(cache_path, "wb") as fh:
        pickle.dump({"key": key, "files": {r: (meta[r][0], results[r]) for r in results}}, fh,
                    protocol=pickle.HIGHEST_PROTOCOL)
    return results, parse_sec, len(todo)


def _j(x):
    return json.dumps(x, ensure_ascii=False, separators=(",", ":")) if x else ""


def analyze_all(jfacts, xfacts, allfiles, cfg, copy_facts=False):
    """사실(dict) → 분석 결과. sensitivity에서 반복 호출할 때는 copy_facts=True."""
    if copy_facts:
        import copy
        jfacts = copy.deepcopy(jfacts)
    idx = Index(jfacts, cfg)
    idx.resolve_calls()
    A.const_args(idx)
    keys = A.key_containers(idx, cfg)
    pairs = A.file_pairs(idx, allfiles)
    link_rules, vlinks = A.value_links(idx, xfacts, allfiles, cfg, pairs)
    cxlinks = A.class_xml_links(idx, xfacts)
    area = A.business_area(idx, cfg, vlinks, keys)
    com = A.origin_and_com(idx, cfg)
    role_vocab, n_named = A.roles(idx, cfg)
    rules = A.convention_rules(idx, cfg)
    verb_vocab, suffix_vocab = A.verbs(idx, cfg)
    return {"idx": idx, "area": area, "com": com, "role_vocab": role_vocab, "n_named": n_named, "rules": rules,
            "verb_vocab": verb_vocab, "suffix_vocab": suffix_vocab, "keys": keys, "link_rules": link_rules,
            "vlinks": vlinks, "cxlinks": cxlinks, "pairs": pairs}


def build_tables(res, jfacts, xfacts, cfg):
    idx = res["idx"]
    T = {k: [] for k in SCHEMA}
    for f in jfacts:
        ok = not f.get("fatal") and f["errors"] == 0 and f["missing"] == 0
        T["files"].append((f["path"], "java", f.get("encoding"), f.get("bytes"), f.get("lines"), f.get("sha256"),
                           ok, f["errors"], f["missing"], f.get("first_error_line"), f.get("generated", False),
                           len(f["types"]), None, f.get("fatal")))
    kinds = {}
    for x in xfacts:
        note = x.get("fatal") or "; ".join(v for v in (
            ("부분 읽음: 오류 %d건, 첫 오류 %s줄 %s" % (x.get("parse_errors", 0), x.get("first_error_line"),
                                                   x.get("error") or "")).strip() if x.get("partial") else None,
            x.get("enc_note"), None if x.get("ok") else x.get("error")) if v) or None
        T["files"].append((x["path"], "xml", x.get("encoding"), x.get("bytes"), None, x.get("sha256"),
                           bool(x.get("ok")) and not x.get("fatal") and not x.get("partial"), x.get("parse_errors", 0),
                           0, x.get("first_error_line"), False, 0, x.get("root"), note))
        for nd in x.get("nodes") or []:
            T["xml_nodes"].append((x["path"],) + tuple(nd[:4]) + ((nd[4] if len(nd) > 4 else None),))
        for e in x.get("elements") or []:
            T["xml_elements"].append((x["path"],) + tuple(e))
        if x.get("kind_sig"):
            k = kinds.setdefault(x["kind_sig"], {"files": [], "partial": 0, "paths": Counter()})
            k["files"].append(x["path"])
            k["partial"] += 1 if x.get("partial") else 0
            k["paths"].update(x.get("sig_paths") or [])
    for kd, k in kinds.items():
        n = len(k["files"])
        common = [p for p, c in sorted(k["paths"].items(), key=lambda pc: (-pc[1], pc[0])) if c * 2 >= n][:30]
        T["xml_kinds"].append((kd, n, k["partial"], " ; ".join(common), sorted(k["files"])[0]))
    T["xml_kinds"].sort(key=lambda r: (-r[1], r[0]))
    unres = Counter()
    # 수신자를 못 푼 호출이라도, 분석 소스 어디에도 같은 이름 메서드가 없으면 내부 호출일 수 없다 → 외부(EXT).
    inner_names = {m["name"] for t in idx.all_types for m in t["methods"]}
    for t in idx.all_types:
        so = A.origin_of(idx, t["super_fqn"], t.get("super_how")) if t["super_fqn"] else None
        T["types"].append((t["fqn"], t["path"], t["line"], t["end"], t["simple"], t["kind"], t["outer_fqn"],
                           t["pkg"], t["area"], t["origin"], t["role"], t["role_src"], t["anon"], t["local_class"],
                           t["abstract"], t["dup"], t.get("generated", False), t["superclass"], t["super_fqn"], so,
                           ";".join(t["iface_fqns"]), ";".join(t["annotations"]), _j(t["ann_values"]),
                           t.get("fanin_areas"), t.get("fanin_classes"), t.get("wrapper_ratio"), t.get("com_score"),
                           len(t["methods"]), len(t["fields"])))
        for fd in t["fields"]:
            T["fields"].append((t["fqn"], t["path"], fd["name"], fd["type"], fd.get("type_fqn"),
                                A.origin_of(idx, fd.get("type_fqn"), fd.get("type_how")), fd["static"],
                                fd["final"], fd.get("const"), fd["line"]))
        for m in t["methods"]:
            is_unit = not m["abstract"] and not m["pseudo"]
            T["methods"].append((m["unit_key"], t["fqn"], t["path"], m["name"],
                                 ",".join(p[0] for p in m["params"]), m["ret"], m.get("verb"), m["line"], m["end"],
                                 m["stmts"], m["stmts"] > cfg["long_method_stmts"], m["lambdas"], len(m["calls"]),
                                 m["ctor"], m["abstract"], m["pseudo"], m.get("static", False), is_unit,
                                 ";".join(m["annotations"]), _j(m["ann_values"])))
            for ev in m["calls"]:
                rt = ev["recv_type"]
                if rt and rt != EXT:
                    ro = A.origin_of(idx, rt, ev.get("recv_how"))
                else:
                    ro = "UNK" if ev["name"] in inner_names else "EXT"
                rtext = idx.recv_text(ev)
                rtype = rt if rt and rt != EXT else "%s:%s.%s" % (EXT, rtext, ev["name"])
                if not rt or rt == EXT:
                    unres[(ev["recv_how"], rtext)] += 1
                sargs = [[i, v[0], v[1]] for i, v in enumerate(ev.get("svals") or []) if v is not None]
                T["calls"].append((m["unit_key"], ev["seq"], ev["line"], ev["kind"], ev["name"], ev["argc"],
                                   ev["recv"][0], rtext, rtype, ev["recv_how"], ro, ev.get("target"),
                                   ev["in_lambda"], ev["as_stmt"], _j(sargs)))
    T["unresolved_top"] = [(h, tx, c) for (h, tx), c in unres.most_common(200)]
    T["vocab_role"] = list(res["role_vocab"])
    T["vocab_verb"] = [("verb",) + r for r in res["verb_vocab"]] + [("suffix",) + r for r in res["suffix_vocab"]]
    T["key_containers"] = list(res["keys"])
    T["link_rules"] = [(r["context"], r["values"], r["matched"], r["target"], r["ratio"], r["status"], r["second"])
                       for r in res["link_rules"]]
    T["value_links"] = list(res["vlinks"])
    T["class_xml_links"] = list(res["cxlinks"])
    T["file_pairs"] = list(res["pairs"])
    T["conv_rules"] = list(res["rules"])
    T["area_depths"] = [tuple(r) for r in res["area"]["table"]]
    ag = Counter()
    agt = Counter()
    for t in idx.all_types:
        ag[t["area"]] += 1
        if not t["outer_fqn"]:
            agt[t["area"]] += 1
    T["area_groups"] = sorted((a, n, agt[a]) for a, n in ag.items())
    T["dup_types"] = sorted(idx.dups)
    for k in ("files", "types", "fields", "methods", "xml_nodes", "xml_elements", "class_xml_links", "dup_types"):
        T[k].sort(key=lambda r: tuple("" if v is None else str(v) for v in r))
    T["calls"].sort(key=lambda r: (r[0], r[1]))
    return T


def write_outputs(T, out):
    from .tables import write_tables
    return write_tables(T, SCHEMA, out, "fnd.duckdb", NO_HASH)


def metrics(T, res, cfg, extra):
    files = [r for r in T["files"] if r[1] == "java"]
    ok = sum(1 for r in files if r[6])
    calls = T["calls"]
    ext = sum(1 for r in calls if r[8].startswith(EXT))
    unk = sum(1 for r in calls if r[10] == "UNK")
    ext_o = sum(1 for r in calls if r[10] == "EXT")
    n_calls = len(calls) or 1
    pr = ok / len(files) if files else 0.0
    er = ext / n_calls
    M = [
        ("FND-1", "Java 파싱 성공률(오류 노드 0 파일)", "%.4f (%d/%d)" % (pr, ok, len(files)), ">= 0.99",
         "PASS" if pr >= 0.99 else "FAIL"),
        ("FND-2", "소속 판정 정확도", "label-sample → score", ">= 0.90", "PENDING"),
        ("FND-3", "역할 라벨 정확도", "label-sample → score", ">= 0.85", "PENDING"),
        ("FND-4", "연결 오탐률", "label-sample → score", "<= 0.10", "PENDING"),
        ("FND-5", "EXT? 비율(수신자 미해석 호출)", "%.4f (%d/%d)" % (er, ext, len(calls)), "<= 0.20 (잠정)",
         "PASS" if er <= 0.20 else "FAIL"),
        ("FND-5b", "참고: 소속 판정 불가(UNK) 비율 — 수신자 미해석 중 같은 이름 내부 메서드가 있는 호출, 타입명만 알고 패키지 모름 포함",
         "%.4f (%d)" % (unk / n_calls, unk), "-", "INFO"),
        ("FND-5c", "참고: 외부(EXT) 비율 — 수신자 미해석이지만 같은 이름 내부 메서드가 없는 호출(FW·자바기본 구분 불가)",
         "%.4f (%d)" % (ext_o / n_calls, ext_o), "-", "INFO"),
        ("FND-6", "민감도", "sensitivity 명령", "보고 전용", "INFO"),
        ("FND-7", "처리량(새로 파싱한 파일/초)", ("%.1f files/s (파싱 %d개 %.1fs, 전체 %.1fs)" % (
            extra["parsed"] / extra["parse_sec"] if extra["parse_sec"] > 0 else 0, extra["parsed"],
            extra["parse_sec"], extra["total_sec"])) if extra["parsed"] else
         "캐시 전부 재사용 (전체 %.1fs)" % extra["total_sec"], "보고", "INFO"),
        ("FND-8", "결정성", "table_hashes 비교(같은 입력 2회 실행)", "해시 동일", "CHECK"),
    ]
    return M


def run(root, out, cfg, jobs=1, quiet=False):
    def log(s):
        if not quiet:
            print(s, file=sys.stderr, flush=True)

    t_all = time.time()
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise SystemExit("루트 폴더가 없습니다: %s" % root)
    os.makedirs(out, exist_ok=True)
    log("[1/5] 파일 수집: %s" % root)
    java, xml, allfiles, wstats = scan.walk(root, cfg)
    log("  Java %d, XML %d, 전체 %d, 테스트 제외 %d" % (len(java), len(xml), len(allfiles),
                                                 wstats["test_files_excluded"]))
    from . import profile as PF
    import copy
    cfg = copy.deepcopy(cfg)  # 프로필이 바꾸는 값이 다른 실행(벤치 등)에 남지 않게
    chosen = PF.detect(root, java, allfiles, cfg)
    if chosen:
        PF.apply_fnd(cfg, chosen)
        if any((pr.get("fnd") or {}).get("exclude_globs") for pr, _s, _e in chosen):
            java, xml, allfiles = PF.refilter(java, xml, allfiles, cfg)
        if any((pr.get("fnd") or {}).get("xml_exts") for pr, _s, _e in chosen):
            have = set(xml)
            exts = tuple(e.lower() for e in cfg["xml_exts"])
            jset = set(java)
            xml = sorted(have | {r for r in allfiles if r.lower().endswith(exts) and r not in jset
                                 and not any(p in cfg["test_dirs"] for p in r.split("/")[:-1])
                                 and "/src/test/" not in "/" + r})
        log("  프레임워크 프로필: " + "; ".join("%s(점수 %d: %s)" % (pr["name"], s, ", ".join(ev))
                                          for pr, s, ev in chosen))
    if not java:
        raise SystemExit("Java 파일이 없습니다. 루트 경로를 확인하십시오.")
    log("[2/5] 사실 추출(1회 파싱, 해시 캐시)")
    results, parse_sec, parsed = extract_all(root, [(p, "java") for p in java] + [(p, "xml") for p in xml],
                                             out, cfg, jobs, log)
    jfacts = [results[p] for p in java]
    xfacts = [results[p] for p in xml]
    log("[3/5] 해석·분석")
    res = analyze_all(jfacts, xfacts, allfiles, cfg)
    log("[4/5] 표 작성")
    T = build_tables(res, jfacts, xfacts, cfg)
    T["all_files"] = sorted((r, r.rsplit("/", 1)[0] if "/" in r else "",
                             ("." + r.rsplit("/", 1)[-1].rsplit(".", 1)[-1].lower()) if "." in r.rsplit("/", 1)[-1] else "")
                            for r in allfiles)
    total = time.time() - t_all
    M = metrics(T, res, cfg, {"parse_sec": parse_sec, "parsed": parsed, "total_sec": total})
    T["metrics"] = M
    info = [("tool_version", C.TOOL_VERSION), ("schema_version", C.SCHEMA_VERSION), ("root", root),
            ("python", sys.version.split()[0]), ("area_depth", str(res["area"]["depth"])),
            ("area_how", res["area"]["how"]), ("area_prefix", res["area"]["prefix"]),
            ("area_stability", str(res["area"].get("stability"))), ("area_groups", str(res["area"]["groups"])),
            ("test_files_excluded", str(wstats["test_files_excluded"])),
            ("profiles", PF.summary(chosen)),
            ("config", json.dumps(cfg, ensure_ascii=False, sort_keys=True))]
    T["run_info"] = info
    log("[5/5] 저장: %s" % out)
    hashes = write_outputs(T, out)
    from .report import write_report
    rp = write_report(out, T, res, cfg, M, hashes, wstats, root)
    with open(os.path.join(out, "table_hashes.json"), "w", encoding="utf-8") as fh:
        json.dump(hashes, fh, indent=1, sort_keys=True)
    log("완료: %.1fs  보고서: %s" % (time.time() - t_all, rp))
    return T, res, M
