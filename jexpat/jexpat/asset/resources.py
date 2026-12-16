"""프레임워크 정의 파일(리소스) 분석. 무엇을 읽을지는 프레임워크 프로필(resources:)이 정한다. 코어는 이름을 모른다.

파일마다: 항목(items.tags 요소, 이름 = items.key 속성) 수, 필드(fields.tags) 수, 구역별(sections) 필드 수,
         묶음(groups) 수, 표시 속성(flags) 값이 있는 필드 수, 루트 아래 요소 글(props), 텍스트 머리 항목(header).
자바와 잇기:
  same_name : 확장자를 뺀 파일 이름 = 최상위 클래스 이름(기본 단계 file_pairs)
  literal   : 자바 호출 인자 문자열 = 확장자를 뺀 파일 이름(그 문자열을 쓴 메서드)
  item_link: method  : 항목 이름 = 이어진 클래스의 메서드 이름
  item_link: literal : 항목 이름이 이어진 클래스 안에서 호출 인자 문자열로 쓰임(예: SQL 이름)
짝 점검: '이어지지 않은 항목'(메서드·문자열을 못 찾은 항목), method 방식은 '항목이 없는 메서드'(접근자 제외)도 센다."""
import fnmatch
import json
import os
import re
from collections import Counter, defaultdict

SCHEMA = {
    "asset_resource_files": [("kind", "VARCHAR"), ("title", "VARCHAR"), ("path", "VARCHAR"), ("items", "BIGINT"),
                             ("fields", "BIGINT"), ("props", "VARCHAR"), ("class_fqn", "VARCHAR"),
                             ("link_how", "VARCHAR"), ("units", "BIGINT"), ("unit_list", "VARCHAR"),
                             ("note", "VARCHAR")],
    "asset_resource_items": [("kind", "VARCHAR"), ("path", "VARCHAR"), ("item_key", "VARCHAR"), ("line", "BIGINT"),
                             ("fields", "BIGINT"), ("sections", "VARCHAR"), ("groups", "BIGINT"), ("flags", "VARCHAR"),
                             ("unit_key", "VARCHAR")],
    "asset_resource_summary": [("kind", "VARCHAR"), ("title", "VARCHAR"), ("profile", "VARCHAR"), ("files", "BIGINT"),
                               ("items", "BIGINT"), ("fields", "BIGINT"), ("linked_files", "BIGINT"),
                               ("items_no_method", "BIGINT"), ("methods_no_item", "BIGINT")],
    "asset_xml_kinds": [("kind", "VARCHAR"), ("files", "BIGINT"), ("partial_files", "BIGINT"),
                        ("common_paths", "VARCHAR"), ("example", "VARCHAR")],
}


def _local(tag):
    return tag.split("}", 1)[-1] if isinstance(tag, str) else None


def _walk(root, fcfg, exts):
    ex_dirs = set(fcfg.get("exclude_dirs") or [])
    globs = fcfg.get("exclude_globs") or []
    test_dirs = set(fcfg.get("test_dirs") or [])
    out = []
    for dp, dns, fns in os.walk(root):
        dns[:] = sorted(d for d in dns if d not in ex_dirs and not d.startswith("."))
        rel_dir = os.path.relpath(dp, root).replace(os.sep, "/")
        rel_dir = "" if rel_dir == "." else rel_dir
        parts = rel_dir.split("/") if rel_dir else []
        if any(p in test_dirs for p in parts) or "/src/test/" in "/" + rel_dir + "/":
            continue
        for fn in sorted(fns):
            if fn.lower().endswith(exts):
                rel = (rel_dir + "/" + fn) if rel_dir else fn
                if not any(fnmatch.fnmatch(rel, g) for g in globs):
                    out.append(rel)
    return out


def _base(rel):
    b = rel.rsplit("/", 1)[-1]
    return b.rsplit(".", 1)[0] if "." in b else b


def _fields_of(el, fdef):
    ftags = set(fdef.get("tags") or [])
    return [e for e in el.iter() if _local(e.tag) in ftags]


def _field_stats(el, fdef):
    fs = _fields_of(el, fdef)
    sec = {}
    for s in fdef.get("sections") or []:
        n = 0
        for e in el.iter():
            if _local(e.tag) == s:
                n += len(_fields_of(e, fdef))
        sec[s] = n
    gtags = set(fdef.get("groups") or [])
    groups = sum(1 for e in el.iter() if _local(e.tag) in gtags)
    flags = {}
    for fl in fdef.get("flags") or []:
        n = sum(1 for e in fs if (e.get(fl) or "").strip())
        if n:
            flags[fl] = n
    return len(fs), sec, groups, flags


