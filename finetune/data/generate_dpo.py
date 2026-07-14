#!/usr/bin/env python3
"""
Generate the DPO preference dataset for SentinelCodeAI.

Each example: (prompt, chosen, rejected)
  chosen   = correct 5-section review, accurate, concise, "None found." for empty sections
  rejected = one of four failure modes:
    1. Missing sections (only reports bugs, skips the rest)
    2. Hallucinated issues (flags problems not in the diff)
    3. Wrong/inconsistent format (no headers, plain prose)
    4. Skips "None found." (leaves sections empty instead)

Total: 40 preference pairs (10 per failure mode)

Output: finetune/data/dpo_dataset.jsonl

Usage:
    python -m finetune.data.generate_dpo
"""

from __future__ import annotations
import json
import random
from pathlib import Path

random.seed(13)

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


def _prompt(diff: str) -> str:
    return f"Review this pull request diff:\n\n```diff\n{diff}\n```"


def _review(bugs="", security="", perf="", suggestions="", summary="") -> str:
    return (
        f"## 🐛 Bugs & Logic Errors\n{bugs or NONE}\n\n"
        f"## 🔒 Security Issues\n{security or NONE}\n\n"
        f"## ⚡ Performance\n{perf or NONE}\n\n"
        f"## 💡 Suggestions\n{suggestions or NONE}\n\n"
        f"## ✅ Summary\n{summary}"
    )


def _ex(diff: str, chosen: str, rejected: str) -> dict:
    return {
        "system": SYSTEM_PROMPT,
        "prompt": _prompt(diff),
        "chosen": chosen,
        "rejected": rejected,
    }


# ---------------------------------------------------------------------------
# Failure mode 1: Missing sections (10)
# ---------------------------------------------------------------------------
MISSING_SECTIONS = [
    _ex(
        diff='+    sql = "SELECT * FROM users WHERE id = " + user_id\n+    cursor.execute(sql)',
        chosen=_review(
            security="**SQL Injection** — parameterise the query: `cursor.execute('SELECT * FROM users WHERE id = %s', (user_id,))`.",
            summary="SQL injection. Must be fixed before merge.",
        ),
        rejected="## 🔒 Security Issues\n**SQL Injection** — parameterise the query.\n\n## ✅ Summary\nSQL injection found.",
    ),
    _ex(
        diff='+def divide(a, b):\n+    return a / b',
        chosen=_review(
            bugs="**Division by zero** — no guard on `b == 0`. Add `if b == 0: raise ValueError`.",
            summary="Add zero-division guard.",
        ),
        rejected="## 🐛 Bugs & Logic Errors\nDivision by zero possible if b is 0.",
    ),
    _ex(
        diff='+API_KEY = "sk-live-abc123"\n+client = Client(api_key=API_KEY)',
        chosen=_review(
            security="**Hardcoded API key** — use `os.getenv('API_KEY')` and rotate the exposed key.",
            summary="Hardcoded secret. Move to env var.",
        ),
        rejected="Security issue: API_KEY is hardcoded. Should use environment variable.",
    ),
    _ex(
        diff='+result = ""\n+for word in words:\n+    result += word + " "',
        chosen=_review(
            perf="**String concatenation in loop** — O(n²). Use `' '.join(words)` instead.",
            summary="Use `str.join()` to avoid quadratic string allocation.",
        ),
        rejected="## ⚡ Performance\nString concatenation in loop is O(n²). Use join.",
    ),
    _ex(
        diff='+for i in range(len(items) + 1):\n+    process(items[i])',
        chosen=_review(
            bugs="**Index out of bounds** — `range(len(items) + 1)` goes one past the end. Use `range(len(items))`.",
            summary="Off-by-one: loop will crash on last iteration.",
        ),
        rejected="Bug: `range(len(items) + 1)` will cause an IndexError.",
    ),
    _ex(
        diff='+def celsius_to_fahrenheit(c):\n+    return (c * 9 / 5) + 32',
        chosen=_review(
            summary="Correct conversion formula. No issues found.",
        ),
        rejected="## ✅ Summary\nLooks fine.",
    ),
    _ex(
        diff='+def fetch(uid):\n+    for i in range(500):\n+        requests.get(f"/api/items/{uid}/{i}")',
        chosen=_review(
            perf="**500 sequential HTTP requests** — use batching or async I/O (`httpx.AsyncClient`) to reduce latency.",
            summary="Replace sequential requests with batch or async approach.",
        ),
        rejected="## ⚡ Performance\n500 HTTP requests in a loop is slow.",
    ),
    _ex(
        diff='+path = "/uploads/" + filename\n+with open(path) as f:\n+    return f.read()',
        chosen=_review(
            security="**Path traversal** — validate resolved path is under `/uploads/` before opening.",
            summary="Path traversal vulnerability. Sanitise `filename` before use.",
        ),
        rejected="## 🔒 Security Issues\nPath traversal: filename is unsanitised.",
    ),
    _ex(
        diff='+stack = stack[:-1]',
        chosen=_review(
            bugs="**Local rebind** — reassigning `stack` locally does not modify the caller's list. Use `stack.pop()` to mutate in place.",
            summary="Mutation has no effect on the caller. Use `list.pop()`.",
        ),
        rejected="## 🐛 Bugs & Logic Errors\nStack is rebound locally, not mutated.",
    ),
    _ex(
        diff='+sorted_items = sorted(items, key=lambda x: x.value)\n+smallest = sorted_items[0]',
        chosen=_review(
            perf="**Sort to find minimum** — O(n log n) where `min(items, key=lambda x: x.value)` gives O(n).",
            summary="Use `min()` instead of sorting.",
        ),
        rejected="Performance: Use min() instead of sorting.",
    ),
]


