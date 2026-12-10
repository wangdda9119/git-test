"""2차 패스: 전역 타입 색인, 타입 이름 해석, 수신자 해석(FND-R3).

해석 순서(FND-R3): 지역변수 → 파라미터 → 필드(소스 상위클래스 포함) → 정적 호출(타입명)
→ 수신자 없는 호출(소스 선언, 다음 정적 import, 다음 외부 상위클래스) → EXT?:{수신자}.{메서드}
"""

PRIMS = {"int", "long", "short", "byte", "char", "boolean", "float", "double", "void"}
JAVA_LANG = set("""Object String StringBuilder StringBuffer Integer Long Short Byte Character Boolean Float
Double Number Math StrictMath System Thread Runnable Exception RuntimeException Error Throwable Class
ClassLoader Enum Iterable Comparable CharSequence Void Process ProcessBuilder Runtime Record
IllegalArgumentException IllegalStateException NullPointerException ClassCastException
IndexOutOfBoundsException ArrayIndexOutOfBoundsException NumberFormatException
UnsupportedOperationException ArithmeticException InterruptedException CloneNotSupportedException
ClassNotFoundException NoSuchMethodException NoSuchFieldException IllegalAccessException
InstantiationException SecurityException StackOverflowError OutOfMemoryError AssertionError
Override Deprecated SuppressWarnings FunctionalInterface SafeVarargs AutoCloseable Cloneable
ThreadLocal InheritableThreadLocal StackTraceElement""".split())
EXT = "EXT?"


class FileCtx:
    __slots__ = ("pkg", "single", "wild", "static_single", "static_wild", "path")

    def __init__(self, f):
        self.path = f["path"]
        self.pkg = f["package"]
        self.single, self.wild, self.static_single, self.static_wild = {}, [], {}, []
        for name, static, wild in f["imports"]:
            if static:
                if wild:
                    self.static_wild.append(name)
                else:
                    cls, _, mem = name.rpartition(".")
                    self.static_single.setdefault(mem, cls)
            elif wild:
                self.wild.append(name)
            else:
                self.single.setdefault(name.rsplit(".", 1)[-1], name)


def unit_key(t, m):
    return "%s#%s#%s(%s)" % (t["path"], t["fqn"], m["name"], ",".join(p[0] for p in m["params"]))


