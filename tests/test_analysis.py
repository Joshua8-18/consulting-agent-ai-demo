import math
import unittest

from utils.analysis import quick_profitability_calc, quick_tam_calc


class AnalysisCalculationTests(unittest.TestCase):
    def test_profitability_includes_cost_assumptions_and_fixed_cost(self):
        result = quick_profitability_calc(100, 20, 40, 500)

        self.assertEqual(result["revenue"], 2000)
        self.assertEqual(result["variable_cost_total"], 800)
        self.assertEqual(result["gross_profit"], 1200)
        self.assertEqual(result["profit_after_fixed_costs"], 700)
        self.assertEqual(result["fixed_cost"], 500)
        self.assertEqual(result["breakeven_volume"], 500 / 60)

    def test_profitability_reports_unreachable_breakeven(self):
        result = quick_profitability_calc(40, 10, 40, 500)

        self.assertTrue(math.isinf(result["breakeven_volume"]))
        self.assertEqual(result["profit_after_fixed_costs"], -500)

    def test_zero_market_inputs_produce_zero_sized_tam(self):
        result = quick_tam_calc(0, 0, 0, 0)

        self.assertEqual(result["tam_monthly_inr"], 0)
        self.assertEqual(result["tam_yearly_inr"], 0)


if __name__ == "__main__":
    unittest.main()
