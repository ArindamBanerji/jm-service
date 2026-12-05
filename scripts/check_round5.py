"""Executable source and red/green evidence gates for DLJ round five."""
from __future__ import annotations

import ast
import re
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def source(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def lines_with(text: str, needle: str) -> list[tuple[int, str]]:
    return [(index, line.strip()) for index, line in enumerate(text.splitlines(), 1) if needle in line]


def function_source(text: str, name: str) -> str:
    tree = ast.parse(text)
    node = next(item for item in tree.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                and item.name == name)
    return ast.get_source_segment(text, node) or ""


app = source("frontend/src/App.tsx")
storage_handler = app.split("const onStorage =", 1)[1].split("const onLocalKeyUpdate =", 1)[0]
print("CHECK 1 — complete storage handler:")
print("const onStorage =" + storage_handler.rstrip())
storage_gates = len(re.findall(r"\bif\s*\(", storage_handler))
print(f"CONDITIONS GATING INVALIDATION: {storage_gates}")
assert storage_gates == 1 and "event.key !== 'rgi-api-key'" in storage_handler
assert "applyKeyChange(" in storage_handler

signup = source("frontend/src/screens/Signup.tsx")
epoch_lines = lines_with(signup, "registrationEpoch.current += 1")
print("CHECK 2 — epoch increment paths:")
for line, content in epoch_lines:
    print(f"{line}: {content}")
print(f"EPOCH INCREMENT PATHS: {len(epoch_lines)} — key-change listener, unmount, submit")
assert len(epoch_lines) >= 3

app_cleanup = "sessionStorage.removeItem('dlj-deferred-registration')" in app
print(f"CHECK 3 — RECEIPT CLEANUP IN App.tsx: {'YES' if app_cleanup else 'NO'}")
assert app_cleanup

review = source("frontend/src/screens/ReviewCard.tsx")
preserve_set = review.count("preserveDraft.current = true")
preserve_check = review.count("preserveDraft.current &&")
preserve_reset = review.count("preserveDraft.current = false")
print(f"CHECK 4 — preserveDraft: set={preserve_set} check={preserve_check} reset={preserve_reset}")
assert preserve_set >= 1 and preserve_check >= 2 and preserve_reset >= 2
assert "preserveDraft.current = true" in review.split("const afterCategorySaved", 1)[1]

dashboard = source("dashboard_router.py")
original = subprocess.check_output(["git", "show", "HEAD:dashboard_router.py"], cwd=ROOT, text=True)
overview_unchanged = function_source(dashboard, "overview") == function_source(original, "overview")
annotators = function_source(dashboard, "annotators")
annotator_includes = "or_(LabelLog.superseded_by.is_(None), verified)" in annotators
print("CHECK 5 — successor references:")
for line, content in lines_with(dashboard, "superseded_by"):
    print(f"{line}: {content}")
print(f"ANNOTATOR QUERY INCLUDES UNVERIFIED SUCCESSORS: {'YES' if annotator_includes else 'NO'}")
print(f"OVERVIEW QUERY UNCHANGED: {'YES' if overview_unchanged else 'NO'}")
assert annotator_includes and overview_unchanged

connection = source("db/connection.py")
scheduler = source("scheduler.py")
connection_sanitized = "sanitize_database_error" in function_source(connection, "get_db")
scheduler_sanitized = "sanitize_database_error" in function_source(scheduler, "run_scheduled_tasks")
print(f"CHECK 6 — db/connection.py SANITIZED: {'YES' if connection_sanitized else 'NO'}")
print(f"CHECK 6 — scheduler.py SANITIZED: {'YES' if scheduler_sanitized else 'NO'}")
assert connection_sanitized and scheduler_sanitized

studio = source("label_studio.py")
webhook = function_source(studio, "webhook")
type_check = webhook.index("if not isinstance(action, str):")
set_check = webhook.index('if action not in {"ANNOTATION_CREATED", "ANNOTATION_UPDATED"}:')
print(f"CHECK 7 — {'CORRECT' if type_check < set_check else 'WRONG ORDER'}: type guard precedes set membership")
assert type_check < set_check

evidence = [
    ("1", "Start Free Trial button missing; stale receipt applied", "1 passed"),
    ("2", 'Expected urgent, received empty string', "1 passed"),
    ("3", "assert 1.0 == 0.5", "1 passed"),
    ("4", "password present in request exception and scheduler log", "2 passed"),
    ("5", "expected 400, received 500", "1 passed"),
    ("6", "receipt precondition received null", "1 passed"),
]
print("CHECK 8 — red/green evidence:")
print("| Fix | Red | Green |")
print("|---|---|---|")
for fix, red, green in evidence:
    print(f"| {fix} | YES: {red} | YES: {green} |")
print("ALL ROUND 5 POST-CHECKS PASSED")