def analyze(root, F, fcfg, profiles, fallback="cp949"):
    """반환 표 dict. profiles: 프로필 정의 목록."""
    from ..xml_facts import parse as xparse
    T = {k: [] for k in SCHEMA}
    T["asset_xml_kinds"] = list(F.get("xml_kinds") or [])
    defs = [(pr["name"], r) for pr in profiles for r in (pr.get("resources") or [])]
    if not defs:
        return T
    exts = tuple(sorted({e.lower() for _, r in defs for e in r.get("exts") or []}))
    files = _walk(root, fcfg, exts) if exts else []
    pair_of = defaultdict(list)
    for fqn, path in F.get("pairs_all", ()):
        pair_of[path].append(fqn)
    lit_units = defaultdict(set)
    for uk, val in F.get("str_vals", ()):
        lit_units[val].add(uk)
    mby = defaultdict(dict)
    for uk, m in F["methods"].items():
        if m["unit"] and not m["ctor"]:
            mby[m["type"]].setdefault(m["name"], uk)
    for prof, r in defs:
        kind, title = r.get("kind", "?"), r.get("title", "")
        rex = tuple(e.lower() for e in r.get("exts") or [])
        fdef = r.get("fields") or {}
        idef = r.get("items") or {}
        n_files = n_items = n_fields = n_linked = no_m = no_i = 0
        for rel in [f for f in files if f.lower().endswith(rex)]:
            props, items, note = {}, [], None
            nf = 0
            try:
                with open(os.path.join(root, rel), "rb") as fh:
                    data = fh.read()
            except OSError:
                continue
            if r.get("format", "xml") == "xml":
                el, info = xparse(data, fallback)
                if el is None:
                    note = "읽기 실패: %s" % (info.get("error") or "")
                else:
                    if info.get("errors"):
                        note = "부분 읽음(오류 %d)" % info["errors"]
                    for p in r.get("props") or []:
                        for c in el:
                            if _local(c.tag) == p and (c.text or "").strip():
                                props[p] = c.text.strip()[:200]
                                break
                    itags = set(idef.get("tags") or [])
                    if itags:
                        for e in el.iter():
                            if _local(e.tag) in itags:
                                f, sec, g, fl = _field_stats(e, fdef) if fdef else (0, {}, 0, {})
                                items.append([e.get(idef.get("key", "id")) or "", e.sourceline or 0, f, sec, g, fl])
                    nf = len(_fields_of(el, fdef)) if fdef else 0
            else:
                from ..scan import decode
                text, _ = decode(data, fallback)
                head = text[:4000]
                for k, rx in (r.get("header") or {}).items():
                    m = re.search(rx, head)
                    if m:
                        props[k] = m.group(1).strip()[:200]
            # 자바와 잇기
            cls, how, units = None, [], set()
            if "same_name" in (r.get("link") or []) and pair_of.get(rel):
                cls = pair_of[rel][0]
                how.append("같은 이름 클래스")
            if "literal" in (r.get("link") or []):
                us = lit_units.get(_base(rel), set())
                if us:
                    units |= us
                    how.append("자바 문자열")
            item_rows = []
            if r.get("item_link") == "literal" and cls:
                cu = {uk for uk, m in F["methods"].items()  # 안쪽·익명 클래스 메서드 포함
                      if m["type"] == cls or m["type"].startswith((cls + "$", cls + "."))}
                for it in items:
                    hit = sorted(lit_units.get(it[0], set()) & cu)
                    units |= set(hit)
                    if not hit:
                        no_m += 1
                    item_rows.append((kind, rel, it[0], it[1], it[2], json.dumps(it[3], ensure_ascii=False) if it[3] else "",
                                      it[4], json.dumps(it[5], ensure_ascii=False) if it[5] else "",
                                      "; ".join(hit) or None))
            elif r.get("item_link") == "method" and cls:
                names = mby.get(cls, {})
                keys = {it[0] for it in items}
                for it in items:
                    uk = names.get(it[0])
                    if uk:
                        units.add(uk)
                    else:
                        no_m += 1
                    item_rows.append((kind, rel, it[0], it[1], it[2], json.dumps(it[3], ensure_ascii=False) if it[3] else "",
                                      it[4], json.dumps(it[5], ensure_ascii=False) if it[5] else "", uk))
                no_i += sum(1 for nm in names if nm not in keys and not nm.startswith(("get", "set", "is", "<")))
            else:
                for it in items:
                    item_rows.append((kind, rel, it[0], it[1], it[2], json.dumps(it[3], ensure_ascii=False) if it[3] else "",
                                      it[4], json.dumps(it[5], ensure_ascii=False) if it[5] else "", None))
            if cls and not units and not r.get("item_link"):
                units = set(mby.get(cls, {}).values())
            T["asset_resource_items"] += item_rows
            us = sorted(units)
            T["asset_resource_files"].append((kind, title, rel, len(items), nf or sum(it[2] for it in items),
                                              json.dumps(props, ensure_ascii=False) if props else "", cls,
                                              ", ".join(how), len(us), "; ".join(us[:5]), note))
            n_files += 1
            n_items += len(items)
            n_fields += nf or sum(it[2] for it in items)
            n_linked += bool(cls or us)
        T["asset_resource_summary"].append((kind, title, prof, n_files, n_items, n_fields, n_linked,
                                            no_m if r.get("item_link") else None,
                                            no_i if r.get("item_link") == "method" else None))
    for k in ("asset_resource_files", "asset_resource_items"):
        T[k].sort(key=lambda x: tuple("" if v is None else str(v) for v in x))
    return T
