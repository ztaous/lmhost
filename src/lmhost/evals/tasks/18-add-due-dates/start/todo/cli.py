"""python3 -m todo add TEXT | list [--all] | done ID"""

import argparse

from . import storage
from .model import Item


def line(item):
    return f"{item.id:>3} [{'x' if item.done else ' '}] {item.text}"


def main(argv=None):
    parser = argparse.ArgumentParser(prog="todo")
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("add")
    add.add_argument("text")
    show = commands.add_parser("list")
    show.add_argument("--all", action="store_true", help="include done items")
    finish = commands.add_parser("done")
    finish.add_argument("id", type=int)
    args = parser.parse_args(argv)

    items = storage.load()
    if args.command == "add":
        item = Item(id=max((i.id for i in items), default=0) + 1, text=args.text)
        items.append(item)
        storage.save(items)
        print(f"added {item.id}")
    elif args.command == "list":
        for item in items:
            if args.all or not item.done:
                print(line(item))
    else:
        matches = [i for i in items if i.id == args.id]
        if not matches:
            parser.exit(1, f"todo: no item {args.id}\n")
        matches[0].done = True
        storage.save(items)
        print(f"done {args.id}")
    return 0
