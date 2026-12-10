"""합성 정답 코퍼스: 정답(어떤 메서드가 어떤 패턴인지, 빈칸이 어디인지)을 알고 만드는 가짜 Java 프로젝트.

- 특정 프레임워크를 흉내 내지 않는다. 외부 라이브러리는 지어낸 이름(ext.lib.*)이고 소스에 없다.
- 패턴 가족 6개 × 구성원 14개를 여러 업무영역 클래스에 흩어 심고, 나머지는 무작위 '잡음' 메서드로 채운다.
- 구성원마다 변형 1가지: 이름·값만 다름 / 문장 1개 끼워 넣기 / 문장 1개 빼기 / 문장 1개 바꾸기.
- 정답표(manifest.json)는 코퍼스 폴더 밖에 쓰고 해시를 남긴다(도구는 정답표를 읽지 않는다).
"""
import hashlib
import json
import os
import random
import re

AREAS = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel"]
FAMILIES = {
    "F1": ["String {v1} = in.get({KEY});",
           "String {v2} = in.get({KEY});",
           "{IT} {v3} = new {IT}();",
           "{v3}.setCode({v1});",
           "{v3}.setName({v2});",
           "List<Object> {v4} = dao.select({XML}, {v3});",
           "out.put({KEY}, {v4});",
           "log.info({STR});",
           "return {v4}.size();"],
    "F2": ["{IT} {v1} = new {IT}();",
           "{v1}.setCode(in.get({KEY}));",
           "{v1}.setName(in.get({KEY}));",
           "int {v2} = dao.update({XML}, {v1});",
           "if ({v2} < {NUM}) {\n    throw new IllegalStateException({STR});\n}",
           "out.put({KEY}, {v2});",
           "log.info({STR});",
           "return {v2};"],
    "F3": ["{IT} {v1} = helper.{IM}(in.get({KEY}));",
           "if ({v1} == null) {\n    return null;\n}",
           "out.put({KEY}, {v1}.getName());",
           "out.put({KEY}, {v1}.getCode());",
           "log.debug({STR});",
           "return {v1}.getCode();"],
    "F4": ["List<Object> {v1} = dao.select({XML}, in.get({KEY}));",
           "int {v2} = 0;",
           "for (Object {v3} : {v1}) {\n    {v2} += helper.{IM}({v3});\n}",
           "out.put({KEY}, {v2});",
           "log.debug({STR});",
           "return {v2};"],
    "F5": ["try {\n    {IT} {v1} = helper.{IM}(in.get({KEY}));\n    dao.insert({XML}, {v1});\n} catch (Exception {v2}) {\n"
           "    log.error({STR}, {v2});\n    throw new RuntimeException({v2});\n}",
           "out.put({KEY}, {NUM});",
           "log.info({STR});",
           "return {NUM};"],
    "F6": ["Map<String, Object> {v1} = new HashMap<>();",
           "{v1}.put({STR}, in.get({KEY}));",
           "{v1}.put({STR}, in.get({KEY}));",
           "{v1}.put({STR}, {NUM});",
           "out.put({KEY}, {v1});",
           "log.info({STR});",
           "return {v1}.size();"],
}
SLOT_TYPE = {"XML": "XML참조", "KEY": "KEY", "STR": "문자열", "NUM": "숫자", "IT": "내부클래스", "IM": "내부메서드"}
VARIATIONS = ["names"] * 5 + ["insert"] * 3 + ["delete"] * 3 + ["modify"] * 3
INSERTS = ["System.out.println(\"check\");", "Thread.yield();", "in.touch();", "out.flush();",
           "long tick = System.currentTimeMillis();", "int size0 = in.size();"]
LOG_SWAP = {"info": "warn", "debug": "trace", "error": "fatal"}
WORDS = ["acct", "addr", "amt", "bal", "bank", "bill", "card", "cust", "date", "dept", "fee", "item", "limit",
         "memo", "name", "note", "ord", "pay", "plan", "qty", "rate", "ref", "seq", "stat", "tax", "tel", "term",
         "type", "unit", "user", "zip", "code", "flag", "kind", "mode", "rank", "role", "size", "time", "zone"]


def _name(rnd, n=2):
    return "".join(rnd.choice(WORDS).capitalize() for _ in range(n))


