
import os
import sqlite3
from pathlib import Path
from werkzeug.security import generate_password_hash, check_password_hash
from getpass import getpass

DB_PATH = Path(os.environ.get("DATA_DIR", Path(__file__).resolve().parent)) / "todo.db"

con = sqlite3.connect(DB_PATH)
cur = con.cursor()

# Show registered accounts
cur.execute("SELECT id, username, email FROM users")
users = cur.fetchall()

print("\nRegistered accounts:")
for user in users:
    print(f"ID: {user[0]} | Username: {user[1]} | Email: {user[2]}")

email = input("\nEnter your registered email: ").strip()

cur.execute("SELECT id FROM users WHERE email = ?", (email,))
user = cur.fetchone()

if user is None:
    print("Account not found. Check your email.")
else:
    new_password = getpass("Enter your new password: ")
    confirm_password = getpass("Confirm your new password: ")

    if len(new_password) < 8:
        print("Password must be at least 8 characters.")
    elif new_password != confirm_password:
        print("Passwords do not match.")
    else:
        password_hash = generate_password_hash(new_password)

        cur.execute(
            "UPDATE users SET password = ? WHERE email = ?",
            (password_hash, email)
        )
        con.commit()
        print("\nPassword reset successfully!")

con.close()
