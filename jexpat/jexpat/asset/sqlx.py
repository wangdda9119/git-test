"""SQL 찾기·해석(외부 라이브러리 없이).

- 후보: 앞뒤 공백과 앞에 붙은 주석(/* */, --)을 뺀 글이 SELECT/INSERT/UPDATE/DELETE/MERGE/WITH 로 시작하는 것.
- 확정: 문장 뼈대가 맞는 것만 SQL로 본다(SELECT … FROM, INSERT INTO, UPDATE x SET, DELETE [FROM] x, MERGE INTO).
  SELECT 1 처럼 FROM 없는 SELECT도 SQL로 보지만 테이블은 없다.
- 값 자리(#{..}, ${..}, ?, :name, 코드 변수 자리)는 해석 전에 임시 값으로 바꾼다.
- 테이블: FROM/JOIN/USING 뒤 → 읽기(R), INSERT INTO → 생성(C), UPDATE → 수정(U), DELETE → 삭제(D),
  MERGE INTO → 생성·수정(C,U). WITH 로 만든 임시 이름과 함수 괄호 안 FROM(EXTRACT(.. FROM ..))은 뺀다.
- 특정 프레임워크 태그나 이름은 보지 않는다. DB 제품별 문법은 따로 표시만 한다.
"""
import re

VAR = "⁣V⁣"  # 코드에서 변수가 들어가는 자리(자바 문자열 결합)
_START = re.compile(r"^(?:\s|\(|/\*.*?\*/|--[^\n]*(?:\n|$))*(SELECT|INSERT|UPDATE|DELETE|MERGE|WITH)\b", re.I | re.S)
_LC = re.compile(r"'(?:[^']|'')*'|--[^\n]*")
_ANY = re.compile(r"\b(SELECT|INSERT|UPDATE|DELETE|MERGE|WITH)\b", re.I)
_PH = re.compile(r"#\{[^}]*\}|\$\{[^}]*\}|\?|(?<![:\w]):[A-Za-z_]\w*|" + VAR)
_TOK = re.compile(r"""
    (?P<hint>/\*\+.*?\*/) |
    (?P<bc>/\*.*?\*/) |
    (?P<lc>--[^\n]*) |
    (?P<str>'(?:[^']|'')*') |
    (?P<qid>"[^"]+"|`[^`]+`|\[[^\]]+\]) |
    (?P<word>[A-Za-z_\u0080-￿][\w$#\u0080-￿]*) |
    (?P<num>\d+(?:\.\d+)?) |
    (?P<op>\(\+\)|::|<>|!=|<=|>=|\|\||[(),.;=<>*+\-/%]) |
    (?P<ws>\s+) |
    (?P<other>.)
""", re.S | re.X)

KW = {
    "SELECT", "FROM", "WHERE", "AND", "OR", "NOT", "IN", "EXISTS", "JOIN", "INNER", "LEFT", "RIGHT", "FULL",
    "OUTER", "CROSS", "NATURAL", "ON", "USING", "GROUP", "BY", "ORDER", "HAVING", "UNION", "ALL", "INTERSECT",
    "MINUS", "EXCEPT", "INSERT", "INTO", "VALUES", "UPDATE", "SET", "DELETE", "MERGE", "WHEN", "MATCHED",
    "THEN", "ELSE", "END", "CASE", "AS", "WITH", "DISTINCT", "LIMIT", "OFFSET", "FETCH", "FIRST", "NEXT",
    "ROWS", "ROW", "ONLY", "CONNECT", "START", "PRIOR", "IS", "NULL", "LIKE", "BETWEEN", "ASC", "DESC",
    "FOR", "TOP", "WINDOW", "OVER", "PARTITION", "LATERAL", "APPLY", "RETURNING", "LOCK", "SHARE", "NOWAIT",
    "WAIT", "SKIP", "LOCKED", "DUPLICATE", "KEY", "IGNORE", "TABLE", "PIVOT", "UNPIVOT", "SAMPLE", "STRAIGHT_JOIN",
    "RECURSIVE", "OF",
}
# FROM 다음에 오면 테이블 목록이 끝나는 단어
STOP = KW - {"KEY", "TABLE", "ROW", "ROWS", "FIRST", "NEXT", "ONLY", "START", "LOCK", "SHARE", "SKIP"}
PSEUDO = {"DUAL"}  # 오라클 가상 테이블(실제 테이블 아님)
_PROSE = {"the", "a", "an", "your", "my", "this", "that", "these", "those", "one", "some", "any", "to"}  # 사람 문장 표지