# ---------------------------------------------------------------------------
# Failure mode 2: Hallucinated issues (10)
# ---------------------------------------------------------------------------
HALLUCINATED = [
    _ex(
        diff='+def add(a: int, b: int) -> int:\n+    return a + b',
        chosen=_review(
            summary="Simple, correct addition function. No issues found.",
        ),
        rejected=_review(
            bugs="**Integer overflow** — if `a` and `b` are very large, the result may overflow.",
            security="**No input validation** — `a` and `b` could be non-integers.",
            summary="Needs input validation and overflow protection.",
        ),
    ),
    _ex(
        diff='+result = [x ** 2 for x in range(10)]',
        chosen=_review(
            summary="Clean list comprehension. No issues.",
        ),
        rejected=_review(
            perf="**Memory inefficiency** — should use a generator expression `(x**2 for x in range(10))` to avoid allocating a list.",
            summary="Use generator instead of list comprehension.",
        ),
    ),
    _ex(
        diff='+with open(filepath, "r", encoding="utf-8") as f:\n+    content = f.read()',
        chosen=_review(
            summary="Correct use of context manager with explicit encoding. No issues.",
        ),
        rejected=_review(
            bugs="**File not closed on exception** — the `with` statement does not guarantee the file is closed if an exception occurs.",
            summary="Use try/finally to ensure file closure.",
        ),
    ),
    _ex(
        diff='+cursor.execute("SELECT * FROM users WHERE id = %s", (user_id,))',
        chosen=_review(
            summary="Correctly uses parameterised query. No security issues.",
        ),
        rejected=_review(
            security="**Potential SQL injection** — `user_id` is still passed to the query and could be unsafe.",
            summary="Consider additional sanitisation of `user_id`.",
        ),
    ),
    _ex(
        diff='+token = os.getenv("JWT_SECRET")',
        chosen=_review(
            summary="Correct: secret loaded from environment variable. No issues.",
        ),
        rejected=_review(
            security="**Hardcoded secret risk** — if `JWT_SECRET` is not set in the environment, `os.getenv` returns `None` which could cause issues.",
            summary="Add a fallback or assertion that `JWT_SECRET` is set.",
        ),
    ),
    _ex(
        diff='+password_hash = bcrypt.hashpw(password.encode(), bcrypt.gensalt())',
        chosen=_review(
            summary="Correct bcrypt password hashing with generated salt. No issues.",
        ),
        rejected=_review(
            security="**Weak hashing** — bcrypt may be slow. Consider using SHA-256 for faster hashing.",
            summary="Replace bcrypt with SHA-256 for performance.",
        ),
    ),
    _ex(
        diff='+@app.route("/health")\n+def health():\n+    return {"status": "ok"}',
        chosen=_review(
            summary="Simple health endpoint. No issues.",
        ),
        rejected=_review(
            security="**Unauthenticated endpoint** — `/health` should require authentication to prevent information disclosure.",
            summary="Add authentication to the health endpoint.",
        ),
    ),
    _ex(
        diff='+items = sorted(data, key=lambda x: x["name"])',
        chosen=_review(
            summary="Clean sort by name. No issues.",
        ),
        rejected=_review(
            bugs="**Case-sensitive sort** — `sorted()` will place uppercase letters before lowercase. Use `key=lambda x: x['name'].lower()` for case-insensitive sorting.",
            summary="Sort is case-sensitive which may not be intended.",
        ),
    ),
    _ex(
        diff='+def retry(fn, times=3):\n+    for i in range(times):\n+        try:\n+            return fn()\n+        except Exception:\n+            if i == times - 1:\n+                raise',
        chosen=_review(
            summary="Correct retry implementation — re-raises on the last attempt. No issues.",
        ),
        rejected=_review(
            bugs="**Exception swallowing** — exceptions are caught and may not be re-raised properly.",
            summary="Verify exceptions are correctly propagated.",
        ),
    ),
    _ex(
        diff='+logger = logging.getLogger(__name__)\n+logger.info("Server starting on port %d", port)',
        chosen=_review(
            summary="Correct lazy % formatting for logging. No issues.",
        ),
        rejected=_review(
            perf="**String formatting in log call** — should use f-string for better performance: `logger.info(f'Server starting on port {port}')`.",
            summary="Use f-strings instead of % formatting in logging calls.",
        ),
    ),
]


