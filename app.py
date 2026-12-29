import os, sqlite3, secrets, time
from functools import wraps
from flask import Flask, request, jsonify, session, g
from werkzeug.security import generate_password_hash, check_password_hash

SCHOOL = {"name": "Greenfield Public School", "session": "2026–27",
          "address": "12 Knowledge Road, Your City", "phone": "+91 00000 00000",
          "email": "office@example.edu"}
ADMIN_USER = os.environ.get("ADMIN_USER", "admin")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD")
if not ADMIN_PASSWORD or len(ADMIN_PASSWORD) < 8:
    raise SystemExit("Set ADMIN_PASSWORD (at least 8 characters) before starting.")
ADMIN_HASH = generate_password_hash(ADMIN_PASSWORD)
DB = os.environ.get("DB_PATH", "school.db")

app = Flask(__name__, static_url_path="/static")
app.config.update(SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_SAMESITE="Strict", SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SECURE=os.environ.get("HTTPS") == "1", PERMANENT_SESSION_LIFETIME=3600)

SCHEMA = """
CREATE TABLE IF NOT EXISTS classes(id INTEGER PRIMARY KEY, name TEXT NOT NULL, section TEXT NOT NULL, UNIQUE(name,section));
CREATE TABLE IF NOT EXISTS subjects(id INTEGER PRIMARY KEY, class_id INTEGER NOT NULL REFERENCES classes ON DELETE CASCADE,
  name TEXT NOT NULL, max INTEGER NOT NULL CHECK(max>0), pass INTEGER NOT NULL CHECK(pass BETWEEN 0 AND max), UNIQUE(class_id,name));
CREATE TABLE IF NOT EXISTS students(id INTEGER PRIMARY KEY, roll TEXT NOT NULL UNIQUE, name TEXT NOT NULL, father TEXT NOT NULL,
  dob TEXT NOT NULL, class_id INTEGER NOT NULL REFERENCES classes, published INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS marks(student_id INTEGER REFERENCES students ON DELETE CASCADE,
  subject_id INTEGER REFERENCES subjects ON DELETE CASCADE, score REAL NOT NULL, PRIMARY KEY(student_id,subject_id));
"""

def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys=ON")
    return g.db

@app.teardown_appcontext
def close(_):
    if "db" in g: g.db.close()

def rows(sql, *a): return [dict(r) for r in db().execute(sql, a)]
def run(sql, *a):
    with db(): return db().execute(sql, a)
def err(msg, code=400): return jsonify(error=msg), code

# Simple in-memory rate limit: 8 failed attempts per IP per 10 minutes
FAILS = {}
def blocked(kind):
    key = (kind, request.remote_addr)
    FAILS[key] = [t for t in FAILS.get(key, []) if time.time() - t < 600]
    return len(FAILS[key]) >= 8
def failed(kind): FAILS.setdefault((kind, request.remote_addr), []).append(time.time())

def admin(f):
    @wraps(f)
    def inner(*a, **k):
        if not session.get("admin"): return err("Please log in.", 401)
        return f(*a, **k)
    return inner

@app.before_request
def csrf():
    if request.method in ("POST", "PUT", "DELETE") and request.headers.get("X-Requested-With") != "portal":
        return err("Invalid request.", 403)

@app.after_request
def headers(r):
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["X-Frame-Options"] = "DENY"
    if request.path.startswith("/api/"): r.headers["Cache-Control"] = "no-store"
    return r

@app.errorhandler(sqlite3.IntegrityError)
def integrity(_): return err("That record already exists or is still in use.")
@app.errorhandler(KeyError)
@app.errorhandler(ValueError)
@app.errorhandler(TypeError)
def bad(_): return err("Please fill in every field correctly.")

@app.get("/")
def home(): return app.send_static_file("index.html")
@app.get("/admin")
def admin_page(): return app.send_static_file("admin.html")
@app.get("/api/school")
def school(): return jsonify(SCHOOL)

def grade(p):
    return next(g_ for m, g_ in [(90,"A+"),(80,"A"),(70,"B+"),(60,"B"),(50,"C"),(33,"D"),(0,"F")] if p >= m)

