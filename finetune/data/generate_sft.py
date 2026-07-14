#!/usr/bin/env python3
"""
Generate the SFT dataset for SentinelCodeAI code review fine-tuning.

Each example: (system_prompt, diff_prompt) → correct 5-section review.

Coverage:
  - SQL injection (5 examples)
  - Hardcoded secrets / credentials (5 examples)
  - Logic / off-by-one errors (8 examples)
  - Performance issues (5 examples)
  - Security (non-SQL) issues (5 examples)
  - Clean code — "None found." in most sections (7 examples)
  - Multi-issue diffs (5 examples)

Total: 40 examples

Output: finetune/data/sft_dataset.jsonl

Usage:
    python -m finetune.data.generate_sft
"""

from __future__ import annotations
import json
import random
from pathlib import Path

random.seed(42)

SYSTEM_PROMPT = """You are an expert code reviewer. You will receive a git diff of a pull request.

Your job:
1. Identify real bugs or logic errors (not style preferences)
2. Flag security issues (SQL injection, hardcoded secrets, unsafe inputs)
3. Note performance concerns if significant
4. Suggest improvements only if they meaningfully change correctness or clarity

Format your response in markdown with these sections:
## 🐛 Bugs & Logic Errors
## 🔒 Security Issues  
## ⚡ Performance
## 💡 Suggestions
## ✅ Summary

Be concise. If a section has nothing to report, write "None found."
Never hallucinate issues that aren't in the diff."""

NONE = "None found."


def _ex(diff: str, review: str) -> dict:
    return {
        "system": SYSTEM_PROMPT,
        "prompt": f"Review this pull request diff:\n\n```diff\n{diff}\n```",
        "completion": review,
    }


def _review(bugs="", security="", perf="", suggestions="", summary="") -> str:
    return (
        f"## 🐛 Bugs & Logic Errors\n{bugs or NONE}\n\n"
        f"## 🔒 Security Issues\n{security or NONE}\n\n"
        f"## ⚡ Performance\n{perf or NONE}\n\n"
        f"## 💡 Suggestions\n{suggestions or NONE}\n\n"
        f"## ✅ Summary\n{summary}"
    )


# ---------------------------------------------------------------------------
# SQL Injection (5)
# ---------------------------------------------------------------------------
SQL_EXAMPLES = [
    _ex(
        diff="""\
-    query = "SELECT * FROM users WHERE id = " + user_id
+    query = f"SELECT * FROM users WHERE id = {user_id}"
     cursor.execute(query)""",
        review=_review(
            security="**SQL Injection** — `user_id` is interpolated directly into the query string. Use parameterised queries: `cursor.execute('SELECT * FROM users WHERE id = %s', (user_id,))`.",
            summary="Critical SQL injection vulnerability. Replace string interpolation with parameterised query before merging.",
        ),
    ),
    _ex(
        diff="""\
+def get_user(username):
+    sql = "SELECT * FROM users WHERE username = '" + username + "'"
+    return db.execute(sql)""",
        review=_review(
            security="**SQL Injection** — `username` is concatenated directly into the SQL string. An attacker can pass `' OR '1'='1` to bypass authentication. Use `db.execute('SELECT * FROM users WHERE username = ?', (username,))`.",
            summary="SQL injection on the `username` parameter. Must be fixed before merge.",
        ),
    ),
    _ex(
        diff="""\
+    query = "DELETE FROM sessions WHERE token = '%s'" % token
+    cursor.execute(query)""",
        review=_review(
            security="**SQL Injection** — `%` string formatting into SQL is unsafe. Use `cursor.execute('DELETE FROM sessions WHERE token = %s', (token,))`.",
            summary="SQL injection via `%` formatting. Use parameterised queries.",
        ),
    ),
    _ex(
        diff="""\
-    rows = db.query(f"SELECT id, email FROM accounts WHERE role = '{role}'")
+    rows = db.query("SELECT id, email FROM accounts WHERE role = %s", (role,))""",
        review=_review(
            summary="Good fix — correctly replaces f-string SQL interpolation with a parameterised query. No issues found.",
        ),
    ),
    _ex(
        diff="""\
+def search_products(keyword):
+    return db.execute(
+        "SELECT * FROM products WHERE name LIKE '%" + keyword + "%'"
+    )""",
        review=_review(
            security="**SQL Injection** — `keyword` is concatenated into a LIKE clause. Use `db.execute(\"SELECT * FROM products WHERE name LIKE %s\", (f'%{keyword}%',))`.",
            summary="SQL injection in LIKE clause. Must be parameterised.",
        ),
    ),
]


