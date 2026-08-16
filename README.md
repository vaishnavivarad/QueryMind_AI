# QueryMind AI — Database Assistant

## Setup Instructions

### 1. Install Python dependencies
```bash
pip install -r requirements.txt
```

### 2. Configure your API Key
Open `config.py` and replace the `GOOGLE_API_KEY` with your Gemini API key:
```python
GOOGLE_API_KEY = "your_key_here"
```

### 3. Run the app
```bash
python app.py
```

Then open: http://localhost:5000

---

## Features
- 🔐 Login / Signup with secure password storage
- 💬 Natural language → SQL/MongoDB query generation (Gemini AI)
- ⚡ Auto-execute queries and show results
- 📖 Line-by-line query explanation
- 📊 Auto-visualizations (bar charts) for result data
- 🎤 Voice input — speak your question
- 📚 Revision Mode — view history, re-run queries, save favourites
- 🔄 SQL + MongoDB support

## MongoDB
If you want MongoDB to work, make sure MongoDB is running locally:
```bash
mongod --dbpath /data/db
```
SQL (SQLite) works out of the box with no extra setup.
