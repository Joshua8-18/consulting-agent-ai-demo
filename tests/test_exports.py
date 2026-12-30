import unittest
import os
import tempfile

from pptx import Presentation

from utils.ppt_export import export_to_ppt, sanitize_export_name


class ExportNameTests(unittest.TestCase):
    def test_sanitizes_path_separators_and_limits_length(self):
        self.assertEqual(sanitize_export_name("../monthly report"), "monthly_report")
        self.assertEqual(len(sanitize_export_name("x" * 100)), 80)

    def test_rejects_names_without_letters_or_numbers(self):
        with self.assertRaisesRegex(ValueError, "at least one letter or number"):
            sanitize_export_name("../")


class PowerPointExportTests(unittest.TestCase):
    def test_exports_modern_wide_deck(self):
        analysis = {
            "problem": "Improve customer acquisition",
            "objective": "Increase profitable growth",
            "frameworks": ["Growth Strategy", "Profitability"],
            "profit": {
                "revenue": 100000,
                "variable_cost_total": 40000,
                "gross_profit": 60000,
                "gross_margin_pct": 60,
                "breakeven_volume": 250,
            },
            "tam": {
                "tam_monthly_inr": 500000,
                "tam_yearly_inr": 6000000,
            },
            "issue_tree": {"Buckets": {"Customers": {"Segments": ["SMB", "Enterprise"]}}},
            "market_context": {
                "country": "India",
                "country_code": "IND",
                "source": "World Bank Open Data",
                "indicators": [
                    {
                        "name": "GDP growth",
                        "year": 2023,
                        "value": 7.6,
                        "unit": "% annual",
                        "source_url": "https://api.worldbank.org/v2/country/IND/indicator/NY.GDP.MKTP.KD.ZG?format=json",
                    },
                ],
            },
        }
        old_cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            os.chdir(tmp)
            try:
                path = export_to_ppt(
                    "test_deck",
                    analysis,
                    "### Strategic Options\n- Test pricing\n- Expand acquisition",
                )
                prs = Presentation(path)
                self.assertGreaterEqual(len(prs.slides), 8)
                self.assertAlmostEqual(prs.slide_width / 914400, 13.333, places=2)
                self.assertAlmostEqual(prs.slide_height / 914400, 7.5, places=2)
                slide_text = "\n".join(
                    shape.text
                    for slide in prs.slides
                    for shape in slide.shapes
                    if shape.has_text_frame
                )
                self.assertIn("India Market Context", slide_text)
                self.assertIn("GDP growth", slide_text)
                self.assertIn("7.6%", slide_text)
            finally:
                os.chdir(old_cwd)


if __name__ == "__main__":
    unittest.main()