# ---------------------------------------------------------------------------
# Hardcoded Secrets (5)
# ---------------------------------------------------------------------------
SECRET_EXAMPLES = [
    _ex(
        diff="""\
+API_KEY = "sk-prod-abc123xyz789secret"
+SECRET_KEY = "supersecretpassword123"
+
+def init_client():
+    return Client(api_key=API_KEY)""",
        review=_review(
            security="**Hardcoded secrets** — `API_KEY` and `SECRET_KEY` are committed in plaintext. Move to environment variables: `API_KEY = os.getenv('API_KEY')`. Rotate the exposed keys immediately.",
            summary="Two hardcoded secrets committed to source. Must be moved to env vars and existing keys rotated.",
        ),
    ),
    _ex(
        diff="""\
+    conn = psycopg2.connect(
+        host="db.prod.internal",
+        user="admin",
+        password="Passw0rd!prod",
+        database="appdb"
+    )""",
        review=_review(
            security="**Hardcoded database password** — `Passw0rd!prod` and the production host are committed in plaintext. Use `os.getenv('DB_PASSWORD')` and `os.getenv('DB_HOST')` instead.",
            summary="Hardcoded production database credentials. Move to environment variables.",
        ),
    ),
    _ex(
        diff="""\
+GITHUB_TOKEN = "ghp_aBcDeFgHiJkLmNoPqRsTuVwXyZ123456"
+
+def create_pr(title, body):
+    headers = {"Authorization": f"token {GITHUB_TOKEN}"}""",
        review=_review(
            security="**Hardcoded GitHub token** — personal access token committed to source. This token is now compromised. Revoke it immediately and use `os.getenv('GITHUB_TOKEN')` instead.",
            summary="Live GitHub token committed. Revoke immediately, use env var.",
        ),
    ),
    _ex(
        diff="""\
-    token = os.getenv("JWT_SECRET")
+    token = "my-jwt-secret-key-do-not-share"
+    # TODO: move back to env later""",
        review=_review(
            security="**Hardcoded JWT secret** — the TODO comment confirms this is temporary but the secret is now in git history. Use `os.getenv('JWT_SECRET')` and never commit secrets even temporarily.",
            summary="JWT secret hardcoded. Revert to env var; git history now contains the secret.",
        ),
    ),
    _ex(
        diff="""\
+    r = requests.post(
+        "https://api.stripe.com/v1/charges",
+        auth=("sk_live_abc123realkey", ""),
+        data={"amount": amount, "currency": "usd"}
+    )""",
        review=_review(
            security="**Hardcoded Stripe live key** — `sk_live_abc123realkey` is a production API key committed to source. Revoke immediately and move to `os.getenv('STRIPE_SECRET_KEY')`.",
            summary="Live Stripe key exposed in source. Revoke and use env var.",
        ),
    ),
]


