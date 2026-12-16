"""추가 분석 합성 정답 대조(selftest).

어느 실제 코드에도 맞추지 않은 가짜 프로젝트를 만들고, 심어 둔 정답과 결과를 맞춘다.
태그 이름·애너테이션 이름·패키지 이름은 일부러 흔하지 않은 것을 쓴다(특정 프레임워크에 기대지 않는지 보려고).

AS-T1 SQL 찾기: 심은 SQL을 찾은 비율(재현율) / 심은 '사람 문장'을 SQL로 잘못 본 수
AS-T2 테이블·동작: 찾은 SQL의 테이블·C/R/U/D가 정답과 같은 비율
AS-T3 메서드 잇기: SQL이 정답 메서드와 이어진 비율(XML 값 연결, 이웃 요소 이름표, 메서드 안, 상수 사용)
AS-T4 진입점 CRUD: 진입점별 테이블·동작이 정답과 같은 비율
AS-T5 라이브러리: jar 사용 파일 수·버전, 빌드 설정 버전 치환, groupId 일치
AS-T6 복잡도: 순환 복잡도·최대 중첩이 정답과 같은 비율
AS-T7 닿지 않는 코드: 심은 미사용 메서드를 찾은 비율 / 근거 있는 메서드를 잘못 넣은 수
AS-T8 외부 연동: 심은 연동 지점(소켓·파일·IP·URL·DB 주소·경로)을 찾은 비율
AS-T9 약어 사전: 심은 조각→낱말 정답과 같은 비율 / 묶음 주석으로 낱말을 잘못 만든 수 / '항목명 : 값' 주석
AS-T3o 호출하는 곳을 못 찾은 SQL이 심은 1개와 정확히 같음
AS-T2s 소유자 이름(SCH.TB)이 붙은 테이블과 안 붙은 테이블을 하나로 셈
AS-X1 확장자가 xml이 아닌 XML 파일(내용으로 판별)에서, 앞에 주석이 붙은 SQL 찾기
AS-X2 같은 SQL 이름을 두 클래스가 쓸 때, 클래스와 이름이 같은 파일의 SQL로만 잇기
AS-X3 다른 요소의 글을 끼워 넣는 SQL(조각 끼워 넣기, 자식 요소로 시작) 테이블 찾기
AS-X4 SQL 요소 안에 든 별도 SQL(키 만들기 조회)을 바깥 SQL과 나눠 세기
AS-X5 인코딩 선언이 실제와 다른 XML의 한글 값을 바르게 읽고 기록하기
AS-X6 깨진 XML을 '부분 읽음'으로 기록하고 앞쪽 값은 살리기
AS-P1 팀이 더한 프로필(임의 확장자·패키지)을 표지 점수로 골라 적용하기
AS-P2 정의 파일 항목(id)을 같은 이름 클래스의 메서드와 잇고, 빠진 쪽(항목만·메서드만)을 세기
AS-P3 정의 파일의 구역별 필드 수 세기, 문자열로 부르는 레이아웃 파일 잇기, 텍스트 머리 주석 뽑기
AS-P4 표지가 모자라면(확장자만) 프로필을 고르지 않기
"""
import os
import shutil
import tempfile
import zipfile

N_STMT = 24
N_ONE = 12
QB = "res/qbook/cust.xml"
OPS = [("SELECT a.k, b.v FROM TB_A a JOIN TB_B b ON a.k = b.k WHERE a.k = #{k}", {("TB_A", "R"), ("TB_B", "R")}),
       ("INSERT INTO TB_C (k, v) VALUES (#{k}, #{v})", {("TB_C", "C")}),
       ("UPDATE TB_D SET v = #{v} WHERE k = #{k}", {("TB_D", "U")}),
       ("DELETE FROM TB_E WHERE k = #{k}", {("TB_E", "D")})]


def _w(root, rel, text, binary=False):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb" if binary else "w", **({} if binary else {"encoding": "utf-8"})) as fh:
        fh.write(text)


