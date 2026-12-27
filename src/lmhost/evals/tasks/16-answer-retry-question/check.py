from checklib import fail, repo, start

answer = repo / "ANSWER.txt"
if not answer.exists():
    fail("no ANSWER.txt")
if answer.read_text().strip().strip("`*.") != "7":
    fail(f"ANSWER.txt: {answer.read_text()!r}")

for path in start.rglob("*"):
    if path.is_file() and (repo / path.relative_to(start)).read_bytes() != path.read_bytes():
        fail(f"{path.relative_to(start)} was changed")