# ---------------------------------------------------------------------------
# Logic / Off-by-one Errors (8)
# ---------------------------------------------------------------------------
LOGIC_EXAMPLES = [
    _ex(
        diff="""\
+def get_last_n(items, n):
+    return items[len(items) - n - 1:]""",
        review=_review(
            bugs="**Off-by-one** — `len(items) - n - 1` skips one extra element. Should be `items[len(items) - n:]` or equivalently `items[-n:]`.",
            summary="Off-by-one in slice index. Use `items[-n:]` instead.",
        ),
    ),
    _ex(
        diff="""\
+def divide(a, b):
+    return a / b""",
        review=_review(
            bugs="**Division by zero** — no guard on `b == 0`. Will raise `ZeroDivisionError` at runtime. Add `if b == 0: raise ValueError('denominator cannot be zero')` or return a sentinel.",
            summary="Missing zero-division guard.",
        ),
    ),
    _ex(
        diff="""\
+def is_palindrome(s):
+    return s == s[::-1]""",
        review=_review(
            summary="Clean, correct implementation of palindrome check. No issues found.",
        ),
    ),
    _ex(
        diff="""\
+for i in range(len(items) + 1):
+    process(items[i])""",
        review=_review(
            bugs="**Index out of bounds** — `range(len(items) + 1)` iterates one past the last valid index. The loop will raise `IndexError` on the final iteration. Use `range(len(items))` or `for item in items`.",
            summary="Off-by-one in range bound — will crash on last iteration.",
        ),
    ),
    _ex(
        diff="""\
+def pop_stack(stack):
+    if len(stack) == 0:
+        return None
+    item = stack[-1]
+    stack = stack[:-1]
+    return item""",
        review=_review(
            bugs="**Mutation has no effect** — `stack = stack[:-1]` creates a new list and rebinds the local variable. The caller's list is unchanged. Use `stack.pop()` to mutate in place, or return both the item and the new list.",
            summary="Local rebind instead of mutation — caller's stack is not modified.",
        ),
    ),
    _ex(
        diff="""\
+if user.age > 18:
+    allow_access()
+else:
+    deny_access()""",
        review=_review(
            bugs="**Off-by-one in age check** — `> 18` excludes 18-year-olds. If the intent is \"adult (18+)\", use `>= 18`.",
            suggestions="Clarify the minimum age requirement in a comment so the boundary is explicit.",
            summary="Boundary condition likely wrong: `> 18` should probably be `>= 18`.",
        ),
    ),
    _ex(
        diff="""\
+def retry(fn, times=3):
+    for i in range(times):
+        try:
+            return fn()
+        except Exception:
+            if i == times:
+                raise""",
        review=_review(
            bugs="**Unreachable re-raise** — `i` goes from 0 to `times - 1`, so `i == times` is never true. The last exception is silently swallowed. Change to `if i == times - 1: raise`.",
            summary="Off-by-one in retry loop — final exception is never propagated.",
        ),
    ),
    _ex(
        diff="""\
+def chunk(lst, n):
+    return [lst[i:i+n] for i in range(0, len(lst), n)]""",
        review=_review(
            summary="Correct implementation of list chunking. Handles uneven tail via slice semantics. No issues found.",
        ),
    ),
]


