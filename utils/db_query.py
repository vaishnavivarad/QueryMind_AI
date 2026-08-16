import re
import ast
import time
import sqlite3
from groq import Groq
from config import GROQ_API_KEY, DB_PATH
from pymongo import MongoClient

client = Groq(api_key=GROQ_API_KEY)
GROQ_MODEL = "llama-3.3-70b-versatile"


# ── MongoDB lazy connect ──────────────────────────────────────────────────────
_mongo_db = None
def get_mongo_db():
    global _mongo_db
    if _mongo_db is None:
        try:
            mongo_client = MongoClient("mongodb://localhost:27017/", serverSelectionTimeoutMS=2000)
            mongo_client.server_info()
            _mongo_db = mongo_client["company"]
        except Exception:
            pass
    return _mongo_db


# ── Rate-limit safe Groq call ─────────────────────────────────────────────────
def _groq_call(prompt, retries=3):
    for attempt in range(retries):
        try:
            response = client.chat.completions.create(
                model=GROQ_MODEL,
                messages=[
                    {
                        "role": "system",
                        "content": "You are a database expert. Return ONLY the raw query with no markdown, no backticks, no explanation."
                    },
                    {
                        "role": "user",
                        "content": prompt
                    }
                ],
                max_tokens=1024,
                temperature=0.1,
            )
            return response.choices[0].message.content.strip()
        except Exception as e:
            err = str(e)
            if "429" in err or "rate" in err.lower() or "quota" in err.lower():
                wait = 10 * (attempt + 1)
                time.sleep(wait)
            else:
                raise
    raise Exception("Groq API rate limit reached. Please wait a moment and try again.")


# ── Read full schema with actual DDL ─────────────────────────────────────────
def _get_db_schema():
    try:
        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        cur.execute("SELECT name, sql FROM sqlite_master WHERE type='table' ORDER BY name")
        rows = cur.fetchall()
        conn.close()
        if not rows:
            return "NO TABLES EXIST YET — user needs to CREATE TABLE first."
        parts = []
        for name, ddl in rows:
            if ddl:
                parts.append(ddl.strip())
        return "\n\n".join(parts) if parts else "No tables found."
    except Exception as e:
        return f"Schema read error: {e}"


