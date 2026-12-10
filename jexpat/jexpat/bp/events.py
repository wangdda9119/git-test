"""2단계 행위: 단위(1단계와 같은 메서드·블록)마다 '무엇을 어떤 순서로 하는가'를 이벤트 줄로 뽑는다.

이벤트 어휘(BP-R2). 특정 프레임워크 이름을 도구가 알지 않는다. 이름은 소스와 기본 단계(fnd) 결과에서만 온다.
  CALL  외부 호출   {소속}:{수신 타입 짧은 이름}.{메서드}      예) FW:JexCommonUtil.createIMOData, JDK:Map.put
        외부(EXT)   EXT:?.{메서드}                            (수신 타입을 몰라도 소스에 같은 이름 메서드가 없는 호출)
        공통(COM)   COM:{클래스 짧은 이름}.{메서드}           (여러 업무영역이 함께 쓰는 내부 클래스는 이름이 공통 어휘)
        업무(BIZ)   BIZ:{역할}.{동사}                         예) BIZ:Dao.select  (업무마다 다른 이름 대신 역할·동사)
        판정 불가   UNK:?.{메서드}
  NEW   생성        NEW {소속}:{타입}  (업무 클래스는 NEW BIZ:{역할})
  IF / LOOP / TRY / CATCH {예외 타입} / FINALLY / THROW / RETURN  — 제어 구조는 들어가는 지점만 기록
순서는 줄 순서, 한 줄 안에서는 실행 순서(인자 안 호출이 먼저, a.b().c()는 b 다음 c).
IF·LOOP·RETURN·THROW는 같은 줄의 조건·값 안 호출 뒤에 놓는다(if (a.ok()) → a.ok 다음 IF). TRY·FINALLY는 들어가는 지점에.
"""
import bisect
from collections import defaultdict

CTRL = {"if": "IF", "switch": "IF", "for": "LOOP", "while": "LOOP", "do": "LOOP", "try": "TRY",
        "catch": "CATCH", "finally": "FINALLY", "throw": "THROW", "return": "RETURN"}
NOT_CALL = {"if", "for", "while", "switch", "catch", "synchronized", "return", "super", "this", "new", "throw",
            "assert", "do", "try"}
EXT = "EXT?"


def _simple(fqn):
    if not fqn:
        return "?"
    if fqn.startswith(EXT):
        return "?"
    return fqn.rsplit(".", 1)[-1].rsplit("$", 1)[-1]


class Meta:
    """기본 단계 결과에서 이벤트 이름 짓기에 필요한 것: 호출 행, 메서드 동사, 클래스 역할·소속."""

    def __init__(self, con):
        self.calls = defaultdict(lambda: defaultdict(list))
        for uk, seq, line, kind, method, recv_text, recv_type, recv_how, origin, target, as_stmt in con.execute(
                "select unit_key, seq, line, kind, method, recv_text, recv_type, recv_how, recv_origin, target_unit,"
                " as_stmt from calls order by unit_key, seq").fetchall():
            self.calls[uk][(line, method)].append({
                "kind": kind, "method": method, "recv_text": recv_text, "recv_type": recv_type, "how": recv_how,
                "origin": origin, "target": target, "as_stmt": bool(as_stmt)})
        self.verb = dict(con.execute("select unit_key, verb from methods").fetchall())
        self.mtype = dict(con.execute("select unit_key, type_fqn from methods").fetchall())
        self.verb_by_name = {}
        self.verb_any = {}
        for t, n, v in con.execute("select type_fqn, name, verb from methods order by unit_key").fetchall():
            self.verb_by_name.setdefault((t, n), v)
            self.verb_any.setdefault(n, v)
        self.sup = dict(con.execute("select fqn, super_fqn from types where super_fqn is not null").fetchall())
        self.role = {}
        self.torigin = {}
        for fqn, role, origin in con.execute("select fqn, role, origin from types").fetchall():
            self.role[fqn] = role or "OTHER"
            self.torigin[fqn] = origin

    def verb_of(self, fqn, name):
        """상위 클래스까지 따라가며 같은 이름 메서드의 동사. 못 찾으면 소스 어디든 같은 이름 메서드의 동사."""
        seen = set()
        while fqn and fqn not in seen:
            seen.add(fqn)
            if (fqn, name) in self.verb_by_name:
                return self.verb_by_name[(fqn, name)]
            fqn = self.sup.get(fqn)
        return self.verb_any.get(name)

    def role_of(self, fqn):
        return self.role.get(fqn, "?")


