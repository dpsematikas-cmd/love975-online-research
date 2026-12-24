"""Bounded spreadsheet parsing for the isolated music catalog."""
import csv
import io
import re
import unicodedata
from datetime import date
from zipfile import ZipFile
from openpyxl import load_workbook

FIELDS = {
    "artist": ("Καλλιτέχνης", ("artist","performer","καλλιτέχνης","interpret")),
    "title": ("Τίτλος", ("title","song name","song","track","track name","τίτλος","τραγούδι")),
    "year": ("Έτος κυκλοφορίας", ("year","release year","release date","έτος","χρονολογία")),
    "external_id": ("Κωδικός τραγουδιού", ("song id","track id","id","code","κωδικός")),
    "category": ("Κατηγορία", ("category","rotation","music category","κατηγορία")),
    "plays": ("Μεταδόσεις (περίοδος εξαγωγής)", ("plays","spin count","spins","plays per week","μεταδόσεις")),
    "genre": ("Μουσικό είδος", ("genre","music genre","είδος")),
    "language": ("Γλώσσα", ("language","γλώσσα")),
    "bpm": ("BPM", ("bpm","tempo")),
    "duration": ("Διάρκεια", ("duration","length","διάρκεια")),
    "last_played": ("Τελευταία μετάδοση", ("last played","last aired","last play")),
}
MAX_BYTES=8*1024*1024
MAX_ROWS=20000
MAX_COLUMNS=100

def norm(text):
    return " ".join(unicodedata.normalize("NFKC",str(text or "")).casefold().split())

def key(artist,title):
    return norm(artist),norm(title)

def clean(value):
    return "" if value is None else str(value).strip()[:500]

def read_library(raw, extension, sheet="", header=1):
    if not raw or len(raw)>MAX_BYTES or not 1<=header<=100:
        raise ValueError("Μη έγκυρο αρχείο ή γραμμή επικεφαλίδας.")
    sheets=[]
    if extension=="xlsx":
        with ZipFile(io.BytesIO(raw)) as z:
            if sum(i.file_size for i in z.infolist())>80*1024*1024 or len(z.infolist())>2000:
                raise ValueError("Το Excel υπερβαίνει τα όρια.")
        wb=load_workbook(io.BytesIO(raw),read_only=True,data_only=True,keep_links=False)
        try:
            sheets=wb.sheetnames
            if sheet and sheet not in sheets:
                raise ValueError("Το φύλλο δεν υπάρχει.")
            ws=wb[sheet or sheets[0]]
            if ws.max_column and ws.max_column>MAX_COLUMNS:
                raise ValueError("Μέγιστο 100 στήλες.")
            if ws.max_row and ws.max_row>MAX_ROWS+header:
                raise ValueError("Μέγιστο 20.000 γραμμές δεδομένων.")
            data=[list(map(clean,r)) for r in ws.iter_rows(min_row=header,max_row= min(ws.max_row or MAX_ROWS+header,MAX_ROWS+header+1),values_only=True)]
            sheet=ws.title
        finally:
            wb.close()
    elif extension=="csv":
        for encoding in ("utf-8-sig","cp1253"):
            try:
                contents=raw.decode(encoding);break
            except UnicodeDecodeError:
                continue
        else:
            raise ValueError("Χρησιμοποίησε CSV UTF-8.")
        try: dialect=csv.Sniffer().sniff(contents[:10000],delimiters=",;\t")
        except csv.Error: dialect=csv.excel
        reader=csv.reader(io.StringIO(contents),dialect)
        data=[]
        for i,row in enumerate(reader):
            if i>=MAX_ROWS+header: raise ValueError("Μέγιστο 20.000 γραμμές δεδομένων.")
            if i+1<header: continue
            if len(row)>MAX_COLUMNS: raise ValueError("Μέγιστο 100 στήλες.")
            data.append(list(map(clean,row)))
        sheet=""
    else:
        raise ValueError("Επιτρέπονται Excel .xlsx και CSV.")
    if not data or len(data)<2 or len(data)>MAX_ROWS+1 or not any(data[0]):
        raise ValueError("Δεν βρέθηκαν επικεφαλίδες και δεδομένα.")
    width=len(data[0])
    if not 1<=width<=MAX_COLUMNS or any(len(r)>width and any(r[width:]) for r in data[1:]):
        raise ValueError("Οι γραμμές πρέπει να αντιστοιχούν στις στήλες επικεφαλίδας.")
    headings=[h or f"Στήλη {i+1}" for i,h in enumerate(data[0])]
    rows=[(r+[""]*width)[:width] for r in data[1:] if any(r)]
    if not rows: raise ValueError("Δεν βρέθηκαν τραγούδια.")
    return dict(headings=headings,rows=rows,sheet=sheet,sheets=sheets,header=header)

def suggested(headings):
    normalized=[norm(v) for v in headings]
    return {f: next((i for i,h in enumerate(normalized) if h in aliases),None) for f,(_,aliases) in FIELDS.items()}

def map_rows(data, mapping):
    if any(mapping.get(f) is None for f in ("artist","title")):
        raise ValueError("Ο καλλιτέχνης και ο τίτλος είναι απαραίτητα.")
    indexes=[v for v in mapping.values() if v is not None]
    if len(set(indexes))!=len(indexes) or any(type(i) is not int or i<0 or i>=len(data["headings"]) for i in indexes):
        raise ValueError("Κάθε πεδίο χρειάζεται διαφορετική, έγκυρη στήλη.")
    rows=[]; invalid=[]; seen=set()
    for i,raw in enumerate(data["rows"],data["header"]+1):
        row={f:raw[idx] if idx is not None else "" for f,idx in mapping.items()}
        if not row["artist"] or not row["title"]:
            invalid.append((i,"Κενός τίτλος ή καλλιτέχνης"));continue
        y=row.get("year","")
        if y and (not re.fullmatch(r"[0-9]{4}",y) or not 1900<=int(y)<=date.today().year):
            invalid.append((i,"Μη έγκυρο έτος"));continue
        row["year"]=int(y) if y else None
        p=row.get("plays","")
        if p and (not re.fullmatch(r"[0-9]{1,9}",p)):
            invalid.append((i,"Οι μεταδόσεις πρέπει να είναι μη αρνητικός ακέραιος"));continue
        row["plays"]=int(p) if p else None
        k=key(row["artist"],row["title"])
        if k in seen:
            invalid.append((i,"Διπλό τραγούδι στο αρχείο — παράλειψη"));continue
        seen.add(k);rows.append(row)
    return rows,invalid