# ── Main query generator ──────────────────────────────────────────────────────
def generate_query(question, db_type):
    live_schema = _get_db_schema()

    if db_type == "SQL":
        prompt = f"""You are an expert SQLite database assistant converting natural language to SQL.

=== OUTPUT RULE ===
Return ONLY the raw SQL query. NO markdown, NO backticks, NO explanation, NO "SQL:" prefix, NO extra text.

=== SQL TYPE RULES ===
Always use proper SQL types — NEVER use "TEXT" unless nothing else fits:
- Whole numbers → INTEGER
- Names, strings → VARCHAR(n)  (choose n: 50 for names, 100 for addresses, 10 for codes/grades)
- Decimal numbers → FLOAT or DECIMAL(10,2)
- Dates → DATE
- Long descriptions → TEXT (only when needed)
- Primary keys → INTEGER PRIMARY KEY AUTOINCREMENT or INTEGER PRIMARY KEY

=== DDL RULES ===
- CREATE TABLE → always use: CREATE TABLE IF NOT EXISTS table_name (...)
- DROP TABLE → DROP TABLE IF EXISTS table_name
- ALTER TABLE → standard SQLite ALTER syntax

=== INSERT RULES ===
- Use EXACTLY the column names from the live schema below
- Map user's natural language values to correct columns in order
- Strings in single quotes, numbers without quotes
- If table not in schema, create a sensible INSERT based on context

=== SELECT RULES ===
Support ALL SQL features:
- WHERE with =, !=, <, >, BETWEEN, IN, LIKE, IS NULL
- ORDER BY col ASC/DESC
- LIMIT n / OFFSET n
- GROUP BY + HAVING
- Aggregate: COUNT(*), SUM(col), AVG(col), MAX(col), MIN(col)
- DISTINCT
- JOIN (INNER, LEFT, RIGHT)
- Subqueries
- UNION
- CASE WHEN
- String functions: UPPER, LOWER, SUBSTR, LENGTH, TRIM
- Date functions: DATE(), STRFTIME()

=== SPECIAL QUERIES ===
- "show all tables" / "list tables"         → SELECT name FROM sqlite_master WHERE type='table' ORDER BY name
- "describe X" / "show columns of X"        → PRAGMA table_info(X)
- "show table X" / "display X"              → SELECT * FROM X
- "top N by col" / "highest N by col"       → SELECT * FROM tbl ORDER BY col DESC LIMIT N
- "bottom N by col" / "lowest N by col"     → SELECT * FROM tbl ORDER BY col ASC LIMIT N
- "average col by group"                    → SELECT grp, AVG(col) AS avg_col FROM tbl GROUP BY grp ORDER BY avg_col DESC
- "count per group" / "how many in each"    → SELECT grp, COUNT(*) AS total FROM tbl GROUP BY grp ORDER BY total DESC
- "students who passed" / "marks > 40"      → SELECT * FROM tbl WHERE marks > 40 ORDER BY marks DESC
- "insert X with values Y"                  → INSERT INTO tbl (cols...) VALUES (vals...)
- "update X set col=val where condition"    → UPDATE tbl SET col=val WHERE condition
- "delete where condition"                  → DELETE FROM tbl WHERE condition

=== CURRENT DATABASE SCHEMA ===
{live_schema}

=== USER'S QUESTION ===
{question}

SQL Query:"""

    else:
        prompt = f"""You are a MongoDB expert converting natural language to MongoDB queries.

OUTPUT RULE: Return ONLY the raw MongoDB query. No markdown, no backticks, no explanation.

STRICT FORMAT RULES - ALWAYS use this exact format:
- Insert one:    db.collectionName.insertOne({{ "field": "value" }})
- Insert many:   db.collectionName.insertMany([{{ "field": "value" }}, {{ "field": "value" }}])
- Find all:      db.collectionName.find({{}})
- Find filter:   db.collectionName.find({{ "field": "value" }})
- Sort:          db.collectionName.find({{}}).sort({{ "field": -1 }}).limit(N)
- Update one:    db.collectionName.updateOne({{ "filter": "value" }}, {{ "$set": {{ "field": "value" }} }})
- Update many:   db.collectionName.updateMany({{ "filter": "value" }}, {{ "$set": {{ "field": "value" }} }})
- Delete one:    db.collectionName.deleteOne({{ "field": "value" }})
- Delete many:   db.collectionName.deleteMany({{ "field": "value" }})
- Aggregate:     db.collectionName.aggregate([{{ "$group": {{ "_id": "$field", "avg": {{ "$avg": "$marks" }} }} }}])
- Count:         db.collectionName.countDocuments({{ "field": "value" }})
- Create:        db.createCollection("collectionName")

NEVER use this wrong format: insertMany({{ collection: ..., documents: ... }})
ALWAYS use: db.collectionName.insertMany([...])

Use double quotes for all string keys and values.

Question: {question}

MongoDB Query:"""

    raw = _groq_call(prompt)
    query = (raw
             .replace("```sql", "").replace("```SQL", "")
             .replace("```javascript", "").replace("```js", "")
             .replace("```python", "").replace("```", "")
             .strip())
    for prefix in ("SQL Query:", "SQL:", "Query:", "MongoDB Query:"):
        if query.upper().startswith(prefix.upper()):
            query = query[len(prefix):].strip()
    return query


# ── SQL Executor ──────────────────────────────────────────────────────────────
def execute_sql(query):
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    cur = conn.cursor()
    try:
        cur.execute(query.strip())
        q_up = query.strip().upper().lstrip()

        READ_STARTS = ("SELECT", "PRAGMA", "EXPLAIN", "WITH")
        is_read = any(q_up.startswith(s) for s in READ_STARTS)

        if is_read:
            rows = cur.fetchall()
            cols = [d[0] for d in cur.description] if cur.description else []
            conn.close()
            return cols, list(rows)
        else:
            conn.commit()
            affected = cur.rowcount if cur.rowcount >= 0 else 0
            conn.close()
            if q_up.startswith("CREATE TABLE"):
                return None, "__SUCCESS__Table created successfully! ✅"
            elif q_up.startswith("CREATE"):
                return None, "__SUCCESS__Created successfully! ✅"
            elif q_up.startswith("DROP"):
                return None, "__SUCCESS__Table dropped successfully! ✅"
            elif q_up.startswith("INSERT"):
                return None, f"__SUCCESS__{affected} row(s) inserted successfully! ✅"
            elif q_up.startswith("UPDATE"):
                return None, f"__SUCCESS__{affected} row(s) updated successfully! ✅"
            elif q_up.startswith("DELETE"):
                return None, f"__SUCCESS__{affected} row(s) deleted successfully! ✅"
            elif q_up.startswith("ALTER"):
                return None, "__SUCCESS__Table altered successfully! ✅"
            else:
                return None, "__SUCCESS__Query executed successfully! ✅"
    except Exception as e:
        try:
            conn.close()
        except:
            pass
        return None, str(e)