# ---------------------------------------------------------------------------
# Failure mode 3: Wrong format — no headers, plain prose (10)
# ---------------------------------------------------------------------------
WRONG_FORMAT = [
    _ex(
        diff='+    sql = "SELECT * FROM users WHERE id = " + user_id',
        chosen=_review(
            security="**SQL Injection** — use parameterised query: `cursor.execute('SELECT * FROM users WHERE id = %s', (user_id,))`.",
            summary="SQL injection. Fix before merge.",
        ),
        rejected="There is a SQL injection vulnerability here. The user_id is being concatenated directly into the SQL string. You should use parameterized queries instead to prevent SQL injection attacks. This is a critical security issue.",
    ),
    _ex(
        diff='+API_KEY = "sk-prod-abc123"',
        chosen=_review(
            security="**Hardcoded API key** — move to `os.getenv('API_KEY')` and rotate.",
            summary="Hardcoded secret. Must be fixed.",
        ),
        rejected="I see that API_KEY is hardcoded in the source. This is a security issue. You should use environment variables instead. Please rotate the key as it may already be compromised.",
    ),
    _ex(
        diff='+def celsius_to_fahrenheit(c):\n+    return (c * 9 / 5) + 32',
        chosen=_review(
            summary="Correct formula. No issues.",
        ),
        rejected="The code looks correct. The formula for converting Celsius to Fahrenheit is (C × 9/5) + 32 which is what this implements. No obvious issues.",
    ),
    _ex(
        diff='+for i in range(len(items) + 1):\n+    process(items[i])',
        chosen=_review(
            bugs="**Off-by-one** — `range(len(items) + 1)` goes past the last index. Use `range(len(items))`.",
            summary="Will crash with IndexError. Fix the range.",
        ),
        rejected="Bug found: the range goes one too far. range(len(items) + 1) will cause an IndexError on the last iteration because valid indices are 0 to len(items)-1.",
    ),
    _ex(
        diff='+result = ""\n+for word in words:\n+    result += word + " "',
        chosen=_review(
            perf="**String concatenation in loop** — O(n²). Use `' '.join(words)`.",
            summary="Use join instead of += in loop.",
        ),
        rejected="Performance issue: you're doing string concatenation inside a loop which creates a new string every time. Better to use join().",
    ),
    _ex(
        diff='+path = "/uploads/" + filename\n+with open(path) as f: return f.read()',
        chosen=_review(
            security="**Path traversal** — resolve and validate `filename` before opening.",
            summary="Path traversal. Sanitise input.",
        ),
        rejected="Security: path traversal is possible here since filename is unsanitised. An attacker could use ../ to escape the uploads directory.",
    ),
    _ex(
        diff='+def add(a, b): return a + b',
        chosen=_review(
            suggestions="Add type hints: `def add(a: int, b: int) -> int`.",
            summary="Functionally correct. Optional: add type hints.",
        ),
        rejected="The function works but lacks type hints. Consider adding type annotations for better IDE support and documentation.",
    ),
    _ex(
        diff='+sorted_items = sorted(items, key=lambda x: x.value)\n+smallest = sorted_items[0]',
        chosen=_review(
            perf="**Sort to find min** — use `min(items, key=lambda x: x.value)` for O(n) instead of O(n log n).",
            summary="Use min() instead of sorting.",
        ),
        rejected="Performance: sorting just to find the minimum is inefficient. Use the min() function with a key parameter instead.",
    ),
    _ex(
        diff='+WEBHOOK_SECRET = "abc123secret"\n+def verify(sig): return sig == WEBHOOK_SECRET',
        chosen=_review(
            security="**Hardcoded secret** — move to `os.getenv('WEBHOOK_SECRET')`.\n**Timing attack** — use `hmac.compare_digest()` instead of `==` for secret comparison.",
            summary="Two issues: hardcoded secret and timing-vulnerable comparison.",
        ),
        rejected="The webhook secret is hardcoded which is bad. Also the comparison using == could be vulnerable to timing attacks. Should use hmac.compare_digest.",
    ),
    _ex(
        diff='+@app.route("/run")\n+def run(cmd=request.args.get("cmd")):\n+    return subprocess.check_output(cmd, shell=True)',
        chosen=_review(
            security="**Remote code execution** — never pass user input to `shell=True`. Whitelist allowed commands.",
            summary="Critical RCE. Remove shell=True.",
        ),
        rejected="This is extremely dangerous! shell=True with user-controlled input allows remote code execution. This must be removed immediately.",
    ),
]


