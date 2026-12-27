"""Render rows of data as text tables."""


def render_text(headers, rows):
    """Columns padded with spaces, numbers right-aligned."""
    cells = []
    for row in rows:
        line = []
        for value in row:
            if value is None:
                line.append("")
            elif isinstance(value, float):
                line.append(f"{value:.2f}")
            else:
                line.append(str(value))
        cells.append(line)
    widths = [len(h) for h in headers]
    for line in cells:
        for i, cell in enumerate(line):
            widths[i] = max(widths[i], len(cell))
    numeric = [all(isinstance(row[i], (int, float)) for row in rows if row[i] is not None) for i in range(len(headers))]
    out = ["  ".join(h.ljust(w) for h, w in zip(headers, widths)).rstrip()]
    for line in cells:
        parts = [c.rjust(w) if numeric[i] else c.ljust(w) for i, (c, w) in enumerate(zip(line, widths))]
        out.append("  ".join(parts).rstrip())
    return "\n".join(out)


def render_markdown(headers, rows):
    """A Markdown table; numeric columns are right-aligned."""
    cells = []
    for row in rows:
        line = []
        for value in row:
            if value is None:
                line.append("")
            elif isinstance(value, float):
                line.append(f"{value:.2f}")
            else:
                line.append(str(value).replace("|", "\\|"))
        cells.append(line)
    widths = [len(h) for h in headers]
    for line in cells:
        for i, cell in enumerate(line):
            widths[i] = max(widths[i], len(cell))
    numeric = [all(isinstance(row[i], (int, float)) for row in rows if row[i] is not None) for i in range(len(headers))]
    out = ["| " + " | ".join(h.ljust(w) for h, w in zip(headers, widths)) + " |"]
    out.append("|" + "|".join(("-" * (w + 1) + ":") if numeric[i] else "-" * (w + 2) for i, w in enumerate(widths)) + "|")
    for line in cells:
        parts = [c.rjust(w) if numeric[i] else c.ljust(w) for i, (c, w) in enumerate(zip(line, widths))]
        out.append("| " + " | ".join(parts) + " |")
    return "\n".join(out)


def render_grid(headers, rows):
    """A table with box borders."""
    cells = []
    for row in rows:
        line = []
        for value in row:
            if value is None:
                line.append("")
            elif isinstance(value, float):
                line.append(f"{value:.2f}")
            else:
                line.append(str(value))
        cells.append(line)
    widths = [len(h) for h in headers]
    for line in cells:
        for i, cell in enumerate(line):
            widths[i] = max(widths[i], len(cell))
    numeric = [all(isinstance(row[i], (int, float)) for row in rows if row[i] is not None) for i in range(len(headers))]
    rule = "+" + "+".join("-" * (w + 2) for w in widths) + "+"
    out = [rule, "| " + " | ".join(h.ljust(w) for h, w in zip(headers, widths)) + " |", rule]
    for line in cells:
        parts = [c.rjust(w) if numeric[i] else c.ljust(w) for i, (c, w) in enumerate(zip(line, widths))]
        out.append("| " + " | ".join(parts) + " |")
    out.append(rule)
    return "\n".join(out)
