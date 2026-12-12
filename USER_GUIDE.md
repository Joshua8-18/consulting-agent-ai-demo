# User Guide

## Quick start

1. In the sidebar, select a demo scenario and click **Load Complete Scenario**.
2. Click **Run All Analyses** to populate the problem structure, profitability, and TAM calculations.
3. Review the results in **Case**, **Financials**, and **Competitors**. You can also enter your own assumptions instead of using a scenario.
4. Open **Recommendations** and generate a rule-based report, or choose an optional AI provider in the sidebar.
5. Export the report as PowerPoint, Markdown, or JSON.

The primary navigation follows this workflow. Secondary analysis, scenario planning, dashboard, illustrative benchmarks, SWOT prompts, and help are grouped under **More tools**.

## Main sections

- **Problem Structure:** Enter a problem statement and objective, choose analysis frameworks, and create an issue breakdown.
- **Financial Analysis:** Estimate monthly revenue, gross profit, gross margin, break-even volume, and TAM. Gross profit includes fixed costs; gross margin is calculated before fixed costs.
- **Competitor Analysis:** Upload a CSV with a `name`, `company`, `competitor`, or `brand` column and at least one numeric metric. Use market share values from 0 to 100. Column names and formatted numbers are normalized during upload.
- **Recommendations:** Produce draft recommendations from the available analysis. Optional AI providers require a configured API key and send the supplied analysis to that provider.
- **Advanced Analytics and Scenario Planning:** Explore charts and simple what-if comparisons based on current session inputs.
- **Executive Dashboard:** Review a summary of the analyses entered in the current session.
- **Industry Benchmarks:** Browse illustrative reference values for Food Delivery, E-commerce, SaaS, and Fintech. These figures are not live or independently sourced.
- **SWOT Analysis and Help:** Consult the built-in prompts and usage notes.

## Data and privacy

Use your own current, reliable assumptions. Demo values, rules-based suggestions, and industry ranges are starting points, not verified market research or professional advice. Review and edit the output before using it in a business decision or client presentation.

Analysis data remains in Streamlit session state and is not saved to a shared database. The app has no user authentication or team collaboration backend. Avoid entering sensitive client information when hosting it publicly.
