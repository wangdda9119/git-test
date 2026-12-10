"""표 저장 공통: CSV(utf-8-sig) + DuckDB + 표 해시."""
import csv
import hashlib
import os


def write_tables(T, schema, out, dbname, no_hash=()):
    import duckdb
    csvdir = os.path.join(out, "csv")
    os.makedirs(csvdir, exist_ok=True)
    hashes = {}
    for name, cols in schema.items():
        p = os.path.join(csvdir, name + ".csv")
        with open(p, "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh)
            w.writerow([c for c, _ in cols])
            for r in T[name]:
                w.writerow(["" if v is None else ("true" if v is True else "false" if v is False else v) for v in r])
        if name not in no_hash:
            with open(p, "rb") as fh:
                hashes[name] = hashlib.sha256(fh.read()).hexdigest()
    dbp = os.path.join(out, dbname)
    if os.path.exists(dbp):
        os.remove(dbp)
    con = duckdb.connect(dbp)
    for name, cols in schema.items():
        p = os.path.join(csvdir, name + ".csv").replace("\\", "/")
        colspec = "{" + ", ".join("'%s': '%s'" % (c, t) for c, t in cols) + "}"
        con.execute("CREATE TABLE %s AS SELECT * FROM read_csv('%s', header=true, columns=%s, quote='\"', "
                    "escape='\"', nullstr='', max_line_size=10000000)" % (name, p.replace("'", "''"), colspec))
    con.close()
    return hashes
