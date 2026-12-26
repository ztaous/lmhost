from geometry import calc_area
from report import describe

rooms = [("kitchen", 3, 4), ("hall", 2, 5)]
print("\n".join(describe(rooms)))
print("total:", sum(calc_area(w, h) for _, w, h in rooms))
