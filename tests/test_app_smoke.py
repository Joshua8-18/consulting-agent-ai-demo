import unittest
from pathlib import Path

from streamlit.testing.v1 import AppTest


class AppSmokeTests(unittest.TestCase):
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
