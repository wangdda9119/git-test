"""3단계 합성 정답 코퍼스. 지어낸 이름(ext.lib.*, org.sample.app.*)만 쓴다. 특정 프레임워크를 흉내 내지 않는다.

- 모듈 = 한 업무영역 안에서 클래스 여러 개를 함께 쓰는 거래 묶음(정답 작업 묶음). 모듈마다 거래(진입 메서드) 3개.
- 줄기 가족 3종(가족마다 모듈 4개 × 거래 3개 = 줄기 12개, 정답 연계 패턴 3개):
    F1  Ctl → Svc(인터페이스) → SvcImpl → Dao → 쿼리 XML     (일부 거래는 Dao 메서드를 2개 부름: 모양은 같아야 함)
    F2  Ctl → Biz → Dao 2개 → 쿼리 XML 2곳
    F3  XML에 클래스 이름이 적힌 Job → Dao → 쿼리 XML
- 모든 거래가 여러 영역에서 함께 쓰는 Util을 부르고, 모든 Dao가 공용 코드 조회 XML(CodeSql.xml)을 쓴다
  → 작업 묶음을 잇는 데 쓰이면 안 됨(공유 자원).
- 모든 Dao가 항목 이름(FIELD_k, 몇 개를 되풀이)으로 값을 꺼낸다. 항목 이름은 공용 항목 정의 XML에 있다 → 키 접근으로 보고 잇지 않아야 함.
- 진입점 근거·화면(LP-6): F1·F2 진입 메서드에 지어낸 @Route(클래스 경로 + 메서드 경로)를 달고, 화면(JSP)에서 앞 거래 2개의 주소를 부른다.
  F3은 첫 Job 이름을 화면(JS)에서 부른다. 없는 주소·이름도 하나씩 섞는다. 모듈마다 아무도 부르지 않고 근거도 없는 메서드를 하나 둔다.
- F4(0.5.0): 거래마다 클래스 하나가 소스 밖 상위 타입(ext.lib.BaseTask)을 상속하고 직접 쿼리 XML을 쓴다. 클래스 이름 끝 단어는
  거래마다 제각각(같은 끝 단어가 2개씩) → 이름 끝 단어로만 표지를 정하면 패턴이 갈려 정답 패턴이 안 생겨야 하고(음성 대조),
  기본 표지 규칙(역할·상위 타입 중 많은 쪽)에서는 한 패턴이 되어야 함.
- 데이터 항목(LP-7): 거래가 닿는 메서드가 꺼내는 항목 이름(FIELD_k)을 정답표에 적는다.
- 정답표는 코퍼스 폴더 밖에 쓴다(도구는 읽지 않는다).
"""
import hashlib
import json
import os
import random

AREAS = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel"]
WORDS = ["Acct", "Addr", "Bal", "Bank", "Bill", "Card", "Cust", "Dept", "Fee", "Item", "Limit", "Memo", "Note",
         "Ord", "Pay", "Plan", "Rate", "Ref", "Stat", "Tax", "Term", "Loan", "Fund", "Gift"]
FIELDS = ["FIELD_%02d" % i for i in range(30)]
CODE_XML = "src/main/resources/sql/common/CodeSql.xml"
PKG = "org.sample.app"
IMPORTS = ["import ext.lib.Bag;", "import ext.lib.Db;"]