def generate(root):
    T = {"sql": {}, "units": {}, "nonsql": [], "crud": {}, "cc": {}, "dead": set(), "alive": set(), "ext": set(),
         "terms": {}}
    # --- XML SQL (태그 이름은 임의)
    L = ['<?xml version="1.0" encoding="UTF-8"?>', '<qbook space="cust">']
    line = 3
    for i in range(N_STMT):
        sql, tabs = OPS[i % 4]
        if i == 5:
            L.append('  <q key="cust.op%d">UPDATE TB_D SET v = 1' % i)
            L.append('    <when test="x">, w = #{w}</when> WHERE k = #{k}</q>')
            T["sql"][("XML", QB, line)] = {("TB_D", "U")}
            T["units"][("XML", QB, line)] = "op%d" % i
            line += 2
            continue
        if i == 6:
            sql = "SELECT * FROM TB_A WHERE ${col} = 1 AND ROWNUM &lt; 10"
            tabs = {("TB_A", "R")}
        L.append('  <q key="cust.op%d">%s</q>' % (i, sql))
        T["sql"][("XML", QB, line)] = tabs
        T["units"][("XML", QB, line)] = "op%d" % i
        line += 1
    L.append('  <note key="cust.memo">Select the right one from the list.</note>')
    L.append("</qbook>")
    _w(root, QB, "\n".join(L) + "\n")
    T["nonsql"].append("Select the right one from the list.")
    # --- XML SQL 2: 이름표가 SQL 요소 밖의 이웃 요소에 있는 꼴(파일 하나에 SQL 하나 / 묶음 파일)
    #     테이블 이름 앞에 소유자 이름이 붙은 것과 안 붙은 것을 섞는다(같은 테이블로 세야 함)
    for i in range(N_ONE):
        rel = "res/qset/ITM_RD_%02d.xml" % i
        tb = "APP.TB_M" if i % 2 == 0 else "TB_M"
        _w(root, rel, '<?xml version="1.0" encoding="UTF-8"?>\n<unit>\n  <code>ITM_RD_%02d</code>\n'
                      '  <body>SELECT m.x FROM %s m WHERE m.k = :k</body>\n</unit>\n' % (i, tb))
        T["sql"][("XML", rel, 4)] = {("TB_M", "R")}
        T["units"][("XML", rel, 4)] = "rd%d" % i
    _w(root, "res/qset/ITM_RD_99.xml", '<?xml version="1.0" encoding="UTF-8"?>\n<unit>\n  <code>ITM_RD_99</code>\n'
                                       '  <body>DELETE FROM TB_M WHERE k = :k</body>\n</unit>\n')
    T["sql"][("XML", "res/qset/ITM_RD_99.xml", 4)] = {("TB_M", "D")}
    T["orphan"] = {"res/qset/ITM_RD_99.xml"}
    E = ['<?xml version="1.0" encoding="UTF-8"?>', "<entries>"]
    for i in range(N_ONE):
        E += ["  <entry>", "    <code>ITM_WR_%02d</code>" % i,
              "    <body>UPDATE TB_N SET v = :v WHERE k = %d</body></entry>" % i]
        T["sql"][("XML", "res/qset/ITM_WR.xml", 5 + 3 * i)] = {("TB_N", "U")}
        T["units"][("XML", "res/qset/ITM_WR.xml", 5 + 3 * i)] = "wr%d" % i
    E.append("</entries>")
    _w(root, "res/qset/ITM_WR.xml", "\n".join(E) + "\n")
    M = ["package zz.item;", "", "import zz.core.Loader;", "", "public class ItemStore {",
         "    private Loader loader = new Loader();"]
    for i in range(N_ONE):
        M += ["    public Object rd%d(Object p) {" % i, '        return loader.load("ITM_RD_%02d", p);' % i, "    }",
              "    public Object wr%d(Object p) {" % i, '        return loader.load("ITM_WR_%02d", p);' % i, "    }"]
    M.append("}")
    _w(root, "src/zz/item/ItemStore.java", "\n".join(M) + "\n")
    _w(root, "src/zz/core/Loader.java", "package zz.core;\n\npublic class Loader {\n"
                                        "    public Object load(String id, Object p) {\n        return p;\n    }\n}\n")
    # --- 공용 실행기
    _w(root, "src/zz/core/Runner.java", """package zz.core;

public class Runner {
    public Object call(String key, Object p) {
        return p;
    }
}
""")
    # --- DAO: 키 문자열로 XML SQL 부르기(값 연결 규칙이 채택되도록 24곳)
    M = ["package zz.cust;", "", "import zz.core.Runner;", "", "public class CustStore {",
         "    private Runner runner = new Runner();"]
    for i in range(N_STMT):
        M.append("    public Object op%d(Object p) {" % i)
        M.append('        return runner.call("cust.op%d", p);' % i)
        M.append("    }")
    M.append("}")
    _w(root, "src/zz/cust/CustStore.java", "\n".join(M) + "\n")
    # --- 진입점(흔하지 않은 애너테이션)
    _w(root, "src/zz/cust/Gate.java", """package zz.cust;

public @interface Gate {
}
""")
    _w(root, "src/zz/cust/CustDesk.java", """package zz.cust;

public class CustDesk {
    private CustStore store = new CustStore();

    @Gate
    public Object handle(Object p) {
        store.op0(p);
        store.op1(p);
        store.op2(p);
        return store.op3(p);
    }

    @Gate
    public Object direct(Object p) {
        return new RawStore().save(p, 1);
    }
}
""")
    T["crud"]["handle"] = {("TB_A", "R"), ("TB_B", "R"), ("TB_C", "C"), ("TB_D", "U"), ("TB_E", "D")}
    T["crud"]["direct"] = {("TB_F", "U"), ("TB_G", "R"), ("TB_H", "R"), ("TB_K", "D")}
    T["alive"] |= {"handle", "direct", "save", "op0", "op1", "op2", "op3"}
    # --- 자바 안 SQL(결합·StringBuilder·상수) + 사람 문장
    _w(root, "src/zz/cust/RawStore.java", """package zz.cust;

import com.acme.util.Strs;
import org.other.Thing;

public class RawStore {
    static final String SQL_DEL = "DELETE FROM TB_K WHERE id = ?";

    public Object save(Object p, int id) {
        StringBuilder sb = new StringBuilder();
        sb.append("UPDATE TB_F SET a = ? ");
        sb.append("WHERE id = ").append(id);
        String q = "SELECT g.x FROM TB_G g, TB_H h " + "WHERE g.id = h.id AND g.n = '" + p + "'";
        String m1 = "Select the item.";
        String m2 = "delete token failed: {}";
        String m3 = "insert data : {}";
        String m4 = "update your profile";
        exec(SQL_DEL);
        exec(sb.toString());
        return exec(q + m1 + m2 + m3 + m4);
    }

    private Object exec(String s) {
        return s;
    }
}
""")
    T["sql"][("JAVA", "UPDATE")] = {("TB_F", "U")}
    T["sql"][("JAVA", "SELECT")] = {("TB_G", "R"), ("TB_H", "R")}
    T["sql"][("JAVA", "DELETE")] = {("TB_K", "D")}
    T["units"][("JAVA", "UPDATE")] = "save"
    T["units"][("JAVA", "SELECT")] = "save"
    T["units"][("JAVA", "DELETE")] = "save"
    T["nonsql"] += ["Select the item.", "delete token failed: {}", "insert data : {}", "update your profile"]
    T["alive"].add("exec")
    # --- 라이브러리: pom + jar
    _w(root, "pom.xml", """<?xml version="1.0"?>
<project xmlns="http://maven.apache.org/POM/4.0.0">
  <groupId>zz</groupId><artifactId>app</artifactId><version>9.9</version>
  <properties><acme.ver>1.2.3</acme.ver></properties>
  <dependencies>
    <dependency><groupId>com.acme</groupId><artifactId>acme-util</artifactId><version>${acme.ver}</version></dependency>
    <dependency><groupId>org.other</groupId><artifactId>other-core</artifactId><version>4.0</version></dependency>
  </dependencies>
  <build><plugins><plugin><artifactId>p</artifactId><dependencies>
    <dependency><groupId>x.plugin</groupId><artifactId>plug-dep</artifactId><version>1</version></dependency>
  </dependencies></plugin></plugins></build>
</project>
""")
    jp = os.path.join(root, "web/lib/acme-util-1.2.3.jar")
    os.makedirs(os.path.dirname(jp), exist_ok=True)
    with zipfile.ZipFile(jp, "w") as z:
        z.writestr("META-INF/MANIFEST.MF", "Manifest-Version: 1.0\nImplementation-Title: acme util\n"
                                           "Implementation-Version: 1.2.3\n")
        z.writestr("com/acme/util/Strs.class", b"\xca\xfe\xba\xbe")
        z.writestr("com/acme/util/inner/Pad.class", b"\xca\xfe\xba\xbe")
    # --- 복잡도(정답 계산 가능)
    _w(root, "src/zz/calc/Rules.java", """package zz.calc;

import com.acme.util.Strs;

public class Rules {
    public int grade(int a, int b) {
        int r = 0;
        if (a > 1 && b > 1) {
            for (int i = 0; i < a; i++) {
                if (i % 2 == 0) {
                    r++;
                }
            }
        } else if (a < 0) {
            r = -1;
        } else {
            r = 2;
        }
        return r;
    }
""" + "    public int many(int x) {\n        int r = 0;\n" + "".join(
        "        if (x == %d) { r += %d; }\n" % (k, k) for k in range(26)) + "        return r;\n    }\n}\n")
    T["cc"]["grade"] = (6, 3)  # if, &&, for, if, else-if → 1+5=6, 중첩 3
    T["cc"]["many"] = (27, 1)
    T["alive"] |= set()
    # --- 닿지 않는 코드
    _w(root, "src/zz/old/OldUtil.java", """package zz.old;

public class OldUtil {
    private int x;

    public int getX() {
        return x;
    }

    public int unusedA(int v) {
        int y = v * 2;
        return unusedB(y);
    }

    public int unusedB(int v) {
        int z = v + 1;
        return z;
    }
}
""")
    T["dead"] |= {"unusedA", "unusedB"}
    # --- 외부 연동
    _w(root, "src/zz/core/NetLink.java", """package zz.core;

import java.io.FileInputStream;
import java.net.Socket;

public class NetLink {
    @Gate2
    public void send(String msg) throws Exception {
        Socket s = new Socket("10.20.30.40", 7001);
        FileInputStream in = new FileInputStream("/data/upload/in.dat");
        String u = "http://ext.example.com/api";
        s.close();
        in.close();
    }
}
""")
    _w(root, "src/zz/core/Gate2.java", "package zz.core;\n\npublic @interface Gate2 {\n}\n")
    _w(root, "conf/app.properties", "# 설정\ndb.url=jdbc:oracle:thin:@dbhost:1521:ORCL\nupload.dir=/data/upload\n")
    T["ext"] = {("네트워크", "Socket"), ("파일", "FileInputStream"), ("IP 주소", "10.20.30.40"),
                ("URL 주소", "http://ext.example.com/api"), ("DB 접속 주소", "jdbc:oracle:thin:@dbhost:1521:ORCL"),
                ("파일 경로", "/data/upload")}
    T["alive"].add("send")
    # --- 약어 사전(주석 짝)
    _w(root, "src/zz/cust/CustInfo.java", """package zz.cust;

/**
 * 업무명 : 고객 정보
 */
public class CustInfo {
    private String fixRt1m; // 기본금리
    private String fixRt3m; // 기본금리
    private String fixRt6m; // 기본금리
    private String fixRt12m; // 기본금리
    private String fixRt24m; // 기본금리
    private String fixRt36m; // 기본금리
    private String rateLow; // 최저 금리
    private String rateHigh; // 최고 금리
    private String rateFix; // 고정 금리
    private String rateSpdA; // 가산 금리
    private String rateSpdB; // 우대 금리
    private String rateSpdC; // 특별 금리
    private String loanRate; // 대출 금리
    private String lowLimit; // 최저 한도
    private String highLimit; // 최고 한도
    private String custNo; // 고객번호
    private String custNm; // 고객명
    private String custAddr; // 고객주소
    private String ordNo; // 주문번호
    /** 주문일자 */
    private String ordDt;
    private String ordAmt; // 주문금액
    private String acctNo; // 계좌번호
    private String bankCd; // 은행코드
    private String brchCd; // 지점코드
    private String prodCd; // 상품코드
}
""")
    T["terms"] = {"cust": "고객", "no": "번호", "ord": "주문", "cd": "코드"}
    T["terms"]["rate"] = "금리"
    T["no_terms"] = {"fix", "rt", "spd"}  # spd는 rate와 늘 같이 나와 '금리'가 rate에만 남아야 함  # 한 주석을 여러 식별자가 함께 쓰는 경우: 근거 1개라 낱말로 보지 않음
    T["label"] = ("CustInfo", "고객 정보")  # '업무명 : 고객 정보' → 값 쪽
    _gen_xml_cases(root, T)
    return T


