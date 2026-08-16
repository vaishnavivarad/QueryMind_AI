from flask import Flask, render_template, request, jsonify, session, redirect, url_for
import os
import json
import sqlite3
import hashlib
import secrets
from datetime import datetime
from utils.db_query import generate_query, execute_sql, execute_mongo, explain_mongo
from utils.sql_explainer import explain_sql
from utils.charts import create_chart_data

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)

USERS_FILE = "data/users.json"
QUERIES_FILE = "data/saved_queries.json"

# ── helpers ──────────────────────────────────────────────────────────────────

def load_users():
    if not os.path.exists(USERS_FILE):
        return {}
    with open(USERS_FILE) as f:
        return json.load(f)

def save_users(users):
    os.makedirs("data", exist_ok=True)
    with open(USERS_FILE, "w") as f:
        json.dump(users, f, indent=2)

def hash_password(pw):
    return hashlib.sha256(pw.encode()).hexdigest()

def load_queries():
    if not os.path.exists(QUERIES_FILE):
        return {}
    with open(QUERIES_FILE) as f:
        return json.load(f)

def save_queries(data):
    os.makedirs("data", exist_ok=True)
    with open(QUERIES_FILE, "w") as f:
        json.dump(data, f, indent=2)

# ── auth routes ───────────────────────────────────────────────────────────────

@app.route("/")
def index():
    if "username" in session:
        return redirect(url_for("dashboard"))
    return render_template("login.html")

@app.route("/signup", methods=["POST"])
def signup():
    data = request.json
    username = data.get("username", "").strip()
    password = data.get("password", "").strip()
    email    = data.get("email", "").strip()

    if not username or not password:
        return jsonify({"success": False, "message": "Username and password required"})

    users = load_users()
    if username in users:
        return jsonify({"success": False, "message": "Username already exists"})

    users[username] = {
        "password": hash_password(password),
        "email": email,
        "created": datetime.now().isoformat()
    }
    save_users(users)
    return jsonify({"success": True, "message": "Account created! Please login."})

@app.route("/login", methods=["POST"])
def login():
    data = request.json
    username = data.get("username", "").strip()
    password = data.get("password", "").strip()

    users = load_users()
    if username not in users:
        return jsonify({"success": False, "message": "User not found"})
    if users[username]["password"] != hash_password(password):
        return jsonify({"success": False, "message": "Incorrect password"})

    session["username"] = username
    return jsonify({"success": True, "message": "Login successful"})

@app.route("/logout")
def logout():
    session.pop("username", None)
    return redirect(url_for("index"))

@app.route("/dashboard")
def dashboard():
    if "username" not in session:
        return redirect(url_for("index"))
    return render_template("dashboard.html", username=session["username"])

# ── query API ─────────────────────────────────────────────────────────────────

@app.route("/api/query", methods=["POST"])
def api_query():
    if "username" not in session:
        return jsonify({"error": "Not logged in"}), 401

    data    = request.json
    question = data.get("question", "")
    db_type  = data.get("db_type", "SQL")

    result = {
        "query":       "",
        "explanation": "",
        "columns":     [],
        "rows":        [],
        "chart":       None,
        "message":     "",
        "success":     False,
        "query_type":  "read"
    }

    try:
        query = generate_query(question, db_type)
    except Exception as e:
        err = str(e)
        if "rate limit" in err.lower() or "429" in err or "quota" in err.lower():
            result["message"] = "⏳ Groq API rate limit reached. Please wait a moment and try again."
        else:
            result["message"] = f"AI Error: {err}"
        return jsonify(result)

    result["query"] = query

    try:
        if db_type == "SQL":
            explanation = explain_sql(query)
            result["explanation"] = explanation
        else:
            explanation = explain_mongo(query)
            result["explanation"] = explanation
    except Exception:
        result["explanation"] = "(Explanation unavailable due to rate limit)"

    # detect DML vs SELECT
    q_upper = query.strip().upper()

    if db_type == "SQL":
        cols, rows = execute_sql(query)
        if cols is not None:
            # READ query — show table
            result["success"]    = True
            result["columns"]    = cols
            result["rows"]       = [list(r) for r in rows]
            result["query_type"] = "read"
            chart = create_chart_data(cols, rows)
            if chart:
                result["chart"] = chart
        else:
            msg = str(rows)
            if msg.startswith("__SUCCESS__"):
                # WRITE query executed cleanly
                result["success"]    = True
                result["message"]    = "✅ " + msg.replace("__SUCCESS__", "")
                result["query_type"] = "write"
            else:
                # Actual DB error
                result["success"] = False
                result["message"] = "❌ " + msg
    else:
        mongo_result = execute_mongo(query)
        if isinstance(mongo_result, list):
            result["success"]    = True
            result["query_type"] = "read"
            if len(mongo_result) > 0:
                cols = list(mongo_result[0].keys())
                rows = [[str(r.get(c, "")) for c in cols] for r in mongo_result]
                result["columns"] = cols
                result["rows"]    = rows
                chart = create_chart_data(cols, rows)
                if chart:
                    result["chart"] = chart
            else:
                result["message"] = "No documents found."
        elif "success" in str(mongo_result).lower() or "executed" in str(mongo_result).lower():
            result["success"]    = True
            result["message"]    = f"✅ {mongo_result}"
            result["query_type"] = "write"
        else:
            result["message"] = str(mongo_result)

    _save_history(session["username"], question, query, db_type)
    return jsonify(result)

# ── history / saved queries ───────────────────────────────────────────────────

def _save_history(username, question, query, db_type):
    data = load_queries()
    if username not in data:
        data[username] = {"history": [], "favourites": []}
    entry = {
        "id":        datetime.now().isoformat(),
        "question":  question,
        "query":     query,
        "db_type":   db_type,
        "timestamp": datetime.now().strftime("%d %b %Y, %H:%M")
    }
    data[username]["history"].insert(0, entry)
    data[username]["history"] = data[username]["history"][:100]  # keep last 100
    save_queries(data)

@app.route("/api/history")
def api_history():
    if "username" not in session:
        return jsonify([])
    data = load_queries()
    user_data = data.get(session["username"], {"history": [], "favourites": []})
    return jsonify(user_data)

@app.route("/api/favourite", methods=["POST"])
def api_favourite():
    if "username" not in session:
        return jsonify({"success": False})
    payload = request.json
    query_id = payload.get("id")
    data = load_queries()
    username = session["username"]
    if username not in data:
        data[username] = {"history": [], "favourites": []}

    # find in history
    entry = next((h for h in data[username]["history"] if h["id"] == query_id), None)
    if entry:
        favs = data[username]["favourites"]
        if not any(f["id"] == query_id for f in favs):
            favs.insert(0, entry)
            data[username]["favourites"] = favs
            save_queries(data)
    return jsonify({"success": True})

@app.route("/api/unfavourite", methods=["POST"])
def api_unfavourite():
    if "username" not in session:
        return jsonify({"success": False})
    payload = request.json
    query_id = payload.get("id")
    data = load_queries()
    username = session["username"]
    if username in data:
        data[username]["favourites"] = [
            f for f in data[username]["favourites"] if f["id"] != query_id
        ]
        save_queries(data)
    return jsonify({"success": True})

if __name__ == "__main__":
    app.run(debug=True, port=5000)
