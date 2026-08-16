from utils.db_query import _groq_call

def explain_sql(sql):
    prompt = f"""Explain this SQL query in simple English for a non-technical user.

SQL Query:
{sql}

Give a clear explanation:
1. What this query does (1 sentence)
2. Which table(s) are used
3. What condition/filter is applied (if any)
4. Any sorting, grouping, or limit
5. What the output will look like

Use very simple language. No jargon. Keep it short."""
    return _groq_call(prompt)
