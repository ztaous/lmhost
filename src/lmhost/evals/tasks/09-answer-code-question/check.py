from checklib import fail, repo

answer = repo / "ANSWER.txt"
if not answer.exists():
    fail("no ANSWER.txt")
text = answer.read_text().strip().strip("`").removesuffix("()")
if text != "save_snapshot":
    fail(f"ANSWER.txt: {answer.read_text()!r}")
