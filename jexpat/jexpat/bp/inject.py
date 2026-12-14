"""2단계 합성 정답 코퍼스. 지어낸 외부 라이브러리(ext.lib.*)만 쓴다. 특정 프레임워크를 흉내 내지 않는다.

- 행위 가족 10개 × 12개(B6A·B6B는 호출 하나만 다른 갈래 짝). 가족마다 '부르는 순서'가 정해져 있다.
- B7(0.5.0): 구성원 절반에만 호출 2개짜리 구간(OPTIONAL)이 중간에 더 있다 → 갈래로 나뉘지 않고 한 주 관용구여야 함(BP-9).
- 구성원 변형:
    plain  그대로
    extra  관계없는 문장 1개 끼움                 → 같은 주 관용구여야 함(BP-1)
    expr   선언과 대입을 두 문장으로 나눔(모양만 바뀜) → 같은 주 관용구여야 함(BP-1)
    wrap   전체를 try/catch로 감쌈                → 같은 주 관용구여야 함(BP-1)
    swap   업무 호출 두 개의 순서를 바꿈            → 다른 주 관용구여야 함(BP-2)
- B4와 B4i, B5와 B5i는 부르는 순서는 같고 코드 모양만 다르다(임시 변수 vs 한 줄 중첩) → 1단계는 따로, 2단계는 병합 후보(BP-5).
- 모든 메서드(잡음 포함)에 일정 확률로 Audit.trace(…)와 log.debug(…)를 아무 위치에나 끼운다 → 공통 관심사(BP-3).
- 정답표는 코퍼스 폴더 밖에 쓴다(도구는 읽지 않는다).
"""
import hashlib
import json
import os
import random
import re

AREAS = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel"]
FAMILIES = {
    "B1": ["Conn c = Conn.open({STR});",
           "Packet p = c.packet({STR});",
           "p.put({STR}, in.get({STR}));",
           "Packet r = c.send(p);",
           "if (!r.ok()) {\n    throw new IllegalStateException(r.msg());\n}",
           "out.put({STR}, r.body());",
           "c.close();",
           "return r;"],
    "B2": ["List<Object> rows = store.find({STR}, in.get({STR}));",
           "int n = 0;",
           "for (Object row : rows) {\n    n += fmt.size(row);\n}",
           "out.put({STR}, n);",
           "out.mark({STR});",
           "return rows;"],
    "B3": ["Object rec = store.load({STR}, in.get({STR}));",
           "if (rec == null) {\n    return null;\n}",
           "store.lock(rec);",
           "int k = store.save({STR}, rec);",
           "store.unlock(rec);",
           "out.put({STR}, k);",
           "return rec;"],
    "B4": ["int lim = {NUM};",
           "String a = in.get({STR});",
           "String b = fmt.trim(a);",
           "Object c = store.pick({STR}, b);",
           "String d = fmt.text(c);",
           "out.put({STR}, d);",
           "out.flag({STR});",
           "return d;"],
    "B4i": ["int lim = {NUM};",
            "String d = fmt.text(store.pick({STR}, fmt.trim(in.get({STR}))));",
            "out.put({STR}, d);",
            "out.flag({STR});",
            "return d;"],
    "B5": ["Object a = store.head({STR});",
           "Object b = fmt.wrap(a);",
           "Object c = fmt.seal(b);",
           "store.push({STR}, c);",
           "out.mark({STR});",
           "return c;"],
    "B5i": ["Object c = fmt.seal(fmt.wrap(store.head({STR})));",
            "store.push({STR}, c);",
            "out.mark({STR});",
            "return c;"],
    # 갈래 짝: 한 호출(packetA / packetB)만 다르다. 1단계·묶기에서는 한 덩어리가 되기 쉬우므로 2단계 갈래 나누기로 갈려야 한다(BP-8).
    "B6A": ["Conn c = Conn.open({STR});",
            "Packet p = c.packetA({STR});",
            "p.put({STR}, in.get({STR}));",
            "Packet r = c.send(p);",
            "out.put({STR}, r.body());",
            "c.close();",
            "return r;"],
    "B6B": ["Conn c = Conn.open({STR});",
            "Packet p = c.packetB({STR});",
            "p.put({STR}, in.get({STR}));",
            "Packet r = c.send(p);",
            "out.put({STR}, r.body());",
            "c.close();",
            "return r;"],
    # 선택 구간 가족: '{OPT}' 자리에 구성원 절반만 OPTIONAL을 넣는다
    "B7": ["Conn c = Conn.open({STR});",
           "Object h = store.head({STR});",
           "String a = fmt.trim(in.get({STR}));",
           "Object v = store.pick({STR}, a);",
           "store.lock(v);",
           "{OPT}",
           "int k = store.save({STR}, v);",
           "store.unlock(v);",
           "out.put({STR}, k);",
           "out.flag({STR});",
           "c.close();",
           "return v;"],
}
OPTIONAL = {"B7": ["store.verify({STR}, v);", "out.note({STR});"]}
BRANCH = [("B6A", "B6B")]
# 호출이 없는 준비 문장. 1단계가 가족을 패턴으로 묶을 만큼 메서드를 길게 하려고 모든 가족 앞에 붙인다(이벤트는 생기지 않음).
FILLER = ["int f1 = {NUM};", "boolean f2 = false;", "long f3 = {NUM}L;", "double f4 = {NUM}.5;", "char f5 = 'x';"]
GROUP = {"B4": "G4", "B4i": "G4", "B5": "G5", "B5i": "G5"}
# swap: 바꿀 두 문장 번호(둘 다 업무 호출이 있고, 바꿔도 호출 순서만 달라지는 것)
SWAP = {"B1": (5, 6), "B2": (3, 4), "B3": (2, 3), "B4": (5, 6), "B5": (3, 4)}
VARIATIONS = ["plain"] * 4 + ["extra"] * 2 + ["expr"] * 2 + ["wrap"] * 2 + ["swap"] * 2
EXTRAS = ["int z = {NUM};", "String note = String.valueOf({NUM});", "boolean ok0 = true;", "long t0 = {NUM}L;"]
INJECT = [("Audit.trace({STR});", 0.35, "FW:Audit.trace"), ("log.debug({STR});", 0.3, "FW:Log.debug")]
WORDS = ["acct", "addr", "amt", "bal", "bank", "bill", "card", "cust", "date", "dept", "fee", "item", "limit",
         "memo", "name", "note", "ord", "pay", "plan", "qty", "rate", "ref", "seq", "stat", "tax", "tel", "term"]


