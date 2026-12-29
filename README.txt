SCHOOL RESULT PORTAL (Python 3.10+)

1. pip install -r requirements.txt
2. Set an admin password (8+ characters):
   Mac/Linux:      export ADMIN_PASSWORD='choose-a-strong-one'
   Windows (PowerShell): $env:ADMIN_PASSWORD='choose-a-strong-one'
3. python app.py
4. Open http://127.0.0.1:5000  (admin: /admin, username: admin)

First use: add a class, its subjects, a student, enter marks, then Publish.
School name, session and contacts: edit SCHOOL at the top of app.py.
Data is stored in school.db. Back it up regularly.

Going live: use HTTPS, run behind a production server (e.g. waitress or gunicorn),
and set SECRET_KEY and HTTPS=1. Behind a reverse proxy, configure Werkzeug ProxyFix
so the attempt limit sees each visitor's real address.
