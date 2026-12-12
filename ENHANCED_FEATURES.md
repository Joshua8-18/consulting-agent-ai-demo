# Feature scope and status

The supported application entry point is `app.py`. It currently includes:

- Case structuring and basic financial/TAM calculators.
- Competitor CSV review and market-share summaries.
- Rule-based recommendations, with optional OpenAI and Gemini integrations.
- Basic scenario comparisons, dashboard views, and PowerPoint/Markdown/JSON exports.

Several modules under `utils/` contain experiments for analytics, visualizations, collaboration, and data integrations. They are not wired into the main user workflow and must not be treated as supported product features. In particular, mock/sample responses in experimental integrations are not live market data. The older `app_clean.py`, `app_enhanced.py`, `app_fixed.py`, and `app_working.py` files are alternate prototypes; host `app.py`.

The current app is a prototype, not a multi-user enterprise service. It has no authentication, shared persistence, or team workspace backend. Review the hosting and data-handling notes in [README.md](./README.md) before deployment.
