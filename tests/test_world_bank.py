import unittest
from types import SimpleNamespace
from unittest.mock import patch

import app
import pandas as pd
import requests


class WorldBankIndicatorTests(unittest.TestCase):
    def test_parser_sorts_observations_and_omits_missing_values(self):
        response = SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: [
                {"page": 1},
                [
                    {"date": "2022", "value": 2.4},
                    {"date": "2024", "value": None},
                    {"date": "2023", "value": 3.1},
                ],
            ],
        )
        with patch.object(app.requests, "get", return_value=response) as get:
            data = app._fetch_world_bank_indicator("TST", "TEST.IND", 2010)

        self.assertEqual(
            data.to_dict("records"),
            [
                {"Year": 2022, "Value": 2.4},
                {"Year": 2023, "Value": 3.1},
            ],
        )
        self.assertEqual(get.call_args.kwargs["params"]["format"], "json")

    def test_parser_rejects_unexpected_api_response(self):
        response = SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {"error": "bad response"},
        )
        with (
            patch.object(app.requests, "get", return_value=response),
            self.assertRaisesRegex(ValueError, "unexpected response"),
        ):
            app._fetch_world_bank_indicator("BAD", "TEST.IND", 2010)

    def test_parser_retries_a_transient_timeout_once(self):
        response = SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: [{"page": 1}, [{"date": "2023", "value": 2.5}]],
        )
        with patch.object(
            app.requests,
            "get",
            side_effect=[requests.Timeout("temporary timeout"), response],
        ) as get:
            data = app._fetch_world_bank_indicator("RETRY", "TEST.IND", 2010)

        self.assertEqual(len(data), 1)
        self.assertEqual(get.call_count, 2)

    def test_market_context_keeps_successful_indicators_when_one_times_out(self):
        def fetch_indicator(country_code, indicator_code, start_year):
            if indicator_code == "NY.GDP.MKTP.KD.ZG":
                raise requests.Timeout("slow public API")
            return pd.DataFrame([{"Year": 2023, "Value": 2.5}])

        with patch.object(
            app, "_fetch_world_bank_indicator", side_effect=fetch_indicator
        ):
            results, failures = app._fetch_world_bank_market_context("IND", 2010)

        self.assertIn("GDP growth", failures)
        self.assertEqual(results["GDP growth"]["data"], [])
        self.assertEqual(results["Population"]["data"], [
            {"Year": 2023, "Value": 2.5},
        ])


if __name__ == "__main__":
    unittest.main()