# DB 제품별 문법(표시용). (이름, 정규식, 계열)
VENDOR = [
    ("NVL", r"\bNVL2?\s*\(", "Oracle"),
    ("DECODE", r"\bDECODE\s*\(", "Oracle"),
    ("CONNECT BY", r"\bCONNECT\s+BY\b", "Oracle"),
    ("(+) 외부조인", r"\(\s*\+\s*\)", "Oracle"),
    ("ROWNUM", r"\bROWNUM\b", "Oracle"),
    ("ROWID", r"\bROWID\b", "Oracle"),
    ("SYSDATE", r"\bSYS(?:DATE|TIMESTAMP)\b", "Oracle"),
    ("시퀀스 NEXTVAL", r"\.\s*(?:NEXTVAL|CURRVAL)\b", "Oracle"),
    ("MINUS", r"\bMINUS\b", "Oracle"),
    ("DUAL", r"\bFROM\s+DUAL\b", "Oracle"),
    ("힌트 /*+ */", r"/\*\+", "Oracle"),
    ("TO_CHAR/TO_DATE", r"\bTO_(?:CHAR|DATE|NUMBER|TIMESTAMP)\s*\(", "Oracle·PostgreSQL"),
    ("LISTAGG", r"\bLISTAGG\s*\(", "Oracle"),
    ("IFNULL", r"\bIFNULL\s*\(", "MySQL"),
    ("DATE_FORMAT", r"\bDATE_FORMAT\s*\(", "MySQL"),
    ("GROUP_CONCAT", r"\bGROUP_CONCAT\s*\(", "MySQL"),
    ("NOW()", r"\bNOW\s*\(\s*\)", "MySQL·PostgreSQL"),
    ("LIMIT", r"\bLIMIT\s+(?:\d|" + VAR + r"|\?|#\{|\$\{)", "MySQL·PostgreSQL"),
    ("ON DUPLICATE KEY", r"\bON\s+DUPLICATE\s+KEY\b", "MySQL"),
    ("백틱 `이름`", r"`[^`]+`", "MySQL"),
    ("TOP n", r"\bSELECT\s+(?:DISTINCT\s+)?TOP\s*\(?\s*\d", "SQL Server"),
    ("ISNULL", r"\bISNULL\s*\(", "SQL Server"),
    ("GETDATE", r"\bGETDATE\s*\(", "SQL Server"),
    ("NOLOCK", r"\bNOLOCK\b", "SQL Server"),
    (":: 형변환", r"::\s*[A-Za-z]", "PostgreSQL"),
    ("ILIKE", r"\bILIKE\b", "PostgreSQL"),
    ("RETURNING", r"\bRETURNING\b", "PostgreSQL·Oracle"),
]
VENDOR_RE = [(n, re.compile(p, re.I), fam) for n, p, fam in VENDOR]


def looks_like(text):
    return bool(text) and bool(_START.match(text))


def from_first_keyword(text, within=300):
    """앞부분(within 글자 안)에 SQL 시작 단어가 있으면 거기부터 자른 글. 구조 근거가 있을 때만 쓴다."""
    m = _ANY.search(text[:within])
    return text[m.start():] if m else None


def normalize(text):
    """값 자리를 임시 값으로, 공백을 하나로."""
    t = _PH.sub(" 0 ", text)
    t = _LC.sub(lambda m: m.group(0) if m.group(0).startswith("'") else " ", t)  # 줄 주석은 줄을 합치기 전에 뺀다(합치면 뒤 문장까지 주석이 됨)
    return re.sub(r"\s+", " ", t).strip()


