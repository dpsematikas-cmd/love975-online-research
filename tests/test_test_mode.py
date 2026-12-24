"""Run locally: python -m unittest discover -s tests -v
No production server, production database, or Railway access is required.
"""
import io
import os
import tempfile
import unittest

class TestModeIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="love975-testmode-")
        os.environ["DATA_DIR"] = cls.tmp.name
        os.environ["SECRET_KEY"] = "isolated-test-key"
        os.environ["ADMIN_PASSWORD"] = "isolated-test-password"
        os.environ["ADMIN_USERNAME"] = "admin"
        import app
        cls.app = app.app
        cls.app.config.update(TESTING=True)
        cls.client = cls.app.test_client()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.client = self.app.test_client()

    def admin_login(self):
        response = self.client.post("/admin-login", data={
            "username":"admin","password":"isolated-test-password"
        })
        self.assertEqual(response.status_code,302)
        with self.client.session_transaction() as sess:
            self.assertTrue(sess["admin_logged_in"])

    def test_catalog_import(self):
        from test_mode import connection
        from library_import import read_library
        from openpyxl import Workbook
        wb=Workbook()
        wb.active.append(["Title","Artist","Year"])
        wb.active.append(["Spreadsheet track","Example","2001"])
        buffer=io.BytesIO()
        wb.save(buffer)
        self.assertEqual(read_library(buffer.getvalue(),"xlsx")["rows"][0],["Spreadsheet track","Example","2001"])
        self.assertEqual(self.client.get("/test-mode/library-import").status_code,302)
        self.admin_login()
        self.assertEqual(self.client.get("/test-mode/library-import").status_code,200)
        with self.client.session_transaction() as sess:
            csrf=sess["library_import_csrf"]
        raw=b"Category;Title;Artist;Year;Plays\nGOLD;Catalog Track;Catalog Artist;1988;7\nGOLD;Catalog Track;Catalog Artist;1988;7\nHOT;;Missing;1989;2\n"
        def upload():
            p=self.client.post("/test-mode/library-import",data={"csrf":csrf,"action":"upload","library":(io.BytesIO(raw),"catalog.csv")},content_type="multipart/form-data")
            self.assertEqual(p.status_code,200)
            con=connection()
            token=con.execute("SELECT token FROM test_library_import_drafts WHERE owner=?",(csrf,)).fetchone()[0]
            con.close()
            return token
        token=upload()
        self.client.post("/test-mode/library-import",data={"csrf":csrf,"action":"confirm","token":token})
        con=connection()
        self.assertEqual(con.execute("SELECT COUNT(*) FROM test_library_catalog").fetchone()[0],0)
        con.close()
        mapped={"csrf":csrf,"action":"preview","token":token,"map_artist":"2","map_title":"1","map_year":"3","map_plays":"4","map_category":"0","profile_name":"Catalog test"}
        p=self.client.post("/test-mode/library-import",data=mapped)
        self.assertEqual(p.status_code,200)
        self.assertIn(b"Catalog Track",p.data)
        self.assertEqual(self.client.post("/test-mode/library-import",data={"csrf":csrf,"action":"confirm","token":token}).status_code,302)
        con=connection()
        self.assertEqual(con.execute("SELECT COUNT(*) FROM test_library_catalog").fetchone()[0],1)
        self.assertEqual(con.execute("SELECT year FROM test_library_catalog").fetchone()[0],1988)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM test_library_import_profiles").fetchone()[0],1)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM test_answers").fetchone()[0],0)
        con.close()
        self.assertIn(b"Catalog Track",self.client.get("/test-mode/song-history?view=library&year=1988").data)
        self.assertNotIn(b"Catalog Track",self.client.get("/test-mode/song-history?view=library&year=1990").data)
        self.assertIn(b"Catalog Track",self.client.get("/test-mode/song-history?view=powergold").data)
        token=upload()
        self.client.post("/test-mode/library-import",data={**mapped,"token":token})
        self.assertEqual(self.client.post("/test-mode/library-import",data={"csrf":csrf,"action":"confirm","token":token}).status_code,302)
        con=connection()
        self.assertEqual(con.execute("SELECT COUNT(*) FROM test_library_catalog").fetchone()[0],1)
        con.close()

    def test_historical_archive_import(self):
        import json
        from historical_import import FIELDS
        from test_mode import connection
        score={f:50 for f in FIELDS}
        score.update(TITLE="Historical track",ARTIST="Example artist",N=100)
        raw=json.dumps({"format":"love-research-archive-v1","researches":[
            {"id":"test-history-01","label":"Historical test","date":"2026-10","source":"fictional.xlsx","results":[score]}
        ]}).encode()
        endpoint="/test-mode/historical-import"
        self.assertEqual(self.client.get(endpoint).status_code,302)
        self.admin_login()
        self.assertEqual(self.client.get(endpoint).status_code,200)
        with self.client.session_transaction() as sess:
            csrf=sess["historical_import_csrf"]
        con=connection()
        before=[con.execute("SELECT COUNT(*) FROM "+t).fetchone()[0] for t in ("test_songs","test_participants","test_answers")]
        con.close()
        def preview():
            r=self.client.post(endpoint,data={"csrf":csrf,"action":"preview","bundle":(io.BytesIO(raw),"history.json")},content_type="multipart/form-data")
            self.assertEqual(r.status_code,200)
            self.assertIn(b"Historical test",r.data)
            con=connection()
            token=con.execute("SELECT token FROM test_history_import_drafts WHERE owner=?",(csrf,)).fetchone()[0]
            con.close()
            return token
        token=preview()
        con=connection()
        self.assertEqual(con.execute("SELECT COUNT(*) FROM test_history_snapshots WHERE import_key='test-history-01'").fetchone()[0],0)
        con.close()
        self.assertEqual(self.client.post(endpoint,data={"csrf":csrf,"action":"confirm","token":token}).status_code,200)
        token=preview()
        self.assertEqual(self.client.post(endpoint,data={"csrf":csrf,"action":"confirm","token":token}).status_code,200)
        con=connection()
        rows=con.execute("SELECT * FROM test_history_snapshots WHERE import_key='test-history-01'").fetchall()
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["research_date"],"2026-10")
        self.assertEqual(json.loads(rows[0]["results"])[0],score)
        self.assertEqual(before,[con.execute("SELECT COUNT(*) FROM "+t).fetchone()[0] for t in ("test_songs","test_participants","test_answers")])
        con.close()
        self.assertIn(b"Historical test",self.client.get("/test-mode/song-history?view=researches").data)
        self.assertIn(b"Historical track",self.client.get("/test-mode/song-history?view=library").data)

    def test_isolated_vote_and_export(self):
        from test_mode import connection, TEST_DB, TEST_UPLOADS
        from app import DB_PATH
        self.assertNotEqual(TEST_DB, DB_PATH)
        from pathlib import Path
        live_before = Path(DB_PATH).read_bytes()
        self.assertNotEqual(TEST_UPLOADS, os.path.join(os.environ["DATA_DIR"], "uploads"))
        self.admin_login()
        response = self.client.post("/test-mode/admin", data={
            "action":"upload",
            "songs":(io.BytesIO(b"ID3demo"),"Demo Artist - Demo Song.mp3"),
            "years":"1987",
        }, content_type="multipart/form-data")
        self.assertEqual(response.status_code, 200)
        con = connection()
        song = con.execute("SELECT * FROM test_songs").fetchone()
        token = con.execute("SELECT value FROM test_settings WHERE key='invite'").fetchone()[0]
        self.assertIsNotNone(song)
        self.assertEqual(song["year"],1987)
        con.close()
        with self.client.session_transaction() as sess:
            csrf=sess["song_edit_csrf"]
        changed={"action":"edit_song","csrf":csrf,"song_id":song["id"],"artist":"Demo Artist","title":"Demo Song"}
        self.assertEqual(self.client.post("/test-mode/admin",data={**changed,"year":"9999"}).status_code,400)
        self.assertEqual(self.client.post("/test-mode/admin",data={**changed,"year":"1991"}).status_code,200)
        page=self.client.get("/test-mode/analytics?view=music")
        self.assertIn(b'data-decade="1990"',page.data)
        self.assertNotIn("Αυτόματη εύρεση χρονολογιών".encode(),page.data)
        self.assertEqual(self.client.post("/test-mode/metadata/year",json={"title":"Demo Song","artist":"Demo Artist"}).status_code,404)
        with self.client.session_transaction() as sess:
            sess.pop("admin_logged_in", None)
        self.assertEqual(self.client.get("/test-mode/").status_code,403)
        audio_url = "/test-mode/audio/" + song["filename"]
        self.assertEqual(self.client.get(audio_url).status_code,403)
        self.assertEqual(self.client.get("/test-mode/export-excel").status_code,302)
        self.assertEqual(self.client.get("/test-mode/?invite="+token).status_code,200)
        audio = self.client.get(audio_url)
        self.assertEqual(audio.status_code,200)
        audio.close()
        data = {
            "name":"Test", "age":"35-44", "area":"Athens", "email":"test@example.com",
            "favorite_station":"LOVE RADIO 97.5", "weekly_stations":"Κανέναν άλλο", "listening_places":"Σπίτι",
            "listening_method":"Και τα δύο (Internet & FM)", "listening_times":"Πρωί",
            f"song_{song['id']}":"LIKE",
        }
        for field in ("name", "age", "area", "email", "favorite_station", "weekly_stations",
                      "listening_places", "listening_method", "listening_times"):
            incomplete = dict(data)
            del incomplete[field]
            self.assertEqual(self.client.post("/test-mode/check-email",data=incomplete).status_code,400,field)
            self.assertEqual(self.client.post("/test-mode/submit",data=incomplete).status_code,400,field)
        self.assertEqual(self.client.post("/test-mode/submit",data={**data,"email":"invalid"}).status_code,400)
        self.assertEqual(self.client.post("/test-mode/submit",data={**data,"weekly_stations":["Κανέναν άλλο","HIT 88.9"]}).status_code,400)
        self.assertEqual(self.client.post("/test-mode/submit",data={**data,"weekly_stations":"LOVE RADIO 97.5"}).status_code,400)
        self.assertEqual(self.client.post("/test-mode/submit",data={**data,f"song_{song['id']}":"INVALID"}).status_code,400)
        self.assertTrue(self.client.post("/test-mode/check-email",data=data).json["ok"])
        self.assertEqual(self.client.post("/test-mode/submit",data=data).status_code,200)
        con=connection()
        self.assertEqual(con.execute("SELECT COUNT(*) FROM test_participants").fetchone()[0],1)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM test_answers").fetchone()[0],1)
        con.close()
        duplicate = {**data, "email":" TEST@EXAMPLE.COM "}
        self.assertEqual(self.client.post("/test-mode/submit",data=duplicate).status_code,200)
        con=connection()
        self.assertEqual(con.execute("SELECT COUNT(*) FROM test_participants").fetchone()[0],1)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM test_answers").fetchone()[0],1)
        self.assertEqual(con.execute("SELECT listening_method FROM test_participants").fetchone()[0],"Και τα δύο (Internet & FM)")
        con.close()
        self.admin_login()
        excel=self.client.get("/test-mode/export-excel")
        self.assertEqual(excel.status_code,200)
        from openpyxl import load_workbook
        workbook = load_workbook(io.BytesIO(excel.data))
        self.assertEqual(set(workbook.sheetnames), {"Radio Summary","Age Group Summary","Raw Song Answers","Participants"})
        headers = [cell.value for cell in workbook["Radio Summary"][1]]
        self.assertEqual(workbook["Radio Summary"].cell(2,headers.index("YEAR")+1).value,1991)
        self.assertEqual(workbook["Radio Summary"].cell(2,headers.index("DECADE")+1).value,"1990s")
        self.assertEqual(workbook["Participants"].max_row,2)
        self.assertEqual(workbook["Raw Song Answers"].max_row,2)
        workbook.close()
        # Save a synthetic snapshot; check the real archive and history tabs before and after reset.
        page=self.client.get("/test-mode/song-history")
        self.assertEqual(page.status_code,200)
        with self.client.session_transaction() as sess:
            csrf=sess["history_csrf"]
        self.assertEqual(self.client.post("/test-mode/song-history",data={"csrf":csrf,"label":"Synthetic snapshot"}).status_code,302)
        con=connection()
        snapshot=con.execute("SELECT id FROM test_history_snapshots WHERE label='Synthetic snapshot'").fetchone()[0]
        con.close()
        archive=self.client.get("/test-mode/song-history?view=researches")
        self.assertIn(b"Synthetic snapshot",archive.data)
        history=self.client.get("/test-mode/song-history?view=songs")
        self.assertEqual(history.status_code,200)
        self.assertIn(b"Demo Song",history.data)
        for view in ("library","songs"):
            for query,found in (("year=1991",True),("year=1987",False),("year_from=1990&year_to=1999",True),("decade=1990",True),("year=unknown",False),("year_from=2000&year_to=1990",False)):
                filtered=self.client.get(f"/test-mode/song-history?view={view}&{query}")
                self.assertEqual(filtered.status_code,200)
                self.assertEqual(b"Demo Song" in filtered.data,found,(view,query))
        archived_excel=self.client.get(f"/test-mode/history-export/{snapshot}")
        self.assertEqual(archived_excel.status_code,200)
        book=load_workbook(io.BytesIO(archived_excel.data))
        self.assertEqual(set(book.sheetnames),{"Archived Summary","Research"})
        self.assertEqual(book["Archived Summary"].max_row,2)
        book.close()
        self.assertEqual(self.client.post("/test-mode/admin",data={"action":"reset"}).status_code,200)
        con=connection()
        self.assertEqual(con.execute("SELECT COUNT(*) FROM test_participants").fetchone()[0],0)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM test_songs").fetchone()[0],0)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM test_history_snapshots WHERE id=?",(snapshot,)).fetchone()[0],1)
        con.close()
        # The archived release year remains searchable after resetting the current test.
        self.assertIn(b"Demo Song",self.client.get("/test-mode/song-history?view=library&year=1991").data)
        self.assertNotIn(b"Demo Song",self.client.get("/test-mode/song-history?view=library&year=1987").data)
        with self.client.session_transaction() as sess:
            sess.pop("admin_logged_in", None)
        self.assertEqual(self.client.get("/test-mode/?invite="+token).status_code,403)
        self.assertEqual(self.client.post("/test-mode/submit",data=data).status_code,403)
        self.assertEqual(live_before, Path(DB_PATH).read_bytes())

    def test_research_pages_and_demo(self):
        self.admin_login()
        for url in [
            "/test-mode/admin", "/test-mode/analytics", "/test-mode/analytics?view=audience",
            "/test-mode/analytics?view=music","/test-mode/analytics?view=cross",
            "/test-mode/analytics?view=competition","/test-mode/analytics?view=geography",
            "/test-mode/song-history?view=researches","/test-mode/song-history?view=songs",
            "/test-mode/song-history?view=library","/test-mode/song-history?view=powergold",
            "/test-mode/station-profile","/test-mode/research-import",
            "/test-mode/analytics?view=overview&demo=1","/test-mode/analytics?view=music&demo=1",
            "/test-mode/analytics?view=audience&demo=1",
            "/test-mode/analytics?view=cross&demo=1",
            "/test-mode/song-history?view=researches&demo=1",
            "/test-mode/song-history?view=library&demo=1",
            "/test-mode/song-history?view=powergold&demo=1",
        ]:
            response=self.client.get(url)
            self.assertEqual(response.status_code,200,url)
            self.assertEqual(response.data.count(b'class="research-nav"'),1,url)
            self.assertIn(b"love975_logo.jpeg",response.data,url)
        from test_mode import connection
        con=connection()
        self.assertEqual(con.execute("SELECT COUNT(*) FROM test_participants").fetchone()[0],0)
        con.close()

    def test_live_archive_and_validation(self):
        from app import db
        from openpyxl import load_workbook
        self.assertEqual(self.client.get("/export_excel").status_code,302)
        self.assertEqual(self.client.get("/admin/archives").status_code,302)
        self.admin_login()
        # A synthetic active survey in the isolated temporary DB; never production audio.
        response = self.client.post("/admin",data={"action":"upload_songs",
            "songs":(io.BytesIO(b"ID3fixture"),"Synthetic - Track.mp3")},
            content_type="multipart/form-data")
        self.assertEqual(response.status_code,200)
        with db() as con:
            song = con.execute("SELECT id,survey_id FROM songs").fetchone()
            survey_id = song["survey_id"]
            song_id = song["id"]
        data={"name":"Synthetic", "age":"45-54", "area":"Athens", "email":"synthetic@example.com",
              "favorite_station":"LOVE RADIO 97.5", "weekly_stations":"Κανέναν άλλο",
              "listening_places":"Σπίτι", "listening_method":"Και τα δύο (Internet & FM)",
              "listening_times":"Πρωί", f"song_{song_id}":"FAV"}
        for field in ("name","weekly_stations"):
            incomplete = dict(data)
            del incomplete[field]
            self.assertEqual(self.client.post("/check-email",data=incomplete).status_code,400)
            self.assertEqual(self.client.post("/submit",data=incomplete).status_code,400)
        self.assertEqual(self.client.post("/submit",data={**data,f"song_{song_id}":"INVALID"}).status_code,400)
        self.assertEqual(self.client.post("/submit",data=data).status_code,200)
        self.assertEqual(self.client.post("/submit",data={**data,"email":"SYNTHETIC@example.com"}).status_code,200)
        with db() as con:
            self.assertEqual(con.execute("SELECT COUNT(*) FROM participants WHERE survey_id=?",(survey_id,)).fetchone()[0],1)
        self.assertEqual(self.client.get("/export_excel").status_code,200)
        self.assertEqual(self.client.post("/admin",data={"action":"close_survey","archive_name":"Synthetic survey"}).status_code,200)
        with db() as con:
            archive = con.execute("SELECT id FROM survey_archives WHERE survey_id=?",(survey_id,)).fetchone()
            archive_id = archive["id"]
            legacy_id = con.execute("INSERT INTO survey_archives(name,participants_count,songs_count) VALUES ('Unlinked',1,0)").lastrowid
        archive_page=self.client.get("/admin/archives")
        self.assertEqual(archive_page.status_code,200)
        self.assertIn(b"love975_logo.jpeg",archive_page.data)
        self.assertIn(b"Synthetic survey",archive_page.data)
        for aid, expected_rows in ((archive_id,2),(legacy_id,2)):
            response=self.client.get(f"/export_archive_excel/{aid}")
            self.assertEqual(response.status_code,200)
            book=load_workbook(io.BytesIO(response.data))
            self.assertEqual(book["Participants"].max_row,expected_rows)
            values=list(book["Participants"].values)
            if aid==legacy_id:
                self.assertEqual(values[0][0],"NOTE")
                self.assertNotIn("synthetic@example.com",str(values))
            else:
                self.assertIn("synthetic@example.com",str(values))
            book.close()
        self.assertEqual(self.client.post("/admin",data={"action":"clear_results"}).status_code,200)
        with db() as con:
            self.assertEqual(con.execute("SELECT COUNT(*) FROM participants WHERE survey_id=?",(survey_id,)).fetchone()[0],1)

if __name__=="__main__":
    unittest.main()