# ---------------------------------------------------------------------------
# Performance Issues (5)
# ---------------------------------------------------------------------------
PERF_EXAMPLES = [
    _ex(
        diff="""\
+def find_users(ids):
+    result = []
+    for uid in ids:
+        result.append(db.query("SELECT * FROM users WHERE id = %s", (uid,)))
+    return result""",
        review=_review(
            perf="**N+1 query** — executes one DB query per ID. For 1000 IDs, that's 1000 round-trips. Use `WHERE id IN %s` with a single query: `db.query('SELECT * FROM users WHERE id = ANY(%s)', (ids,))`.",
            summary="N+1 query pattern. Replace with a single IN/ANY query.",
        ),
    ),
    _ex(
        diff="""\
+def has_duplicates(items):
+    for i in range(len(items)):
+        for j in range(len(items)):
+            if i != j and items[i] == items[j]:
+                return True
+    return False""",
        review=_review(
            perf="**O(n²) duplicate check** — nested loops are unnecessary. Use `len(items) != len(set(items))` for O(n) time and O(n) space.",
            summary="O(n²) algorithm where O(n) suffices. Use set conversion.",
        ),
    ),
    _ex(
        diff="""\
+result = ""
+for word in words:
+    result += word + " "
+return result.strip()""",
        review=_review(
            perf="**String concatenation in loop** — `+=` on strings creates a new string object on each iteration, giving O(n²) total allocations. Use `' '.join(words)` instead.",
            summary="Quadratic string concatenation. Use `str.join()`.",
        ),
    ),
    _ex(
        diff="""\
+def get_config(key):
+    with open('config.json') as f:
+        config = json.load(f)
+    return config.get(key)""",
        review=_review(
            perf="**File read on every call** — `config.json` is re-read and re-parsed on each invocation. Cache the result with `@lru_cache` or load once at module level.",
            summary="Unnecessary file I/O per call. Cache the config at module level.",
        ),
    ),
    _ex(
        diff="""\
+sorted_items = sorted(items, key=lambda x: x.value)
+smallest = sorted_items[0]""",
        review=_review(
            perf="**Sorting to find minimum** — O(n log n) sort when O(n) `min()` suffices: `smallest = min(items, key=lambda x: x.value)`.",
            summary="Use `min()` instead of sorting to find the smallest element.",
        ),
    ),
]


# ---------------------------------------------------------------------------
# Security — non-SQL (5)
# ---------------------------------------------------------------------------
SECURITY_EXAMPLES = [
    _ex(
        diff="""\
+def load_user_file(filename):
+    path = "/uploads/" + filename
+    with open(path) as f:
+        return f.read()""",
        review=_review(
            security="**Path traversal** — `filename` is appended without sanitisation. An attacker can pass `../../etc/passwd` to read arbitrary files. Use `pathlib.Path('/uploads').joinpath(filename).resolve()` and verify the result is still under `/uploads/`.",
            summary="Path traversal vulnerability. Sanitise and validate the resolved path.",
        ),
    ),
    _ex(
        diff="""\
+@app.route('/run')
+def run_command():
+    cmd = request.args.get('cmd')
+    output = subprocess.check_output(cmd, shell=True)
+    return output""",
        review=_review(
            security="**Remote code execution** — `shell=True` with unsanitised user input allows arbitrary command execution. Never pass user input to `shell=True`. Use a whitelist of allowed commands or pass arguments as a list: `subprocess.check_output(['safe_cmd', arg])`.",
            summary="Critical RCE vulnerability via shell injection. Remove `shell=True` and whitelist allowed commands.",
        ),
    ),
    _ex(
        diff="""\
+def render_template(user_input):
+    template = f"<h1>Hello {user_input}!</h1>"
+    return template""",
        review=_review(
            security="**XSS** — `user_input` is interpolated directly into HTML without escaping. An attacker can inject `<script>...</script>`. Use `html.escape(user_input)` or a template engine that auto-escapes.",
            summary="Cross-site scripting via unescaped user input in HTML output.",
        ),
    ),
    _ex(
        diff="""\
+def verify_token(token):
+    try:
+        payload = jwt.decode(token, options={"verify_signature": False})
+        return payload["user_id"]
+    except Exception:
+        return None""",
        review=_review(
            security="**JWT signature not verified** — `verify_signature: False` means any token is accepted regardless of authenticity. Remove this option and provide the actual secret: `jwt.decode(token, SECRET_KEY, algorithms=['HS256'])`.",
            summary="Critical: JWT tokens accepted without signature verification.",
        ),
    ),
    _ex(
        diff="""\
+def get_user_data(user_id):
+    if not user_id:
+        raise ValueError("user_id required")
+    return db.get_user(int(user_id))""",
        review=_review(
            suggestions="Consider catching `ValueError` from `int(user_id)` in case `user_id` is non-numeric (e.g. from a query string), and return a 400 error rather than a 500.",
            summary="Minor: no critical bugs. Add input validation around `int()` cast.",
        ),
    ),
]


