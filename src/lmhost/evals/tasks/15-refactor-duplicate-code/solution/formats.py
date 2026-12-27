"""Render rows of data as text tables."""


def layout(headers, rows, escape=str):
    """The cell texts, column widths and which columns are numeric."""
    cells = [
        ["" if v is None else f"{v:.2f}" if isinstance(v, float) else escape(str(v)) for v in row] for row in rows
    ]
    widths = [max([len(h)] + [len(line[i]) for line in cells]) for i, h in enumerate(headers)]
    numeric = [
        all(isinstance(row[i], (int, float)) for row in rows if row[i] is not None) for i in range(len(headers))
    ]
    aligned = [
        [c.rjust(w) if numeric[i] else c.ljust(w) for i, (c, w) in enumerate(zip(line, widths))] for line in cells
    ]
    return aligned, widths, numeric


def render_text(headers, rows):
    """Columns padded with spaces, numbers right-aligned."""
    lines, widths, _ = layout(headers, rows)
    out = ["  ".join(h.ljust(w) for h, w in zip(headers, widths)).rstrip()]
    return "\n".join(out + ["  ".join(parts).rstrip() for parts in lines])


def render_markdown(headers, rows):
    """A Markdown table; numeric columns are right-aligned."""
    lines, widths, numeric = layout(headers, rows, escape=lambda s: s.replace("|", "\\|"))
    out = ["| " + " | ".join(h.ljust(w) for h, w in zip(headers, widths)) + " |"]
    out.append("|" + "|".join(("-" * (w + 1) + ":") if n else "-" * (w + 2) for w, n in zip(widths, numeric)) + "|")
    return "\n".join(out + ["| " + " | ".join(parts) + " |" for parts in lines])


def render_grid(headers, rows):
    """A table with box borders."""
    lines, widths, _ = layout(headers, rows)
    rule = "+" + "+".join("-" * (w + 2) for w in widths) + "+"
    out = [rule, "| " + " | ".join(h.ljust(w) for h, w in zip(headers, widths)) + " |", rule]
    return "\n".join(out + ["| " + " | ".join(parts) + " |" for parts in lines] + [rule])
