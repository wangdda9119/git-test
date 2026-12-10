"""XML 사실 추출: 속성값·짧은 텍스트값을 (줄, 태그, 속성, 값) 행으로 펼친다.
의미 해석은 하지 않는다(어떤 태그가 무엇인지 모름). 연결은 analyze.py에서 값 일치로만 판단한다."""
import re

from .scan import decode

_DECL = re.compile(r"^\s*<\?xml[^>]*\?>", re.S)


def _local(name):
    if not isinstance(name, str):
        return None
    return name.split("}", 1)[1] if name.startswith("{") else name.split(":")[-1]


def extract(path, data, max_text=200):
    from lxml import etree
    p = etree.XMLParser(recover=True, no_network=True, resolve_entities=False, huge_tree=True,
                        remove_comments=True, remove_pis=True)
    root = None
    err = None
    enc = "decl"
    try:
        root = etree.fromstring(data, p)
    except Exception as e:  # 선언 인코딩이 틀린 경우 등
        err = str(e)[:200]
    if root is None:
        text, enc = decode(data)
        try:
            root = etree.fromstring(_DECL.sub("", text, count=1).encode("utf-8"), p)
            err = None
        except Exception as e:
            err = str(e)[:200]
    nodes = []
    if root is None:
        return {"path": path, "ok": False, "error": err or "empty", "root": None, "nodes": nodes,
                "encoding": enc, "parse_errors": 1}
    rtag = _local(root.tag)
    root_attrs = {}
    for el in root.iter():
        tag = _local(el.tag)
        if tag is None:
            continue
        line = el.sourceline or 0
        for k, v in el.attrib.items():
            k2 = _local(k)
            v2 = (v or "").strip()
            if v2:
                nodes.append([line, tag, k2, v2])
                if el is root:
                    root_attrs[k2] = v2
        tx = (el.text or "").strip()
        if tx and len(tx) <= max_text and "\n" not in tx:
            nodes.append([line, tag, "#text", tx])
    nerr = len(p.error_log) if p.error_log is not None else 0
    return {"path": path, "ok": True, "error": err, "root": rtag, "root_attrs": root_attrs,
            "nodes": nodes, "encoding": enc, "parse_errors": nerr}