# ---------------------------------------------------------------------------
# Clean Code — "None found." dominates (7)
# ---------------------------------------------------------------------------
CLEAN_EXAMPLES = [
    _ex(
        diff="""\
+def celsius_to_fahrenheit(c: float) -> float:
+    \"\"\"Convert Celsius to Fahrenheit.\"\"\"
+    return (c * 9 / 5) + 32""",
        review=_review(
            summary="Clean, correct conversion with type hints and docstring. No issues found.",
        ),
    ),
    _ex(
        diff="""\
+@lru_cache(maxsize=256)
+def fibonacci(n: int) -> int:
+    if n < 2:
+        return n
+    return fibonacci(n - 1) + fibonacci(n - 2)""",
        review=_review(
            suggestions="Consider adding an explicit guard for negative `n` to prevent infinite recursion if called with invalid input.",
            summary="Good use of `lru_cache`. Minor: add guard for negative input.",
        ),
    ),
    _ex(
        diff="""\
+result = [x ** 2 for x in range(10) if x % 2 == 0]""",
        review=_review(
            summary="Clean list comprehension. No issues.",
        ),
    ),
    _ex(
        diff="""\
+with open(filepath, 'r', encoding='utf-8') as f:
+    content = f.read()""",
        review=_review(
            summary="Correct use of context manager and explicit UTF-8 encoding. No issues.",
        ),
    ),
    _ex(
        diff="""\
+def add(a: int, b: int) -> int:
+    return a + b
+
+def subtract(a: int, b: int) -> int:
+    return a - b""",
        review=_review(
            summary="Simple arithmetic helpers with correct type hints. No issues found.",
        ),
    ),
    _ex(
        diff="""\
-def process(data):
+def process(data: list[dict]) -> list[dict]:
+    \"\"\"Filter and transform incoming records.\"\"\"
     return [
-        {"id": d["id"], "value": d["val"]}
+        {"id": d["id"], "value": d["value"]}
         for d in data
+        if d.get("value") is not None
     ]""",
        review=_review(
            suggestions="Good improvements: type hints, docstring, correct key name (`value` not `val`), and null filter. Consider logging a warning when records are filtered out for observability.",
            summary="Solid refactor. Optional: add logging for filtered records.",
        ),
    ),
    _ex(
        diff="""\
+import hashlib
+
+def hash_password(password: str, salt: str) -> str:
+    return hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), 100_000).hex()""",
        review=_review(
            suggestions="Good: uses PBKDF2 with 100k iterations. For new code, prefer `bcrypt` or `argon2-cffi` which handle salt generation internally and are harder to misuse.",
            summary="Acceptable password hashing. Consider `bcrypt` or `argon2` for new projects.",
        ),
    ),
]


