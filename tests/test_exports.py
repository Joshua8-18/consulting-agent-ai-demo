import unittest

from utils.ppt_export import sanitize_export_name


class ExportNameTests(unittest.TestCase):
    def test_sanitizes_path_separators_and_limits_length(self):
        self.assertEqual(sanitize_export_name("../monthly report"), "monthly_report")
        self.assertEqual(len(sanitize_export_name("x" * 100)), 80)

    def test_rejects_names_without_letters_or_numbers(self):
        with self.assertRaisesRegex(ValueError, "at least one letter or number"):
            sanitize_export_name("../")


if __name__ == "__main__":
    unittest.main()
