from geometry import rectangle_area


def describe(rooms):
    return [f"{name}: {rectangle_area(w, h)} m2" for name, w, h in rooms]
