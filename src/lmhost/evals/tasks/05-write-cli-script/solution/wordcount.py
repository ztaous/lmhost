import argparse

ap = argparse.ArgumentParser()
ap.add_argument("--words", action="store_true")
ap.add_argument("file")
a = ap.parse_args()
text = open(a.file, encoding="utf-8").read()
words = len(text.split())
print(words if a.words else f"{text.count(chr(10))} {words} {len(text)}")