class Index:
    def __init__(self, jfacts, cfg):
        self.cfg = cfg
        self.jdk = tuple(cfg["jdk_prefixes"])
        self.types = {}
        self.all_types = []
        self.dups = []
        self.ctx = {}
        self.src_packages = set()
        for f in jfacts:
            ctx = FileCtx(f)
            self.ctx[f["path"]] = ctx
            pkg = f["package"]
            if f["types"]:
                self.src_packages.add(pkg)
            for t in f["types"]:
                fqn = (pkg + "." + t["local"]) if pkg else t["local"]
                t["fqn"] = fqn
                t["path"] = f["path"]
                t["pkg"] = pkg
                t["outer_fqn"] = ((pkg + "." + t["outer"]) if pkg else t["outer"]) if t["outer"] else None
                t["generated"] = f.get("generated", False)
                self.all_types.append(t)
                if fqn in self.types:
                    t["dup"] = True
                    self.dups.append((fqn, self.types[fqn]["path"], f["path"]))
                else:
                    t["dup"] = False
                    self.types[fqn] = t
        self._member_cache = {}
        # 상위 타입 해석
        for t in self.all_types:
            ctx = self.ctx[t["path"]]
            owner = t["outer_fqn"]
            tps = self.type_params_chain(t)
            t["super_fqn"], t["super_how"] = (None, None)
            ifs = []
            if t["superclass"]:
                fq, how = self.resolve_type(t["superclass"], ctx, owner, tps)
                if t.get("anon_base") and fq in self.types and self.types[fq]["kind"] == "interface":
                    ifs.append(fq)
                else:
                    t["super_fqn"], t["super_how"] = fq, how
            for i in t["interfaces"]:
                fq, how = self.resolve_type(i, ctx, owner, tps)
                if fq:
                    ifs.append(fq)
            t["iface_fqns"] = ifs
        # 필드·메서드 색인(해석된 타입 포함)
        for t in self.all_types:
            ctx = self.ctx[t["path"]]
            tps = self.type_params_chain(t)
            t["fidx"] = {}
            for fd in t["fields"]:
                fq, how = self.resolve_type(fd["type"], ctx, t["fqn"], tps)
                fd["type_fqn"], fd["type_how"] = fq, how
                t["fidx"].setdefault(fd["name"], fd)
            t["midx"] = {}
            for m in t["methods"]:
                m["unit_key"] = unit_key(t, m)
                t["midx"].setdefault(m["name"], []).append(m)

    # ---------- 타입 ----------
    def type_params_chain(self, t):
        out = set(t.get("type_params") or [])
        o = t.get("outer_fqn")
        while o and o in self.types:
            out |= set(self.types[o].get("type_params") or [])
            o = self.types[o].get("outer_fqn")
        return out

    def resolve_type(self, raw, ctx, owner, tparams=()):
        if not raw:
            return None, "none"
        t = raw.replace("[]", "")
        if t in PRIMS:
            return t, "prim"
        if t in tparams:
            return "java.lang.Object", "typevar"
        if t == "var":
            return None, "var"
        if "." in t:
            first, rest = t.split(".", 1)
            if first[:1].islower():
                return t, "qualified"
            r, how = self.resolve_type(first, ctx, owner, tparams)
            if r is None:
                return None, how
            return r + "." + rest, how
        o = owner
        while o:
            c = o + "." + t
            if c in self.types:
                return c, "nested"
            o = self.types[o]["outer_fqn"] if o in self.types else None
        if t in ctx.single:
            return ctx.single[t], "import"
        c = (ctx.pkg + "." + t) if ctx.pkg else t
        if c in self.types:
            return c, "samepkg"
        if t in JAVA_LANG:
            return "java.lang." + t, "javalang"
        for p in ctx.wild:
            c = p + "." + t
            if c in self.types:
                return c, "wild_src"
        if len(ctx.wild) == 1:
            return ctx.wild[0] + "." + t, "wild_one"
        if ctx.wild:
            jd = [p.startswith(self.jdk) or (p + ".").startswith(self.jdk) for p in ctx.wild]
            how = "wild_multi_jdk" if all(jd) else ("wild_multi_fw" if not any(jd) else "wild_multi_mixed")
            return "?." + t, how
        return "?." + t, "unresolved"

    def is_internal(self, fqn):
        if not fqn:
            return None
        x = fqn
        while x:
            if x in self.types:
                return x
            if "." not in x:
                return None
            x = x.rsplit(".", 1)[0]
        return None

    def ext_origin(self, fqn, how=None):
        if fqn is None:
            return "UNK"
        if how == "prim" or fqn in PRIMS:
            return "PRIM"
        if fqn.startswith("?."):
            return {"wild_multi_jdk": "JDK", "wild_multi_fw": "FW"}.get(how, "UNK")
        if fqn.startswith(self.jdk) or (fqn + ".").startswith(self.jdk):
            return "JDK"
        return "FW"

    # ---------- 멤버 탐색 ----------
    def supers(self, fqn):
        t = self.types.get(fqn)
        if t is None:
            return []
        out = []
        if t["super_fqn"]:
            out.append(t["super_fqn"])
        out.extend(t["iface_fqns"])
        return out

    def find_member(self, fqn, kind, name):
        """반환 (상태, 선언타입, 레코드). 상태: src | ext | none"""
        key = (fqn, kind, name)
        if key in self._member_cache:
            return self._member_cache[key]
        queue, seen, first_ext = [fqn], set(), None
        res = ("none", None, None)
        while queue:
            x = queue.pop(0)
            if x in seen:
                continue
            seen.add(x)
            t = self.types.get(x)
            if t is None:
                if first_ext is None and x != "java.lang.Object":
                    first_ext = x
                continue
            idx = t["midx"] if kind == "method" else t["fidx"]
            if name in idx:
                res = ("src", x, idx[name])
                break
            queue.extend(self.supers(x))
        else:
            if first_ext:
                res = ("ext", first_ext, None)
        self._member_cache[key] = res
        return res

    def owner_chain(self, t):
        out, o = [], t["fqn"]
        while o and o in self.types:
            out.append(o)
            o = self.types[o]["outer_fqn"]
        return out

    def pick_method(self, recs, argc):
        if not recs:
            return None
        cands = [m for m in recs if argc < 0 or len(m["params"]) == argc or
                 (m["params"] and m["params"][-1][0].endswith("[]") and argc >= len(m["params"]) - 1)]
        if not cands:
            cands = recs
        return cands[0] if len(cands) == 1 else None

    # ---------- 수신자 해석 ----------
    def resolve_calls(self):
        """각 호출에 recv_type, recv_how, target(내부 메서드) 부여."""
        for t in self.all_types:
            ctx = self.ctx[t["path"]]
            ttp = self.type_params_chain(t)
            chain = self.owner_chain(t) if not t["dup"] else [t["fqn"]]
            for m in t["methods"]:
                tps = ttp | set(m.get("type_params") or [])
                params = {p[1]: p[0] for p in m["params"]}
                vcache = {}

                def var_type(x):
                    if x in vcache:
                        return vcache[x]
                    r = None
                    if x in m["locals"]:
                        fq, _ = self.resolve_type(m["locals"][x], ctx, t["fqn"], tps)
                        r = (fq, "local")
                    elif x in params:
                        fq, _ = self.resolve_type(params[x], ctx, t["fqn"], tps)
                        r = (fq, "param")
                    else:
                        for i, o in enumerate(chain):
                            st, d, fd = self.find_member(o, "field", x)
                            if st == "src":
                                r = (fd["type_fqn"], "field" if d == t["fqn"] else ("outer_field" if i else "super_field"))
                                break
                    vcache[x] = r
                    return r

                done = []
                for ev in m["calls"]:
                    rt, how = self._recv(ev, t, m, ctx, tps, chain, var_type, done)
                    ev["recv_type"], ev["recv_how"] = rt, how
                    tgt = None
                    if rt and rt != EXT and self.is_internal(rt) == rt and ev["kind"] != "mref":
                        st, d, recs = self.find_member(rt, "method", ev["name"])
                        if st == "src":
                            tgt = self.pick_method(recs, ev["argc"])
                    elif rt and ev["kind"] == "mref" and self.is_internal(rt) == rt:
                        st, d, recs = self.find_member(rt, "method", ev["name"])
                        if st == "src" and len(recs) == 1:
                            tgt = recs[0]
                    ev["target"] = tgt["unit_key"] if tgt else None
                    ev["_tgt"] = tgt
                    done.append(ev)
                for ev in m["calls"]:
                    ev.pop("_tgt", None)

    def _walk_fields(self, cur, parts):
        for p in parts:
            if cur is None:
                return None
            if cur in self.types:
                if (cur + "." + p) in self.types:
                    cur = cur + "." + p
                    continue
                st, d, fd = self.find_member(cur, "field", p)
                if st == "src":
                    cur = fd["type_fqn"]
                    continue
                return None
            if p[:1].isupper() and not p.isupper():
                cur = cur + "." + p  # 외부 중첩 타입으로 간주
                continue
            return None
        return cur

    def _recv(self, ev, t, m, ctx, tps, chain, var_type, done):
        kind, data = ev["recv"]
        name = ev["name"]
        if kind == "new":
            fq, how = self.resolve_type(data, ctx, t["fqn"], tps)
            return fq, "new"
        if ev["kind"] == "ctorcall":
            if kind == "this":
                return t["fqn"], "this"
            return (t["super_fqn"] or "java.lang.Object"), "super"
        if kind == "none":
            ext = None
            for i, o in enumerate(chain):
                st, d, recs = self.find_member(o, "method", name)
                if st == "src":
                    return d, ("this" if d == t["fqn"] else ("outer" if i else "super_src"))
                if st == "ext" and ext is None and i == 0:
                    ext = d
            if name in ctx.static_single:
                return ctx.static_single[name], "static_import"
            if ext:
                return ext, "super_ext"
            if len(ctx.static_wild) == 1:
                return ctx.static_wild[0], "static_import_wild"
            return EXT, "none"
        if kind == "name":
            r = var_type(data)
            if r is not None and r[0]:
                return r[0], r[1]
            if r is None and data[:1].isupper():
                fq, how = self.resolve_type(data, ctx, t["fqn"], tps)
                return fq, ("static" if not fq.startswith("?.") else "static_unres")
            return EXT, "name"
        if kind == "this":
            return t["fqn"], "this"
        if kind == "super":
            return (t["super_fqn"] or "java.lang.Object"), "super"
        if kind in ("thisfield", "superfield"):
            st, d, fd = self.find_member(t["fqn"] if kind == "thisfield" else (t["super_fqn"] or ""), "field", data)
            if st == "src" and fd["type_fqn"]:
                return fd["type_fqn"], "field"
            return EXT, kind
        if kind == "dotted":
            parts = data.split(".")
            r = var_type(parts[0])
            if r is not None:
                cur = self._walk_fields(r[0], parts[1:])
                return (cur, "field_path") if cur else (EXT, "field_path")
            if parts[0][:1].isupper():
                fq, how = self.resolve_type(parts[0], ctx, t["fqn"], tps)
                cur = self._walk_fields(fq, parts[1:])
                return (cur, "static_path") if cur else (EXT, "static_path")
            idx = next((i for i, p in enumerate(parts) if p[:1].isupper()), None)
            if idx is None:
                return EXT, "dotted"
            cur = self._walk_fields(".".join(parts[:idx + 1]), parts[idx + 1:])
            return (cur, "qualified") if cur else (EXT, "qualified")
        if kind == "chain":
            i = int(data)
            if 0 <= i < len(done):
                inner = done[i]
                tgt = inner.get("_tgt")
                if tgt is not None and tgt.get("ret") and tgt["ret"] != "void":
                    owner = self.types.get(tgt["unit_key"].split("#")[1])
                    if owner is not None:
                        octx = self.ctx[owner["path"]]
                        fq, how = self.resolve_type(tgt["ret"], octx, owner["fqn"],
                                                    self.type_params_chain(owner) | set(tgt.get("type_params") or []))
                        if fq and how != "typevar":
                            return fq, "chain"
            return EXT, "chain"
        if kind == "cast":
            fq, how = self.resolve_type(data, ctx, t["fqn"], tps)
            return fq, "cast"
        if kind == "lit":
            return "java.lang.String", "literal"
        if kind == "classlit":
            return "java.lang.Class", "literal"
        return EXT, kind

    def recv_text(self, ev):
        kind, data = ev["recv"]
        if kind == "none":
            return "this"
        if kind == "chain":
            return "(chain)"
        if kind in ("this", "super"):
            return kind
        if kind == "thisfield":
            return "this." + data
        return data
