import unittest

from formats import render_grid, render_markdown, render_text

HEADERS = ["name", "qty", "price", "note"]
ROWS = [["apple", 3, 0.5, None], ["kiwi|gold", 12, 1.25, "ripe"], ["fig", None, 10.0, "x"]]


class Keep(unittest.TestCase):
    def test_text(self):
        self.assertEqual(
            render_text(HEADERS, ROWS),
            "name       qty  price  note\n"
            "apple        3   0.50\n"
            "kiwi|gold   12   1.25  ripe\n"
            "fig             10.00  x",
        )

    def test_markdown_escapes_pipes(self):
        self.assertEqual(
            render_markdown(HEADERS, ROWS).splitlines(),
            [
                "| name       | qty | price | note |",
                "|------------|----:|------:|------|",
                "| apple      |   3 |  0.50 |      |",
                "| kiwi\\|gold |  12 |  1.25 | ripe |",
                "| fig        |     | 10.00 | x    |",
            ],
        )

    def test_grid(self):
        grid = render_grid(["a", "b"], [["x", 1], ["yy", 22]])
        self.assertEqual(grid, "+----+----+\n| a  | b  |\n+----+----+\n| x  |  1 |\n| yy | 22 |\n+----+----+")

    def test_empty(self):
        self.assertEqual(render_text(["a"], []), "a")
        self.assertEqual(render_grid(["a"], []), "+---+\n| a |\n+---+\n+---+")
