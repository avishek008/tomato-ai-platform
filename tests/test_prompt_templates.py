import unittest

from backend.control_plane.prompt_templates import TemplateError, render, variables


class TestTemplates(unittest.TestCase):
    def test_sorted_unique(self):
        self.assertEqual(variables("{{z}}", "{{ name }} {{z}}"), ("name", "z"))

    def test_roles(self):
        self.assertEqual(render("Use {{lang}}", "Hi {{name}}", {"lang": "Hindi", "name": "A"}),
                         [{"role": "system", "content": "Use Hindi"},
                          {"role": "user", "content": "Hi A"}])

    def test_literal(self):
        value = r"{{secret}} \1 ₹"
        self.assertEqual(render("", "{{x}}", {"x": value}), [{"role": "user", "content": value}])

    def test_json(self):
        self.assertEqual(render("", '{"ok":true}', {})[0]["content"], '{"ok":true}')

    def test_syntax(self):
        for text in ("{{x.y}}", "{{x[1]}}", "{{}}", "{{x", "x}}", "{% for %}", "{{x()}}"):
            with self.assertRaises(TemplateError):
                variables("", text)

    def test_exact_keys(self):
        for data in ({}, {"x": "ok", "y": "extra"}, {"x": 1}, {"x": " "}, {"x": "a\x00"}):
            with self.assertRaises(TemplateError):
                render("", "{{x}}", data)

    def test_limits(self):
        for text in (" ", "a"*16385, "".join("{{v%d}}" % i for i in range(33))):
            with self.assertRaises(TemplateError):
                variables("", text)
        with self.assertRaises(TemplateError):
            render("", "{{x}}"*5, {"x": "a"*8192})

    def test_no_value_in_error(self):
        with self.assertRaises(TemplateError) as error:
            render("", "{{x}}", {"private": "sensitive"})
        self.assertNotIn("sensitive", str(error.exception))