def _gen_xml_cases(root, T):
    """XML 읽기 강화 점검용. 확장자·태그·속성 이름은 임의(.qdef / stmts / stmt name / use ref / frag)."""
    _w(root, "src/zz/core/Exec.java", "package zz.core;\n\npublic class Exec {\n"
                                      "    public Object run(String name, Object p) {\n        return p;\n    }\n}\n")
    ms = ["fetch", "store", "drop", "head"]
    J = ["package zz.ledger;", "", "import zz.core.Exec;", "", "public class LedgerBook {",
         "    private Exec ex = new Exec();"]
    for m in ms:
        J += ["    public Object %s(Object p) {" % m, '        return ex.run("%s", p);' % m, "    }"]
    _w(root, "src/zz/ledger/LedgerBook.java", "\n".join(J + ["}"]) + "\n")
    _w(root, "src/zz/ledger/LedgerLog.java", "package zz.ledger;\n\nimport zz.core.Exec;\n\npublic class LedgerLog {\n"
                                             "    private Exec ex = new Exec();\n    public Object fetch(Object p) {\n"
                                             '        return ex.run("fetch", p);\n    }\n}\n')
    _w(root, "src/zz/ledger/def/LedgerBook.qdef", """<?xml version="1.0" encoding="UTF-8"?>
<stmts>
  <frag name="tgt">TB_LX</frag>
  <frag name="sel">SELECT a, b</frag>
  <stmt name="fetch"><![CDATA[/* writer: x, 2025-01-01 */
SELECT v1 FROM TB_LB WHERE k = #{k}]]></stmt>
  <stmt name="store"><key>SELECT SEQ_LB.NEXTVAL FROM DUAL</key>
    INSERT INTO TB_LB (k) VALUES (#{k})</stmt>
  <stmt name="drop">DELETE FROM <use ref="tgt"/> WHERE k = #{k}</stmt>
  <stmt name="head"><use ref="sel"/> FROM TB_LY WHERE k = #{k}</stmt>
</stmts>
""")
    _w(root, "src/zz/ledger/def/LedgerLog.qdef", """<?xml version="1.0" encoding="UTF-8"?>
<stmts>
  <stmt name="fetch">-- log read
SELECT v1 FROM TB_LL WHERE k = #{k}</stmt>
</stmts>
""")
    B, G = "src/zz/ledger/def/LedgerBook.qdef", "src/zz/ledger/def/LedgerLog.qdef"
    T["x"] = {(B, "fetch"): ({("TB_LB", "R")}, {"zz.ledger.LedgerBook#fetch"}),
              (B, "store"): ({("TB_LB", "C")}, {"zz.ledger.LedgerBook#store"}),
              (B, "drop"): ({("TB_LX", "D")}, {"zz.ledger.LedgerBook#drop"}),
              (B, "head"): ({("TB_LY", "R")}, {"zz.ledger.LedgerBook#head"}),
              (G, "fetch"): ({("TB_LL", "R")}, {"zz.ledger.LedgerLog#fetch"})}
    T["x_nested"] = (B, "<key>", {"zz.ledger.LedgerBook#store"})
    _w(root, "res/enc/bad.xml", '<?xml version="1.0" encoding="UTF-8"?>\n<cfg>\n  <item label="한글값"/>\n</cfg>\n'
       .encode("cp949"), binary=True)
    _w(root, "res/broken/half.xml", '<?xml version="1.0"?>\n<cfg>\n  <item label="앞값"/>\n  <item label="x">\n</cfg>\n')
    T["x_enc"] = ("res/enc/bad.xml", "한글값")
    T["x_broken"] = ("res/broken/half.xml", "앞값")


