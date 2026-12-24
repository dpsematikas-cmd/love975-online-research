"""Aggregate-only historic research import; never reads participant data."""
import hashlib
import json
import math
import re
from datetime import date, datetime

MAX_BYTES = 2 * 1024 * 1024
FIELDS = ("TITLE","ARTIST","N","POSITIVE","FAV","LIKE","SO&SO","BURN","NEGATIVE","UNFAMILIARITY","TOTAL_SCORE") + tuple(f"{metric} {age}" for age in ("15-24","25-34","35-44","45-54","55-64","65-74") for metric in ("POSITIVE","TOTAL"))

def parse_bundle(raw):
    if len(raw) > MAX_BYTES:
        raise ValueError("Το αρχείο υπερβαίνει τα 2 MB.")
    data = json.loads(raw)
    if not isinstance(data, dict) or set(data) != {"format","researches"} or data["format"] != "love-research-archive-v1":
        raise ValueError("Μη συμβατό αρχείο ιστορικού.")
    records = data["researches"]
    if not isinstance(records,list) or not 1 <= len(records) <= 100:
        raise ValueError("Επιτρέπονται 1–100 έρευνες.")
    seen=set()
    for r in records:
        if not isinstance(r,dict) or set(r) != {"id","label","date","source","results"}:
            raise ValueError("Μη συμβατή δομή έρευνας.")
        for f,limit in (("id",100),("label",150),("date",10),("source",250)):
            if not isinstance(r[f],str) or not r[f].strip() or len(r[f])>limit:
                raise ValueError("Μη έγκυρα στοιχεία έρευνας.")
        if not re.fullmatch(r"[a-zA-Z0-9_-]+",r["id"]) or r["id"] in seen:
            raise ValueError("Διπλό ή μη έγκυρο αναγνωριστικό έρευνας.")
        seen.add(r["id"])
        if not re.fullmatch(r"\d{4}-\d{2}(-\d{2})?",r["date"]):
            raise ValueError("Μη έγκυρη ημερομηνία.")
        date.fromisoformat(r["date"] if len(r["date"])==10 else r["date"]+"-01")
        rows=r["results"]
        if not isinstance(rows,list) or not 1<=len(rows)<=1000:
            raise ValueError("Μη έγκυρος αριθμός τραγουδιών.")
        for s in rows:
            if not isinstance(s,dict) or set(s)!=set(FIELDS):
                raise ValueError("Επιτρέπονται μόνο οι καθορισμένες συγκεντρωτικές στήλες.")
            if not isinstance(s["TITLE"],str) or not s["TITLE"].strip() or len(s["TITLE"])>500 or not isinstance(s["ARTIST"],str) or len(s["ARTIST"])>500:
                raise ValueError("Μη έγκυρος τίτλος ή καλλιτέχνης.")
            if type(s["N"]) is not int or not 0<=s["N"]<=10000000:
                raise ValueError("Μη έγκυρο N.")
            for f in FIELDS[3:]:
                v=s[f]
                if type(v) not in (int,float) or not math.isfinite(v) or not (-100 if f.startswith("TOTAL") else 0)<=v<=100:
                    raise ValueError("Μη έγκυρη βαθμολογία.")
    return records

def ensure_history(con):
    con.execute("""CREATE TABLE IF NOT EXISTS test_history_snapshots (
        id INTEGER PRIMARY KEY, label TEXT NOT NULL, created_at TEXT NOT NULL,
        results TEXT NOT NULL, fingerprint TEXT NOT NULL UNIQUE)""")
    cols={r[1] for r in con.execute("PRAGMA table_info(test_history_snapshots)")}
    for col in ("research_date","source_file","import_key"):
        if col not in cols:
            con.execute(f"ALTER TABLE test_history_snapshots ADD COLUMN {col} TEXT")
    con.execute("CREATE UNIQUE INDEX IF NOT EXISTS test_history_import_key ON test_history_snapshots(import_key)")
    con.execute("""CREATE TABLE IF NOT EXISTS test_history_import_drafts (
        token TEXT PRIMARY KEY, owner TEXT NOT NULL, expires INTEGER NOT NULL, data TEXT NOT NULL)""")

def classify(con, records, save=False):
    results=[]
    for r in records:
        raw=json.dumps(r["results"],ensure_ascii=False,sort_keys=True)
        canonical=json.dumps(sorted(r["results"],key=lambda s:json.dumps(s,sort_keys=True,ensure_ascii=False)),sort_keys=True,ensure_ascii=False)
        fingerprint=hashlib.sha256(canonical.encode()).hexdigest()
        existing=con.execute("SELECT fingerprint, results FROM test_history_snapshots WHERE import_key=? OR fingerprint=?",(r["id"],fingerprint)).fetchone()
        status="new"
        if existing:
            status="duplicate" if existing["fingerprint"]==fingerprint else "conflict"
        if save and status=="new":
            con.execute("INSERT INTO test_history_snapshots(label,created_at,results,fingerprint,research_date,source_file,import_key) VALUES (?,?,?,?,?,?,?)",(r["label"],datetime.now().isoformat(),raw,fingerprint,r["date"],r["source"],r["id"]))
        ns=[s["N"] for s in r["results"]]
        results.append(dict(label=r["label"],date=r["date"],source=r["source"],songs=len(ns),n_min=min(ns),n_max=max(ns),status=status))
    return results