def _label(row, raw, is_new, meta):
    if row is None:
        return ("NEW ?:%s" % raw) if is_new else "UNK:?.%s" % raw
    o = row["origin"] or "UNK"
    if is_new:
        t = row["recv_type"]
        if o == "BIZ":
            return "NEW BIZ:%s" % meta.role_of(t)
        return "NEW %s:%s" % (o, _simple(t) if t and not t.startswith(EXT) else raw)
    if o == "BIZ":
        tgt = row["target"]
        if tgt:
            return "BIZ:%s.%s" % (meta.role_of(meta.mtype.get(tgt)), meta.verb.get(tgt) or "OTHER")
        v = meta.verb_of(row["recv_type"], row["method"])
        return "BIZ:%s.%s" % (meta.role_of(row["recv_type"]), v or "?")
    if o in ("EXT", "UNK"):
        return "%s:?.%s" % (o, row["method"])
    return "%s:%s.%s" % (o, _simple(row["recv_type"]), row["method"])


def _line_index(src):
    starts = [0]
    for ln in src:
        starts.append(starts[-1] + len(ln.encode("utf-8")) + 1)
    return starts


def unit_events(u, meta, cache):
    """반환: [{'d': 깊이, 'ev': 이벤트, 'call': 호출 행 또는 None, 'pos': 순번}]"""
    key = id(u["src"])
    if key not in cache:
        cache.clear()
        cache[key] = _line_index(u["src"])
    starts = cache[key]
    pool = {k: list(v) for k, v in meta.calls.get(u["unit_key"], {}).items()}
    out = []
    for d, toks, s, e in u["rep"]["lines"]:
        if not toks:
            continue
        first = toks[0][3]
        c = CTRL.get(first)
        if c == "CATCH":
            ex = next((t for t in toks[1:] if t[3] not in ("(", ")", "final", "|") and t[2][:1] != "v"), None)
            if ex is None:
                nm = "?"
            elif ex[2].startswith("IT") and ex[2][2:].isdigit():
                nm = "BIZ"  # 이 소스에 선언된 예외: 이름 대신 업무(BIZ)로
            else:
                nm = ex[3]
            out.append({"d": d, "ev": "CATCH %s" % nm, "call": None})
        after = None
        if c in ("TRY", "FINALLY"):
            out.append({"d": d, "ev": c, "call": None})
        elif c is not None:
            after = {"d": d, "ev": c, "call": None}  # 조건·반환값 안의 호출이 먼저 실행되므로 그 뒤에 놓는다
        close = {}
        stack = []
        for i, t in enumerate(toks):
            if t[3] == "(":
                stack.append(i)
            elif t[3] == ")" and stack:
                close[stack.pop()] = i
        found = []
        for i in range(len(toks) - 1):
            if toks[i + 1][3] != "(":
                continue
            raw = toks[i][3]
            if raw in NOT_CALL or not (raw[:1].isalpha() or raw[:1] in "_$"):
                continue
            k = i - 1
            while k >= 1 and toks[k][3] == "." :
                k -= 2
            is_new = k >= 0 and toks[k][3] == "new"
            span = toks[i][4]
            line = bisect.bisect_right(starts, span[0]) if span else s
            lst = pool.get((line, "<init>" if is_new else raw))
            row = lst.pop(0) if lst else None
            # 실행 순서: 괄호가 먼저 닫히는 호출이 먼저 끝난다(인자 안 호출 → 바깥 호출, a.b().c()는 b → c)
            found.append((close.get(i + 1, len(toks)), i, {"d": d, "ev": _label(row, raw, is_new, meta), "call": row}))
        out.extend(x for _, _, x in sorted(found, key=lambda f: (f[0], f[1])))
        if after is not None:
            out.append(after)
    for k, x in enumerate(out):
        x["pos"] = k
    return out