def verify(out, T):
    import duckdb
    con = duckdb.connect(os.path.join(out, "asset", "asset.duckdb"), read_only=True)
    q = lambda s: con.execute(s).fetchall()
    rows = q("select sql_id, src_kind, line, kind, text, path from asset_sql")
    tabs = {}
    for sid, op, t in [(r[0], r[2], r[1]) for r in q("select sql_id, table_name, op from asset_sql_tables")]:
        tabs.setdefault(sid, set()).add((t, op))
    units = {}
    for sid, uk in q("select sql_id, unit_key from asset_sql_units"):
        units.setdefault(sid, set()).add(uk.rsplit("#", 1)[-1].split("(")[0])
    found = {}
    for sid, src, line, kind, text, path in rows:
        key = (src, path, line) if src == "XML" else (src, kind)
        found[key] = sid
    R = {}
    hit = [k for k in T["sql"] if k in found]
    R["AS-T1"] = len(hit) / len(T["sql"])
    texts = [r[4] for r in rows]
    R["AS-T1n"] = sum(1 for ns in T["nonsql"] for t in texts if ns in t)
    R["AS-T2"] = sum(1 for k in hit if tabs.get(found[k], set()) == T["sql"][k]) / len(T["sql"])
    R["AS-T3"] = sum(1 for k in hit if k not in T["units"] or T["units"][k] in units.get(found[k], set())) / len(T["sql"])
    orphan = {r[0] for r in q("select path from asset_sql where coalesce(linked_by, '') = ''")}
    R["AS-T3o"] = orphan == T["orphan"]
    crud = {}
    for eu, t, ops in q("select entry_unit, table_name, ops from asset_crud"):
        nm = eu.rsplit("#", 1)[-1].split("(")[0]
        for o in ops:
            crud.setdefault(nm, set()).add((t, o))
    R["AS-T4"] = sum(1 for e, exp in T["crud"].items() if crud.get(e) == exp) / len(T["crud"])
    jar = q("select version, files_using from lib_jars where file = 'acme-util-1.2.3.jar'")
    dec = dict(((g, a), v) for g, a, v in q("select group_id, artifact_id, version from lib_declared"))
    use = dict(((p, m) for p, m in q("select package, matched_by from lib_usage")))
    checks = [bool(jar) and jar[0] == ("1.2.3", 2),
              dec.get(("com.acme", "acme-util")) == "1.2.3",
              ("x.plugin", "plug-dep") not in dec,
              use.get("com.acme.util") == "jar",
              (use.get("org.other") or "").startswith("빌드 설정")]
    R["AS-T5"] = sum(checks) / len(checks)
    R["_T5"] = checks
    cc = {uk.rsplit("#", 1)[-1].split("(")[0]: (c, n) for uk, c, n in
          q("select unit_key, cyclomatic, max_nesting from asset_complexity")}
    R["AS-T6"] = sum(1 for k, v in T["cc"].items() if cc.get(k) == v) / len(T["cc"])
    R["_T6"] = {k: cc.get(k) for k in T["cc"]}
    un = {uk.rsplit("#", 1)[-1].split("(")[0] for (uk,) in q("select unit_key from asset_unreached")}
    R["AS-T7"] = len(T["dead"] & un) / len(T["dead"])
    R["AS-T7f"] = len(T["alive"] & un) + (1 if "getX" in un else 0)
    whole = q("select count(*) from asset_unreached where type_fqn = 'zz.old.OldUtil' and whole_class")[0][0]
    R["AS-T7w"] = whole == 2
    ext = q("select category, detail from asset_external")
    R["AS-T8"] = sum(1 for cat, needle in T["ext"] if any(c == cat and needle in d for c, d in ext)) / len(T["ext"])
    terms = dict(q("select token, korean from asset_terms"))
    R["AS-T9"] = sum(1 for t, k in T["terms"].items() if terms.get(t) == k) / len(T["terms"])
    R["AS-T9n"] = len(T["no_terms"] & set(terms))
    R["AS-T9l"] = dict(q("select identifier, korean from asset_id_comments")).get(T["label"][0]) == T["label"][1]
    tu = dict(q("select table_name, written_as from asset_table_usage"))
    R["AS-T2s"] = "APP.TB_M" not in tu and tu.get("TB_M") == "APP.TB_M, TB_M"
    R["_T9"] = {t: terms.get(t) for t in T["terms"]}
    # --- XML 읽기 강화
    xs = q("select sql_id, path, owner from asset_sql where src_kind = 'XML'")
    def _units(sid):
        return {uk.split("#", 1)[1].split("#", 1)[0] + "#" + uk.rsplit("#", 1)[-1].split("(")[0]
                for (uk,) in q("select unit_key from asset_sql_units where sql_id = '%s'" % sid)}
    got = {}
    for sid, path, owner in xs:
        for (pth, nm) in T["x"]:
            if path == pth and ('name="%s"' % nm) in owner:
                got[(pth, nm)] = sid
    R["AS-X1"] = all(k in got for k in T["x"] if k[1] == "fetch")
    R["AS-X2"] = all(_units(got[k]) == T["x"][k][1] for k in T["x"] if k[1] == "fetch" and k in got) and R["AS-X1"]
    R["AS-X3"] = all(k in got and tabs.get(got[k], set()) == T["x"][k][0] for k in T["x"] if k[1] in ("drop", "head"))
    nest = [sid for sid, path, owner in xs if path == T["x_nested"][0] and owner.startswith(T["x_nested"][1])]
    ks = (T["x_nested"][0], "store")
    R["AS-X4"] = (ks in got and tabs.get(got[ks], set()) == T["x"][ks][0] and len(nest) == 1
                  and _units(nest[0]) == T["x_nested"][2])
    R["_X"] = {k: (tabs.get(got.get(k)), _units(got[k]) if k in got else None) for k in T["x"]}
    con.close()
    f = duckdb.connect(os.path.join(out, "fnd.duckdb"), read_only=True)
    fq = lambda s, *a: f.execute(s, list(a)).fetchall()
    ep, ev = T["x_enc"]
    note = fq("select note from files where path = ?", ep)
    R["AS-X5"] = bool(fq("select 1 from xml_nodes where path = ? and value = ?", ep, ev)) and bool(note) and \
        "선언 인코딩" in (note[0][0] or "")
    bp, bv = T["x_broken"]
    st = fq("select parse_ok, note from files where path = ?", bp)
    R["AS-X6"] = bool(st) and st[0][0] is False and (st[0][1] or "").startswith("부분 읽음") and \
        bool(fq("select 1 from xml_nodes where path = ? and value = ?", bp, bv))
    f.close()
    gates = [("AS-T1", "SQL 찾기 재현율", ">=", 1.0), ("AS-T1n", "사람 문장을 SQL로 본 수", "<=", 0),
             ("AS-T2", "테이블·동작 일치", ">=", 1.0), ("AS-T3", "메서드 잇기", ">=", 1.0),
             ("AS-T4", "진입점 CRUD 일치", ">=", 1.0), ("AS-T5", "라이브러리 점검", ">=", 1.0),
             ("AS-T6", "복잡도 일치", ">=", 1.0), ("AS-T7", "닿지 않는 메서드 찾기", ">=", 1.0),
             ("AS-T7f", "근거 있는·접근자 메서드 오표시 수", "<=", 0), ("AS-T8", "외부 연동 찾기", ">=", 1.0),
             ("AS-T9", "약어 사전 일치", ">=", 1.0), ("AS-T9n", "잘못 만든 낱말 수(묶음 주석·같이 붙는 조각)", "<=", 0)]
    L, ok = ["추가 분석 selftest(합성 정답 대조)"], True
    for k, nm, op, th in gates:
        v = R[k]
        p = v >= th if op == ">=" else v <= th
        ok &= p
        L.append("  %-7s %-30s %s %s %s  %s" % (k, nm, ("%.3f" % v) if isinstance(v, float) else v, op, th,
                                               "PASS" if p else "FAIL"))
    L.append("  %-7s %-30s %s  %s" % ("AS-T7w", "클래스 전체 표시", R["AS-T7w"], "PASS" if R["AS-T7w"] else "FAIL"))
    ok &= R["AS-T7w"]
    for k, nm in (("AS-T3o", "호출하는 곳 없는 SQL만 골라냄"), ("AS-T2s", "소유자 이름 붙은 테이블 합치기"), ("AS-T9l", "'항목명 : 값' 주석에서 값 쓰기"),
                  ("AS-X1", "다른 확장자 XML·주석 시작 SQL"), ("AS-X2", "같은 이름 파일 SQL로만 잇기"),
                  ("AS-X3", "조각 끼워 넣기·자식 먼저 SQL"), ("AS-X4", "안에 든 SQL 따로 세기"),
                  ("AS-X5", "인코딩 선언 틀린 XML"), ("AS-X6", "깨진 XML 부분 읽음 기록")):
        L.append("  %-7s %-30s %s  %s" % (k, nm, R[k], "PASS" if R[k] else "FAIL"))
        ok &= R[k]
    if not ok:
        L.append("  상세: T5=%s T6=%s T9=%s X=%s" % (R["_T5"], R["_T6"], R["_T9"], R["_X"]))
    R["pass"] = ok
    R["report_text"] = "\n".join(L)
    return R


