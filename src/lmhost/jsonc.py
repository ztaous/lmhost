"""Change one key of a JSON file with comments (JSONC) and keep the rest of its text as it is."""

import copy
import json
import re

STRING = re.compile(r'"(?:[^"\\\n]|\\.)*"')
COMMENT = r"//[^\n]*|/\*(?:[^*]|\*(?!/))*\*/"
SPACE = re.compile(rf"(?:\s+|{COMMENT})*", re.S)
LITERAL = re.compile(r"-?\d[\d.eE+-]*|true|false|null")
BLANKS = re.compile(r"[ \t]*")
LINE_TAIL = re.compile(r"[ \t]*(?://[^\n]*)?")
STRIP = re.compile(rf"({STRING.pattern})|({COMMENT})|,(?=(?:\s|{COMMENT})*[}}\]])", re.S)


class JSONCError(Exception):
    pass


class Member:
    def __init__(self, key, key_start, value_start, value_end, obj):
        self.key, self.key_start, self.value_start, self.value_end = key, key_start, value_start, value_end
        self.obj = obj


class Object:
    def __init__(self, start):
        self.start, self.end, self.members = start, None, []


class Parser:
    def __init__(self, text):
        self.text, self.pos = text, 0

    def skip(self):
        self.pos = SPACE.match(self.text, self.pos).end()

    def error(self, what):
        raise JSONCError(f"line {self.text.count('\n', 0, self.pos) + 1}: {what}")

    def value(self):
        """The start, end and Object (for an object) of the value at the current position."""
        self.skip()
        start, char = self.pos, self.text[self.pos : self.pos + 1]
        if char == "{":
            return start, *self.object()
        if char == "[":
            return start, self.array(), None
        match = (STRING if char == '"' else LITERAL).match(self.text, start)
        if not match:
            self.error("unexpected text")
        self.pos = match.end()
        return start, self.pos, None

    def object(self):
        obj = Object(self.pos)
        self.pos += 1
        while True:
            self.skip()
            if self.text.startswith("}", self.pos):
                self.pos += 1
                obj.end = self.pos
                return self.pos, obj
            match = STRING.match(self.text, self.pos)
            if not match:
                self.error("expected a key in quotes")
            key_start, self.pos = self.pos, match.end()
            self.skip()
            if not self.text.startswith(":", self.pos):
                self.error("expected :")
            self.pos += 1
            value_start, value_end, inner = self.value()
            obj.members.append(Member(json.loads(match.group()), key_start, value_start, value_end, inner))
            self.end_of_item("}")

    def array(self):
        self.pos += 1
        while True:
            self.skip()
            if self.text.startswith("]", self.pos):
                self.pos += 1
                return self.pos
            self.value()
            self.end_of_item("]")

    def end_of_item(self, close):
        self.skip()
        if self.text.startswith(",", self.pos):
            self.pos += 1
        elif not self.text.startswith(close, self.pos):
            self.error(f"expected , or {close}")


def loads(text):
    """The data of a JSONC text: comments and trailing commas are allowed."""

    def plain(match):
        string, comment = match.group(1, 2)
        return string or ("\n" * comment.count("\n") or " " if comment else "")

    try:
        return json.loads(STRIP.sub(plain, text))
    except ValueError as e:
        raise JSONCError(f"line {e.lineno}: {e.msg}") from None


def root(text):
    parser = Parser(text)
    _, _, obj = parser.value()
    parser.skip()
    if parser.pos != len(text):
        parser.error("unexpected text after the end")
    if obj is None:
        raise JSONCError("the file is not a JSON object")
    return obj


def find(obj, key):
    found = [m for m in obj.members if m.key == key]
    if len(found) > 1:
        raise JSONCError(f"the key {key!r} appears twice")
    return found[0] if found else None


def locate(text, path):
    """The object that holds the last key of `path` and its member, or None for each that is missing."""
    obj = root(text)
    for key in path[:-1]:
        member = find(obj, key)
        if member is None or member.obj is None:
            return None, None
        obj = member.obj
    return obj, find(obj, path[-1])


def line_start(text, pos):
    return text.rfind("\n", 0, pos) + 1


def indent_at(text, pos):
    return BLANKS.match(text, line_start(text, pos), pos).group()


def indent_unit(text, top):
    if top.members and "\n" in text[top.start : top.members[0].key_start]:
        return indent_at(text, top.members[0].key_start) or "  "
    return "  "


def render(value, indent, unit):
    return json.dumps(value, indent=unit, ensure_ascii=False).replace("\n", "\n" + indent)