class Gen:
    def __init__(self, seed):
        self.r = random.Random(seed)
        self.files = {}      # 상대 경로 → 내용
        self.qno = 0
        self.codes = []      # 모든 모듈이 함께 쓰는 코드 조회 쿼리(여러 영역 공유 XML)
        self.keys = {}       # 메서드 이름 → 꺼내는 항목 이름

    def qid(self, area):
        self.qno += 1
        return "Q_%s_%04d" % (area.upper(), self.qno)

    def java(self, area, cls, body, kind="class", extra_imports=(), ext="", pre=None):
        src = ["package %s.%s;" % (PKG, area), ""] + IMPORTS + list(extra_imports) + [""]
        if pre:
            src.append(pre)
        src.append("public %s %s%s {" % (kind, cls, ext))
        src += body
        src.append("}")
        self.files["src/main/java/%s/%s/%s.java" % (PKG.replace(".", "/"), area, cls)] = "\n".join(src) + "\n"
        return "%s.%s.%s" % (PKG, area, cls)

    def sqlxml(self, area, name, ids):
        p = "src/main/resources/sql/%s/%s.xml" % (area, name)
        self.files[p] = "<?xml version=\"1.0\"?>\n<sqls>\n" + "".join(
            "  <query id=\"%s\">select 1</query>\n" % q for q in ids) + "</sqls>\n"
        return p

    def dao_method(self, name, q):
        r = self.r
        keys = r.sample(FIELDS, 2)
        self.keys[name] = keys
        self.qno += 1
        code = "Q_CODE_%04d" % self.qno
        self.codes.append(code)
        return ["    public Object %s(Bag in) {" % name,
                "        String a = in.get(\"%s\");" % keys[0],
                "        String b = in.get(\"%s\");" % keys[1],
                "        db.query(\"%s\", a);" % code,
                "        return db.query(\"%s\", a, b);" % q,
                "    }"]


UTIL = "%s.common.Util" % PKG
SUFFIX = ["Regi", "Lst", "Revo", "Inqr", "Updt", "Cncl"]  # F4: 거래마다 다른 끝 단어(같은 것 2개씩)


def _util_call():
    return "        Util.mark(in);"