_PROFILE = """name: zzfw
title: ZZ 합성 프레임워크
detect: {file_exts: [.zio], imports: [zz.fw.], min_score: 2}
resources:
  - kind: ZIO
    title: 메서드 입출력
    exts: [.zio]
    format: xml
    items: {tags: [op], key: id}
    fields: {tags: [fld], key: id, sections: [in, out], flags: [mask]}
    link: [same_name]
    item_link: method
  - kind: ZLAY
    title: 레이아웃
    exts: [.zlay]
    format: xml
    props: [title]
    fields: {tags: [fld], key: id}
    link: [literal]
  - kind: ZRUN
    title: 실행 스크립트
    exts: [.zrun]
    format: text
    header: {job: 'JOB[ \\t]*=[ \\t]*([^\\n]+)'}
    link: [same_name]
"""


def _gen_profile_case(root, with_import=True):
    """프로필 점검용 합성 소스. 프레임워크·확장자·태그 이름은 모두 임의."""
    imp = "import zz.fw.Ctx;\n" if with_import else ""
    _w(root, "src/zz/fw/Ctx.java", "package zz.fw;\npublic class Ctx {\n    public Object layout(String n) { return n; }\n}\n")
    _w(root, "src/zz/acct/AcctSvc.java",
       "package zz.acct;\n" + imp + "public class AcctSvc {\n    private zz.fw.Ctx cx;\n"
       "    public Object open(Object p) { return cx.layout(\"AcctLay\"); }\n"
       "    public Object close(Object p) { return p; }\n"
       "    public Object list(Object p) { return p; }\n}\n")
    _w(root, "src/zz/acct/AcctSvc.zio",
       '<?xml version="1.0" encoding="UTF-8"?>\n<ops>\n'
       '  <op id="open"><in><fld id="a"/><fld id="b" mask="Y"/></in><out><fld id="c"/></out></op>\n'
       '  <op id="close"><in><fld id="a"/></in></op>\n'
       '  <op id="audit"><in><fld id="a"/></in></op>\n</ops>\n')
    _w(root, "src/zz/lay/AcctLay.zlay",
       '<?xml version="1.0" encoding="UTF-8"?>\n<layout><title>계좌 레이아웃</title><fld id="x"/><fld id="y"/></layout>\n')
    _w(root, "run/AcctSvc.zrun", "#!/bin/sh\n# JOB = 계좌 마감\necho run\n")


