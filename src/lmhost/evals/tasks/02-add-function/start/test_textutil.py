import unittest

from textutil import slugify


class SlugifyTest(unittest.TestCase):
    def test_spaces_and_case(self):
        self.assertEqual(slugify("Hello World"), "hello-world")

    def test_punctuation(self):
        self.assertEqual(slugify("Ready, set... go!"), "ready-set-go")

    def test_outer_spaces(self):
        self.assertEqual(slugify("  many   spaces  "), "many-spaces")


if __name__ == "__main__":
    unittest.main()