def tokens(text):
    out = []
    for m in _TOK.finditer(text):
        k = m.lastgroup
        if k in ("ws", "bc", "lc", "hint"):
            continue
        v = m.group(k)
        if k == "word":
            out.append(("kw" if v.upper() in KW else "id", v))
        elif k == "qid":
            out.append(("id", v[1:-1]))
        elif k == "str":
            out.append(("str", v))
        elif k == "num":
            out.append(("num", v))
        else:
            out.append(("op", v))
    return out


def _u(t):
    return t[1].upper() if t[0] == "kw" else None


def _name(toks, i, paren_ok=False):
    """i에서 a.b.c 이름을 읽는다. 반환 (이름, 다음 위치) 또는 (None, i)."""
    if i >= len(toks) or toks[i][0] != "id":
        return None, i
    parts = [toks[i][1]]
    j = i + 1
    while j + 1 < len(toks) and toks[j] == ("op", ".") and toks[j + 1][0] in ("id", "kw"):
        parts.append(toks[j + 1][1])
        j += 2
    if not paren_ok and j < len(toks) and toks[j] == ("op", "("):  # 함수 호출(TABLE(...) 등)은 테이블 아님
        return None, i
    return ".".join(parts), j


def parse(text):
    """반환: None(SQL 아님) 또는 {"kind", "tables": [(이름, 동작)], "ctes"}."""
    if not looks_like(text):
        return None
    toks = tokens(normalize(text))
    if not toks:
        return None
    # 맨 앞 괄호 건너뛰기
    k0 = 0
    while k0 < len(toks) and toks[k0] == ("op", "("):
        k0 += 1
    if k0 >= len(toks) or toks[k0][0] != "kw":
        return None
    kind = toks[k0][1].upper()
    words = [_u(t) for t in toks]
    # 뼈대 확인
    if kind == "WITH":
        main = next((w for w in words[k0 + 1:] if w in ("SELECT", "INSERT", "UPDATE", "DELETE", "MERGE")), None)
        if not main:
            return None
        kind = main
        if "AS" not in words:
            return None
    if kind == "INSERT" and "INTO" not in words[k0:k0 + 4] and not (
            k0 + 1 < len(toks) and toks[k0 + 1][0] == "id"):
        return None
    if kind == "UPDATE" and "SET" not in words:
        return None
    if kind == "MERGE" and "INTO" not in words[k0:k0 + 3]:
        return None
    # 사람 문장 걸러내기: "Select the ...", "Delete this ..." (첫 단어 뒤가 관사·대명사)
    if k0 + 1 < len(toks) and toks[k0 + 1][0] == "id" and toks[k0 + 1][1] in _PROSE and not (
            k0 + 2 < len(toks) and toks[k0 + 2] in (("op", "."), ("op", ","))):
        return None
    if re.search(r"[.!]\s*$", text.strip()):
        return None
    if kind == "SELECT":
        if "FROM" not in words:
            return None
    if kind == "DELETE" and len(toks) < 2:
        return None
    # CTE 이름
    ctes = set()
    for i, t in enumerate(toks):
        if t[0] == "id" and i + 2 < len(toks) and words[i + 1] == "AS" and toks[i + 2] == ("op", "("):
            prev = words[i - 1] if i else None
            if prev in ("WITH", "RECURSIVE") or toks[i - 1] == ("op", ","):
                ctes.add(t[1].upper())
        # WITH x (a, b) AS (
        if t[0] == "id" and i and words[i - 1] in ("WITH", "RECURSIVE"):
            ctes.add(t[1].upper())
    tables = []
    stack = []  # 괄호 종류: 'f'(함수) / 's'(묶음·하위 질의)

    def add(nm, op):
        if not nm:
            return
        base = nm.split(".")[-1].upper()
        if base in PSEUDO or nm.upper() in ctes or base in ctes:
            return
        tables.append((nm, op))

    def read_list(i, op, many=True):
        """i부터 테이블 목록을 읽는다(별칭 건너뜀)."""
        while i < len(toks):
            if toks[i] == ("op", "("):
                return i  # 하위 질의: 루프가 계속 처리
            nm, j = _name(toks, i, paren_ok=(op == "C"))
            if nm is None:
                return i
            add(nm, op)
            i = j
            if i < len(toks) and words[i] == "AS":
                i += 1
            if i < len(toks) and toks[i][0] == "id":
                i += 1  # 별칭
            if many and i < len(toks) and toks[i] == ("op", ","):
                i += 1
                continue
            return i
        return i

    i = 0
    last_kw = None
    while i < len(toks):
        t = toks[i]
        w = words[i]
        if t == ("op", "("):
            prev = toks[i - 1] if i else None
            stack.append("f" if prev and prev[0] in ("id",) or (prev and prev[0] == "kw" and words[i - 1] not in (
                "FROM", "JOIN", "IN", "EXISTS", "AS", "USING", "INTO", "UNION", "ALL", "SELECT", "WHERE", "AND", "OR",
                "NOT", "ON", "INTERSECT", "MINUS", "EXCEPT", "WITH", "LATERAL", "APPLY", "TABLE", "SET", "VALUES",
                "THEN", "ELSE", "WHEN", "BY", "HAVING")) else "s")
            i += 1
            continue
        if t == ("op", ")"):
            if stack:
                stack.pop()
            i += 1
            continue
        in_func = bool(stack) and stack[-1] == "f"
        if w and not in_func:
            if w == "FROM":
                if last_kw == "DELETE":
                    i = read_list(i + 1, "D", many=False)
                else:
                    i = read_list(i + 1, "R")
                last_kw = w
                continue
            if w == "JOIN" or w == "STRAIGHT_JOIN" or w == "APPLY":
                i = read_list(i + 1, "R", many=False)
                last_kw = w
                continue
            if w == "USING" and kind == "MERGE" and last_kw == "INTO":
                i = read_list(i + 1, "R", many=False)
                last_kw = w
                continue
            if w == "INTO" and last_kw == "INSERT":
                j = read_list(i + 1, "C", many=False)
                if j >= len(toks) or not (words[j] in ("VALUES", "SELECT", "WITH", "SET") or toks[j] == ("op", "(")):
                    return None
                i = j
                last_kw = w
                continue
            if w == "INTO" and last_kw == "MERGE":
                j = read_list(i + 1, "C", many=False)
                if tables and tables[-1][1] == "C":
                    tables.append((tables[-1][0], "U"))
                i = j
                last_kw = w
                continue
            if w == "UPDATE" and last_kw not in ("KEY", "FOR"):  # ON DUPLICATE KEY UPDATE, FOR UPDATE 제외
                nxt = i + 1
                if nxt < len(toks) and toks[nxt][0] == "id":
                    i = read_list(nxt, "U", many=False)
                    last_kw = w
                    continue
            if w == "DELETE":
                last_kw = w
                nxt = i + 1
                if nxt < len(toks) and toks[nxt][0] == "id":  # DELETE x WHERE (FROM 생략)
                    j = read_list(nxt, "D", many=False)
                    if j < len(toks) and words[j] not in ("WHERE", "RETURNING") and toks[j] != ("op", ";"):
                        return None  # 'delete token failed' 같은 사람 문장
                    i = j
                    continue
                i += 1
                continue
            if w == "INSERT":
                last_kw = w
                nxt = i + 1
                if nxt < len(toks) and toks[nxt][0] == "id":  # INSERT x VALUES (INTO 생략)
                    j = read_list(nxt, "C", many=False)
                    if j >= len(toks) or not (words[j] in ("VALUES", "SELECT", "WITH") or toks[j] == ("op", "(")):
                        return None
                    i = j
                    continue
                i += 1
                continue
            last_kw = w
        i += 1
    seen, uniq = set(), []
    for nm, op in tables:
        k = (nm.upper(), op)
        if k not in seen:
            seen.add(k)
            uniq.append((nm.upper(), op))
    return {"kind": kind, "tables": uniq, "ctes": sorted(ctes)}


def vendor_marks(text):
    t = re.sub(r"'(?:[^']|'')*'", "''", text)
    return sorted({(n, fam) for n, rx, fam in VENDOR_RE if rx.search(t)})


def dynamic_marks(text, java_concat=False, xml_children=False):
    m = []
    if "${" in text:
        m.append("문자열 치환(${})")
    if java_concat or VAR in text:
        m.append("문자열 결합(변수)")
    if xml_children:
        m.append("조건 조립(XML 하위 요소)")
    return m
