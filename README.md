# TaskMentor

Flask + SQLite task manager (tasks, projects, goals, calendar, statistics, documents).
Installable on a phone as an app (PWA).

## Run locally
    pip install -r requirements.txt
    python app.py              # http://127.0.0.1:5000
    # phone on same Wi-Fi:     http://<your-computer-ip>:5000

## Production
    gunicorn app:app --bind 0.0.0.0:$PORT --workers 2

Environment variables
- SECRET_KEY     long random string (set it in production)
- DATA_DIR       folder for todo.db + uploads (use a persistent disk)
- COOKIE_SECURE  set to 1 when served over HTTPS
- FLASK_DEBUG    1 only for local development

Forgot a password: python reset_password.py
