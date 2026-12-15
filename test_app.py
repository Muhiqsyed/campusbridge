import http.client
import re
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.parse import urlencode
from app import init,server,database,closing

class Client:
    def __init__(self,port):
        self.port=port
        self.cookie=""
        self.csrf=""
    def call(self,path,data=None):
        c=http.client.HTTPConnection("127.0.0.1",self.port,timeout=4)
        headers={"Cookie":self.cookie} if self.cookie else {}
        if data is not None:
            headers["Content-Type"]="application/x-www-form-urlencoded"
        try:
            c.request("GET" if data is None else "POST",path,None if data is None else urlencode({"csrf":self.csrf,**data}),headers)
            r=c.getresponse()
            cookie=r.getheader("Set-Cookie")
            if cookie:
                self.cookie=cookie.split(";")[0]
            page=r.read().decode()
            key=re.search(r'name="csrf" value="([^"]+)"',page)
            if key: self.csrf=key.group(1)
            return r.status,page,r.getheader("Location")
        finally: c.close()
    def login(self,name):
        assert self.call("/login")[0]==200
        assert self.call("/login",{"username":name,"password":"CampusDemo123!"})[0]==303
        assert self.call("/")[0]==200

class CampusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory()
        cls.file=Path(cls.temp.name)/"test.sqlite"
        init(cls.file,seed=True)
        cls.web=server(cls.file,0)
        cls.thread=threading.Thread(target=cls.web.serve_forever,daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.web.shutdown()
        cls.web.server_close()
        cls.thread.join()
        cls.temp.cleanup()

    def client(self,name=None):
        c=Client(self.web.server_port)
        if name: c.login(name)
        return c

    def test_unauthenticated_and_csrf(self):
        c=self.client()
        self.assertEqual(c.call("/notes")[2],"/login")
        self.assertEqual(c.call("/login",{"username":"x","password":"x"})[0],403)
        c.call("/login")
        self.assertEqual(c.call("/login",{"username":"brindavan_admin","password":"wrong"})[0],401)

    def test_colleges_cannot_read_each_others_notes_or_help(self):
        for campus,other in [("brindavan","lakeside"),("lakeside","brindavan")]:
            for role in ("student","teacher","admin"):
                with self.subTest(campus=campus,role=role):
                    c=self.client(f"{campus}_{role}")
                    page=c.call("/notes")[1]
                    self.assertIn(campus.title()+" course notes",page)
                    self.assertNotIn(other.title()+" course notes",page)
                    posts=c.call("/help")[1]
                    own=1 if campus=="brindavan" else 2
                    alien=3-own
                    self.assertIn(f'/help/{own}',posts)
                    self.assertEqual(c.call(f"/help/{alien}")[0],404)
                    self.assertEqual(c.call(f"/help/{alien}",{"body":"should never be saved"})[0],404)

    def test_admins_cannot_write_other_campus_attendance(self):
        with closing(database(self.file)) as db:
            ids={x["username"]:x["id"] for x in db.execute("SELECT username,id FROM member WHERE role='student'")}
        for campus,other in [("brindavan","lakeside"),("lakeside","brindavan")]:
            c=self.client(campus+"_admin")
            denied=c.call("/attendance",{"student":ids[other+"_student"],"college_id":"1","day":"2026-12-16","status":"Absent"})
            self.assertEqual(denied[0],404)
        with closing(database(self.file)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM attendance WHERE day='2026-12-16'").fetchone()[0],0)

    def test_students_see_only_their_attendance_and_cannot_write_staff_data(self):
        admin=self.client("brindavan_admin")
        page=admin.call("/members")[1]
        self.assertNotIn("lakeside_student",page)
        self.assertEqual(admin.call("/members",{"username":"br_test","name":"Brindavan test classmate","password":"CampusDemo123!","role":"student","program":"B.E."})[0],303)
        with closing(database(self.file)) as db:
            uid=db.execute("SELECT id FROM member WHERE username='br_test'").fetchone()[0]
        teacher=self.client("brindavan_teacher")
        self.assertEqual(teacher.call("/attendance",{"student":uid,"day":"2026-12-18","status":"Absent"})[0],303)
        student=self.client("brindavan_student")
        self.assertNotIn("Brindavan test classmate",student.call("/attendance")[1])
        self.assertEqual(student.call("/notes",{"title":"x","body":"x"})[0],403)
        self.assertEqual(student.call("/attendance",{"student":uid,"day":"2026-12-18","status":"Present"})[0],403)
        self.assertEqual(teacher.call("/members")[0],403)

    def test_help_collaboration_and_html_escaping(self):
        c=self.client("lakeside_student")
        status,_,post=c.call("/help",{"topic":"Project","body":"<script>demo</script>"})
        self.assertEqual(status,303)
        teacher=self.client("lakeside_teacher")
        self.assertIn("&lt;script&gt;demo&lt;/script&gt;",teacher.call(post)[1])
        self.assertEqual(teacher.call(post,{"body":"Try a narrower problem."})[0],303)
        self.assertIn("Try a narrower problem.",c.call(post)[1])

if __name__=="__main__": unittest.main()
