"""파일 수집과 인코딩 판별."""
import codecs
import fnmatch
import os


def walk(root, cfg):
    """반환: (java 목록, xml 목록, 전체 파일 상대경로 목록, 제외 통계).
    목록은 상대경로(posix) 정렬. 테스트 소스는 제외하고 개수만 센다."""
    ex_dirs = set(cfg["exclude_dirs"])
    test_dirs = set(cfg["test_dirs"])
    test_globs = cfg["test_file_globs"]
    extra_ex = cfg.get("exclude_globs") or []
    java, xml, allfiles = [], [], []
    stats = {"test_files_excluded": 0, "excluded_by_glob": 0}
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = os.path.relpath(dirpath, root).replace(os.sep, "/")
        rel_dir = "" if rel_dir == "." else rel_dir
        dirnames[:] = sorted(d for d in dirnames if d not in ex_dirs and not d.startswith("."))
        parts = rel_dir.split("/") if rel_dir else []
        in_test = any(p in test_dirs for p in parts) or "/src/test/" in "/" + rel_dir + "/"
        for fn in sorted(filenames):
            rel = (rel_dir + "/" + fn) if rel_dir else fn
            if any(fnmatch.fnmatch(rel, g) for g in extra_ex):
                stats["excluded_by_glob"] += 1
                continue
            allfiles.append(rel)
            low = fn.lower()
            if low.endswith(".java"):
                if in_test or any(fnmatch.fnmatch(fn, g) for g in test_globs):
                    stats["test_files_excluded"] += 1
                    continue
                java.append(rel)
            elif low.endswith(tuple(e.lower() for e in cfg["xml_exts"])) or (
                    cfg.get("xml_sniff") and _looks_xml(os.path.join(dirpath, fn), cfg)):
                if in_test:
                    stats["test_files_excluded"] += 1
                    continue
                xml.append(rel)
    return java, xml, allfiles, stats


_SNIFF_SKIP = (".java", ".class", ".jar", ".zip", ".war", ".ear", ".png", ".jpg", ".jpeg", ".gif", ".pdf", ".exe",
               ".dll", ".so", ".html", ".htm", ".jsp")


def _looks_xml(path, cfg):
    """확장자와 상관없이 내용이 XML 선언(<?xml)으로 시작하면 XML로 본다(예: 프레임워크 전용 확장자의 XML 정의 파일)."""
    if path.lower().endswith(_SNIFF_SKIP):
        return False
    try:
        if os.path.getsize(path) > cfg.get("xml_sniff_max_bytes", 20000000):
            return False
        with open(path, "rb") as fh:
            head = fh.read(64)
    except OSError:
        return False
    for bom in (codecs.BOM_UTF8,):
        if head.startswith(bom):
            head = head[len(bom):]
    if head.startswith(codecs.BOM_UTF16_LE) or head.startswith(codecs.BOM_UTF16_BE):
        try:
            head = head.decode("utf-16").encode("utf-8")
        except UnicodeDecodeError:
            return False
    return head.lstrip().startswith(b"<?xml")


def decode(data, fallback="cp949"):
    """BOM → 엄격 UTF-8 → charset-normalizer → cp949(설정) 순서. 반환 (text, encoding)."""
    if data.startswith(codecs.BOM_UTF8):
        return data[3:].decode("utf-8", "replace"), "utf-8-sig"
    if data.startswith(codecs.BOM_UTF16_LE) or data.startswith(codecs.BOM_UTF16_BE):
        return data.decode("utf-16", "replace"), "utf-16"
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        pass
    try:
        from charset_normalizer import from_bytes
        best = from_bytes(data, cp_isolation=["cp949", "euc_kr", "utf_8", "latin_1", "cp1252"]).best()
        if best is not None and best.encoding:
            return str(best), best.encoding
    except Exception:
        pass
    return data.decode(fallback, "replace"), fallback + "?"