class Gen:
    def __init__(self, seed):
        self.r = random.Random(seed)
        self.xml = {a: set() for a in AREAS}
        self.helper_methods = set()
        self.dtos = ["Rec%02d" % i for i in range(1, 25)]

    def xml_id(self, area, verb):
        qid = "%s%s%d" % (verb, _name(self.r, 1), self.r.randint(1, 999))
        self.xml[area].add(qid)
        return '"%s.%s"' % (area, qid)

    def fill(self, stmt, area, vars_, cache):
        r = self.r

        def rep(m):
            k = m.group(1)
            if k.startswith("v"):
                return vars_[k]
            if k == "IT":
                if "IT" not in cache:
                    cache["IT"] = r.choice(self.dtos)
                return cache["IT"]
            if k == "IM":
                nm = "load" + _name(r, 2)
                self.helper_methods.add(nm)
                return nm
            if k == "KEY":
                return '"%s%s"' % (r.choice(WORDS), r.choice(WORDS).capitalize())
            if k == "XML":
                verb = "find" if "select" in stmt else "save" if "update" in stmt else "add"
                return self.xml_id(area, verb)
            if k == "STR":
                return '"%s %s %d"' % (r.choice(WORDS), r.choice(WORDS), r.randint(1, 9999))
            if k == "NUM":
                return str(r.randint(2, 9999))
            return m.group(0)
        return re.sub(r"\{(\w+)\}", rep, stmt)

    def member(self, fam, area, variation):
        r = self.r
        stmts = FAMILIES[fam]
        nvar = len(set(re.findall(r"\{(v\d+)\}", " ".join(stmts))))
        names = r.sample(["a", "b", "c", "d", "x", "y", "z", "res", "tmp", "val", "obj", "row", "rec", "cnt",
                          "list", "data", "item", "map", "key2", "num"], nvar)
        vars_ = {"v%d" % (i + 1): names[i] for i in range(nvar)}
        cache = {}
        body = [self.fill(s, area, vars_, cache) for s in stmts]
        self.changed = None
        if variation == "insert":
            at = r.randint(1, len(body) - 1)
            ins = r.choice(INSERTS)
            body.insert(at, ins)
            self.changed = ins
        elif variation == "delete":
            cand = [i for i, s in enumerate(body) if s.startswith("log.")]
            del body[cand[0] if cand else len(body) - 2]
        elif variation == "modify":
            cand = [i for i, s in enumerate(body) if re.search(r"\blog\.(info|debug|error)\(", s)]
            i = cand[0] if cand else 0
            body[i] = re.sub(r"\blog\.(info|debug|error)\(", lambda m: "log.%s(" % LOG_SWAP[m.group(1)], body[i], 1)
            self.changed = next(ln.strip() for ln in body[i].split("\n") if re.search(r"\blog\.(warn|trace|fatal)\(", ln))
        return body

    def noise(self, area):
        r = self.r
        vs = ["p", "q", "s", "t", "u", "w", "k", "m", "n", "h"]
        r.shuffle(vs)
        pool = [
            lambda v: "String %s = in.get(%s);" % (v, '"%s%s"' % (r.choice(WORDS), r.choice(WORDS).capitalize())),
            lambda v: "out.put(\"%s\", %s);" % (r.choice(WORDS), v),
            lambda v: "int %s = %d;" % (v, r.randint(0, 99)),
            lambda v: "List<Object> %s = dao.select(%s, in);" % (v, self.xml_id(area, "find")),
            lambda v: "int %s = dao.update(%s, in);" % (v, self.xml_id(area, "save")),
            lambda v: "dao.insert(%s, in);" % self.xml_id(area, "add"),
            lambda v: "log.info(\"%s\");" % r.choice(WORDS),
            lambda v: "StringBuilder %s = new StringBuilder();" % v,
            lambda v: "if (in.has(\"%s\")) {\n    out.put(\"%s\", \"%s\");\n}" % (r.choice(WORDS), r.choice(WORDS), r.choice(WORDS)),
            lambda v: "for (int %s = 0; %s < %d; %s++) {\n    out.add(%s);\n}" % (v, v, r.randint(2, 9), v, v),
            lambda v: "Object %s = in.raw(%d);" % (v, r.randint(0, 9)),
            lambda v: "while (in.next()) {\n    out.count();\n}",
            lambda v: "%s %s = new %s();" % ((lambda d: (d, v, d))(r.choice(self.dtos))),
            lambda v: "out.set(\"%s\", in.get(\"%s\"));" % (r.choice(WORDS), r.choice(WORDS)),
            lambda v: "Thread.sleep(%d);" % r.randint(1, 50),
            lambda v: "double %s = Math.max(%d, %d);" % (v, r.randint(0, 9), r.randint(0, 9)),
        ]
        n = r.randint(3, 9)
        return [r.choice(pool)(vs[i % len(vs)] + str(i)) for i in range(n)] + ["return null;"]


