"""XML 사실 추출.

- 읽기: BOM → 선언 인코딩으로 엄격 해독 → 실패하면 UTF-8 → 자동 판별. 선언과 실제가 다르면 기록한다.
  lxml은 복구 모드(recover)로 읽되, 오류가 있으면 '부분 읽음'과 첫 오류 줄을 남긴다(조용히 성공 처리하지 않음).
  네트워크·외부 DTD는 읽지 않고, 문서 안에서 정의한 엔티티만 펼친다.
- 값: 속성값·짧은 한 줄 텍스트를 (줄, 태그, 속성, 값, 요소번호) 행으로 펼친다(값 연결용).
- 구조: 요소마다 (번호, 부모, 깊이, 줄, 태그, 이름공간, 경로, 속성 수, 글자 수, 자식 수)를 남긴다.
- 종류: 루트 태그(+이름공간)가 같으면 같은 종류로 본다. 종류마다 자주 나오는 요소 경로(깊이 3까지)를 함께 남긴다.
의미 해석은 하지 않는다(어떤 태그가 무엇인지 모름)."""
import codecs
import re

from .scan import decode

_DECL = re.compile(r"^\s*<\?xml[^>]*\?>", re.S)
_DECL_ENC = re.compile(rb"^\s*<\?xml[^>]*?encoding\s*=\s*[\"']([A-Za-z0-9._\-]+)[\"']", re.S)
SIG_DEPTH = 3


def _local(name):
    if not isinstance(name, str):
        return None
    return name.split("}", 1)[1] if name.startswith("{") else name.split(":")[-1]


def _ns(name):
    return name[1:].split("}", 1)[0] if isinstance(name, str) and name.startswith("{") else ""


def read_text(data, fallback="cp949"):
    """반환 (text, encoding, note). note는 선언과 실제가 다를 때만."""
    if data.startswith(codecs.BOM_UTF8) or data.startswith(codecs.BOM_UTF16_LE) or data.startswith(codecs.BOM_UTF16_BE):
        t, e = decode(data, fallback)
        return t, e, None
    m = _DECL_ENC.match(data[:300])
    decl = m.group(1).decode("ascii").lower() if m else None
    want = decl or "utf-8"
    try:
        codecs.lookup(want)
    except LookupError:
        want = "utf-8"
    try:
        return data.decode(want), want, None
    except UnicodeDecodeError:
        pass
    t, e = decode(data, fallback)
    return t, e, "선언 인코딩(%s)으로 읽을 수 없어 %s로 읽음" % (decl or "없음=utf-8", e)


def _parser():
    from lxml import etree
    kw = dict(recover=True, no_network=True, huge_tree=True, remove_comments=True, remove_pis=True,
              load_dtd=False, dtd_validation=False)
    try:
        return etree.XMLParser(resolve_entities="internal", **kw)
    except (TypeError, ValueError):  # lxml < 5: 외부 엔티티 위험이 있어 펼치지 않는다
        return etree.XMLParser(resolve_entities=False, **kw)


def parse(data, fallback="cp949"):
    """반환 (root 또는 None, info). info: encoding, enc_note, errors, first_error_line, error."""
    from lxml import etree
    text, enc, note = read_text(data, fallback)
    p = _parser()
    root, err = None, None
    try:
        root = etree.fromstring(_DECL.sub("", text, count=1).encode("utf-8"), p)
    except Exception as e:
        err = str(e)[:200]
    errs = [x for x in (p.error_log or []) if x.level >= 2]  # ERROR, FATAL
    info = {"encoding": enc, "enc_note": note, "errors": len(errs) + (1 if root is None else 0),
            "first_error_line": (errs[0].line if errs else None), "error": err or (errs[0].message[:200] if errs else None)}
    return root, info


def extract(path, data, max_text=200, fallback="cp949"):
    root, info = parse(data, fallback)
    base = {"path": path, "encoding": info["encoding"], "parse_errors": info["errors"],
            "first_error_line": info["first_error_line"], "enc_note": info["enc_note"]}
    if root is None:
        base.update({"ok": False, "partial": False, "error": info["error"] or "empty", "root": None, "nodes": [],
                     "elements": [], "kind_sig": None, "sig_paths": []})
        return base
    nodes, elements = [], []
    ids = {}
    sig = set()
    root_attrs = {}
    for el in root.iter():
        tag = _local(el.tag)
        if tag is None:
            continue
        n = len(elements)
        ids[el] = n
        par = el.getparent()
        while par is not None and par not in ids:
            par = par.getparent()
        pid = ids.get(par) if par is not None else None
        depth = 0 if pid is None else elements[pid][2] + 1
        ppath = elements[pid][6] if pid is not None else ""
        epath = (ppath + "/" + tag) if ppath else tag
        tx = el.text or ""
        kids = sum(1 for c in el if isinstance(c.tag, str))
        line = el.sourceline or 0
        elements.append([n, pid, depth, line, tag, _ns(el.tag), epath, len(el.attrib), len(tx.strip()), kids])
        if depth <= SIG_DEPTH:
            sig.add(epath)
        for k, v in el.attrib.items():
            k2 = _local(k)
            v2 = (v or "").strip()
            if v2:
                nodes.append([line, tag, k2, v2, n])
                if el is root:
                    root_attrs[k2] = v2
        t = tx.strip()
        if t and len(t) <= max_text and "\n" not in t:
            nodes.append([line, tag, "#text", t, n])
    sp = sorted(sig)
    base.update({"ok": True, "partial": info["errors"] > 0, "error": info["error"], "root": _local(root.tag),
                 "root_attrs": root_attrs, "nodes": nodes, "elements": elements,
                 "kind_sig": ((_ns(root.tag) + "|") if _ns(root.tag) else "") + _local(root.tag), "sig_paths": sp})
    return base