def insert(text, obj, key, value, unit):
    if not obj.members:
        outer = indent_at(text, obj.start)
        member = f"{json.dumps(key)}: {render(value, outer + unit, unit)}"
        inside = obj.start + 1
        if text[inside : obj.end - 1].strip():
            return text[:inside] + f"\n{outer + unit}{member}" + text[inside:]
        return text[:inside] + f"\n{outer + unit}{member}\n{outer}" + text[obj.end - 1 :]
    indent = indent_at(text, obj.members[0].key_start)
    member = f"{json.dumps(key)}: {render(value, indent, unit)}"
    end = obj.members[-1].value_end
    after = SPACE.match(text, end).end()
    if text.startswith(",", after):
        tail = LINE_TAIL.match(text, after + 1).end()
        return text[:tail] + f"\n{indent}{member}," + text[tail:]
    tail = LINE_TAIL.match(text, end).end()
    return text[:end] + "," + text[end:tail] + f"\n{indent}{member}" + text[tail:]


def cut(text, obj, member):
    """The text without `member` and its comma; a member on its own line goes with its line."""
    index = obj.members.index(member)
    after = SPACE.match(text, member.value_end).end()
    has_comma = text.startswith(",", after)
    end = after + 1 if has_comma else member.value_end
    start = line_start(text, member.key_start)
    tail = LINE_TAIL.match(text, end).end()
    own_line = not text[start : member.key_start].strip() and text[tail : tail + 1] in ("\n", "")
    cuts = []
    if not has_comma and index:
        previous = SPACE.match(text, obj.members[index - 1].value_end).end()
        cuts.append((previous, previous + 1))
    if own_line:
        cuts.append((start, tail + 1))
    elif has_comma:
        cuts.append((member.key_start, BLANKS.match(text, end).end()))
    else:
        before = text[: member.key_start]
        cut_start = len(before.rstrip())
        if "//" in text[line_start(text, cut_start) : cut_start]:
            cut_start = len(before.rstrip(" \t"))
        cuts.append((cut_start, end))
    for cut_start, cut_end in reversed(cuts):
        text = text[:cut_start] + text[cut_end:]
    return text


def with_newlines(text, edit):
    """Run `edit` on the text with \\n line ends, and give back \\r\\n line ends if the text had them."""
    crlf = "\r\n" in text
    plain = text.replace("\r\n", "\n")
    if "\r" in plain or (crlf and "\n" in text.replace("\r\n", "")):
        raise JSONCError("the file mixes line endings")
    new = edit(plain)
    return new.replace("\n", "\r\n") if crlf else new


def set_key(text, path, value):
    """The text with the value at `path` (a tuple of keys) set; parent objects are added when missing."""

    def edit(text):
        top = root(text)
        unit, obj = indent_unit(text, top), top
        for i, key in enumerate(path):
            member = find(obj, key)
            if member is None:
                nested = value
                for inner in reversed(path[i + 1 :]):
                    nested = {inner: nested}
                return insert(text, obj, key, nested, unit)
            if i == len(path) - 1:
                rendered = render(value, indent_at(text, member.key_start), unit)
                return text[: member.value_start] + rendered + text[member.value_end :]
            if member.obj is None:
                raise JSONCError(f"{'.'.join(path[: i + 1])} is not an object")
            obj = member.obj

    new = with_newlines(text, edit)
    check(text, new, path)
    if get(loads(new), path) != value:
        raise JSONCError("the edit did not set the value")
    return new


def remove_key(text, path):
    """The text without the key at `path` and the parent objects this leaves empty; unchanged without it."""

    def edit(text):
        for depth in range(len(path), 0, -1):
            obj, member = locate(text, path[:depth])
            if member is None:
                return text
            text = cut(text, obj, member)
            obj, _ = locate(text, path[:depth])
            if obj.members or text[obj.start + 1 : obj.end - 1].strip():
                return text
            text = text[: obj.start + 1] + text[obj.end - 1 :]
        return text

    new = with_newlines(text, edit)
    check(text, new, path)
    if get(loads(new), path) is not None:
        raise JSONCError("the edit did not remove the key")
    return new


def without(data, path):
    data = copy.deepcopy(data)
    objects = [data]
    for key in path[:-1]:
        inner = objects[-1].get(key)
        if not isinstance(inner, dict):
            return data
        objects.append(inner)
    objects[-1].pop(path[-1], None)
    for parent, key, obj in reversed(list(zip(objects, path, objects[1:]))):
        if not obj:
            parent.pop(key)
    return data


def get(data, path):
    for key in path:
        if not isinstance(data, dict) or key not in data:
            return None
        data = data[key]
    return data


def check(old, new, path):
    """Raise unless `new` differs from `old` only at `path`."""
    if without(loads(old), path) != without(loads(new), path):
        raise JSONCError("the edit would change other settings")
