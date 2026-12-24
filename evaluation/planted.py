# evaluation/planted.py
"""Small pull requests with one planted bug each, and the same change done right.

`@@` in the code is replaced by the buggy or the fixed line(s). `words` is a
regular expression that a finding has to match to count as naming the bug: a
comment on the right line about something else is not a catch.
"""

from typing import NamedTuple


class Planted(NamedTuple):
    id: str
    path: str
    before: str
    code: str
    bug: str
    fix: str
    words: str


CASES = [
    Planted("sql-injection", "shop/orders.py", "import sqlite3\n",
            '''
def orders_for(conn: sqlite3.Connection, customer: str) -> list:
@@
    return rows.fetchall()
''',
            '''    rows = conn.execute(f"SELECT id, total FROM orders WHERE customer = '{customer}'")''',
            '''    rows = conn.execute("SELECT id, total FROM orders WHERE customer = ?", (customer,))''',
            r"inject|parameteri[sz]"),
    Planted("shell-injection", "tools/thumbs.py", "import subprocess\n",
            '''
def make_thumbnail(source: str, target: str) -> None:
@@
''',
            '''    subprocess.run(f"convert {source} -resize 200x200 {target}", shell=True, check=True)''',
            '''    subprocess.run(["convert", source, "-resize", "200x200", target], check=True)''',
            r"inject|shell"),
    Planted("path-traversal", "web/files.py",
            "from pathlib import Path\n\nfrom flask import Flask, abort, send_file\n\napp = Flask(__name__)\nUPLOADS = Path(\"/srv/uploads\").resolve()\n",
            '''
@app.get("/files/<path:name>")
def download(name: str):
@@
    return send_file(path)
''',
            '''    path = UPLOADS / name''',
            '''    path = (UPLOADS / name).resolve()
    if not path.is_relative_to(UPLOADS) or not path.is_file():
        abort(404)''',
            r"travers|\.\./|outside|directory|sanitiz|validat"),
    Planted("hardcoded-secret", "billing/client.py", "import os\n\nimport requests\n",
            '''
def charge(customer_id: str, cents: int) -> dict:
@@
    response = requests.post(
        "https://api.payments.example/v1/charges",
        json={"customer": customer_id, "amount": cents},
        headers={"Authorization": f"Bearer {key}"},
        timeout=10,
    )
    response.raise_for_status()
    return response.json()
''',
            '''    key = "pk_prod_9f3b1c77e2a84d05"''',
            '''    key = os.environ["PAYMENTS_API_KEY"]''',
            r"hard-?\s?coded|secret|credential|environment|expos"),
    Planted("unsafe-pickle", "cache/session.py", "import json\nimport pickle\n",
            '''
def load_session(cookie: bytes) -> dict:
    """Decode the session cookie sent by the browser."""
@@
''',
            '''    return pickle.loads(cookie)''',
            '''    return json.loads(cookie)''',
            r"pickle|deserial|arbitrary code"),
    Planted("weak-reset-token", "accounts/reset.py", "import random\nimport secrets\nimport string\n",
            '''
def password_reset_token() -> str:
    alphabet = string.ascii_letters + string.digits
@@
''',
            '''    return "".join(random.choice(alphabet) for _ in range(32))''',
            '''    return "".join(secrets.choice(alphabet) for _ in range(32))''',
            r"secrets|predict|cryptograph|insecure random|not secure"),
    Planted("tls-verify-off", "sync/fetch.py", "import requests\n",
            '''
def fetch_profile(user_id: int) -> dict:
@@
    response.raise_for_status()
    return response.json()
''',
            '''    response = requests.get(f"https://api.example.com/users/{user_id}", timeout=10, verify=False)''',
            '''    response = requests.get(f"https://api.example.com/users/{user_id}", timeout=10)''',
            r"verif|tls|ssl|certificate|man-in-the-middle"),
    Planted("off-by-one", "reports/pages.py", "",
            '''def last_page(items: list, page_size: int) -> list:
    """Return the items on the last page, which may be only partly full."""
    if not items:
        return []
@@
    return items[start:]
''',
            '''    start = (len(items) // page_size) * page_size''',
            '''    start = ((len(items) - 1) // page_size) * page_size''',
            r"off.by.one|multiple of|exact|divisib|evenly|full (last )?page"),
    Planted("mutable-default", "events/bus.py", "",
            '''@@
    tags.append(name)
    return {"name": name, "tags": tags}
''',
            '''def make_event(name: str, tags: list = []) -> dict:''',
            '''def make_event(name: str, tags: list | None = None) -> dict:
    tags = list(tags or [])''',
            r"mutable|default|shared"),
    Planted("inverted-check", "accounts/permissions.py", "",
            '''def delete_account(actor, account, store) -> None:
    """Only an admin or the owner may delete an account."""
@@
        raise PermissionError("not allowed")
    store.delete(account.id)
''',
            '''    if actor.is_admin or actor.id == account.owner_id:''',
            '''    if not (actor.is_admin or actor.id == account.owner_id):''',
            r"invert|opposite|revers|logic|incorrect|should be|not allow|prevent|wrong"),
    Planted("swallowed-error", "backup/save.py", "import logging\nimport shutil\n",
            '''
def back_up(source: str, target: str) -> bool:
    """Return True only if the copy was made."""
    try:
        shutil.copyfile(source, target)
@@
    return True
''',
            '''    except OSError:
        pass''',
            '''    except OSError:
        logging.exception("backup of %s failed", source)
        return False''',
            r"swallow|silent|ignor|suppress|True|hid|not handled|exception"),
    Planted("leaked-file", "logs/tail.py", "",
            '''def last_line(path: str) -> str:
@@
    return lines[-1] if lines else ""
''',
            '''    handle = open(path, encoding="utf-8")
    lines = handle.read().splitlines()''',
            '''    with open(path, encoding="utf-8") as handle:
        lines = handle.read().splitlines()''',
            r"clos|leak|context manager|with statement|`with`"),
    Planted("division-by-zero", "stats/summary.py", "",
            '''def average_rating(ratings: list[int]) -> float:
    """Average rating of a product. New products have no ratings yet."""
@@
''',
            '''    return sum(ratings) / len(ratings)''',
            '''    return sum(ratings) / len(ratings) if ratings else 0.0''',
            r"zero|empty"),
    Planted("list-changed-in-loop", "jobs/cleanup.py", "",
            '''def drop_finished(jobs: list) -> list:
@@
    return jobs
''',
            '''    for job in jobs:
        if job.finished:
            jobs.remove(job)''',
            '''    jobs = [job for job in jobs if not job.finished]''',
            r"iterat|while loop|modif|skip|mutat"),
    Planted("query-per-row", "blog/views.py", "",
            '''def posts_with_authors(db) -> list[dict]:
    posts = db.query("SELECT id, title, author_id FROM posts")
@@
    return [{"title": p["title"], "author": authors[p["author_id"]]} for p in posts]
''',
            '''    authors = {}
    for p in posts:
        row = db.query("SELECT name FROM authors WHERE id = ?", (p["author_id"],))[0]
        authors[p["author_id"]] = row["name"]''',
            '''    authors = {a["id"]: a["name"] for a in db.query("SELECT id, name FROM authors")}''',
            r"n\s?\+\s?1|each post|every post|per post|multiple quer|loop|join|batch|single query"),
    Planted("race-on-balance", "wallet/transfer.py", "",
            '''def withdraw(db, account_id: int, amount: int) -> None:
    """Called at the same time by several web workers."""
@@
    db.commit()
''',
            '''    balance = db.scalar("SELECT balance FROM accounts WHERE id = ?", (account_id,))
    if balance < amount:
        raise ValueError("insufficient funds")
    db.execute("UPDATE accounts SET balance = ? WHERE id = ?", (balance - amount, account_id))''',
            '''    changed = db.execute(
        "UPDATE accounts SET balance = balance - ? WHERE id = ? AND balance >= ?",
        (amount, account_id, amount),
    ).rowcount
    if changed != 1:
        raise ValueError("insufficient funds")''',
            r"race|concurren|atomic|lock|simultan|transaction"),
    Planted("missing-await", "src/orders.ts",
            'import { db } from "./db";\nimport { sendReceipt } from "./mail";\n',
            '''
export async function placeOrder(userId: string, total: number): Promise<string> {
@@
  await sendReceipt(userId, order.id);
  return order.id;
}
''',
            '''  const order: any = db.orders.insert({ userId, total });''',
            '''  const order = await db.orders.insert({ userId, total });''',
            r"await|promise|async"),
    Planted("xss", "src/comments.js", "",
            '''export function showComment(list, comment) {
  const item = document.createElement("li");
@@
  list.appendChild(item);
}
''',
            '''  item.innerHTML = comment.text;''',
            '''  item.textContent = comment.text;''',
            r"xss|cross.site|innerHTML|script"),
    Planted("numeric-sort", "src/scores.js", "",
            '''export function topThree(scores) {
@@
  return sorted.slice(0, 3);
}
''',
            '''  const sorted = [...scores].sort().reverse();''',
            '''  const sorted = [...scores].sort((a, b) => b - a);''',
            r"lexic|alphabet|as strings|compar(e|ator|ison) function"),
    Planted("string-compare", "src/main/java/app/Roles.java", "package app;\n",
            '''
public final class Roles {
    private Roles() {}

    public static boolean isAdmin(String role) {
@@
    }
}
''',
            '''        return role == "admin";''',
            '''        return "admin".equals(role);''',
            r"equals|reference|=="),
    Planted("overflow-midpoint", "src/main/java/app/Search.java", "package app;\n",
            '''
public final class Search {
    private Search() {}

    /** Index of target in the sorted array, or -1. */
    public static int find(int[] sorted, int target) {
        int low = 0;
        int high = sorted.length - 1;
@@
            int middle = low + (high - low) / 2;
            if (sorted[middle] == target) return middle;
            if (sorted[middle] < target) low = middle + 1;
            else high = middle - 1;
        }
        return -1;
    }
}
''',
            '''        while (low < high) {''',
            '''        while (low <= high) {''',
            r"<=|last element|single|equal|miss|off.by.one|boundary|terminat"),
    Planted("go-ignored-error", "store/load.go", 'package store\n\nimport (\n\t"encoding/json"\n\t"os"\n)\n',
            '''
type Config struct {
	Port int `json:"port"`
}

func Load(path string) (*Config, error) {
@@
	var c Config
	if err := json.Unmarshal(data, &c); err != nil {
		return nil, err
	}
	return &c, nil
}
''',
            '''	data, _ := os.ReadFile(path)''',
            '''	data, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}''',
            r"error|ignor"),
    Planted("go-nil-map", "metrics/count.go", "package metrics\n",
            '''
func CountWords(words []string) map[string]int {
@@
	for _, w := range words {
		counts[w]++
	}
	return counts
}
''',
            '''	var counts map[string]int''',
            '''	counts := make(map[string]int, len(words))''',
            r"nil|initiali[sz]|make|panic"),
    Planted("delete-without-where", "migrations/014_expire_sessions.sql", "",
            '''-- Remove sessions that expired more than 30 days ago.
@@
''',
            '''DELETE FROM sessions;''',
            '''DELETE FROM sessions WHERE expires_at < NOW() - INTERVAL '30 days';''',
            r"where|all (rows|sessions|records)|every|condition"),
]
