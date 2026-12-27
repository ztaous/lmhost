import ast

from checklib import fail, hidden_tests, repo

hidden_tests()
tree = ast.parse((repo / "formats.py").read_text())
functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
renders = [functions.get(name) for name in ("render_text", "render_markdown", "render_grid")]
if None in renders:
    fail("a render function is missing")


def called(node):
    return {c.func.id for c in ast.walk(node) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)}


shared = set.intersection(*(called(f) for f in renders)) & set(functions)
if not shared:
    fail("no helper function is used by all three render functions")
for f in renders:
    if "isinstance" in ast.unparse(f):
        fail(f"{f.name} still converts the cell values itself")