def verify_profile(out, out_neg):
    import json as _j
    import duckdb
    R = {}
    f = duckdb.connect(os.path.join(out, "fnd.duckdb"), read_only=True)
    prof = dict(f.execute("select key, value from run_info").fetchall()).get("profiles") or "[]"
    f.close()
    R["AS-P1"] = [x["name"] for x in _j.loads(prof)] == ["zzfw"]
    a = duckdb.connect(os.path.join(out, "asset", "asset.duckdb"), read_only=True)
    q = lambda s: a.execute(s).fetchall()
    summ = {r[0]: r[1:] for r in q("select kind, files, items, fields, linked_files, items_no_method, methods_no_item "
                                   "from asset_resource_summary")}
    items = {r[0]: r[1] for r in q("select item_key, unit_key from asset_resource_items where kind = 'ZIO'")}
    R["AS-P2"] = summ.get("ZIO", ())[:2] == (1, 3) and summ["ZIO"][3:] == (1, 1, 1) and \
        "#open(" in (items.get("open") or "") and "#close(" in (items.get("close") or "") and \
        items.get("audit") is None
    sec = {r[0]: r[1] for r in q("select item_key, sections from asset_resource_items where kind = 'ZIO'")}
    files = {r[0]: r[1:] for r in q("select kind, props, units, link_how from asset_resource_files")}
    R["AS-P3"] = summ.get("ZIO", (0, 0, 0))[2] == 5 and _j.loads(sec.get("open") or "{}") == {"in": 2, "out": 1} and \
        files.get("ZLAY", (None, 0))[1] == 1 and "계좌 레이아웃" in (files["ZLAY"][0] or "") and \
        "계좌 마감" in (files.get("ZRUN", ("",))[0] or "") and "같은 이름" in (files["ZRUN"][2] or "")
    a.close()
    f = duckdb.connect(os.path.join(out_neg, "fnd.duckdb"), read_only=True)
    R["AS-P4"] = dict(f.execute("select key, value from run_info").fetchall()).get("profiles") in (None, "[]")
    f.close()
    R["_P"] = {"summary": summ, "items": items, "sections": sec, "files": files}
    return R


