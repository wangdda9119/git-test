"""라이브러리 목록: 빌드 설정(pom.xml, build.gradle, .classpath)과 jar 파일.

- jar 는 zip 이다. 안의 .class 경로로 '이 jar 에 든 패키지'를 알고, META-INF/MANIFEST.MF 로 이름·버전을 읽는다.
- 소스의 import 패키지를 jar 패키지와 맞춰 '어느 라이브러리를 몇 파일이 쓰는지'를 센다.
- 특정 프레임워크 이름은 보지 않는다. java./javax. 등은 설정의 jdk_prefixes 로 JDK 여부만 가린다.
"""
import os
import re
import zipfile

_GCOORD = re.compile(r"""(\w+)\s*\(?\s*['"]([\w.\-]+):([\w.\-]+):([\w.\-${}]+)(?::[\w.\-]+)?['"]""")
_GMAP = re.compile(r"""(\w+)\s*\(?\s*group\s*[:=]\s*['"]([\w.\-]+)['"]\s*,\s*name\s*[:=]\s*['"]([\w.\-]+)['"]"""
                   r"""(?:\s*,\s*version\s*[:=]\s*['"]([\w.\-${}]+)['"])?""")
_JARVER = re.compile(r"[-_](\d[\w.\-]*?)(?:-sources|-javadoc)?\.jar$", re.I)
_PROP = re.compile(r"\$\{([^}]+)\}")


def _local(tag):
    return tag.split("}", 1)[1] if isinstance(tag, str) and tag.startswith("{") else tag


def _child(el, name):
    for c in el:
        if _local(c.tag) == name:
            return c
    return None


def _text(el, name):
    c = _child(el, name)
    return (c.text or "").strip() if c is not None and c.text else None


def parse_pom(path):
    from lxml import etree
    p = etree.XMLParser(recover=True, no_network=True, resolve_entities=False, remove_comments=True)
    try:
        root = etree.parse(path, p).getroot()
    except Exception:
        return []
    if root is None:
        return []
    props = {}
    pr = _child(root, "properties")
    if pr is not None:
        for c in pr:
            if isinstance(c.tag, str) and c.text:
                props[_local(c.tag)] = c.text.strip()
    par = _child(root, "parent")
    ver = _text(root, "version") or (_text(par, "version") if par is not None else None)
    gid = _text(root, "groupId") or (_text(par, "groupId") if par is not None else None)
    for k, v in (("project.version", ver), ("version", ver), ("project.groupId", gid), ("pom.version", ver)):
        if v:
            props.setdefault(k, v)

    def res(v):
        if not v:
            return v
        for _ in range(5):
            nv = _PROP.sub(lambda m: props.get(m.group(1), m.group(0)), v)
            if nv == v:
                break
            v = nv
        return v

    out = []
    for el in root.iter():
        if not isinstance(el.tag, str) or _local(el.tag) != "dependency":
            continue
        anc = [_local(a.tag) for a in el.iterancestors() if isinstance(a.tag, str)]
        if "plugin" in anc:  # 빌드 플러그인 자체의 의존성은 앱 라이브러리가 아님
            continue
        scope = _text(el, "scope") or ("관리(dependencyManagement)" if "dependencyManagement" in anc else "compile")
        out.append((res(_text(el, "groupId")), res(_text(el, "artifactId")), res(_text(el, "version")), scope))
    return out


