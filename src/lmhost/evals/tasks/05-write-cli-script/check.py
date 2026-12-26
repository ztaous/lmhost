from checklib import fail, repo, run

sample = repo / ".check-sample.txt"
sample.write_text("one two three\nfour five\n\nsix\n")
try:
    full = run("wordcount.py", str(sample))
    words = run("wordcount.py", "--words", str(sample))
finally:
    sample.unlink()
if full.stdout.split() != ["4", "6", str(len("one two three\nfour five\n\nsix\n"))]:
    fail(f"full output: {full.stdout!r} {full.stderr.strip()[-200:]}")
if words.stdout.strip() != "6":
    fail(f"--words output: {words.stdout!r} {words.stderr.strip()[-200:]}")