class Gen:
    def __init__(self, seed):
        self.r = random.Random(seed)

    def fill(self, s):
        r = self.r

        def rep(m):
            k = m.group(1)
            if k == "STR":
                return '"%s%s"' % (r.choice(WORDS), r.randint(1, 999))
            if k == "NUM":
                return str(r.randint(1, 999))
            return m.group(0)
        return re.sub(r"\{(\w+)\}", rep, s)

    def inject(self, body, start=0):
        """공통 관심사 호출을 처리 문장 사이 아무 위치(준비 문장 뒤 ~ 마지막 return 앞)에 끼운다. 반환: 끼운 것 목록."""
        got = []
        for stmt, p, label in INJECT:
            if self.r.random() < p:
                at = self.r.randint(min(start, len(body) - 1), len(body) - 1)
                body.insert(at, self.fill(stmt))
                got.append(label)
        return got

    def member(self, fam, var, opt=False):
        r = self.r
        stm = []
        for s in FAMILIES[fam]:
            if s == "{OPT}":
                stm += OPTIONAL[fam] if opt else []
            else:
                stm.append(s)
        body = [self.fill(s) for s in FILLER + stm]
        if var == "swap":
            i, j = (x + len(FILLER) for x in SWAP[fam])
            body[i], body[j] = body[j], body[i]
        elif var == "extra":
            body.insert(r.randint(len(FILLER), len(body) - 1), self.fill(r.choice(EXTRAS)))
        elif var == "expr":
            for k, s in enumerate(body):
                m = re.match(r"^([A-Za-z<>]+) (\w+) = (.+);$", s)
                if m and "(" in m.group(3):
                    body[k:k + 1] = ["%s %s = null;" % (m.group(1), m.group(2)) if m.group(1)[0].isupper()
                                     else "%s %s = 0;" % (m.group(1), m.group(2)), "%s = %s;" % (m.group(2), m.group(3))]
                    break
        elif var == "wrap":
            inner = "\n".join("    " + ln for s in body for ln in s.split("\n"))
            body = ["try {\n%s\n} catch (Exception e) {\n    throw new RuntimeException(e);\n}" % inner]
        return body

    def noise(self):
        r = self.r
        pool = [
            lambda: "Object q%d = store.%s%s({STR});" % (r.randint(0, 99), r.choice(WORDS), r.choice(WORDS).capitalize()),
            lambda: "out.%s%s({STR});" % (r.choice(WORDS), r.choice(WORDS).capitalize()),
            lambda: "String s%d = fmt.%s(in.get({STR}));" % (r.randint(0, 99), r.choice(WORDS)),
            lambda: "int n%d = {NUM};" % r.randint(0, 99),
            lambda: "if (in.has({STR})) {\n    out.put({STR}, {NUM});\n}",
            lambda: "for (int i = 0; i < {NUM}; i++) {\n    out.%s(i);\n}" % r.choice(WORDS),
            lambda: "Conn k%d = Conn.open({STR});" % r.randint(0, 99),
            lambda: "store.%s({STR});" % r.choice(WORDS),
        ]
        return [self.fill(r.choice(pool)()) for _ in range(r.randint(3, 8))] + ["return null;"]