def parse_gradle(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            txt = fh.read()
    except OSError:
        return []
    out = []
    for m in _GCOORD.finditer(txt):
        out.append((m.group(2), m.group(3), m.group(4), m.group(1)))
    for m in _GMAP.finditer(txt):
        out.append((m.group(2), m.group(3), m.group(4), m.group(1)))
    return out


def parse_classpath(path):
    from lxml import etree
    p = etree.XMLParser(recover=True, no_network=True, resolve_entities=False)
    try:
        root = etree.parse(path, p).getroot()
    except Exception:
        return []
    out = []
    for el in root.iter():
        if isinstance(el.tag, str) and _local(el.tag) == "classpathentry" and el.get("kind") == "lib":
            out.append(el.get("path") or "")
    return out


def read_jar(path):
    info = {"title": None, "version": None, "classes": 0, "packages": set(), "error": None}
    try:
        with zipfile.ZipFile(path) as z:
            for nm in z.namelist():
                if nm.endswith(".class") and not nm.startswith("META-INF/"):
                    info["classes"] += 1
                    d = nm.rsplit("/", 1)[0] if "/" in nm else ""
                    if d:
                        info["packages"].add(d.replace("/", "."))
            try:
                mf = z.read("META-INF/MANIFEST.MF").decode("utf-8", "replace")
            except KeyError:
                mf = ""
    except Exception as e:
        info["error"] = "%s: %s" % (type(e).__name__, str(e)[:120])
        return info
    attrs = {}
    last = None
    for line in mf.splitlines():
        if line.startswith(" ") and last:
            attrs[last] += line[1:]
            continue
        if ":" in line:
            k, v = line.split(":", 1)
            last = k.strip()
            attrs[last] = v.strip()
    info["title"] = attrs.get("Implementation-Title") or attrs.get("Bundle-SymbolicName") or attrs.get("Bundle-Name")
    info["version"] = attrs.get("Implementation-Version") or attrs.get("Bundle-Version") or attrs.get(
        "Specification-Version")
    return info


def walk(root, cfg):
    """반환: pom, gradle, classpath, jar 상대경로 목록(정렬)."""
    ex = set(cfg["exclude_dirs"]) - {"lib"}
    pom, gradle, cp, jars = [], [], [], []
    for dp, dns, fns in os.walk(root):
        dns[:] = sorted(d for d in dns if d not in ex and not d.startswith("."))
        rel = os.path.relpath(dp, root).replace(os.sep, "/")
        rel = "" if rel == "." else rel
        for fn in sorted(fns):
            r = (rel + "/" + fn) if rel else fn
            low = fn.lower()
            if low == "pom.xml":
                pom.append(r)
            elif low in ("build.gradle", "build.gradle.kts"):
                gradle.append(r)
            elif low == ".classpath":
                cp.append(r)
            elif low.endswith(".jar"):
                jars.append(r)
    # .classpath 는 숨김 이름이 아니라 파일이므로 위에서 잡힌다(숨김 폴더만 건너뜀)
    return pom, gradle, cp, jars


def collect(root, cfg):
    pom, gradle, cp, jars = walk(root, cfg)
    declared = []
    for r in pom:
        for g, a, v, s in parse_pom(os.path.join(root, r)):
            declared.append(("pom.xml", r, g, a, v, s))
    for r in gradle:
        for g, a, v, s in parse_gradle(os.path.join(root, r)):
            declared.append(("build.gradle", r, g, a, v, s))
    for r in cp:
        for jp in parse_classpath(os.path.join(root, r)):
            nm = jp.replace("\\", "/").rsplit("/", 1)[-1]
            m = _JARVER.search(nm)
            declared.append((".classpath", r, None, nm, m.group(1) if m else None, "lib"))
    jinfo = []
    for r in jars:
        i = read_jar(os.path.join(root, r))
        fn = r.rsplit("/", 1)[-1]
        m = _JARVER.search(fn)
        i["file"] = fn
        i["path"] = r
        if not i["version"] and m:
            i["version"] = m.group(1)
        jinfo.append(i)
    return declared, jinfo


def package_of_import(name, static, wild):
    parts = name.split(".")
    if wild and not static:
        return name
    if static:
        parts = parts[:-1]  # 멤버
    # 대문자로 시작하는 첫 조각 앞까지가 패키지(자바 이름 관례). 없으면 마지막 조각을 클래스로 본다.
    for i, p in enumerate(parts):
        if p[:1].isupper():
            return ".".join(parts[:i]) or name
    return ".".join(parts[:-1]) or name
