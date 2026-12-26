from geometry import rectangle_area
from report import describe

rooms = [("kitchen", 3, 4), ("hall", 2, 5)]
print("\n".join(describe(rooms)))
print("total:", sum(rectangle_area(w, h) for _, w, h in rooms))