@app.post("/api/result")
def result():
    if blocked("student"): return err("Too many attempts. Try again in 10 minutes.", 429)
    d = request.get_json()
    s = db().execute("""SELECT s.*,c.name cls,c.section FROM students s JOIN classes c ON c.id=s.class_id
        WHERE roll=? AND dob=? AND published=1""", (str(d["roll"]).strip(), d["dob"])).fetchone()
    if not s:
        failed("student")
        return err("No published result matches that roll number and date of birth.", 404)
    subs = rows("""SELECT b.name,b.max,b.pass,m.score FROM subjects b LEFT JOIN marks m
        ON m.subject_id=b.id AND m.student_id=? WHERE b.class_id=? ORDER BY b.id""", s["id"], s["class_id"])
    if not subs or any(x["score"] is None for x in subs):
        return err("Your result is being updated. Please check again later.", 409)
    total, mx = sum(x["score"] for x in subs), sum(x["max"] for x in subs)
    pct = total * 100 / mx
    ok = all(x["score"] >= x["pass"] for x in subs)
    return jsonify(school=SCHOOL, name=s["name"], roll=s["roll"], cls=s["cls"], section=s["section"],
        father=s["father"], subjects=subs, total=total, max=mx, percentage=round(pct, 2),
        grade=grade(pct) if ok else "F", status="Pass" if ok else "Fail")

@app.post("/api/login")
def login():
    if blocked("admin"): return err("Too many attempts. Try again in 10 minutes.", 429)
    d = request.get_json()
    if d["username"] == ADMIN_USER and check_password_hash(ADMIN_HASH, d["password"]):
        session.clear(); session.permanent = True; session["admin"] = True
        return jsonify(ok=True)
    failed("admin"); return err("Wrong username or password.", 401)

@app.post("/api/logout")
def logout(): session.clear(); return jsonify(ok=True)

@app.get("/api/admin/data")
@admin
def data():
    return jsonify(classes=rows("SELECT * FROM classes ORDER BY name,section"),
        subjects=rows("SELECT * FROM subjects ORDER BY id"),
        students=rows("SELECT * FROM students ORDER BY class_id,roll"),
        marks=rows("SELECT * FROM marks"))

FIELDS = {"classes": ["name","section"], "subjects": ["class_id","name","max","pass"],
          "students": ["roll","name","father","dob","class_id"]}

@app.post("/api/admin/<table>")
@app.put("/api/admin/<table>/<int:i>")
@admin
def save(table, i=None):
    f = FIELDS[table]; d = request.get_json()
    v = [str(d[k]).strip() for k in f]
    if not all(v): return err("Please fill in every field.")
    if i is None:
        run(f"INSERT INTO {table}({','.join(f)}) VALUES({','.join('?'*len(f))})", *v)
    else:
        old = db().execute("SELECT * FROM students WHERE id=?", (i,)).fetchone() if table == "students" else None
        if table != "students": return err("Only students can be edited.")
        run(f"UPDATE students SET {','.join(k+'=?' for k in f)} WHERE id=?", *v, i)
        if old and str(old["class_id"]) != str(d["class_id"]):
            run("DELETE FROM marks WHERE student_id=?", i)
            run("UPDATE students SET published=0 WHERE id=?", i)
    return jsonify(ok=True)

@app.delete("/api/admin/<table>/<int:i>")
@admin
def delete(table, i):
    if table not in FIELDS: return err("Unknown record.", 404)
    run(f"DELETE FROM {table} WHERE id=?", i); return jsonify(ok=True)

@app.put("/api/admin/marks/<int:sid>")
@admin
def marks(sid):
    with db():
        for sub, score in request.get_json().items():
            r = db().execute("""SELECT b.max FROM subjects b JOIN students s ON s.class_id=b.class_id
                WHERE s.id=? AND b.id=?""", (sid, sub)).fetchone()
            if not r or not 0 <= float(score) <= r["max"]:
                raise ValueError
            db().execute("INSERT OR REPLACE INTO marks VALUES(?,?,?)", (sid, sub, float(score)))
    return jsonify(ok=True)

@app.put("/api/admin/publish")
@admin
def publish():
    d = request.get_json()
    col = "class_id" if "class_id" in d else "id"
    run(f"UPDATE students SET published=? WHERE {col}=?", 1 if d["published"] else 0, d[col])
    return jsonify(ok=True)

with app.app_context():
    db().executescript(SCHEMA)

if __name__ == "__main__":
    app.run(port=5000)