def _method(name, body):
    ind = "\n".join("        " + ln for s in body for ln in s.split("\n"))
    return "    public Object %s(Bag in, Bag out) throws Exception {\n%s\n    }\n" % (name, ind)


def generate(dest, manifest_path, seed=20261209, per_family=12, n_noise=150):
    g = Gen(seed)
    r = g.r
    classes = {}
    truth = {"families": {k: {"statements": v, "group": GROUP.get(k, k)} for k, v in FAMILIES.items()},
             "members": [], "concerns": sorted({x[2] for x in INJECT}), "branches": BRANCH,
             "optional": sorted(OPTIONAL), "seed": seed}
    for fam in FAMILIES:
        vs = list(VARIATIONS[:per_family])
        if fam not in SWAP:
            vs = ["plain" if v == "swap" else v for v in vs]
        for k, var in enumerate(vs):
            area = AREAS[(k + r.randint(0, 7)) % len(AREAS)]
            cls = "Svc%s%d" % (r.choice(WORDS).capitalize(), r.randint(1, 99))
            mname = "do%s%s%d" % (fam, r.choice(WORDS).capitalize(), k)
            opt = fam in OPTIONAL and k % 2 == 1
            body = g.member(fam, var, opt)
            inj = g.inject(body, 0 if var == "wrap" else len(FILLER))
            classes.setdefault((area, cls), []).append((mname, body))
            truth["members"].append({"family": fam, "variation": var, "injected": inj, "optional": opt,
                                     "type_fqn": "org.sample.app.%s.%s" % (area, cls), "method": mname})
    for k in range(n_noise):
        area = r.choice(AREAS)
        cls = "Svc%s%d" % (r.choice(WORDS).capitalize(), r.randint(1, 99))
        body = g.noise()
        g.inject(body)
        classes.setdefault((area, cls), []).append(("misc%s%d" % (r.choice(WORDS).capitalize(), k), body))
    base = os.path.join(dest, "src", "main", "java", "org", "sample", "app")
    for (area, cls), ms in sorted(classes.items()):
        d = os.path.join(base, area)
        os.makedirs(d, exist_ok=True)
        src = ["package org.sample.app.%s;" % area, "", "import java.util.*;",
               "import ext.lib.Audit;", "import ext.lib.Bag;", "import ext.lib.Conn;", "import ext.lib.Fmt;",
               "import ext.lib.Log;", "import ext.lib.Packet;", "import ext.lib.Store;", "",
               "public class %s {" % cls, "    private Store store;", "    private Fmt fmt;", "    private Log log;", ""]
        for mname, body in ms:
            src.append(_method(mname, body))
        src.append("}")
        with open(os.path.join(d, cls + ".java"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(src) + "\n")
    data = json.dumps(truth, ensure_ascii=False, indent=1, sort_keys=True)
    os.makedirs(os.path.dirname(os.path.abspath(manifest_path)), exist_ok=True)
    with open(manifest_path, "w", encoding="utf-8") as fh:
        fh.write(data)
    sha = hashlib.sha256(data.encode("utf-8")).hexdigest()
    with open(manifest_path + ".sha256", "w") as fh:
        fh.write(sha + "\n")
    return truth, sha
