import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import app
import streamlit as st
from streamlit.testing.v1 import AppTest


class AppSmokeTests(unittest.TestCase):
    def test_nvidia_provider_uses_openai_compatible_endpoint(self):
        with (
            patch("openai.OpenAI") as openai_client,
            patch.object(st, "session_state", {}),
        ):
            openai_client.return_value.chat.completions.create.return_value = (
                SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            message=SimpleNamespace(content="NVIDIA recommendation")
                        )
                    ]
                )
            )

            result = app._gen_recommendations_nvidia(
                {}, "test-api-key", "nvidia/nemotron-3.5-bolt-e4b"
            )

        self.assertEqual(result, "NVIDIA recommendation")
        openai_client.assert_called_once_with(
            api_key="test-api-key",
            base_url="https://integrate.api.nvidia.com/v1",
            timeout=60.0,
        )
        self.assertEqual(
            openai_client.return_value.chat.completions.create.call_args.kwargs[
                "model"
            ],
            "nvidia/nemotron-3.5-bolt-e4b",
        )

    def test_nvidia_retired_model_error_is_actionable(self):
        class RetiredModelError(Exception):
            status_code = 410

        with (
            patch("openai.OpenAI") as openai_client,
            patch.object(st, "session_state", {}),
            patch.object(st, "warning") as warning,
        ):
            openai_client.return_value.chat.completions.create.side_effect = (
                RetiredModelError("model retired")
            )

            result = app._gen_recommendations_nvidia(
                {}, "test-api-key", "retired/model"
            )

        self.assertTrue(result)
        self.assertIn("has been retired", warning.call_args.args[0])

    def test_gemini_uses_flash_lite_model_with_bounded_generation(self):
        with (
            patch("google.generativeai.configure") as configure,
            patch("google.generativeai.GenerativeModel") as model_factory,
            patch.object(st, "session_state", {}),
        ):
            model_factory.return_value.generate_content.return_value = (
                SimpleNamespace(text="Gemini recommendation")
            )

            result = app._gen_recommendations_gemini({}, "test-api-key")

        self.assertEqual(result, "Gemini recommendation")
        configure.assert_called_once_with(api_key="test-api-key")
        model_factory.assert_called_once_with("gemini-3.5-flash-lite")
        model_factory.return_value.generate_content.assert_called_once()
        self.assertEqual(
            model_factory.return_value.generate_content.call_args.kwargs[
                "request_options"
            ],
            {"timeout": 60},
        )
        self.assertEqual(
            model_factory.return_value.generate_content.call_args.kwargs[
                "generation_config"
            ],
            {"max_output_tokens": 1500, "temperature": 0.7},
        )

    def test_gemini_timeout_shows_actionable_message_and_falls_back(self):
        class DeadlineExceeded(Exception):
            pass

        with (
            patch("google.generativeai.configure"),
            patch("google.generativeai.GenerativeModel") as model_factory,
            patch.object(st, "session_state", {}),
            patch.object(st, "warning") as warning,
        ):
            model_factory.return_value.generate_content.side_effect = (
                DeadlineExceeded("request timed out")
            )

            result = app._gen_recommendations_gemini({}, "test-api-key")

        self.assertTrue(result)
        self.assertIn("Google timed out", warning.call_args.args[0])

    def test_navigation_prioritizes_core_workflow(self):
        app_path = Path(__file__).resolve().parents[1] / "app.py"
        app = AppTest.from_file(str(app_path)).run(timeout=90)
        labels = [widget.label for widget in app.tabs]

        self.assertIn("📋 Case", labels)
        self.assertIn("🧮 Financials", labels)
        self.assertIn("🏢 Competitors", labels)
        self.assertIn("📊 Recommendations", labels)
        self.assertIn("➕ More tools", labels)
        self.assertFalse(app.exception)

    def test_optional_provider_form_loads_without_local_secrets(self):
        app_path = Path(__file__).resolve().parents[1] / "app.py"
        app = AppTest.from_file(str(app_path)).run(timeout=90)

        provider_selector = next(
            widget for widget in app.selectbox
            if widget.label == "LLM Provider"
        )
        provider_selector.set_value("openai").run(timeout=90)
        provider_selector = next(
            widget for widget in app.selectbox
            if widget.label == "LLM Provider"
        )
        provider_selector.set_value("gemini").run(timeout=90)
        provider_selector = next(
            widget for widget in app.selectbox
            if widget.label == "LLM Provider"
        )
        provider_selector.set_value("nvidia").run(timeout=90)

        self.assertTrue(
            any(widget.label == "NVIDIA API Key" for widget in app.text_input)
        )
        self.assertTrue(
            any(widget.label == "NVIDIA Model" for widget in app.text_input)
        )
        model_input = next(
            widget for widget in app.text_input if widget.label == "NVIDIA Model"
        )
        self.assertEqual(model_input.value, "nvidia/nemotron-3.5-bolt-e4b")

        self.assertFalse(app.exception)

    def test_demo_scenario_runs_and_preserves_recommendation_context(self):
        app_path = Path(__file__).resolve().parents[1] / "app.py"
        app = AppTest.from_file(str(app_path)).run(timeout=90)
        self.assertFalse(app.exception)

        scenario_selector = next(
            widget for widget in app.selectbox
            if "Choose Demo Scenario" in widget.label
        )
        scenario_selector.set_value("Food Delivery Expansion").run(timeout=90)
        next(
            button for button in app.button
            if button.label.endswith("Load Demo Scenario")
        ).click().run(timeout=90)
        next(
            button for button in app.button
            if button.label.endswith("Run All Analyses")
        ).click().run(timeout=90)

        structured = app.session_state["structured_problem"]
        self.assertEqual(structured["problem"], structured["Problem"])
        self.assertTrue(structured["objective"])
        self.assertTrue(structured["frameworks"])
        self.assertIn("Buckets", structured["issue_tree"])
        self.assertTrue(app.session_state["profit_analysis"]["fixed_cost"])
        self.assertGreater(app.session_state["tam_analysis"]["tam_yearly_inr"], 0)
        self.assertFalse(app.exception)

    def test_active_scenario_can_be_cleared_after_selecting_none(self):
        app_path = Path(__file__).resolve().parents[1] / "app.py"
        app = AppTest.from_file(str(app_path)).run(timeout=90)
        next(widget for widget in app.selectbox if "Choose Demo Scenario" in widget.label).set_value(
            "Food Delivery Expansion"
        ).run(timeout=90)
        next(button for button in app.button if button.label.endswith("Load Demo Scenario")).click().run(timeout=90)

        next(widget for widget in app.selectbox if "Choose Demo Scenario" in widget.label).set_value("None").run(timeout=90)
        next(button for button in app.button if button.label.endswith("Clear All Data")).click().run(timeout=90)

        self.assertNotIn("current_scenario", app.session_state)
        self.assertNotIn("profit_analysis", app.session_state)
        self.assertFalse(app.exception)

    def test_zero_tam_and_zero_investment_do_not_crash_dashboard(self):
        app_path = Path(__file__).resolve().parents[1] / "app.py"
        app = AppTest.from_file(str(app_path))
        app.session_state["profit_analysis"] = {
            "revenue": 0,
            "variable_cost_total": 0,
            "fixed_cost": 0,
            "price": 0,
            "volume": 0,
            "variable_cost_per_unit": 0,
            "gross_profit": 0,
            "profit_after_fixed_costs": 0,
            "gross_margin_pct": 0,
            "breakeven_volume": 0,
        }
        app.session_state["tam_analysis"] = {
            "tam_monthly_inr": 0,
            "tam_yearly_inr": 0,
        }
        app.run(timeout=90)

        investment = next(
            widget for widget in app.number_input
            if widget.label == "Investment Amount (₹)"
        )
        investment.set_value(0).run(timeout=90)

        self.assertFalse(app.exception)

    def test_legacy_profit_analysis_session_is_migrated(self):
        app_path = Path(__file__).resolve().parents[1] / "app.py"
        app = AppTest.from_file(str(app_path))
        app.session_state["profit_analysis"] = {
            "revenue": 12_500_000,
            "variable_cost_total": 9_000_000,
            "fixed_cost": 4_000_000,
            "price": 250,
            "volume": 50_000,
            "variable_cost_per_unit": 180,
            "gross_profit": -500_000,
            "gross_margin_pct": 28,
            "breakeven_volume": 57_142.857,
        }
        app.session_state["tam_analysis"] = {
            "tam_monthly_inr": 0,
            "tam_yearly_inr": 0,
        }

        app.run(timeout=90)

        self.assertEqual(app.session_state["profit_analysis"]["gross_profit"], 3_500_000)
        self.assertEqual(
            app.session_state["profit_analysis"]["profit_after_fixed_costs"],
            -500_000,
        )
        self.assertFalse(app.exception)


if __name__ == "__main__":
    unittest.main()
