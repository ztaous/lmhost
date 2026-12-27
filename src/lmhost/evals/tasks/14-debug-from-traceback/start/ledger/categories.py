"""Category names and their display order."""

ORDER = ["housing", "groceries", "transport", "health", "leisure", "other"]


def sort_key(category):
    return (ORDER.index(category) if category in ORDER else len(ORDER), category)
