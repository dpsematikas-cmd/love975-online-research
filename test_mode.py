"""Isolated TEST MODE for LOVE music research.

This blueprint deliberately never opens the live music_research.db or live uploads.
It is only registered on the feature branch until an explicit production approval.
"""
import os
import sqlite3
import secrets
import hmac
from datetime import datetime, date
from io import BytesIO
import pandas as pd
from flask import Blueprint, request, render_template, redirect, url_for, session, jsonify, send_file, send_from_directory, current_app
from werkzeug.utils import secure_filename
from audience_analytics import build_audience

test_bp = Blueprint("test_mode", __name__, url_prefix="/test-mode")
DATA_DIR = os.environ.get("DATA_DIR", os.path.join(os.path.dirname(__file__), "data"))
TEST_DB = os.path.join(DATA_DIR, "test_mode_research.db")
TEST_UPLOADS = os.path.join(DATA_DIR, "test_mode_uploads")
ALLOWED = {"mp3", "wav", "m4a", "ogg", "aac"}
CODES = {"UNFAM", "FAV", "LIKE", "SOSO", "BURN", "NEG"}

def connection():
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(TEST_UPLOADS, exist_ok=True)
    con = sqlite3.connect(TEST_DB)
    con.row_factory = sqlite3.Row
    con.execute("""CREATE TABLE IF NOT EXISTS test_songs (
        id INTEGER PRIMARY KEY, title TEXT NOT NULL, artist TEXT, filename TEXT NOT NULL,
        original_filename TEXT, created_at TEXT)""")
    con.execute("""CREATE TABLE IF NOT EXISTS test_participants (
        id INTEGER PRIMARY KEY, name TEXT, age TEXT, area TEXT, email TEXT,
        email_normalized TEXT UNIQUE, marketing_consent TEXT, favorite_station TEXT,
        weekly_stations TEXT, listening_places TEXT, listening_method TEXT,
        listening_times TEXT, created_at TEXT)""")
    con.execute("BEGIN IMMEDIATE")
    song_columns = {row[1] for row in con.execute("PRAGMA table_info(test_songs)")}
    if "year" not in song_columns:
        con.execute("ALTER TABLE test_songs ADD COLUMN year INTEGER")
        # Preserve only previously confirmed manual years; never promote suggestions.
        if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='test_song_metadata'").fetchone():
            for song in con.execute("SELECT id,artist,title FROM test_songs").fetchall():
                cached = con.execute("SELECT year FROM test_song_metadata WHERE key=? AND source='manual'", (song_key(song["artist"],song["title"]),)).fetchone()
                if cached and valid_year(cached["year"]):
                    con.execute("UPDATE test_songs SET year=? WHERE id=?", (cached["year"],song["id"]))
    existing = {row[1] for row in con.execute("PRAGMA table_info(test_participants)")}
    for column in ("gender","postal_code","listening_duration"):
        if column not in existing:
            con.execute(f"ALTER TABLE test_participants ADD COLUMN {column} TEXT")
    con.execute("""CREATE TABLE IF NOT EXISTS test_answers (
        participant_id INTEGER, song_id INTEGER, answer_code TEXT, answered_at TEXT,
        PRIMARY KEY (participant_id, song_id))""")
    con.execute("CREATE TABLE IF NOT EXISTS test_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    if not con.execute("SELECT 1 FROM test_settings WHERE key='invite'").fetchone():
        con.execute("INSERT INTO test_settings VALUES ('invite',?)", (secrets.token_urlsafe(32),))
    con.commit()
    return con

def admin_only():
    return session.get("admin_logged_in") is True

def invited(conn=None):
    claimed = session.get("test_mode_invite")
    if not isinstance(claimed, str):
        return False
    own_connection = conn is None
    if own_connection:
        conn = connection()
    try:
        current = conn.execute("SELECT value FROM test_settings WHERE key='invite'").fetchone()[0]
        return hmac.compare_digest(claimed.encode(), current.encode())
    finally:
        if own_connection:
            conn.close()

def normalize(email):
    return (email or "").strip().lower()

def split_song_name(stem):
    import re
    stem=stem.strip()
    parts=re.split(r"\s+[-–—−]\s+",stem,maxsplit=1)
    if len(parts)==1:
        parts=re.split(r"\s*[-–—−]\s*",stem)
    return (parts[0].strip(),parts[1].strip()) if len(parts)==2 and all(p.strip() for p in parts) else ("",stem)

def metadata_suggestion(song):
    artist=(song["artist"] or "").strip()
    title=song["title"].strip()
    if not artist:
        a,t=split_song_name(title)
        if a: artist,title=a,t
    aliases={"hall and otes":"Hall & Oates","hall and oates":"Hall & Oates","belinda carlisle":"Belinda Carlisle","belinda carlise":"Belinda Carlisle","kim carnes":"Kim Carnes","a-ha":"A-ha","abba":"ABBA","kiss":"KISS","banarama":"Bananarama","bananarama":"Bananarama","bangles":"The Bangles","the bangles":"The Bangles","berlin":"Berlin"}
    artist=aliases.get(artist.casefold(),artist.title() if artist.isupper() and len(artist)>4 else artist)
    titles={"la luna":"La Luna","bette davis eyes":"Bette Davis Eyes","maneater":"Maneater","eternal flame":"Eternal Flame","heaven is a place on earth":"Heaven Is a Place on Earth","take my breath away":"Take My Breath Away","total eclipse of the heart":"Total Eclipse of the Heart","venus":"Venus"}
    title=titles.get(title.casefold(),title)
    return dict(artist=artist,title=title) if artist and (artist!=(song["artist"] or "") or title!=song["title"]) else None

def valid_year(value):
    return type(value) is int and 1900 <= value <= date.today().year

def parse_year(value):
    value = str(value or "").strip()
    if not value:
        return None
    if len(value) != 4 or not value.isascii() or not value.isdigit() or not valid_year(int(value)):
        raise ValueError("Το έτος πρέπει να είναι μεταξύ 1900 και " + str(date.today().year) + ".")
    return int(value)

def song_key(artist, title):
    import re, unicodedata
    def norm(s):
        return " ".join(re.findall(r"\w+", "".join(ch for ch in unicodedata.normalize("NFKD",(s or "").casefold()) if not unicodedata.combining(ch))))
    return norm(artist)+"|"+norm(title)

def songs_for(con):
    return con.execute("SELECT * FROM test_songs ORDER BY id").fetchall()

@test_bp.route("/admin", methods=["GET", "POST"])
def admin():
    if not admin_only():
        return redirect(url_for("admin_login"))
    con = connection()
    msg = None
    if request.method == "POST":
        action = request.form.get("action")
        if action == "upload":
            count = con.execute("SELECT COUNT(*) FROM test_songs").fetchone()[0]
            added = 0
            files = request.files.getlist("songs")
            values = request.form.getlist("years")
            if values and len(values) != len(files):
                con.close()
                return "Invalid upload years", 400
            try:
                years = [parse_year(value) for value in values] if values else [None]*len(files)
            except ValueError as exc:
                con.close()
                return str(exc),400
            for f,year in zip(files,years):
                if count + added >= 30:
                    break
                if not f or "." not in f.filename or f.filename.rsplit(".",1)[1].lower() not in ALLOWED:
                    continue
                original = f.filename
                if con.execute("SELECT 1 FROM test_songs WHERE original_filename=?", (original,)).fetchone():
                    continue
                stem = os.path.splitext(original)[0]
                artist, title = split_song_name(stem)
                filename = datetime.now().strftime("%Y%m%d%H%M%S%f") + "_" + secure_filename(original)
                f.save(os.path.join(TEST_UPLOADS, filename))
                con.execute("INSERT INTO test_songs (title,artist,filename,original_filename,created_at,year) VALUES (?,?,?,?,?,?)",
                            (title,artist,filename,original,datetime.now().isoformat(),year))
                added += 1
            con.commit()
            msg = f"Προστέθηκαν {added} δοκιμαστικά τραγούδια."
        elif action in ("edit_song","repair_metadata","approve_metadata"):
            if not hmac.compare_digest(request.form.get("csrf",""),session.get("song_edit_csrf","!")):
                con.close()
                return "Forbidden",403
            if action=="edit_song":
                artist=request.form.get("artist","").strip()
                title=request.form.get("title","").strip()
                try:
                    year = parse_year(request.form.get("year"))
                except ValueError as exc:
                    con.close()
                    return str(exc),400
                if title and len(title)<=500 and len(artist)<=500:
                    if "year" in request.form:
                        con.execute("UPDATE test_songs SET artist=?,title=?,year=? WHERE id=?",(artist,title,year,request.form.get("song_id")))
                    else:
                        con.execute("UPDATE test_songs SET artist=?,title=? WHERE id=?",(artist,title,request.form.get("song_id")))
                    msg="Τα στοιχεία ενημερώθηκαν."
                else:
                    msg="Απαιτείται έγκυρος τίτλος."
            elif action=="approve_metadata":
                fixed=0
                selected=set(request.form.getlist("selected"))
                for song in songs_for(con):
                    proposal=metadata_suggestion(song)
                    if str(song["id"]) in selected and proposal:
                        con.execute("UPDATE test_songs SET artist=?,title=? WHERE id=?",(proposal["artist"],proposal["title"],song["id"]))
                        fixed+=1
                msg=f"Εγκρίθηκαν {fixed} διορθώσεις."
            else:
                fixed=0
                for song in songs_for(con):
                    if not (song["artist"] or "").strip():
                        artist,title=split_song_name(song["title"])
                        if artist:
                            con.execute("UPDATE test_songs SET artist=?,title=? WHERE id=?",(artist,title,song["id"]))
                            fixed+=1
                msg=f"Διορθώθηκαν {fixed} τίτλοι. Audio και ψήφοι δεν άλλαξαν."
            con.commit()
        elif action == "reset":
            # Clear only TEST data and TEST audio; live DB and audio are never touched.
            filenames = [x["filename"] for x in songs_for(con)]
            con.execute("DELETE FROM test_answers")
            con.execute("DELETE FROM test_participants")
            con.execute("DELETE FROM test_songs")
            con.execute("UPDATE test_settings SET value=? WHERE key='invite'", (secrets.token_urlsafe(32),))
            con.commit()
            for name in filenames:
                try: os.remove(os.path.join(TEST_UPLOADS, name))
                except FileNotFoundError: pass
            msg = "Μηδενίστηκε μόνο η δοκιμαστική έρευνα."
        elif action == "delete_song":
            song = con.execute("SELECT * FROM test_songs WHERE id=?", (request.form.get("song_id"),)).fetchone()
            if song:
                con.execute("DELETE FROM test_answers WHERE song_id=?", (song["id"],))
                con.execute("DELETE FROM test_songs WHERE id=?", (song["id"],))
                con.commit()
                try: os.remove(os.path.join(TEST_UPLOADS, song["filename"]))
                except FileNotFoundError: pass
                msg = "Το δοκιμαστικό τραγούδι διαγράφηκε."
    if not session.get("song_edit_csrf"):
        session["song_edit_csrf"]=secrets.token_urlsafe(32)
    songs = songs_for(con)
    invite_token = con.execute("SELECT value FROM test_settings WHERE key='invite'").fetchone()[0]
    participants = con.execute("SELECT COUNT(*) FROM test_participants").fetchone()[0]
    summary = summary_for(con)
    con.close()
    return render_template("test_admin.html", songs=songs, participants_count=participants,
                           summary=summary, message=msg, invite_token=invite_token, max_year=date.today().year, song_edit_csrf=session["song_edit_csrf"], proposals={s["id"]:metadata_suggestion(s) for s in songs})

@test_bp.route("/")
def survey():
    con = connection()
    token = con.execute("SELECT value FROM test_settings WHERE key='invite'").fetchone()[0]
    if request.args.get("invite") and hmac.compare_digest(request.args["invite"].encode(), token.encode()):
        session["test_mode_invite"] = token
    if not (admin_only() or invited(con)):
        con.close()
        return "Απαιτείται σύνδεσμος πρόσκλησης για τη δοκιμή.", 403
    songs = songs_for(con)
    con.close()
    if not songs:
        return render_template("no_songs.html")
    # Reuse the exact same listener form and six rating options as the live app.
    RATING_OPTIONS = current_app.config["TEST_RATING_OPTIONS"]
    RADIO_STATIONS = current_app.config["TEST_RADIO_STATIONS"]
    AGE_GROUPS = current_app.config["TEST_AGE_GROUPS"]
    LISTENING_PLACES = current_app.config["TEST_LISTENING_PLACES"]
    LISTENING_METHODS = current_app.config["TEST_LISTENING_METHODS"]
    LISTENING_TIMES = current_app.config["TEST_LISTENING_TIMES"]
    return render_template("survey.html", songs=songs, rating_options=RATING_OPTIONS,
                           radio_stations=RADIO_STATIONS, age_groups=AGE_GROUPS,
                           listening_places=LISTENING_PLACES, listening_methods=LISTENING_METHODS,
                           listening_times=LISTENING_TIMES, check_endpoint="test_mode.check_email",
                           submit_endpoint="test_mode.submit", audio_endpoint="test_mode.audio", enriched_profile=True)

@test_bp.route("/audio/<path:filename>")
def audio(filename):
    if not (admin_only() or invited()):
        return "Forbidden", 403
    con = connection()
    exists = con.execute("SELECT 1 FROM test_songs WHERE filename=?", (filename,)).fetchone()
    con.close()
    if not exists:
        return "Not found", 404
    return send_from_directory(TEST_UPLOADS, filename)

def fields():
    f = request.form
    return dict(name=f.get("name","").strip(), age=f.get("age","").strip(),
                area=f.get("area","").strip(), gender=f.get("gender","").strip(), postal_code=f.get("postal_code","").replace(" ",""), listening_duration=f.get("listening_duration","").strip(), email=f.get("email","").strip(),
                email_normalized=normalize(f.get("email")),
                marketing_consent="YES" if f.get("marketing_consent") == "on" else "NO",
                favorite_station=f.get("favorite_station","").strip(),
                weekly_stations=f.getlist("weekly_stations"), listening_places=f.getlist("listening_places"),
                listening_method=f.get("listening_method","").strip(), listening_times=f.getlist("listening_times"))

def validate(d):
    import re
    if d["postal_code"] and not re.fullmatch(r"[0-9]{5}", d["postal_code"]):
        return "Ο ταχυδρομικός κώδικας πρέπει να έχει 5 ψηφία."
    if d["gender"] not in ("","Γυναίκα","Άνδρας","Άλλο","Δεν επιθυμώ να απαντήσω") or d["listening_duration"] not in ("","Κάτω από 30 λεπτά","30–60 λεπτά","1–2 ώρες","2–4 ώρες","Πάνω από 4 ώρες"):
        return "Μη έγκυρη επιλογή προφίλ."
    return current_app.config["TEST_VALIDATE_FN"](
        **{key: d[key] for key in ("name", "age", "area", "email", "favorite_station",
                                  "weekly_stations", "listening_places", "listening_method", "listening_times")},
        allowed_age_groups=current_app.config["TEST_AGE_GROUPS"]
    )

@test_bp.route("/check-email", methods=["POST"])
def check_email():
    if not (admin_only() or invited()): return 'Forbidden', 403
    d = fields()
    err = validate(d)
    if err: return jsonify(ok=False, error=err), 400
    con = connection()
    voted = con.execute("SELECT 1 FROM test_participants WHERE email_normalized=?", (d["email_normalized"],)).fetchone()
    con.close()
    if voted: return render_template("already_voted.html", email=d["email"])
    return jsonify(ok=True)

@test_bp.route("/submit", methods=["POST"])
def submit():
    if not (admin_only() or invited()): return 'Forbidden', 403
    d = fields()
    err = validate(d)
    if err: return err, 400
    con = connection()
    songs = songs_for(con)
    if not songs:
        con.close()
        return "Δεν υπάρχουν δοκιμαστικά τραγούδια.", 400
    if any(request.form.get(f"song_{s['id']}") not in CODES for s in songs):
        con.close()
        return "Απαιτείται έγκυρη απάντηση σε κάθε τραγούδι.", 400
    now = datetime.now().isoformat(timespec="seconds")
    try:
        cur = con.execute("""INSERT INTO test_participants
            (name,age,area,email,email_normalized,marketing_consent,favorite_station,
             weekly_stations,listening_places,listening_method,listening_times,created_at,gender,postal_code,listening_duration)
             VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
             (d["name"],d["age"],d["area"],d["email"],d["email_normalized"],
              d["marketing_consent"],d["favorite_station"]," | ".join(d["weekly_stations"]),
              " | ".join(d["listening_places"]),d["listening_method"]," | ".join(d["listening_times"]),now,d["gender"] or None,d["postal_code"] or None,d["listening_duration"] or None))
        for song in songs:
            con.execute("INSERT INTO test_answers VALUES (?,?,?,?)",
                        (cur.lastrowid, song["id"], request.form[f"song_{song['id']}"], now))
        con.commit()
    except sqlite3.IntegrityError:
        con.rollback()
        con.close()
        return render_template("already_voted.html", email=d["email"])
    finally:
        try: con.close()
        except Exception: pass
    return render_template("thanks.html")

def summary_for(con):
    counts_for_rows = current_app.config["TEST_COUNTS_FN"]
    metrics_from_counts = current_app.config["TEST_METRICS_FN"]
    AGE_GROUPS = current_app.config["TEST_AGE_GROUPS"]
    result = []
    for song in songs_for(con):
        rows = con.execute("SELECT answer_code FROM test_answers WHERE song_id=?", (song["id"],)).fetchall()
        item = {"TITLE":song["title"], "ARTIST":song["artist"],"YEAR":song["year"],"DECADE":str(song["year"]//10*10)+"s" if song["year"] else "",
                **metrics_from_counts(counts_for_rows(rows), len(rows))}
        for age in AGE_GROUPS:
            age_rows = con.execute("""SELECT a.answer_code FROM test_answers a
                JOIN test_participants p ON p.id=a.participant_id
                WHERE a.song_id=? AND p.age=?""", (song["id"],age)).fetchall()
            metrics = metrics_from_counts(counts_for_rows(age_rows),len(age_rows))
            item[f"POSITIVE {age}"] = metrics["POSITIVE"]
            item[f"TOTAL {age}"] = metrics["TOTAL_SCORE"]
        result.append(item)
    return sorted(result,key=lambda x:x["TOTAL_SCORE"],reverse=True)

@test_bp.route("/export-excel")
def export_excel():
    if not admin_only(): return redirect(url_for("admin_login"))
    AGE_GROUPS = current_app.config["TEST_AGE_GROUPS"]
    counts_for_rows = current_app.config["TEST_COUNTS_FN"]
    metrics_from_counts = current_app.config["TEST_METRICS_FN"]
    con = connection()
    summary = summary_for(con)
    ages = []
    for song in songs_for(con):
        for age in AGE_GROUPS:
            rows = con.execute("""SELECT a.answer_code FROM test_answers a
                JOIN test_participants p ON p.id=a.participant_id
                WHERE a.song_id=? AND p.age=?""",(song["id"],age)).fetchall()
            ages.append({"TITLE":song["title"],"ARTIST":song["artist"],"YEAR":song["year"],"AGE_GROUP":age,
                         **metrics_from_counts(counts_for_rows(rows),len(rows))})
    raw = con.execute("""SELECT p.id AS participant_id,p.name,p.age,p.area,p.email,p.marketing_consent,
       p.favorite_station,p.weekly_stations,p.listening_places,p.listening_method,p.listening_times,
       s.artist,s.title,s.year,a.answer_code,a.answered_at
       FROM test_answers a JOIN test_participants p ON p.id=a.participant_id
       JOIN test_songs s ON s.id=a.song_id ORDER BY p.id,s.id""").fetchall()
    participants = con.execute("SELECT * FROM test_participants ORDER BY id").fetchall()
    con.close()
    out = BytesIO()
    with pd.ExcelWriter(out, engine="openpyxl") as writer:
        pd.DataFrame(summary).to_excel(writer,index=False,sheet_name="Radio Summary")
        pd.DataFrame(ages).to_excel(writer,index=False,sheet_name="Age Group Summary")
        pd.DataFrame([dict(x) for x in raw]).to_excel(writer,index=False,sheet_name="Raw Song Answers")
        pd.DataFrame([dict(x) for x in participants]).to_excel(writer,index=False,sheet_name="Participants")
        for ws in writer.book.worksheets:
            ws.freeze_panes="A2"
            for col in ws.columns:
                ws.column_dimensions[col[0].column_letter].width=min(48,max(12,max(len(str(c.value or "")) for c in col)+2))
    out.seek(0)
    return send_file(out,as_attachment=True,download_name="love975_TEST_results.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


def filter_audience_rows(rows):
    from datetime import timedelta
    rows = list(rows)
    options = {k: sorted({v.strip() for row in rows if k in row.keys() for v in (row[k] or "").split("|") if v.strip()}) for k in ("age","favorite_station","area","gender","listening_places","listening_times","listening_method")}
    selected = {k: request.args.get(k,"") for k in options}
    period = request.args.get("period","all")
    if period in ("14","90","365"):
        cutoff = (datetime.now().date()-timedelta(days=int(period)-1)).isoformat()
        rows = [row for row in rows if (row["created_at"] or "")[:10] >= cutoff]
    rows = [row for row in rows if all(not v or (k in row.keys() and v in {part.strip() for part in (row[k] or "").split("|")}) for k,v in selected.items())]
    return rows, options, selected, period

@test_bp.route("/analytics")
def analytics():
    if not admin_only():
        return redirect(url_for("admin_login"))
    view = request.args.get("view", "overview")
    if view not in ("overview", "audience", "music", "cross", "competition", "geography"): view = "overview"
    if request.args.get("demo") == "1":
        from random import Random
        from datetime import timedelta
        rng = Random(975)
        ages = ["18-24","25-34","35-44","45-54","55-64","65-74","75+"]
        stations = ["LOVE 97,5","Σταθμός A","Σταθμός B","Σταθμός C"]
        rows = [dict(age=rng.choice(ages), gender=rng.choice(["Γυναίκα","Άνδρας","Άλλο / δεν επιθυμώ να απαντήσω"]), area=rng.choice(["Αθήνα","Πειραιάς","Γλυφάδα","Χαλάνδρι"]), favorite_station=rng.choice(stations), weekly_stations=" | ".join(rng.sample(stations,2)), listening_places=rng.choice(["Σπίτι","Αυτοκίνητο","Εργασία","Σπίτι | Αυτοκίνητο"]), listening_method=rng.choice(["FM","Internet","FM και Internet"]), listening_times=rng.choice(["Πρωί","Μεσημέρι","Απόγευμα","Βράδυ"]), created_at=(datetime.now()-timedelta(days=rng.randrange(14))).isoformat()) for _ in range(500)]
        for row in rows:
            row["postal_code"] = {"Αθήνα":"10563","Πειραιάς":"18535","Γλυφάδα":"16675","Χαλάνδρι":"15234"}[row["area"]]
            row["listening_duration"] = rng.choice(["Κάτω από 30 λεπτά","30–60 λεπτά","1–2 ώρες","2–4 ώρες","Πάνω από 4 ώρες"])
        for i,row in enumerate(rows):
            row["id"] = i
        all_rows = rows
        rows, options, selected, period = filter_audience_rows(rows)
        songs = [("ABBA","Dancing Queen"),("Queen","Radio Ga Ga"),("George Michael","Careless Whisper"),("Madonna","La Isla Bonita"),("a-ha","Take On Me"),("Toto","Africa"),("Roxette","It Must Have Been Love"),("Eurythmics","Sweet Dreams"),("Bon Jovi","Always"),("Bryan Adams","Heaven"),("Celine Dion","Because You Loved Me"),("Whitney Houston","I Will Always Love You"),("Sting","Fields of Gold"),("Dido","Thank You"),("Robbie Williams","Angels"),("Coldplay","Clocks"),("Adele","Someone Like You"),("The Police","Every Breath You Take"),("Phil Collins","Against All Odds"),("Scorpions","Still Loving You"),("Μιχάλης Χατζηγιάννης","Χέρια ψηλά"),("Άννα Βίσση","Δώδεκα"),("Σάκης Ρουβάς","Σ' έχω ερωτευθεί"),("Κώστας Μπίγαλης","Μικρή μου μέλισσα"),("Πυξ Λαξ","Μοναξιά μου όλα"),("Ελευθερία Αρβανιτάκη","Δυνατά"),("Μπλε","Φοβάμαι"),("Δέσποινα Βανδή","Υποφέρω"),("Γιώργος Μαζωνάκης","Το Gucci φόρεμα"),("Μέλισσες","Κρυφά")]
        counts = current_app.config["TEST_COUNTS_FN"]
        metrics = current_app.config["TEST_METRICS_FN"]
        def demo_scores(members):
            result = []
            for j,(artist,title) in enumerate(songs):
                answers = []
                for member in members:
                    vote_rng = Random(975000 + j*1000 + member["id"])
                    affinity = (j*7 % 23) + (8 if (int(member["age"][:2])//10+j)%3 == 0 else 0)
                    code = vote_rng.choices(["FAV","LIKE","SOSO","BURN","NEG","UNFAM"], weights=[15+affinity,30,18,8+j%9,12,8])[0]
                    answers.append({"answer_code":code})
                result.append(dict(TITLE=title,ARTIST=artist,**metrics(counts(answers),len(answers))))
            return sorted(result,key=lambda s:s["TOTAL_SCORE"],reverse=True)
        if request.args.get("song_profile") == "1":
            return render_song_profile(songs, rows if view == "cross" else all_rows, demo_scores, True)
        if view == "music":
            rows = all_rows
        overall = demo_scores(all_rows)
        music = demo_scores(rows) if view == "cross" else overall
        return render_template("audience_analytics.html", audience=build_audience(rows), summary=overall[:5], song_count=len(songs), demo=True, view=view, music=music, options=options, selected=selected, period=period)
    con = connection()
    try:
        rows = con.execute("""SELECT id, age, area, favorite_station, gender, postal_code, listening_duration,
            weekly_stations, listening_places, listening_method, listening_times, created_at
            FROM test_participants""").fetchall()
        all_rows = rows
        rows, options, selected, period = filter_audience_rows(rows)
        if view == "music":
            rows = all_rows
        if request.args.get("song_profile") == "1":
            songs = [(s["artist"],s["title"]) for s in songs_for(con)]
            def real_scores(members):
                ids = {m["id"] for m in members}
                counts = current_app.config["TEST_COUNTS_FN"]
                metrics = current_app.config["TEST_METRICS_FN"]
                result = []
                for s in songs_for(con):
                    answers = [a for a in con.execute("SELECT participant_id,answer_code FROM test_answers WHERE song_id=?", (s["id"],)) if a["participant_id"] in ids]
                    result.append(dict(TITLE=s["title"],ARTIST=s["artist"],**metrics(counts(answers),len(answers))))
                return result
            return render_song_profile(songs, rows, real_scores, False)
        audience = build_audience(rows)
        music = summary_for(con)
        summary = [r for r in music if r["N"] > 0][:5]
        if view == "cross":
            ids = {row["id"] for row in rows}
            counts = current_app.config["TEST_COUNTS_FN"]
            metrics = current_app.config["TEST_METRICS_FN"]
            music = []
            for song in songs_for(con):
                answers = [a for a in con.execute("SELECT participant_id, answer_code FROM test_answers WHERE song_id=?", (song["id"],)) if a["participant_id"] in ids]
                music.append(dict(TITLE=song["title"], ARTIST=song["artist"], YEAR=song["year"], **metrics(counts(answers), len(answers))))
            music.sort(key=lambda r:r["TOTAL_SCORE"], reverse=True)
        song_count = len(songs_for(con))
    finally:
        con.close()
    return render_template("audience_analytics.html", audience=audience,
                           summary=summary, song_count=song_count, view=view, music=music, options=options, selected=selected, period=period)


@test_bp.route("/station-profile", methods=["GET","POST"])
def station_profile():
    if not admin_only():
        return redirect(url_for("admin_login"))
    import json
    schedulers = ["Δεν ορίστηκε","Powergold","MusicMaster","GSelector","RCS Selector","Jazler","Άλλο","Χωρίς πρόγραμμα"]
    formats = ["Adult Contemporary","Hot AC","CHR / Top 40","Classic Hits","Rock","Greek Mainstream","Jazz / Soul","Custom"]
    ages = ["18-24","25-34","35-44","45-54","55-64","65-74","75+"]
    decades = [str(y)+"s" for y in range(1950,2030,10)]
    defaults = dict(name="LOVE 97,5", scheduler="Δεν ορίστηκε", format="Adult Contemporary", ages=["35-44","45-54","55-64"], decades=["1980s","1990s","2000s"], genres="", languages="", categories="", positive="", burn="")
    con = connection()
    try:
        row = con.execute("SELECT value FROM test_settings WHERE key=?",("station_profile_v1",)).fetchone()
        profile = {**defaults, **json.loads(row["value"])} if row else defaults
        if not session.get("station_profile_csrf"):
            session["station_profile_csrf"] = secrets.token_urlsafe(32)
        error = None
        if request.method == "POST":
            if not hmac.compare_digest(request.form.get("csrf",""),session["station_profile_csrf"]):
                return "Invalid CSRF token",403
            f = request.form
            profile = dict(name=f.get("name","").strip()[:100],scheduler=f.get("scheduler","Δεν ορίστηκε"),format=f.get("format",""),ages=[a for a in ages if a in f.getlist("ages")],decades=[d for d in decades if d in f.getlist("decades")],genres=f.get("genres","").strip()[:1000],languages=f.get("languages","").strip()[:500],categories=f.get("categories","").strip()[:2000],positive=f.get("positive","").strip(),burn=f.get("burn","").strip())
            if not profile["name"] or profile["format"] not in formats or profile["scheduler"] not in schedulers:
                error = "Συμπλήρωσε όνομα και έγκυρο format."
            for key in ("positive","burn"):
                value = profile[key]
                if value and (not value.isascii() or not value.isdigit() or len(value)>3 or int(value)>100):
                    error = "Τα προαιρετικά όρια πρέπει να είναι 0–100."
            if not error:
                con.execute("INSERT OR REPLACE INTO test_settings (key,value) VALUES (?,?)",("station_profile_v1",json.dumps(profile,ensure_ascii=False)))
                con.commit()
                return redirect(url_for("test_mode.station_profile",saved=1))
        return render_template("station_profile.html",profile=profile,formats=formats,schedulers=schedulers,ages=ages,decades=decades,error=error,saved=request.args.get("saved")=="1",csrf=session["station_profile_csrf"])
    finally:
        con.close()


def render_song_profile(songs, members, score_fn, demo):
    title, artist = request.args.get("title",""), request.args.get("artist","")
    if songs.count((artist,title)) != 1:
        return "Song not found or ambiguous",404
    def score(group):
        return next((s for s in score_fn(group) if s["TITLE"] == title and s["ARTIST"] == artist),None)
    overall = score(members)
    sections = []
    for field,label in [("age","Ηλικία"),("gender","Φύλο"),("favorite_station","Αγαπημένος σταθμός")]:
        values = sorted({m[field] or "Δεν καταγράφηκε" for m in members})
        groups = []
        for value in values:
            group = [m for m in members if (m[field] or "Δεν καταγράφηκε") == value]
            s = score(group)
            if s and s["N"] >= 5:
                groups.append(dict(label=value,score=s))
        sections.append(dict(label=label,groups=groups))
    return render_template("song_profile.html",song=overall,sections=sections,demo=demo,back=url_for("test_mode.analytics",**{k:v for k,v in request.args.items() if k not in ("song_profile","title","artist")}))


@test_bp.route("/song-history", methods=["GET","POST"])
def song_history():
    if not admin_only():
        return redirect(url_for("admin_login"))
    import json
    demo = request.args.get("demo") == "1"
    con = connection()
    try:
        from historical_import import ensure_history
        ensure_history(con)
        con.commit()
        if not session.get("history_csrf"):
            session["history_csrf"] = secrets.token_urlsafe(32)
        error = None
        if request.method == "POST":
            if demo or not hmac.compare_digest(request.form.get("csrf",""),session["history_csrf"]):
                return "Forbidden",403
            import hashlib
            label = request.form.get("label","").strip()[:100]
            con.execute("BEGIN IMMEDIATE")
            results = [s for s in summary_for(con) if s["N"] > 0]
            raw = json.dumps(results,ensure_ascii=False,sort_keys=True)
            fingerprint = hashlib.sha256(raw.encode()).hexdigest()
            if not label or not results:
                error = "Χρειάζεται τίτλος έρευνας και τουλάχιστον μία αξιολόγηση."
            elif con.execute("SELECT 1 FROM test_history_snapshots WHERE fingerprint=?",(fingerprint,)).fetchone():
                error = "Τα ίδια συγκεντρωτικά αποτελέσματα έχουν ήδη αποθηκευτεί."
            else:
                con.execute("INSERT INTO test_history_snapshots(label,created_at,results,fingerprint) VALUES (?,?,?,?)",(label,datetime.now().isoformat(),raw,fingerprint))
                con.commit()
                return redirect(url_for("test_mode.song_history",view="researches"))
            con.rollback()
        if demo:
            snapshots = []
            for i,(month,n) in enumerate([("2026-05-15",320),("2026-06-15",410),("2026-09-15",380),("2026-10-15",450),("2026-11-15",500)]):
                results = []
                for j,(artist,title) in enumerate([("George Michael","Careless Whisper"),("ABBA","Dancing Queen"),("Queen","Radio Ga Ga")]):
                    results.append(dict(ARTIST=artist,TITLE=title,N=n,POSITIVE=[69,72,75,73,78][i]-j*3,BURN=[7,8,12,11,9][i]+j,TOTAL_SCORE=[52,55,57,56,60][i]-j*2))
                snapshots.append(dict(label="Demo "+month,created_at=month,results=results))
        else:
            snapshots = [dict(id=s["id"],label=s["label"],created_at=s["created_at"],research_date=s["research_date"],source_file=s["source_file"],results=json.loads(s["results"])) for s in con.execute("SELECT * FROM test_history_snapshots ORDER BY COALESCE(research_date, substr(created_at,1,10)), id")]
        library = {}
        years = {}
        catalog = {}
        for snap in snapshots:
            for s in snap["results"]:
                key = (s["ARTIST"] or "",s["TITLE"])
                library.setdefault(key,[]).append(dict(label=snap["label"],date=snap.get("research_date") or snap["created_at"][:10],score=s))
                if valid_year(s.get("YEAR")):
                    years[key] = s["YEAR"]
        if not demo:
            for s in songs_for(con):
                key = (s["artist"] or "",s["title"])
                library.setdefault(key,[])
                if valid_year(s["year"]):
                    years[key] = s["year"]
        if not demo:
            from library_import import key as catalog_key
            ensure_catalog(con)
            known = {}
            for k in library:
                known.setdefault(catalog_key(*k),[]).append(k)
            for imported in con.execute("SELECT * FROM test_library_catalog"):
                k = (imported["artist"],imported["title"])
                matches = known.get((imported["artist_key"],imported["title_key"]),[])
                if k not in library and len(matches)==1:
                    k=matches[0]
                library.setdefault(k,[])
                catalog[k]=json.loads(imported["metadata"])
                if k not in years and valid_year(imported["year"]):
                    years[k]=imported["year"]
        view = request.args.get("view","songs" if request.args.get("title") else "researches")
        year_filter = library_year_filter(years)
        filtered = {key:history for key,history in library.items() if year_matches(years.get(key),year_filter)}
        if view in ("library","powergold"):
            return render_music_library(con, filtered if view=="library" else library, demo, years, year_filter, catalog)
        title,artist = request.args.get("title",""),request.args.get("artist","")
        selected = library.get((artist,title),[]) if title else []
        return render_template("song_history.html",demo=demo,library=sorted(filtered.items()),years=years,year_filter=year_filter,selected=selected,title=title,artist=artist,error=error,csrf=session["history_csrf"],snapshots=snapshots,archive_view=view)
    finally:
        con.close()


@test_bp.route("/history-export/<int:snapshot_id>")
def history_export(snapshot_id):
    if not admin_only():
        return redirect(url_for("admin_login"))
    import json
    con = connection()
    try:
        table = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='test_history_snapshots'").fetchone()
        row = con.execute("SELECT * FROM test_history_snapshots WHERE id=?", (snapshot_id,)).fetchone() if table else None
        if not row:
            return "Archive not found", 404
        results = json.loads(row["results"])
        out = BytesIO()
        with pd.ExcelWriter(out, engine="openpyxl") as writer:
            pd.DataFrame(results).to_excel(writer,index=False,sheet_name="Archived Summary")
            pd.DataFrame([{"Research":row["label"],"Saved at":row["created_at"],"Research date":row["research_date"] if "research_date" in row.keys() else None,"Source file":row["source_file"] if "source_file" in row.keys() else None,"Note":"Aggregated snapshot only; no individual participant data."}]).to_excel(writer,index=False,sheet_name="Research")
            for ws in writer.book.worksheets:
                ws.freeze_panes = "A2"
                for cells in ws.columns:
                    for cell in cells:
                        if cell.data_type == "f":
                            cell.data_type = "s"
        out.seek(0)
        return send_file(out,as_attachment=True,download_name=f"love975-test-history-{snapshot_id}.xlsx",
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    finally:
        con.close()


def library_year_filter(years):
    """Filter the known recording year, not the date of the research snapshot."""
    values = {k: request.args.get(k,"").strip() for k in ("year","year_from","year_to","decade")}
    error = None
    for k in ("year","year_from","year_to"):
        if k == "year" and values[k] == "unknown":
            continue
        try:
            values[k] = parse_year(values[k])
        except ValueError:
            error = "Μη έγκυρο έτος."
            values[k] = None
    decades = sorted({year//10*10 for year in years.values() if valid_year(year)})
    decade = values["decade"]
    if decade and (not decade.isascii() or not decade.isdigit() or int(decade) not in decades):
        error = "Μη έγκυρη δεκαετία."
        decade = ""
    if values["year_from"] and values["year_to"] and values["year_from"] > values["year_to"]:
        error = "Το αρχικό έτος πρέπει να είναι πριν ή ίσο με το τελικό."
    if values["year"] == "unknown" and (values["year_from"] or values["year_to"] or decade):
        error = "Το φίλτρο χωρίς έτος δεν συνδυάζεται με εύρος ή δεκαετία."
    return {**values,"decade":int(decade) if decade else None,"decades":decades,"years":sorted(set(years.values())),"max_year":date.today().year,"error":error}

def year_matches(year, filters):
    if filters["error"]:
        return False
    if filters["year"] == "unknown":
        return year is None
    if not any(filters[k] for k in ("year","year_from","year_to","decade")):
        return True
    if not valid_year(year):
        return False
    return (not filters["year"] or year == filters["year"]) and (not filters["year_from"] or year >= filters["year_from"]) and (not filters["year_to"] or year <= filters["year_to"]) and (not filters["decade"] or year//10*10 == filters["decade"])

def render_music_library(con, library, demo, years, year_filter, catalog):
    import json
    from datetime import date
    row = con.execute("SELECT value FROM test_settings WHERE key=?",("station_profile_v1",)).fetchone()
    profile = json.loads(row["value"]) if row else {}
    def threshold(key):
        value = str(profile.get(key,""))
        return int(value) if value.isascii() and value.isdigit() and len(value)<=3 and int(value)<=100 else None
    positive, burn = threshold("positive"), threshold("burn")
    entries = []
    for (artist,title),history in library.items():
        latest = history[-1] if history else None
        previous = history[-2] if len(history)>1 else None
        delta = round(latest["score"]["POSITIVE"]-previous["score"]["POSITIVE"],2) if previous else None
        days = (date.today()-date.fromisoformat(latest["date"])).days if latest and len(latest["date"])==10 else None
        flags = []
        if not latest: flags.append("untested")
        if delta is not None and delta>0: flags.append("rising")
        if delta is not None and delta<0: flags.append("falling")
        if latest and burn is not None and latest["score"]["BURN"]>burn: flags.append("burn")
        if latest and positive is not None and latest["score"]["POSITIVE"]<positive: flags.append("low")
        entries.append(dict(artist=artist,title=title,year=years.get((artist,title)),metadata=catalog.get((artist,title),{}),count=len(history),latest=latest,delta=delta,days=days,flags=flags))
    entries.sort(key=lambda e:(e["artist"].casefold(),e["title"].casefold()))
    if request.args.get("view") == "powergold":
        return render_template("powergold_intelligence.html",entries=entries,demo=demo,positive=positive,burn=burn,profile=profile)
    return render_template("music_library.html",entries=entries,demo=demo,positive=positive,burn=burn,year_filter=year_filter)


@test_bp.route("/research-import",methods=["GET","POST"])
def research_import():
    if not admin_only():
        return redirect(url_for("admin_login"))
    from research_import import inspect_workbook
    if not session.get("import_csrf"):
        session["import_csrf"]=secrets.token_urlsafe(32)
    result,error=None,None
    if request.method=="POST":
        if not hmac.compare_digest(request.form.get("csrf",""),session["import_csrf"]):
            return "Forbidden",403
        try:
            upload=request.files.get("workbook")
            if not upload or not upload.filename.lower().endswith(".xlsx"):
                raise ValueError("Select an XLSX workbook")
            result=inspect_workbook(upload.stream.read(8*1024*1024+1),request.form.get("sheet"),int(request.form.get("header",1)),int(request.form.get("levels",1)))
        except Exception:
            error="Δεν ήταν δυνατή η ανάγνωση. Ελέγξτε το XLSX, το φύλλο και τις γραμμές επικεφαλίδων (όριο 8 MB / 300 στήλες)."
    return render_template("research_import.html",result=result,error=error,csrf=session["import_csrf"])


def ensure_catalog(con):
    con.execute("""CREATE TABLE IF NOT EXISTS test_library_catalog (
        artist_key TEXT NOT NULL, title_key TEXT NOT NULL, artist TEXT NOT NULL, title TEXT NOT NULL,
        year INTEGER, metadata TEXT NOT NULL, imported_at TEXT NOT NULL, PRIMARY KEY (artist_key,title_key))""")
    con.execute("""CREATE TABLE IF NOT EXISTS test_library_import_drafts (
        token TEXT PRIMARY KEY, owner TEXT NOT NULL, expires INTEGER NOT NULL, data TEXT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS test_library_import_profiles (
        name TEXT PRIMARY KEY, headings TEXT NOT NULL, mapping TEXT NOT NULL)""")
    con.commit()


@test_bp.route("/library-import",methods=["GET","POST"])
def library_import():
    if not admin_only():
        return redirect(url_for("admin_login"))
    import json, time
    from library_import import FIELDS, MAX_BYTES, read_library, suggested, map_rows, key
    owner=session.setdefault("library_import_csrf",secrets.token_urlsafe(32))
    con=connection()
    error=message=None
    data=mapping=preview=None
    token=""
    try:
        ensure_catalog(con)
        now=int(time.time())
        if request.method=="POST":
            if not hmac.compare_digest(request.form.get("csrf",""),owner):
                return "Forbidden",403
            con.execute("DELETE FROM test_library_import_drafts WHERE expires < ?",(now,))
            con.commit()
            action=request.form.get("action")
            try:
                if action=="upload":
                    f=request.files.get("library")
                    if not f or "." not in f.filename:
                        raise ValueError("Επίλεξε αρχείο.")
                    data=read_library(f.stream.read(MAX_BYTES+1),f.filename.rsplit(".",1)[-1].lower(),request.form.get("sheet","").strip(),int(request.form.get("header",1)))
                    mapping=suggested(data["headings"])
                    selected=request.form.get("profile","")
                    profile=con.execute("SELECT * FROM test_library_import_profiles WHERE name=?",(selected,)).fetchone() if selected else None
                    if profile and json.loads(profile["headings"])==data["headings"]:
                        mapping=json.loads(profile["mapping"])
                    elif selected:
                        message="Οι επικεφαλίδες άλλαξαν. Έλεγξε ξανά την αντιστοίχιση."
                    token=secrets.token_urlsafe(32)
                    payload=json.dumps({"data":data,"mapping":mapping},ensure_ascii=False)
                    if len(payload.encode())>MAX_BYTES*2:
                        raise ValueError("Πολύ μεγάλο αρχείο μετά την ανάλυση.")
                    con.execute("DELETE FROM test_library_import_drafts WHERE owner=?",(owner,))
                    con.execute("INSERT INTO test_library_import_drafts VALUES (?,?,?,?)",(token,owner,now+1800,payload))
                    con.commit()
                elif action in ("preview","confirm"):
                    token=request.form.get("token","")
                    draft=con.execute("SELECT data FROM test_library_import_drafts WHERE token=? AND owner=? AND expires>=?",(token,owner,now)).fetchone()
                    if not draft:
                        raise ValueError("Η προεπισκόπηση έληξε. Ανέβασε ξανά το αρχείο.")
                    payload=json.loads(draft["data"])
                    data=payload["data"]
                    if action=="preview":
                        mapping={f:int(request.form["map_"+f]) if request.form.get("map_"+f,"") else None for f in FIELDS}
                        rows,invalid=map_rows(data,mapping)
                        name=request.form.get("profile_name","").strip()[:100]
                        payload.update(mapping=mapping,confirmed_preview=True,profile_name=name)
                        con.execute("UPDATE test_library_import_drafts SET data=? WHERE token=?",(json.dumps(payload,ensure_ascii=False),token))
                        con.commit()
                    else:
                        if not payload.get("confirmed_preview"):
                            raise ValueError("Πρέπει πρώτα να γίνει προεπισκόπηση.")
                        mapping=payload["mapping"]
                        rows,invalid=map_rows(data,mapping)
                        name=payload.get("profile_name","")
                    # Classify using only the isolated catalog. Existing metadata is not overwritten.
                    existing={(r[0],r[1]) for r in con.execute("SELECT artist_key,title_key FROM test_library_catalog")}
                    new=[r for r in rows if key(r["artist"],r["title"]) not in existing]
                    if action=="preview":
                        preview=dict(new=len(new),existing=len(rows)-len(new),invalid=len(invalid),issues=invalid[:15],sample=rows[:10],profile_name=name)
                    else:
                        con.execute("BEGIN IMMEDIATE")
                        added=0
                        for r in new:
                            k=key(r["artist"],r["title"])
                            cursor=con.execute("INSERT OR IGNORE INTO test_library_catalog VALUES (?,?,?,?,?,?,?)",(*k,r["artist"],r["title"],r["year"],json.dumps(r,ensure_ascii=False),datetime.now().isoformat()))
                            added+=cursor.rowcount
                        if name:
                            con.execute("INSERT OR REPLACE INTO test_library_import_profiles VALUES (?,?,?)",(name,json.dumps(data["headings"],ensure_ascii=False),json.dumps(mapping)))
                        con.execute("DELETE FROM test_library_import_drafts WHERE token=? AND owner=?",(token,owner))
                        con.commit()
                        return redirect(url_for("test_mode.library_import",added=added,skipped=len(rows)-added,invalid=len(invalid)))
                else:
                    return "Invalid action",400
            except ValueError as exc:
                con.rollback();error=str(exc)
            except Exception:
                con.rollback();error="Δεν ήταν δυνατή η ανάγνωση ή η εισαγωγή. Έλεγξε τη μορφή αρχείου."
        profiles=[r[0] for r in con.execute("SELECT name FROM test_library_import_profiles ORDER BY name")]
        count=con.execute("SELECT COUNT(*) FROM test_library_catalog").fetchone()[0]
        if request.args.get("added","").isdigit():
            message=f"Εισαγωγή: {request.args['added']} νέα τραγούδια, {request.args.get('skipped','0')} υπάρχοντα, {request.args.get('invalid','0')} γραμμές προς έλεγχο."
        return render_template("library_import.html",csrf=owner,data=data,mapping=mapping or {},preview=preview,token=token,error=error,message=message,profiles=profiles,count=count,fields=FIELDS)
    finally:
        con.close()


@test_bp.route("/library-import/template")
def library_import_template():
    if not admin_only():
        return redirect(url_for("admin_login"))
    import csv,io
    out=io.StringIO()
    csv.writer(out).writerow(["Artist","Title","Year","Song ID","Category","Plays","Genre","Language","BPM","Duration","Last Played"])
    return send_file(BytesIO(out.getvalue().encode("utf-8-sig")),as_attachment=True,download_name="music_library_template.csv",mimetype="text/csv")

@test_bp.route("/historical-import",methods=["GET","POST"])
def historical_import():
    if not admin_only():
        return redirect(url_for("admin_login"))
    import json,time
    from historical_import import ensure_history,parse_bundle,classify,MAX_BYTES
    csrf=session.setdefault("historical_import_csrf",secrets.token_urlsafe(32))
    con=connection()
    preview=error=message=None
    token=""
    try:
        con.execute("BEGIN IMMEDIATE")
        ensure_history(con)
        con.commit()
        now=int(time.time())
        if request.method=="POST":
            if not hmac.compare_digest(request.form.get("csrf",""),csrf):
                return "Forbidden",403
            try:
                con.execute("BEGIN IMMEDIATE")
                con.execute("DELETE FROM test_history_import_drafts WHERE expires<?",(now,))
                action=request.form.get("action")
                if action=="preview":
                    f=request.files.get("bundle")
                    if not f or not f.filename.lower().endswith(".json"):
                        raise ValueError("Επίλεξε αρχείο JSON ιστορικού.")
                    records=parse_bundle(f.stream.read(MAX_BYTES+1))
                    preview=classify(con,records)
                    token=secrets.token_urlsafe(32)
                    con.execute("DELETE FROM test_history_import_drafts WHERE owner=?",(csrf,))
                    con.execute("INSERT INTO test_history_import_drafts VALUES (?,?,?,?)",(token,csrf,now+1800,json.dumps(records,ensure_ascii=False)))
                elif action=="confirm":
                    draft=con.execute("SELECT data FROM test_history_import_drafts WHERE token=? AND owner=? AND expires>=?",(request.form.get("token",""),csrf,now)).fetchone()
                    if not draft:
                        raise ValueError("Η προεπισκόπηση έληξε. Ανέβασε ξανά το αρχείο.")
                    results=classify(con,json.loads(draft["data"]),save=True)
                    counts={status:sum(r["status"]==status for r in results) for status in ("new","duplicate","conflict")}
                    message=f"Εισαγωγή: {counts['new']} νέες, {counts['duplicate']} ήδη αποθηκευμένες, {counts['conflict']} συγκρούσεις (δεν αντικαταστάθηκαν)."
                    con.execute("DELETE FROM test_history_import_drafts WHERE owner=?",(csrf,))
                else:
                    return "Invalid action",400
                con.commit()
            except (ValueError,TypeError,KeyError):
                con.rollback()
                error="Μη έγκυρο αρχείο ή ληγμένη προεπισκόπηση. Δεν έγινε εισαγωγή."
        return render_template("historical_import.html",csrf=csrf,token=token,preview=preview,error=error,message=message)
    finally:
        con.close()
