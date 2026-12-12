import unittest

import pandas as pd

from utils.data_validation import normalize_competitor_data


class NormalizeCompetitorDataTests(unittest.TestCase):
    def test_normalizes_aliases_and_formatted_numeric_values(self):
        uploaded = pd.DataFrame({
            "Company Name": ["  Alpha  ", "Beta"],
            "Market Share (%)": ["35%", "42%"],
            "Revenue (₹)": ["1,250", "2,500"],
        })

        result = normalize_competitor_data(uploaded)

        self.assertEqual(result["name"].tolist(), ["Alpha", "Beta"])
        self.assertEqual(result["market_share"].tolist(), [35, 42])
        self.assertEqual(result["revenue"].tolist(), [1250, 2500])

    def test_rejects_files_without_a_name_or_numeric_metric(self):
        with self.assertRaisesRegex(ValueError, "competitor name"):
            normalize_competitor_data(pd.DataFrame({"revenue": [100]}))

        with self.assertRaisesRegex(ValueError, "numeric metric"):
            normalize_competitor_data(pd.DataFrame({"name": ["Alpha"], "region": ["West"]}))

    def test_rejects_empty_names_and_out_of_range_market_share(self):
        with self.assertRaisesRegex(ValueError, "non-empty competitor name"):
            normalize_competitor_data(pd.DataFrame({"name": [" "], "revenue": [100]}))

        with self.assertRaisesRegex(ValueError, "between 0 and 100"):
            normalize_competitor_data(pd.DataFrame({"name": ["Alpha"], "market_share": [101]}))

        with self.assertRaisesRegex(ValueError, "numeric values"):
            normalize_competitor_data(pd.DataFrame({"name": ["Alpha"], "market_share": ["unknown"]}))


if __name__ == "__main__":
    unittest.main()
