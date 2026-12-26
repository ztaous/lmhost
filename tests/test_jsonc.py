import unittest

from lmhost import jsonc

PATH = ("providers", "lmhost")
VALUE = {"name": "lmhost", "models": {"m": {"limit": {"context": 8192}}}}

COMMENTED = """{
  // my settings
  "$schema": "https://opencode.ai/config.json",
  "theme": "a // not a comment, {not a brace} \\"quoted\\"",
  /* block
     comment */
  "providers": {
    "other": { "name": "Other", "settings": { "baseURL": "http://x/v1" } }, // keep
  },
  "keybinds": ["a", "b",],
}
"""


class SetTest(unittest.TestCase):
    def test_adds_the_key_next_to_other_providers_and_keeps_the_rest(self):
        text = jsonc.set_key(COMMENTED, PATH, VALUE)
        self.assertEqual(jsonc.loads(text)["providers"]["lmhost"], VALUE)
        self.assertEqual(jsonc.loads(text)["providers"]["other"]["name"], "Other")
        for kept in ("// my settings", "/* block\n     comment */", "// keep", '["a", "b",]'):
            self.assertIn(kept, text)
        self.assertIn('\n    "lmhost": {\n      "name": "lmhost",', text)

    def test_replaces_an_existing_value(self):
        once = jsonc.set_key(COMMENTED, PATH, VALUE)
        twice = jsonc.set_key(once, PATH, {"name": "new"})
        self.assertEqual(jsonc.loads(twice)["providers"]["lmhost"], {"name": "new"})
        self.assertEqual(jsonc.set_key(once, PATH, VALUE), once)

    def test_adds_providers_when_missing(self):
        for text in ('{\n  "theme": "a"\n}\n', "{}", "{\n  // only a comment\n}\n", '{"theme": "a"}'):
            with self.subTest(text=text):
                new = jsonc.set_key(text, PATH, VALUE)
                self.assertEqual(jsonc.loads(new)["providers"], {"lmhost": VALUE})
        self.assertIn("// only a comment", jsonc.set_key("{\n  // only a comment\n}\n", PATH, VALUE))

    def test_follows_tab_indentation(self):
        new = jsonc.set_key('{\n\t"theme": "a"\n}\n', PATH, VALUE)
        self.assertIn('\n\t"providers": {\n\t\t"lmhost": {\n\t\t\t"name"', new)

    def test_refuses_what_it_cannot_edit_safely(self):
        for text in ("", "[]", '{"a": }', '{"providers": 3}', '{"providers": {}, "providers": {}}', "{} x"):
            with self.subTest(text=text), self.assertRaises(jsonc.JSONCError):
                jsonc.set_key(text, PATH, VALUE)


class RemoveTest(unittest.TestCase):
    def test_remove_undoes_set(self):
        for text in (
            COMMENTED,
            '{\n  "providers": {\n    "a": 1\n  }\n}\n',
            '{\n  "providers": {\n    "a": 1,\n  }\n}\n',
            '{\n  "providers": {\n    "a": 1 // note\n  }\n}\n',
            '{"providers": {"a": [1, {"b": "}"}]}}',
            '{\n\t"theme": "a"\n}\n',
            '{\r\n  "theme": "a" // note\r\n}\r\n',
        ):
            with self.subTest(text=text):
                added = jsonc.set_key(text, PATH, VALUE)
                removed = jsonc.remove_key(added, PATH)
                self.assertIsNone(jsonc.get(jsonc.loads(removed), PATH))
                self.assertEqual(
                    jsonc.without(jsonc.loads(removed), PATH), jsonc.without(jsonc.loads(text), PATH)
                )
                if "providers" in text:
                    self.assertEqual(removed, text)

    def test_removes_a_member_in_any_position(self):
        middle = '{"providers": {"a": 1, "lmhost": {"x": 1}, "b": 2}}'
        self.assertEqual(jsonc.remove_key(middle, PATH), '{"providers": {"a": 1, "b": 2}}')
        last = '{"providers": {"a": 1, "lmhost": {"x": 1}}}'
        self.assertEqual(jsonc.remove_key(last, PATH), '{"providers": {"a": 1}}')
        only = '{\n  "providers": {\n    "lmhost": {"x": 1}\n  }\n}\n'
        self.assertEqual(jsonc.remove_key(only, PATH), "{}\n")
        kept = '{\n  "providers": {\n    // mine\n    "lmhost": 1\n  }\n}\n'
        self.assertEqual(jsonc.remove_key(kept, PATH), '{\n  "providers": {\n    // mine\n  }\n}\n')

    def test_keeps_the_comments_around_the_member(self):
        cases = {
            '{\n  "a": 1,\n  "lmhost": {}, // note\n  "b": 2\n}': '{\n  "a": 1,\n  "b": 2\n}',
            '{\n  "x": {}, // c\n  "lmhost": {} // d\n}': '{\n  "x": {} // c\n}',
            '{\n  "x": 1, // keep\n  /* hi */ "lmhost": 2\n}': '{\n  "x": 1 // keep\n  /* hi */\n}',
            '{\n  "a": 1,\n  "lmhost": {}, "other": {}\n}': '{\n  "a": 1,\n  "other": {}\n}',
            '{\n  "x": 1, // keep\n  "lmhost": 2 }': '{\n  "x": 1 // keep\n }',
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(jsonc.remove_key(text, ("lmhost",)), expected)

    def test_keeps_windows_line_ends_and_refuses_mixed_ones(self):
        text = '{\r\n  "a": 1\r\n}\r\n'
        added = jsonc.set_key(text, PATH, VALUE)
        self.assertNotIn("\n", added.replace("\r\n", ""))
        self.assertEqual(jsonc.remove_key(added, PATH), text)
        with self.assertRaises(jsonc.JSONCError):
            jsonc.set_key('{\r\n  "a": 1\n}', PATH, VALUE)

    def test_absent_key_leaves_the_text(self):
        self.assertEqual(jsonc.remove_key(COMMENTED, PATH), COMMENTED)
        self.assertEqual(jsonc.remove_key("{}", PATH), "{}")
        self.assertEqual(jsonc.remove_key('{"providers": {}}', PATH), '{"providers": {}}')


class LoadsTest(unittest.TestCase):
    def test_comments_and_trailing_commas(self):
        data = jsonc.loads(COMMENTED)
        self.assertEqual(data["keybinds"], ["a", "b"])
        self.assertEqual(data["theme"], 'a // not a comment, {not a brace} "quoted"')

    def test_a_block_comment_ends_at_its_first_close(self):
        text = '{"a": 1, /* x */ "b": 2 /* y */}'
        self.assertEqual(jsonc.loads(text), {"a": 1, "b": 2})

    def test_errors_have_a_line(self):
        with self.assertRaises(jsonc.JSONCError) as e:
            jsonc.loads('{\n  /* one\n  two */\n  "a": 1\n  "b": 2\n}')
        self.assertIn("line 5", str(e.exception))


if __name__ == "__main__":
    unittest.main()
