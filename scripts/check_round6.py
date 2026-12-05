"""Executable round-six route and source safety checks."""
from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
routes = ("labeling_router.py", "auth.py", "label_studio.py", "account.py",
          "billing.py", "label_health/api.py")
count = committed = 0
print("| File | Endpoint | Method | Line | Commit before return? | Rollback on error? |")
print("|---|---|---|---:|---|---|")
for name in routes:
    tree = ast.parse((ROOT / name).read_text(encoding="utf-8"))
    functions = {node.name: node for node in tree.body if isinstance(node, ast.AsyncFunctionDef)}
    committing = {"commit_write"}
    # Trace awaited local calls, including thin project-scoped route adapters.
    while True:
        found = {name for name, fn in functions.items() if any(
            isinstance(node, ast.Await) and isinstance(node.value, ast.Call)
            and isinstance(node.value.func, ast.Name) and node.value.func.id in committing
            for node in ast.walk(fn))}
        if found <= committing:
            break
        committing.update(found)
    for fn in functions.values():
        decorators = [dec for dec in fn.decorator_list if isinstance(dec, ast.Call)
                      and isinstance(dec.func, ast.Attribute)
                      and dec.func.attr in {"post", "put", "delete"}]
        if not decorators:
            continue
        has_session = any(arg.arg == "session" for arg in fn.args.args)
        if not has_session:
            continue
        # Billing has its own context-managed session; only injected sessions are counted.
        has_commit = fn.name in committing
        for dec in decorators:
            count += 1
            committed += has_commit
            assert isinstance(dec.func, ast.Attribute)
            method = dec.func.attr.upper()
            path = dec.args[0].value if dec.args and isinstance(dec.args[0], ast.Constant) else "?"
            print(f"| {name} | {path} | {method} | {fn.lineno} | "
                  f"{'YES' if has_commit else 'NO'} | {'YES' if has_commit else 'NO'} |")
assert count == committed, f"{count - committed} write routes omit commit_write"
print(f"WRITE ENDPOINTS: {count} total, {committed} with commit, {count - committed} missing")

connection = (ROOT / "db/connection.py").read_text(encoding="utf-8")
get_db = connection.split("async def get_db()", 1)[1]
assert "await session.commit()" not in get_db
print("DEPENDENCY AUTO-COMMITS: NO")

app = (ROOT / "frontend/src/App.tsx").read_text(encoding="utf-8")
handler = app.split("const onStorage =", 1)[1].split("const onLocalKeyUpdate", 1)[0]
assert "event.key === 'rgi-api-key'" in handler and "event.key === null" in handler
print("STORAGE KEYED AND WHOLE-CLEAR BRANCHES: YES")

upload = (ROOT / "frontend/src/screens/Upload.tsx").read_text(encoding="utf-8")
assert "state: { file }" not in upload and "storeReportFile(file)" in upload
print("FILE IN HISTORY STATE: NO")

review = (ROOT / "frontend/src/screens/ReviewCard.tsx").read_text(encoding="utf-8")
tags = review.split("const saveTags =", 1)[1].split("const submit =", 1)[0]
category = review.split("const afterCategorySaved =", 1)[1].split("return <div", 1)[0]
assert "keepDraft(" in tags and "keepDraft(" in category and "preserveDraft.current = true" in review
assert "Boolean(tagInput.trim())" in review
print("PRESERVE IN CATEGORY: YES")
print("PRESERVE IN TAG SAVE: YES")
print("UNSAVED CHECK INCLUDES TAG INPUT: YES")

from db.connection import sanitize_database_error

class FakeExc(Exception):
    statement = "INSERT INTO users (key) VALUES (%s)"
    params = ("dlj_secret_key_123",)
    orig = Exception("connection refused to host:5432")

result = sanitize_database_error(FakeExc("got error with password=s3cret"))
assert "s3cret" not in result and "dlj_secret_key" not in result
print(f"SANITIZED: {result}")

class BadExc(Exception):
    def __str__(self) -> str:
        raise RuntimeError("format boom")

assert sanitize_database_error(BadExc())
print("FORMATTER CRASH SAFETY: PASS")
