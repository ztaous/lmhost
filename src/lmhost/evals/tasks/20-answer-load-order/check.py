from checklib import fail, repo, start

answer = repo / "ANSWER.txt"
if not answer.exists():
    fail("no ANSWER.txt")
names = [line.strip().strip("`-*0123456789. ") for line in answer.read_text().splitlines() if line.strip()]
if names != ["markdown", "images", "index", "search", "syntax", "feeds"]:
    fail(f"ANSWER.txt: {names}")

for path in start.rglob("*"):
    if path.is_file() and (repo / path.relative_to(start)).read_bytes() != path.read_bytes():
        fail(f"{path.relative_to(start)} was changed")
