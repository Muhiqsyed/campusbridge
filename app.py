"""CampusBridge: localhost-only college portal prototype."""
import argparse
from contextlib import closing
import datetime as dt
from html import escape
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import secrets
import sqlite3
from urllib.parse import parse_qs, urlsplit
import hashlib
import hmac
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS college (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS member (
 id INTEGER PRIMARY KEY, college_id INTEGER NOT NULL REFERENCES college(id),
 username TEXT NOT NULL UNIQUE, name TEXT NOT NULL, program TEXT NOT NULL,
 role TEXT NOT NULL CHECK(role IN ('student','teacher','admin')),
 salt TEXT NOT NULL, digest TEXT NOT NULL, UNIQUE(college_id,id));
CREATE TABLE IF NOT EXISTS note (id INTEGER PRIMARY KEY, college_id INTEGER NOT NULL REFERENCES college(id),
 title TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS attendance (
 college_id INTEGER NOT NULL, student_id INTEGER NOT NULL, day TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('Present','Absent','Excused')),
 PRIMARY KEY(college_id,student_id,day), FOREIGN KEY(college_id,student_id) REFERENCES member(college_id,id));
CREATE TABLE IF NOT EXISTS help_post (
 id INTEGER PRIMARY KEY, college_id INTEGER NOT NULL, author_id INTEGER NOT NULL,
 topic TEXT NOT NULL, body TEXT NOT NULL, UNIQUE(college_id,id),
 FOREIGN KEY(college_id,author_id) REFERENCES member(college_id,id));
CREATE TABLE IF NOT EXISTS help_reply (
 id INTEGER PRIMARY KEY, college_id INTEGER NOT NULL, post_id INTEGER NOT NULL, author_id INTEGER NOT NULL, body TEXT NOT NULL,
 FOREIGN KEY(college_id,post_id) REFERENCES help_post(college_id,id),
 FOREIGN KEY(college_id,author_id) REFERENCES member(college_id,id));
"""
TOPICS = ("Project", "Hackathon", "Résumé / LinkedIn", "Study help")
ROLES = ("student","teacher","admin")
STATUS = ("Present","Absent","Excused")
CSS = """*{box-sizing:border-box}body{margin:0;background:#f4f6fa;color:#192638;font:16px system-ui}
main{max-width:920px;margin:2rem auto;padding:0 1rem}h1{margin:.2rem 0 1rem}h2{margin-top:0}
header,section,article{background:white;border:1px solid #dce4ee;border-radius:12px;padding:1rem;margin:1rem 0}
label{display:block;margin:.5rem 0}input,textarea,select{display:block;padding:.5rem;border:1px solid #9aabc1;border-radius:6px;width:min(100%,32rem)}
button{background:#234d81;color:white;border:0;border-radius:7px;padding:.55rem .85rem}nav a{display:inline-block;margin:.5rem .7rem .5rem 0}
p.body{white-space:pre-wrap;overflow-wrap:anywhere}small{color:#415574}a{color:#214b87}table{width:100%;text-align:left}th,td{padding:.4rem}
"""

def database(path):
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con

def password_digest(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 600_000).hex()

def add_member(db, college, username, name, role, program, password):
    if role not in ROLES or not 10 <= len(password) <= 128:
        raise ValueError("Choose a valid role and a password of 10–128 characters.")
    if not username or not username.isascii() or not username.replace("_","").isalnum() or len(username)>40:
        raise ValueError("Usernames must use only letters, numbers, and underscores.")
    salt = secrets.token_hex(16)
    db.execute("INSERT INTO member(college_id,username,name,program,role,salt,digest) VALUES(?,?,?,?,?,?,?)",
               (college,username.casefold(),name,program,role,salt,password_digest(password,salt)))

def init(path, seed=False):
    with closing(database(path)) as db, db:
        db.executescript(SCHEMA)
        if not seed or db.execute("SELECT 1 FROM college LIMIT 1").fetchone():
            return
        for title, prefix in [("Brindavan (fictional demo workspace)","brindavan"),("Lakeside (fictional demo workspace)","lakeside")]:
            cid = db.execute("INSERT INTO college(name) VALUES(?)",(title,)).lastrowid
            for role in ROLES:
                add_member(db,cid,f"{prefix}_{role}",f"{prefix.title()} demo {role}",role,"B.E. demo", "CampusDemo123!")
            student = db.execute("SELECT id FROM member WHERE college_id=? AND role='student'",(cid,)).fetchone()[0]
            db.execute("INSERT INTO note(college_id,title,body) VALUES(?,?,?)",(cid,f"{prefix.title()} course notes","Sample note: explain how DNS resolution works."))
            db.execute("INSERT INTO attendance VALUES(?,?,?,?)",(cid,student,"2026-12-15","Present"))
            db.execute("INSERT INTO help_post(college_id,author_id,topic,body) VALUES(?,?,?,?)",(cid,student,"Hackathon","Looking for a teammate for a fictional campus accessibility challenge."))

class Portal:
    def __init__(self,path):
        self.path=path
        self.sessions={}

    def session(self,sid):
        row=self.sessions.get(sid)
        if row and row["expiry"] > time.monotonic():
            return row
        self.sessions.pop(sid,None)
        return None

    def new_session(self,user_id=None):
        now = time.monotonic()
        self.sessions = {k:v for k,v in self.sessions.items() if v["expiry"] > now}
        token=secrets.token_urlsafe(32)
        self.sessions[token]={"member":user_id,"csrf":secrets.token_urlsafe(24),"expiry":now+3600}
        return token,self.sessions[token]

def esc(s):
    return escape(str(s),quote=True)

def area(name,label,limit=3000):
    return f'<label>{label}<textarea required name="{name}" maxlength="{limit}"></textarea></label>'

def field(name,label,kind="text",size=100):
    return f'<label>{label}<input required name="{name}" type="{kind}" maxlength="{size}"></label>'

def select(name,label,choices):
    options="".join(f'<option value="{esc(choice)}">{esc(title)}</option>' for choice,title in choices)
    return f'<label>{label}<select name="{name}" required>{options}</select></label>'

def form(path,session,content,button):
    return f'<form method="post" action="{path}"><input type="hidden" name="csrf" value="{esc(session["csrf"])}">{content}<button>{button}</button></form>'

class Handler(BaseHTTPRequestHandler):
    def send_html(self,code,content,session=None,user=None):
        nav=""
        if user:
            nav=(f'<header><strong>{esc(user["college"])}</strong> · {esc(user["name"])} ({esc(user["role"])})'
                 '<nav><a href="/">Dashboard</a><a href="/notes">Notes</a><a href="/attendance">Attendance</a>'
                 '<a href="/profile">Profile</a><a href="/help">Help board</a>'
                 +('<a href="/members">Members</a>' if user["role"]=="admin" else "")
                 +'</nav>'+form("/logout",session,"","Sign out")+'</header>')
        page=f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>CampusBridge</title><style>{CSS}</style><main>{nav}<h1>CampusBridge</h1>{content}</main></html>'
        body=page.encode()
        self.send_response(code)
        self.send_header("Content-Type","text/html; charset=utf-8")
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Content-Security-Policy","default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
        if getattr(self,"set_token",None):
            self.send_header("Set-Cookie","campus_session="+self.set_token+"; Path=/; HttpOnly; SameSite=Strict")
        self.end_headers()
        self.wfile.write(body)

    def redirect(self,path):
        self.send_response(303)
        self.send_header("Location",path)
        self.send_header("Content-Length","0")
        self.send_header("Cache-Control","no-store")
        if getattr(self,"set_token",None):
            self.send_header("Set-Cookie","campus_session="+self.set_token+"; Path=/; HttpOnly; SameSite=Strict")
        self.end_headers()

    def do_GET(self):
        self.dispatch(False)

    def do_POST(self):
        self.dispatch(True)

    def dispatch(self,post):
        port=self.server.server_port
        if self.headers.get("Host") not in (f"127.0.0.1:{port}",f"localhost:{port}"):
            return self.send_html(421,"<p>Use the local demo URL.</p>")
        where=urlsplit(self.path)
        path=where.path
        app=self.server.portal
        jar=SimpleCookie()
        try: jar.load(self.headers.get("Cookie",""))
        except Exception: pass
        sid=jar["campus_session"].value if "campus_session" in jar else ""
        session=app.session(sid)
        if session is None:
            sid,session=app.new_session()
            self.set_token=sid
        with closing(database(app.path)) as db,db:
            user=db.execute("SELECT m.*,c.name AS college FROM member m JOIN college c ON c.id=m.college_id WHERE m.id=?",(session["member"],)).fetchone()
            values={}
            if post:
                try:
                    size=int(self.headers.get("Content-Length","0"))
                    if not 0 < size <= 16000 or self.headers.get_content_type()!="application/x-www-form-urlencoded":
                        return self.send_html(400,"<p>Invalid form body.</p>")
                    values=parse_qs(self.rfile.read(size).decode("utf-8"),keep_blank_values=True,max_num_fields=20)
                except (ValueError,UnicodeError):
                    return self.send_html(400,"<p>Invalid form body.</p>")
                if not hmac.compare_digest(values.get("csrf",[""])[0],session["csrf"]):
                    return self.send_html(403,"<p>Invalid form token.</p>")
            if path=="/login":
                if post:
                    name=values.get("username",[""])[0].strip().casefold()
                    pw=values.get("password",[""])[0]
                    found=db.execute("SELECT * FROM member WHERE username=?",(name,)).fetchone()
                    digest=password_digest(pw[:128],found["salt"] if found else "00"*16)
                    if found and len(pw)<=128 and hmac.compare_digest(digest,found["digest"]):
                        app.sessions.pop(sid,None)
                        self.set_token,_=app.new_session(found["id"])
                        return self.redirect("/")
                if user:
                    return self.redirect("/")
                warning="<p>Incorrect username or password.</p>" if post else ""
                return self.send_html(401 if post else 200,'<section><h2>Sign in</h2>'+warning+form("/login",session,field("username","Username",size=40)+field("password","Password","password",128),"Sign in")+'</section>')
            if not user:
                return self.redirect("/login")
            if path=="/logout" and post:
                app.sessions.pop(sid,None)
                self.set_token,_=app.new_session()
                return self.redirect("/login")
            # Derive tenant from the authenticated member, never from a URL or form field.
            cid,uid,role=user["college_id"],user["id"],user["role"]
            staff=role in ("admin","teacher")
            def reply(status,html):
                return self.send_html(status,html,session,user)
            def val(key,limit):
                v=values.get(key,[""])[0].strip()
                if not v or len(v)>limit:
                    raise ValueError("Enter a value of the allowed length.")
                return v
            def block(title,body):
                return f"<article><h3>{esc(title)}</h3><p class='body'>{esc(body)}</p></article>"
            def missing():
                return reply(404,"<p>Not found in your college workspace.</p>")
            try:
                if path=="/" and not post:
                    return reply(200,"<section><h2>Your college workspace</h2><p>Use the tabs to open attendance, notes, your profile, or the help board. Records belong to the college shown above.</p></section>")
                if path=="/profile" and not post:
                    return reply(200,block("Your profile",f"{user['name']}\n@{user['username']}\n{user['program']}\nRole: {role}"))
                if path=="/notes":
                    if post:
                        if not staff: return reply(403,"<p>Only college staff can publish notes.</p>")
                        db.execute("INSERT INTO note(college_id,title,body) VALUES(?,?,?)",(cid,val("title",100),val("body",3000)))
                        db.commit()
                        return self.redirect(path)
                    rows=db.execute("SELECT title,body FROM note WHERE college_id=? ORDER BY id DESC LIMIT 100",(cid,))
                    compose=form(path,session,field("title","Title")+area("body","Note"),"Publish note") if staff else ""
                    return reply(200,"<section><h2>Notes</h2>"+compose+"</section>"+"".join(block(x["title"],x["body"]) for x in rows))
                if path=="/attendance":
                    if post:
                        if not staff: return reply(403,"<p>Only college staff can record attendance.</p>")
                        student=val("student",12)
                        if not db.execute("SELECT id FROM member WHERE id=? AND college_id=? AND role='student'",(student,cid)).fetchone():
                            return missing()
                        day=dt.date.fromisoformat(val("day",10)).isoformat()
                        status=val("status",10)
                        if status not in STATUS: raise ValueError("Select a valid attendance status.")
                        db.execute("INSERT INTO attendance VALUES(?,?,?,?) ON CONFLICT DO UPDATE SET status=excluded.status",(cid,student,day,status))
                        db.commit()
                        return self.redirect(path)
                    students=db.execute("SELECT id,name FROM member WHERE college_id=? AND role='student' ORDER BY name",(cid,)).fetchall() if staff else []
                    rows=db.execute("SELECT m.name,a.day,a.status FROM attendance a JOIN member m ON m.id=a.student_id AND m.college_id=a.college_id WHERE a.college_id=? AND (? OR a.student_id=?) ORDER BY a.day DESC LIMIT 100",(cid,staff,uid))
                    edit=form(path,session,select("student","Student",[(x["id"],x["name"]) for x in students])+field("day","Date","date")+select("status","Status",[(x,x) for x in STATUS]),"Save attendance") if students else ""
                    table="<table><tr><th>Student</th><th>Date</th><th>Status</th></tr>"+"".join(f"<tr><td>{esc(x['name'])}</td><td>{esc(x['day'])}</td><td>{esc(x['status'])}</td></tr>" for x in rows)+"</table>"
                    return reply(200,"<section><h2>Attendance</h2>"+edit+table+"</section>")
                if path=="/help":
                    if post:
                        topic=val("topic",40)
                        if topic not in TOPICS: raise ValueError("Select a valid help topic.")
                        new=db.execute("INSERT INTO help_post(college_id,author_id,topic,body) VALUES(?,?,?,?)",(cid,uid,topic,val("body",2000))).lastrowid
                        db.commit()
                        return self.redirect(f"/help/{new}")
                    posts=db.execute("SELECT id,topic,body FROM help_post WHERE college_id=? ORDER BY id DESC LIMIT 50",(cid,))
                    editor=form(path,session,select("topic","Topic",[(x,x) for x in TOPICS])+area("body","What can we help with?",2000),"Post to your college")
                    return reply(200,"<section><h2>Help board</h2>"+editor+"</section>"+"".join(block(x["topic"],x["body"])+f'<a href="/help/{x["id"]}">Open discussion</a>' for x in posts))
                if path.startswith("/help/") and path[6:].isascii() and path[6:].isdigit() and len(path[6:])<12:
                    pid=int(path[6:])
                    item=db.execute("SELECT topic,body FROM help_post WHERE id=? AND college_id=?",(pid,cid)).fetchone()
                    if not item: return missing()
                    if post:
                        db.execute("INSERT INTO help_reply(college_id,post_id,author_id,body) VALUES(?,?,?,?)",(cid,pid,uid,val("body",1500)))
                        db.commit()
                        return self.redirect(path)
                    replies=db.execute("SELECT m.name,r.body FROM help_reply r JOIN member m ON m.id=r.author_id AND m.college_id=r.college_id WHERE r.college_id=? AND r.post_id=? ORDER BY r.id LIMIT 100",(cid,pid))
                    return reply(200,block(item["topic"],item["body"])+"".join(block(x["name"],x["body"]) for x in replies)+form(path,session,area("body","Reply",1500),"Reply"))
                if path=="/members":
                    if role!="admin": return reply(403,"<p>College admins only.</p>")
                    if post:
                        add_member(db,cid,val("username",40),val("name",100),val("role",10),val("program",100),val("password",128))
                        db.commit()
                        return self.redirect(path)
                    rows=db.execute("SELECT name,username,role FROM member WHERE college_id=? ORDER BY name LIMIT 100",(cid,))
                    editor=form(path,session,field("name","Name")+field("username","Username",size=40)+field("program","Program or department")+select("role","Role",[(x,x) for x in ROLES])+field("password","Initial password","password",128),"Add member")
                    return reply(200,"<section><h2>Members</h2>"+editor+"</section>"+"".join(block(x["name"],x["username"]+" · "+x["role"]) for x in rows))
                return missing()
            except sqlite3.IntegrityError:
                return reply(409,"<p>That record or username conflicts with an existing one.</p>")
            except ValueError as exc:
                return reply(400,f"<p>{esc(exc)}</p>")

def server(path,port=8000):
    srv=HTTPServer(("127.0.0.1",port),Handler)
    srv.portal=Portal(path)
    return srv

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,default=Path("campusbridge-demo.sqlite"))
    p.add_argument("--port",type=int,default=8000)
    args=p.parse_args()
    init(args.db,seed=True)
    with server(args.db,args.port) as web:
        print(f"CampusBridge demo: http://127.0.0.1:{web.server_port}",flush=True)
        try: web.serve_forever()
        except KeyboardInterrupt: pass

if __name__=="__main__":
    main()
