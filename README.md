# Consulting AI Agent

A Streamlit prototype for structuring business cases, exploring basic unit economics, reviewing competitor CSVs, and drafting recommendations. Rule-based analysis works without external API keys; OpenAI and Gemini are optional providers.

## What it does

- Structures a business problem into selected workstreams.
- Calculates monthly revenue, gross profit, profit after fixed costs, gross margin, break-even volume, and an estimated TAM.
- Summarizes competitor data, including market concentration when market-share data is supplied.
- Loads country-level GDP growth, GDP per capita, population, and internet-use history in **More tools → Market Context** using the public World Bank API (no API key required; cached for 24 hours). Latest observations and source links are included in recommendations and PowerPoint/Markdown exports when the selected country matches the loaded context.
- Provides scenario comparisons, illustrative industry ranges, and rule-based recommendations.
- Exports recommendations as PowerPoint, Markdown, and JSON.

All calculations depend on user-provided assumptions. Industry ranges and sample scenarios are illustrative; validate them before relying on or presenting results. World Bank indicators are country-level historical context, may have reporting lags or gaps, and are not forecasts or company-specific data.

## Run locally

Python 3.10 or newer is required.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Run the test suite with:

```powershell
python -m unittest discover -s tests -v
```

## Optional AI providers

Choose a provider in the sidebar. Configure credentials as environment variables or Streamlit secrets:

- OpenAI: `OPENAI_API_KEY`
- Gemini: `GOOGLE_API_KEY` or `GEMINI_API_KEY`
- NVIDIA API: `NVIDIA_API_KEY` (select **nvidia** in the provider menu; the model ID is configurable in the sidebar)

For Streamlit Community Cloud, add the key to the app's Secrets settings. Do not commit credentials to this repository. When an AI provider is used, analysis text is sent to that provider under its terms.

The Gemini provider uses `gemini-3.5-flash-lite`, with a 1,500-token output limit and 60-second request timeout. The NVIDIA provider uses NVIDIA's OpenAI-compatible API endpoint and defaults to `nvidia/nemotron-3.5-bolt-e4b`. Provider model access and any free usage limits depend on the account and current API catalog.

## Hosting notes

For Streamlit Community Cloud, deploy this repository with `app.py` as the entry point; `requirements.txt` contains the Python dependencies. The configured CSV upload limit is 10 MB.

This app does not provide user authentication, database persistence, or a shared team workspace. Session data is temporary. Do not use it as-is for sensitive client information or an unrestricted public deployment; add appropriate access controls, privacy review, and persistent storage for those use cases.