def selftest(cfg, workdir=None, quiet=True):
    from ..pipeline import run as fnd_run
    from .run import run as as_run
    tmp = workdir or tempfile.mkdtemp(prefix="jexpat_as_selftest_")
    corpus = os.path.join(tmp, "corpus")
    out = os.path.join(tmp, "out")
    shutil.rmtree(corpus, ignore_errors=True)
    shutil.rmtree(out, ignore_errors=True)
    T = generate(corpus)
    fnd_run(corpus, out, cfg["fnd"], jobs=1, quiet=quiet)
    as_run(out, cfg, quiet=quiet)
    res = verify(out, T)
    # 프로필(팀이 더하는 정의) 점검: 따로 만든 작은 소스로
    import copy
    pdir = os.path.join(tmp, "profiles")
    os.makedirs(pdir, exist_ok=True)
    with open(os.path.join(pdir, "zzfw.yaml"), "w", encoding="utf-8") as fh:
        fh.write(_PROFILE)
    pc = copy.deepcopy(cfg)
    pc["fnd"]["profile_dirs"] = [pdir]
    pc["fnd"]["profiles"] = ["auto"]
    pr = {}
    for tag, imp in (("p", True), ("pn", False)):
        c2, o2 = os.path.join(tmp, "corpus_" + tag), os.path.join(tmp, "out_" + tag)
        shutil.rmtree(c2, ignore_errors=True)
        shutil.rmtree(o2, ignore_errors=True)
        _gen_profile_case(c2, imp)
        fnd_run(c2, o2, pc["fnd"], jobs=1, quiet=quiet)
        if imp:
            as_run(o2, pc, quiet=quiet)
    P = verify_profile(os.path.join(tmp, "out_p"), os.path.join(tmp, "out_pn"))
    L = [res["report_text"]]
    for k, nm in (("AS-P1", "팀 프로필 고르기·적용"), ("AS-P2", "정의 항목↔메서드 잇기·빠진 쪽 세기"),
                  ("AS-P3", "구역별 필드·문자열 레이아웃·머리 주석"), ("AS-P4", "표지 모자라면 안 고름")):
        L.append("  %-7s %-30s %s  %s" % (k, nm, P[k], "PASS" if P[k] else "FAIL"))
        res[k] = P[k]
        res["pass"] = res["pass"] and P[k]
    if not all(P[k] for k in ("AS-P1", "AS-P2", "AS-P3", "AS-P4")):
        L.append("  상세: P=%s" % (P["_P"],))
    res["report_text"] = "\n".join(L)
    if workdir is None:
        shutil.rmtree(tmp, ignore_errors=True)
    return res