# ---------------------------------------------------------------------------
# Multi-issue Diffs (5)
# ---------------------------------------------------------------------------
MULTI_EXAMPLES = [
    _ex(
        diff="""\
+def login(username, password):
+    sql = "SELECT * FROM users WHERE username = '" + username + "'"
+    user = db.execute(sql).fetchone()
+    if user and user["password"] == password:
+        return user
+    return None""",
        review=_review(
            bugs="**Plaintext password comparison** — passwords should never be stored or compared in plaintext. Use a constant-time comparison with a hashing library like `bcrypt.checkpw()`.",
            security="**SQL Injection** — `username` is concatenated directly into SQL. Use `db.execute('SELECT * FROM users WHERE username = ?', (username,))`.",
            summary="Two critical issues: SQL injection and plaintext password comparison. Both must be fixed before merge.",
        ),
    ),
    _ex(
        diff="""\
+API_SECRET = "sk_live_realkey123"
+
+def fetch_data(user_id):
+    for i in range(1000):
+        r = requests.get(f"https://api.example.com/data/{user_id}/{i}",
+                         headers={"Authorization": API_SECRET})
+    return r""",
        review=_review(
            bugs="**Return outside loop scope** — `r` is only defined if the loop runs at least once (it will, but semantically the intent is the last response). Return explicitly: `responses = [...]; return responses[-1]` or restructure.",
            security="**Hardcoded API key** — `API_SECRET` is committed in plaintext. Move to `os.getenv('API_SECRET')` and rotate the key.",
            perf="**1000 sequential HTTP requests** — consider batching or using async I/O (`httpx.AsyncClient`) if `user_id/i` data can be retrieved in bulk.",
            summary="Hardcoded secret (critical), 1000 sequential requests (performance), and implicit return value. All three should be addressed.",
        ),
    ),
    _ex(
        diff="""\
+def process_items(items):
+    results = []
+    for i in range(len(items) + 1):
+        item = items[i]
+        result = item["value"] * 2
+        results += [result]
+    return results""",
        review=_review(
            bugs="**Index out of bounds** — `range(len(items) + 1)` iterates one past the last valid index. Change to `range(len(items))` or use `for item in items`.",
            perf="**List concatenation in loop** — `results += [result]` is equivalent to `append` here but less readable. Use `results.append(result)` or a list comprehension.",
            summary="Off-by-one will crash on last iteration. Also minor: prefer `append` over list concatenation.",
        ),
    ),
    _ex(
        diff="""\
+@app.route('/admin/delete/<user_id>')
+def delete_user(user_id):
+    db.execute("DELETE FROM users WHERE id = " + user_id)
+    return "Deleted"
 """,
        review=_review(
            security="**SQL Injection** — `user_id` is concatenated into the DELETE query. Use `db.execute('DELETE FROM users WHERE id = %s', (user_id,))`.\n**Missing authentication** — this admin endpoint has no auth check. Add `@login_required` or equivalent middleware.",
            summary="Critical: SQL injection and unauthenticated admin endpoint. Must be fixed before merge.",
        ),
    ),
    _ex(
        diff="""\
+def read_file(path):
+    with open(path, 'rb') as f:
+        return f.read()
+
+@app.route('/file')
+def serve_file():
+    path = request.args.get('path', '')
+    return read_file(path)""",
        review=_review(
            security="**Path traversal** — `path` from query string is passed directly to `open()`. An attacker can access any readable file on the server. Validate that the resolved path is under an allowed directory.",
            summary="Path traversal vulnerability in file serving endpoint. Sanitise the path before use.",
        ),
    ),
]


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def generate() -> list[dict]:
    all_examples = (
        SQL_EXAMPLES
        + SECRET_EXAMPLES
        + LOGIC_EXAMPLES
        + PERF_EXAMPLES
        + SECURITY_EXAMPLES
        + CLEAN_EXAMPLES
        + MULTI_EXAMPLES
    )
    random.shuffle(all_examples)
    return all_examples


def main() -> None:
    from finetune.config import SFT_DATA_PATH
    examples = generate()
    SFT_DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    with SFT_DATA_PATH.open("w", encoding="utf-8") as f:
        for ex in examples:
            f.write(json.dumps(ex) + "\n")
    print(f"SFT dataset: {len(examples)} examples → {SFT_DATA_PATH}")
    counts = {
        "SQL injection":      len(SQL_EXAMPLES),
        "Hardcoded secrets":  len(SECRET_EXAMPLES),
        "Logic / off-by-one": len(LOGIC_EXAMPLES),
        "Performance":        len(PERF_EXAMPLES),
        "Security (other)":   len(SECURITY_EXAMPLES),
        "Clean code":         len(CLEAN_EXAMPLES),
        "Multi-issue":        len(MULTI_EXAMPLES),
    }
    for cat, n in counts.items():
        print(f"  {cat:<22} {n}")


if __name__ == "__main__":
    main()