# ── MongoDB Executor ──────────────────────────────────────────────────────────
def execute_mongo(query):
    try:
        db = get_mongo_db()
        if db is None:
            return "MongoDB is not running. Start MongoDB with: mongod --dbpath C:\\data\\db"
        if "." not in query:
            return "Invalid MongoDB query format."

        parts = query.split(".")
        collection_name = parts[1].split("(")[0].strip()
        collection = db[collection_name]

        # ── createCollection ──────────────────────────────────────────────────
        if ".createCollection(" in query:
            m = re.search(r'\.createCollection\(\s*["\'](\w+)["\']', query)
            if m:
                col_name = m.group(1)
                db.create_collection(col_name)
                return f"__SUCCESS__Collection '{col_name}' created successfully! ✅"
            return "Collection name not found."

        # ── find ──────────────────────────────────────────────────────────────
        elif ".find(" in query:
            start = query.index(".find(") + 6
            depth = 1; i = start
            while i < len(query) and depth > 0:
                if query[i] in "({[": depth += 1
                elif query[i] in ")}]": depth -= 1
                i += 1
            args_str = query[start:i-1].strip()
            filter_dict = {}
            proj_dict = None
            if args_str:
                try:
                    parsed = ast.literal_eval("(" + args_str + ",)")
                    if len(parsed) >= 1 and isinstance(parsed[0], dict):
                        filter_dict = parsed[0]
                    if len(parsed) >= 2 and isinstance(parsed[1], dict):
                        proj_dict = parsed[1]
                except Exception:
                    filter_dict = {}

            cursor = collection.find(filter_dict, proj_dict)
            chain = query[i:]
            if ".sort(" in chain:
                m = re.search(r"\.sort\((.+?)\)", chain)
                if m:
                    try:
                        sd = ast.literal_eval(m.group(1))
                        if isinstance(sd, dict):
                            cursor = cursor.sort(list(sd.items()))
                    except: pass
            if ".limit(" in chain:
                m = re.search(r"\.limit\((\d+)\)", chain)
                if m: cursor = cursor.limit(int(m.group(1)))
            if ".skip(" in chain:
                m = re.search(r"\.skip\((\d+)\)", chain)
                if m: cursor = cursor.skip(int(m.group(1)))

            data = list(cursor)
            for d in data:
                d["_id"] = str(d["_id"])
            return data

        # ── aggregate ─────────────────────────────────────────────────────────
        elif ".aggregate(" in query:
            start = query.find("[")
            end = query.rfind("]") + 1
            pipeline = ast.literal_eval(query[start:end])
            data = list(collection.aggregate(pipeline))
            for d in data:
                if "_id" in d: d["_id"] = str(d["_id"])
            return data

        # ── insertOne ─────────────────────────────────────────────────────────
        elif ".insertOne(" in query:
            s = query.index(".insertOne(") + 11
            inner = query[s:query.rfind(")")]
            doc = ast.literal_eval(inner.strip())
            r = collection.insert_one(doc)
            return f"__SUCCESS__1 document inserted. ID: {r.inserted_id}"

        # ── insertMany ────────────────────────────────────────────────────────
        elif ".insertMany(" in query:
            s = query.index(".insertMany(") + 12
            inner = query[s:query.rfind(")")]
            docs = ast.literal_eval(inner.strip())
            r = collection.insert_many(docs)
            return f"__SUCCESS__{len(r.inserted_ids)} documents inserted."

        # ── updateOne / updateMany ────────────────────────────────────────────
        elif ".updateOne(" in query or ".updateMany(" in query:
            op = "updateOne" if ".updateOne(" in query else "updateMany"
            s = query.index(f".{op}(") + len(op) + 2
            inner = query[s:query.rfind(")")]
            parsed = ast.literal_eval("(" + inner + ",)")
            if op == "updateOne":
                r = collection.update_one(parsed[0], parsed[1])
            else:
                r = collection.update_many(parsed[0], parsed[1])
            return f"__SUCCESS__{r.modified_count} document(s) updated."

        # ── deleteOne / deleteMany ────────────────────────────────────────────
        elif ".deleteOne(" in query or ".deleteMany(" in query:
            op = "deleteOne" if ".deleteOne(" in query else "deleteMany"
            s = query.index(f".{op}(") + len(op) + 2
            inner = query[s:query.rfind(")")]
            filt = ast.literal_eval(inner.strip()) if inner.strip() else {}
            if op == "deleteOne":
                r = collection.delete_one(filt)
            else:
                r = collection.delete_many(filt)
            return f"__SUCCESS__{r.deleted_count} document(s) deleted."

        else:
            return "MongoDB operation not supported."

    except Exception as e:
        return f"MongoDB Error: {str(e)}"


# ── Explain functions ─────────────────────────────────────────────────────────
def explain_mongo(query):
    return _groq_call(f"""Explain this MongoDB query simply for a non-technical user.
Query: {query}
Give: 1) Collection used 2) Operation performed 3) Filter/condition 4) Expected result.
Use simple words. Max 5 lines.""")