def module(g, fam, mno, area, truth):
    r = g.r
    w = r.choice(WORDS) + str(mno)
    tx = ["%s%d" % (r.choice(["find", "save", "list", "drop"]), k) for k in range(3)]
    imp = ["import %s;" % UTIL]
    classes, xmls, entries = [], [], []
    keys = {}  # 진입 메서드 → 정답 데이터 항목
    if fam == "F4":
        qs = {t: g.qid(area) for t in tx}
        x = g.sqlxml(area, w + "TaskSql", [qs[t] for t in tx])
        xmls = [x]
        for k, t in enumerate(tx):
            suf = SUFFIX[((mno - 1) * 3 + k) // 2 % len(SUFFIX)]
            cn = w + t.capitalize() + suf
            ks = r.sample(FIELDS, 2)
            cj = g.java(area, cn, ["    private Db db;", "    @Override", "    public Object run(Bag in) {", _util_call(),
                                   "        String a = in.get(\"%s\");" % ks[0], "        String b = in.get(\"%s\");" % ks[1],
                                   "        return db.query(\"%s\", a, b);" % qs[t], "    }"],
                        extra_imports=imp + ["import ext.lib.BaseTask;"], ext=" extends BaseTask")
            entries.append((cj, "run"))
            keys[(cj, "run")] = ks
    elif fam == "F1":
        qs = {t: [g.qid(area) for _ in range(2)] for t in tx}
        x = g.sqlxml(area, w + "Sql", [q for t in tx for q in qs[t]])
        dao = []
        for t in tx:
            dao += g.dao_method(t + "A", qs[t][0]) + g.dao_method(t + "B", qs[t][1])
        cd = g.java(area, w + "Dao", ["    private Db db;"] + dao)
        cs = g.java(area, w + "Svc", ["    Object %s(Bag in);" % t for t in tx], kind="interface")
        impl = []
        for k, t in enumerate(tx):
            impl += ["    public Object %s(Bag in) {" % t, "        Object o = dao.%sA(in);" % t]
            if k == 0:  # 첫 거래만 Dao 메서드 2개(모양은 같아야 함)
                impl += ["        dao.%sB(in);" % t]
            impl += ["        return o;", "    }"]
        ci = g.java(area, w + "SvcImpl", ["    private %sDao dao;" % w] + impl, ext=" implements %sSvc" % w)
        ctl = []
        for t in tx:
            ctl += ['    @Route("/%s.act")' % t, "    public Object handle%s(Bag in) {" % t.capitalize(), _util_call(),
                    "        return svc.%s(in);" % t, "    }"]
        cc = g.java(area, w + "Ctl", ["    private %sSvc svc;" % w] + ctl, extra_imports=imp + ["import ext.lib.Route;"],
                    pre='@Route("/%s/%s")' % (area, w.lower()))
        classes = [cc, cs, ci, cd]
        xmls = [x]
        entries = [(cc, "handle%s" % t.capitalize()) for t in tx]
        for k, t in enumerate(tx):
            keys[entries[k]] = g.keys[t + "A"] + (g.keys[t + "B"] if k == 0 else [])
    elif fam == "F2":
        q1 = {t: g.qid(area) for t in tx}
        q2 = {t: g.qid(area) for t in tx}
        x1 = g.sqlxml(area, w + "ReadSql", [q1[t] for t in tx])
        x2 = g.sqlxml(area, w + "WriteSql", [q2[t] for t in tx])
        d1 = g.java(area, w + "ReadDao", ["    private Db db;"] + [ln for t in tx for ln in g.dao_method(t + "R", q1[t])])
        d2 = g.java(area, w + "WriteDao", ["    private Db db;"] + [ln for t in tx for ln in g.dao_method(t + "W", q2[t])])
        biz = []
        for t in tx:
            biz += ["    public Object %s(Bag in) {" % t, "        Object o = rd.%sR(in);" % t,
                    "        wd.%sW(in);" % t, "        return o;", "    }"]
        cb = g.java(area, w + "Biz", ["    private %sReadDao rd;" % w, "    private %sWriteDao wd;" % w] + biz)
        ctl = []
        for t in tx:
            ctl += ['    @Route("/%s.act")' % t, "    public Object handle%s(Bag in) {" % t.capitalize(), _util_call(),
                    "        return biz.%s(in);" % t, "    }"]
        cc = g.java(area, w + "Ctl", ["    private %sBiz biz;" % w] + ctl, extra_imports=imp + ["import ext.lib.Route;"],
                    pre='@Route("/%s/%s")' % (area, w.lower()))
        classes = [cc, cb, d1, d2]
        xmls = [x1, x2]
        entries = [(cc, "handle%s" % t.capitalize()) for t in tx]
        for k, t in enumerate(tx):
            keys[entries[k]] = g.keys[t + "R"] + g.keys[t + "W"]
    else:  # F3: 모듈의 거래마다 Job 클래스 하나, 이름이 XML에 적혀 있음. Dao·쿼리 XML은 모듈이 함께 씀
        qs = {t: g.qid(area) for t in tx}
        x = g.sqlxml(area, w + "JobSql", [qs[t] for t in tx])
        cd = g.java(area, w + "JobDao", ["    private Db db;"] + [ln for t in tx for ln in g.dao_method(t, qs[t])])
        classes = [cd]
        xmls = [x]
        for t in tx:
            jc = w + t.capitalize() + "Job"
            cj = g.java(area, jc, ["    private %sJobDao dao;" % w,
                                   "    public Object execute(Bag in) {", _util_call(),
                                   "        return dao.%s(in);" % t, "    }"], extra_imports=imp)
            dx = "src/main/resources/job/%s/%s.xml" % (area, jc)
            g.files[dx] = "<?xml version=\"1.0\"?>\n<job>\n  <class>%s</class>\n</job>\n" % cj
            classes.append(cj)
            entries.append((cj, "execute", dx))
            keys[(cj, "execute")] = g.keys[t]
    # 화면: 거래 3개 중 앞 2개만 화면에서 부른다(셋째는 애너테이션 근거만). 없는 주소 하나를 섞는다(맞으면 안 됨)
    screen = {}
    if fam == "F4":
        pass
    elif fam in ("F1", "F2"):
        sp = "src/main/webapp/%s/%s.jsp" % (area, w)
        g.files[sp] = "<html><body>\n" + "".join(
            '<form action="${ctx}/%s/%s/%s.act?mode=1"></form>\n' % (area, w.lower(), t) for t in tx[:2]) + \
            '<a href="${ctx}/%s/%s/none%d.act">x</a>\n</body></html>\n' % (area, w.lower(), mno)
        for t in tx[:2]:
            screen[(entries[tx.index(t)][0], "handle%s" % t.capitalize())] = [sp]
    else:
        sp = "src/main/webapp/js/%s_%s.js" % (area, w.lower())
        cj0 = entries[0][0]
        g.files[sp] = "function go() {\n  call('%s.run', {});\n  call('Nope%d.run', {});\n}\n" % (cj0.rsplit(".", 1)[-1], mno)
        screen[(cj0, "execute")] = [sp]
    # 근거 없는 진입점: 어디서도 부르지 않고 애너테이션·선언·화면이 없는 메서드
    oc = g.java(area, w + "Old", ["    public Object legacy%d(Bag in) {" % mno, _util_call(), "        return keep(in);", "    }",
                                  "    private Object keep(Bag in) {", "        return in;", "    }"], extra_imports=imp)
    truth.setdefault("dead", []).append({"type_fqn": oc, "method": "legacy%d" % mno})
    for e in entries:
        if fam == "F3":
            cj, mname, dx = e
            cls = [cj, classes[0]]
            xs = [xmls[0], dx]
        elif fam == "F4":
            cj, mname = e
            cls = [cj]
            xs = list(xmls)
        else:
            cj, mname = e
            cls = list(classes)
            xs = list(xmls)
        truth["entries"].append({"type_fqn": cj, "method": mname, "family": fam, "module": "%s-%d" % (fam, mno),
                                 "classes": sorted(cls), "xml": sorted(xs), "screens": screen.get((cj, mname), []),
                                 "items": sorted(set(keys.get((cj, mname), [])))})


def generate(dest, manifest_path, seed=20261210, modules=4):
    g = Gen(seed)
    r = g.r
    truth = {"entries": [], "families": ["F1", "F2", "F3", "F4"], "shared_classes": [UTIL], "shared_xml": [CODE_XML], "seed": seed,
             "key_xml": "src/main/resources/fields/fields.xml"}
    g.files["src/main/java/%s/common/Util.java" % PKG.replace(".", "/")] = (
        "package %s.common;\n\nimport ext.lib.Bag;\n\npublic class Util {\n"
        "    public static void mark(Bag in) {\n        in.touch();\n    }\n}\n" % PKG)
    g.files[truth["key_xml"]] = "<?xml version=\"1.0\"?>\n<fields>\n" + "".join(
        "  <field id=\"%s\" len=\"10\"/>\n" % f for f in FIELDS) + "</fields>\n"
    mno = 0
    for fam in truth["families"]:
        for _ in range(modules):
            mno += 1
            module(g, fam, mno, AREAS[(mno + r.randint(0, 7)) % len(AREAS)], truth)
    g.files[CODE_XML] = "<?xml version=\"1.0\"?>\n<sqls>\n" + "".join(
        "  <query id=\"%s\">select 1</query>\n" % q for q in g.codes) + "</sqls>\n"
    # 잡음: 서로 조금 부르는 클래스들(진입점이 되어도 정답 비교에는 쓰지 않음)
    for k in range(20):
        area = r.choice(AREAS)
        cls = "Misc%s%d" % (r.choice(WORDS), k)
        g.java(area, cls, ["    public int a%d(int x) {" % k, "        return b%d(x) + 1;" % k, "    }",
                           "    private int b%d(int x) {" % k, "        return x * %d;" % r.randint(2, 9), "    }"])
    for p, txt in sorted(g.files.items()):
        fp = os.path.join(dest, p)
        os.makedirs(os.path.dirname(fp), exist_ok=True)
        with open(fp, "w", encoding="utf-8") as fh:
            fh.write(txt)
    data = json.dumps(truth, ensure_ascii=False, indent=1, sort_keys=True)
    os.makedirs(os.path.dirname(os.path.abspath(manifest_path)), exist_ok=True)
    with open(manifest_path, "w", encoding="utf-8") as fh:
        fh.write(data)
    sha = hashlib.sha256(data.encode("utf-8")).hexdigest()
    with open(manifest_path + ".sha256", "w") as fh:
        fh.write(sha + "\n")
    return truth, sha