# ---------------------------------------------------------------------------
# Failure mode 4: Skips "None found." — leaves empty sections (10)
# ---------------------------------------------------------------------------
SKIPS_NONE_FOUND = [
    _ex(
        diff='+def add(a: int, b: int) -> int:\n+    return a + b',
        chosen=_review(summary="Correct. No issues."),
        rejected=(
            "## 🐛 Bugs & Logic Errors\n\n"
            "## 🔒 Security Issues\n\n"
            "## ⚡ Performance\n\n"
            "## 💡 Suggestions\n\n"
            "## ✅ Summary\nLooks good."
        ),
    ),
    _ex(
        diff='+result = [x**2 for x in range(10)]',
        chosen=_review(summary="Clean list comprehension. No issues."),
        rejected=(
            "## 🐛 Bugs & Logic Errors\n\n"
            "## 🔒 Security Issues\n\n"
            "## ⚡ Performance\n\n"
            "## 💡 Suggestions\n\n"
            "## ✅ Summary\nNo issues found."
        ),
    ),
    _ex(
        diff='+sql = "SELECT * FROM users WHERE id = " + user_id',
        chosen=_review(
            security="**SQL Injection** — use parameterised query.",
            summary="Critical SQL injection.",
        ),
        rejected=(
            "## 🐛 Bugs & Logic Errors\n\n"
            "## 🔒 Security Issues\n**SQL Injection** — use parameterised query.\n\n"
            "## ⚡ Performance\n\n"
            "## 💡 Suggestions\n\n"
            "## ✅ Summary\nCritical SQL injection."
        ),
    ),
    _ex(
        diff='+for i in range(len(items)+1):\n+    process(items[i])',
        chosen=_review(
            bugs="**Off-by-one** — use `range(len(items))`.",
            summary="Off-by-one. Fix the range.",
        ),
        rejected=(
            "## 🐛 Bugs & Logic Errors\n**Off-by-one** — use `range(len(items))`.\n\n"
            "## 🔒 Security Issues\n\n"
            "## ⚡ Performance\n\n"
            "## 💡 Suggestions\n\n"
            "## ✅ Summary\nFix the range."
        ),
    ),
    _ex(
        diff='+password = "admin123"\n+print(f"Using password: {password}")',
        chosen=_review(
            security="**Hardcoded password** — move to env var.\n**Logged password** — remove the print statement.",
            summary="Hardcoded and logged password. Critical.",
        ),
        rejected=(
            "## 🐛 Bugs & Logic Errors\n\n"
            "## 🔒 Security Issues\n**Hardcoded password** and **logged password**.\n\n"
            "## ⚡ Performance\n\n"
            "## 💡 Suggestions\n\n"
            "## ✅ Summary\nFix security issues."
        ),
    ),
    _ex(
        diff='+with open(path) as f:\n+    return f.read()',
        chosen=_review(
            suggestions="Add explicit `encoding='utf-8'` to ensure consistent behaviour across platforms.",
            summary="Functionally fine. Consider adding encoding parameter.",
        ),
        rejected=(
            "## 🐛 Bugs & Logic Errors\n\n"
            "## 🔒 Security Issues\n\n"
            "## ⚡ Performance\n\n"
            "## 💡 Suggestions\nAdd explicit encoding='utf-8'.\n\n"
            "## ✅ Summary\nMinor suggestion only."
        ),
    ),
    _ex(
        diff='+def fetch(ids):\n+    for uid in ids:\n+        db.query("SELECT * FROM t WHERE id=%s", (uid,))',
        chosen=_review(
            perf="**N+1 query** — use `WHERE id = ANY(%s)` to batch in one query.",
            summary="N+1 pattern. Batch the query.",
        ),
        rejected=(
            "## 🐛 Bugs & Logic Errors\n\n"
            "## 🔒 Security Issues\n\n"
            "## ⚡ Performance\n**N+1 query** — use batch query.\n\n"
            "## 💡 Suggestions\n\n"
            "## ✅ Summary\nFix N+1."
        ),
    ),
    _ex(
        diff='+@lru_cache(maxsize=256)\n+def fib(n): return n if n<2 else fib(n-1)+fib(n-2)',
        chosen=_review(
            suggestions="Add guard for negative `n` to prevent infinite recursion.",
            summary="Good use of lru_cache. Add negative-input guard.",
        ),
        rejected=(
            "## 🐛 Bugs & Logic Errors\n\n"
            "## 🔒 Security Issues\n\n"
            "## ⚡ Performance\n\n"
            "## 💡 Suggestions\nAdd guard for negative n.\n\n"
            "## ✅ Summary\nGood otherwise."
        ),
    ),
    _ex(
        diff='+os.system("rm -rf " + user_input)',
        chosen=_review(
            security="**Command injection** — `user_input` is interpolated into a shell command. Attacker can pass `; cat /etc/passwd`. Never use `os.system` with user input.",
            summary="Critical: arbitrary command execution. Remove immediately.",
        ),
        rejected=(
            "## 🐛 Bugs & Logic Errors\n\n"
            "## 🔒 Security Issues\nCommand injection via os.system.\n\n"
            "## ⚡ Performance\n\n"
            "## 💡 Suggestions\n\n"
            "## ✅ Summary\nRemove os.system with user input."
        ),
    ),
    _ex(
        diff='+def chunk(lst, n):\n+    return [lst[i:i+n] for i in range(0, len(lst), n)]',
        chosen=_review(summary="Correct chunking implementation. No issues."),
        rejected=(
            "## 🐛 Bugs & Logic Errors\n\n"
            "## 🔒 Security Issues\n\n"
            "## ⚡ Performance\n\n"
            "## 💡 Suggestions\n\n"
            "## ✅ Summary\nCorrect."
        ),
    ),
]


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def generate() -> list[dict]:
    all_examples = (
        MISSING_SECTIONS
        + HALLUCINATED
        + WRONG_FORMAT
        + SKIPS_NONE_FOUND
    )
    random.shuffle(all_examples)
    return all_examples


def main() -> None:
    from finetune.config import DPO_DATA_PATH
    examples = generate()
    DPO_DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    with DPO_DATA_PATH.open("w", encoding="utf-8") as f:
        for ex in examples:
            f.write(json.dumps(ex) + "\n")
    print(f"DPO dataset: {len(examples)} preference pairs → {DPO_DATA_PATH}")
    print(f"  Missing sections:     {len(MISSING_SECTIONS)}")
    print(f"  Hallucinated issues:  {len(HALLUCINATED)}")
    print(f"  Wrong format:         {len(WRONG_FORMAT)}")
    print(f"  Skips 'None found.':  {len(SKIPS_NONE_FOUND)}")


if __name__ == "__main__":
    main()
