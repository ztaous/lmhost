from geometry import calc_area


def describe(rooms):
    return [f"{name}: {calc_area(w, h)} m2" for name, w, h in rooms]
