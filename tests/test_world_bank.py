import unittest
from types import SimpleNamespace
from unittest.mock import patch

import app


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


if __name__ == "__main__":
    unittest.main()