def _method(name, body):
    ind = "\n".join("        " + ln for s in body for ln in s.split("\n"))
    return "    public Object %s(Bag in, Bag out) throws Exception {\n%s\n    }\n" % (name, ind)


def generate(dest, manifest_path, seed=20261205, per_family=14, n_noise=160):
    g = Gen(seed)
    r = g.r
    os.makedirs(dest, exist_ok=True)
    classes = {}  # (area, cls) -> [(method, body)]
    truth = {"families": {}, "members": []}
    for fam, stmts in FAMILIES.items():
        slots = []
        for s in stmts:
            for k in re.findall(r"\{(\w+)\}", s):
                if k in SLOT_TYPE:
                    slots.append(SLOT_TYPE[k])
        folded = []
        prev = None
        for s in stmts:
            if s != prev:
                folded += [SLOT_TYPE[k] for k in re.findall(r"\{(\w+)\}", s) if k in SLOT_TYPE]
            prev = s
        truth["families"][fam] = {"statements": stmts, "slots": slots, "slots_folded": folded}
        vs = list(VARIATIONS[:per_family])
        while len(vs) < per_family:
            vs.append("names")
        for k, var in enumerate(vs):
            area = AREAS[(k + r.randint(0, 7)) % len(AREAS)]
            cls = "Unit%s%d" % (_name(r, 1), r.randint(1, 99))
            mname = "op%s%s%d" % (fam, _name(r, 1), k)
            classes.setdefault((area, cls), []).append((mname, g.member(fam, area, var)))
            truth["members"].append({"family": fam, "variation": var, "changed": g.changed,
                                     "type_fqn": "org.sample.app.%s.%s" % (area, cls), "method": mname})
    for k in range(n_noise):
        area = r.choice(AREAS)
        cls = "Unit%s%d" % (_name(r, 1), r.randint(1, 99))
        classes.setdefault((area, cls), []).append(("misc%s%d" % (_name(r, 1), k), g.noise(area)))
    base = os.path.join(dest, "src", "main", "java", "org", "sample", "app")
    for (area, cls), ms in sorted(classes.items()):
        d = os.path.join(base, area)
        os.makedirs(d, exist_ok=True)
        src = ["package org.sample.app.%s;" % area, "",
               "import java.util.*;", "import ext.lib.Bag;", "import ext.lib.Dao;", "import ext.lib.Log;",
               "import org.sample.app.common.*;", "",
               "public class %s {" % cls,
               "    private Dao dao;", "    private Log log;", "    private Helper helper;", ""]
        for mname, body in ms:
            src.append(_method(mname, body))
        src.append("}")
        with open(os.path.join(d, cls + ".java"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(src) + "\n")
    cd = os.path.join(base, "common")
    os.makedirs(cd, exist_ok=True)
    for dto in g.dtos:
        with open(os.path.join(cd, dto + ".java"), "w", encoding="utf-8") as fh:
            fh.write("package org.sample.app.common;\n\npublic class %s {\n    private String code;\n    private String name;\n"
                     "    public String getCode() { return code; }\n    public void setCode(String v) { this.code = v; }\n"
                     "    public String getName() { return name; }\n    public void setName(String v) { this.name = v; }\n}\n" % dto)
    hm = "".join("    public Rec01 %s(Object v) { return null; }\n" % m for m in sorted(g.helper_methods))
    with open(os.path.join(cd, "Helper.java"), "w", encoding="utf-8") as fh:
        fh.write("package org.sample.app.common;\n\npublic class Helper {\n%s}\n" % hm)
    rd = os.path.join(dest, "src", "main", "resources", "query")
    os.makedirs(rd, exist_ok=True)
    for area in AREAS:
        with open(os.path.join(rd, area + ".xml"), "w", encoding="utf-8") as fh:
            fh.write('<?xml version="1.0" encoding="UTF-8"?>\n<queries ns="%s">\n' % area)
            for q in sorted(g.xml[area]):
                fh.write('  <query id="%s">SELECT 1</query>\n' % q)
            fh.write("</queries>\n")
    truth["seed"] = seed
    data = json.dumps(truth, ensure_ascii=False, indent=1, sort_keys=True)
    os.makedirs(os.path.dirname(os.path.abspath(manifest_path)), exist_ok=True)
    with open(manifest_path, "w", encoding="utf-8") as fh:
        fh.write(data)
    sha = hashlib.sha256(data.encode("utf-8")).hexdigest()
    with open(manifest_path + ".sha256", "w") as fh:
        fh.write(sha + "\n")
    return truth, sha
