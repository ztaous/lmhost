import ast

from checklib import fail, repo, require_unchanged, run

require_unchanged("test_prices.py")
if run("-m", "unittest", "-q", "test_prices").returncode:
    fail("tests fail")
tree = ast.parse((repo / "prices.py").read_text())
defs = {f.name: f for f in tree.body if isinstance(f, ast.FunctionDef)}
aliases = {t.id: n.value for n in tree.body if isinstance(n, ast.Assign) for t in n.targets
           if isinstance(t, ast.Name)}
if "apply_tax" not in defs:
    fail("no function apply_tax")
for name in ("item_price", "shipping_price", "total_price"):
    if isinstance(aliases.get(name), ast.Name) and aliases[name].id == "apply_tax":
        continue
    if name not in defs:
        fail(f"{name} is not a function")
    nodes = list(ast.walk(defs[name]))
    calls = {getattr(n.func, "id", "") for n in nodes if isinstance(n, ast.Call)}
    if "apply_tax" not in calls:
        fail(f"{name} does not call apply_tax")
    if "round" in calls or any(isinstance(n, ast.Name) and n.id == "TAX" for n in nodes):
        fail(f"{name} still applies the tax or rounding itself")
