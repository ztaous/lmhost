# Due dates

- `python3 -m todo add TEXT --due YYYY-MM-DD` stores a due date with the item. A date in another format
  is an error: the command exits with status 2 and adds nothing.
- `list` shows the due date after the text as ` (due YYYY-MM-DD)`. Items without one look as before.
- `list --overdue` shows only items that are not done and whose due date is before today. It can be
  combined with `--all`, which then changes nothing, since done items are never overdue.
- todo.json files written before this change still load.
