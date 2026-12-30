import os
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
import numpy as np
import pandas as pd
import requests
import streamlit as st
import plotly.express as px

from utils.analysis import (
    structure_problem_mece,
    quick_profitability_calc,
    quick_tam_calc,
    generate_recommendations,
)
from utils.data_validation import normalize_competitor_data
from utils.ppt_export import export_to_ppt, sanitize_export_name


WORLD_BANK_INDICATORS = {
    "GDP growth": ("NY.GDP.MKTP.KD.ZG", "% annual"),
    "GDP per capita": ("NY.GDP.PCAP.CD", "current US$"),
    "Population": ("SP.POP.TOTL", "people"),
    "Internet use": ("IT.NET.USER.ZS", "% of population"),
}


@st.cache_data(ttl=86400)
def _fetch_world_bank_indicator(
    country_code: str, indicator_code: str, start_year: int
) -> pd.DataFrame:
    """Fetch one public World Bank indicator series, cached for one day."""
    url = (
        "https://api.worldbank.org/v2/country/"
        f"{country_code}/indicator/{indicator_code}"
    )
    request_params = {
        "format": "json",
        "date": f"{start_year}:{pd.Timestamp.now().year}",
        "per_page": 100,
    }
    for attempt in range(2):
        try:
            response = requests.get(
                url,
                params=request_params,
                timeout=(5, 30),
            )
            break
        except requests.Timeout:
            if attempt == 1:
                raise
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, list) or len(payload) < 2:
        raise ValueError("The World Bank API returned an unexpected response.")

    observations = payload[1] or []
    records = [
        {"Year": int(row["date"]), "Value": float(row["value"])}
        for row in observations
        if row.get("date") and row.get("value") is not None
    ]
    return pd.DataFrame(records, columns=["Year", "Value"]).sort_values("Year")


def _fetch_world_bank_market_context(
    country_code: str, start_year: int
) -> tuple[dict, dict]:
    """Fetch indicators concurrently and retain successful results if some fail."""
    results = {}
    failures = {}
    with ThreadPoolExecutor(max_workers=len(WORLD_BANK_INDICATORS)) as pool:
        future_labels = {
            pool.submit(
                _fetch_world_bank_indicator,
                country_code,
                indicator_code,
                start_year,
            ): (label, indicator_code, unit)
            for label, (indicator_code, unit) in WORLD_BANK_INDICATORS.items()
        }
        for future in as_completed(future_labels):
            label, indicator_code, unit = future_labels[future]
            try:
                series = future.result()
                results[label] = {
                    "code": indicator_code,
                    "unit": unit,
                    "data": series.to_dict("records"),
                }
            except (requests.RequestException, ValueError, RuntimeError) as exc:
                failures[label] = f"{type(exc).__name__}: {exc}"
                results[label] = {
                    "code": indicator_code,
                    "unit": unit,
                    "data": [],
                    "error": failures[label],
                }
    return results, failures


def _summarize_world_bank_context(context: dict) -> dict:
    """Keep the latest available observation and its source for downstream outputs."""
    indicators = []
    for label, indicator in (context.get("indicators") or {}).items():
        observations = indicator.get("data") or []
        if not observations:
                continue
        latest = max(observations, key=lambda row: row["Year"])
        indicators.append(
                {
                    "name": label,
                    "year": int(latest["Year"]),
                    "value": float(latest["Value"]),
                    "unit": indicator["unit"],
                    "source_url": (
                        "https://api.worldbank.org/v2/country/"
                        f"{context['country_code']}/indicator/{indicator['code']}?format=json"
                    ),
                }
        )
    return {
        "country": context.get("country", ""),
        "country_code": context.get("country_code", ""),
        "source": "World Bank Open Data",
        "indicators": indicators,
    }


def _market_context_value(indicator: dict) -> str:
    value = indicator["value"]
    unit = indicator["unit"]
    if unit in {"% annual", "% of population"}:
        return f"{value:,.1f}%"
    if unit == "current US$":
        return f"${value:,.0f}"
    return f"{value:,.0f}"


def _append_market_context_snapshot(recommendations: str, context: dict) -> str:
    indicators = context.get("indicators", [])
    if not indicators:
        return recommendations

    facts = [
        f"- **{indicator['name']}:** {_market_context_value(indicator)} "
        f"({indicator['year']}) — [World Bank source]({indicator['source_url']})"
        for indicator in indicators
    ]
    snapshot = (
        f"### Market Context Snapshot — {context['country']}\n"
        "Latest available historical country-level observations; years vary by "
        "indicator. These are context, not forecasts or company-specific data.\n\n"
        + "\n".join(facts)
    )
    return f"{recommendations.rstrip()}\n\n{snapshot}" if recommendations else snapshot


def _configured_api_key(name: str) -> str:
    """Read an API key from the process environment or Streamlit secrets."""
    value = os.getenv(name)
    if value:
        return value

    try:
        return st.secrets.get(name, "")
    except FileNotFoundError:
        return ""


def _invalidate_generated_recommendations() -> None:
    st.session_state.pop("recommendations", None)
    st.session_state.pop("analysis", None)


def _migrate_profit_analysis_result(profit_data: dict) -> None:
    if "profit_after_fixed_costs" in profit_data:
        return

    legacy_profit_after_fixed_costs = profit_data["gross_profit"]
    profit_data["gross_profit"] = (
        legacy_profit_after_fixed_costs + profit_data["fixed_cost"]
    )
    profit_data["profit_after_fixed_costs"] = legacy_profit_after_fixed_costs


# LLM provider helpers

def _build_recs_prompt(analysis: dict) -> str:
    # Build richer prompt for LLMs with adjustable detail level and structured sections
    try:
        p = analysis.get("profit", {}) or {}
        t = analysis.get("tam", {}) or {}
        problem = analysis.get("problem", "")
        objective = analysis.get("objective", "")
        frameworks = ", ".join(analysis.get("frameworks", []))
        detail = st.session_state.get("llm_detail", "Comprehensive")
        # Derived metrics
        revenue = p.get('revenue', 0) or 0
        var_total = p.get('variable_cost_total', 0) or 0
        gm_pct = p.get('gross_margin_pct', 0.0) or 0.0
        cm1_pct = (100.0 * (revenue - var_total) / revenue) if revenue else gm_pct
        be = p.get('breakeven_volume', 0)
        tam_m = t.get('tam_monthly_inr', 0)
        tam_y = t.get('tam_yearly_inr', 0)
        market_context = analysis.get("market_context") or {}
        market_lines = [
            f"- {item['name']}: {_market_context_value(item)} "
            f"({item['year']}, World Bank)"
            for item in market_context.get("indicators", [])
        ]
        market_section = (
            f"COUNTRY MARKET CONTEXT — {market_context.get('country', '')}\n"
            + "\n".join(market_lines)
            + "\nUse these historical facts only when relevant; cite the observation "
            "year and do not treat them as forecasts or company-specific evidence."
            if market_lines
            else "COUNTRY MARKET CONTEXT\n- Not provided."
        )

        return f"""
        You are a senior management consultant. Provide {detail.lower()} recommendations.

        PROBLEM: {problem}
        OBJECTIVE: {objective}
        FRAMEWORKS: {frameworks}

        FINANCIALS
        - Revenue: ₹{revenue:,.0f}
        - Gross Margin: {gm_pct:.1f}%
        - Contribution Margin: {cm1_pct:.1f}%
        - Breakeven Volume: {be:,.0f} units
        - TAM (Monthly): ₹{tam_m:,.0f}
        - TAM (Yearly): ₹{tam_y:,.0f}

        {market_section}

        Sections:
        1) Executive Summary
        2) Strategic Options (4-5)
        3) Risks & Mitigation
        4) 30-60-90 Day Plan
        5) KPIs & Targets
        6) Financial Implications
        7) Assumptions
        Integrate relevant market context into the analysis without duplicating
        it as a separate data list. Format as markdown bullets with quantitative
        targets, and cite years for external indicator data.
        """
    except Exception:
        return "Provide strategic business recommendations based on the analysis."


def _gen_recommendations_openai(analysis: dict, api_key: str) -> str:
    prompt = _build_recs_prompt(analysis)
    try:
        from openai import OpenAI
        client = OpenAI(api_key=api_key)
        try_models = [
            "gpt-4o-mini",
            "gpt-4o",
        ]
        last_err = None
        for m in try_models:
            try:
                resp = client.chat.completions.create(
                    model=m,
                    messages=[{"role": "user", "content": prompt}],
                    max_tokens=2000,
                    temperature=0.7,
                )
                if resp.choices and resp.choices[0].message.content:
                    return resp.choices[0].message.content
                raise RuntimeError(f"{m} returned an empty response")
            except Exception as me:
                last_err = me
                continue
        raise last_err if last_err else RuntimeError("OpenAI call failed")
    except Exception as exc:
        st.warning(
            "OpenAI generation failed; using rule-based recommendations. "
            f"{type(exc).__name__}: {exc}"
        )
        return generate_recommendations(analysis)


def _gen_recommendations_nvidia(
    analysis: dict, api_key: str, model: str
) -> str:
    try:
        from openai import OpenAI

        client = OpenAI(
            api_key=api_key,
            base_url="https://integrate.api.nvidia.com/v1",
            timeout=60.0,
        )
        response = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": _build_recs_prompt(analysis)}],
            max_tokens=2000,
            temperature=0.7,
        )
        if response.choices and response.choices[0].message.content:
            return response.choices[0].message.content
        raise RuntimeError(f"{model} returned an empty response")
    except Exception as exc:
        status_code = getattr(exc, "status_code", None)
        if status_code == 410:
            detail = (
                f"Model '{model}' has been retired by NVIDIA. Choose an active "
                "model from the NVIDIA API catalog."
            )
        elif status_code == 404:
            detail = (
                f"Model '{model}' was not found. Check its ID in the NVIDIA API "
                "catalog."
            )
        elif type(exc).__name__ == "APITimeoutError":
            detail = "NVIDIA did not respond within 60 seconds. Try again or choose a faster model."
        else:
            detail = f"{type(exc).__name__}: {exc}"
        st.warning(f"NVIDIA generation failed; using rule-based recommendations. {detail}")
        return generate_recommendations(analysis)


def _gen_recommendations_gemini(analysis: dict, api_key: str) -> str:
    try:
        import google.generativeai as genai

        genai.configure(api_key=api_key)
        model = genai.GenerativeModel("gemini-3.5-flash-lite")
        response = model.generate_content(
            _build_recs_prompt(analysis),
            generation_config={"max_output_tokens": 1500, "temperature": 0.7},
            request_options={"timeout": 60},
        )
        if getattr(response, "text", None):
            return response.text
        raise RuntimeError("Gemini returned an empty response")
    except Exception as e:
        if type(e).__name__ == "DeadlineExceeded":
            detail = "Google timed out while generating. Try again later or use a faster model."
        else:
            detail = f"{type(e).__name__}: {e}"
        st.warning(
            "Gemini generation failed; using rule-based recommendations. "
            f"{detail}"
        )
        return generate_recommendations(analysis)


def main():
    st.set_page_config(
        page_title="Consulting AI Agent",
        page_icon="assets/consulting-agent-favicon.png",
        layout="wide",
        initial_sidebar_state="expanded"
    )
    st.markdown("""
    <style>
    :root {
        --brand: #38BDF8;
        --brand-strong: #0EA5E9;
        --brand-soft: #11243A;
        --ink: #F8FAFC;
        --muted: #94A3B8;
        --line: #203149;
        --surface: #101C2C;
        --surface-2: #0D1828;
    }
    .stApp {
        background:
            radial-gradient(circle at 85% 0%, rgba(14, 165, 233, 0.10), transparent 22rem),
            linear-gradient(145deg, #08111F 0%, #0B1524 100%);
    }
    .block-container {
        max-width: 1180px;
        padding-top: 1.25rem;
        padding-bottom: 3rem;
    }
    [data-testid="stSidebar"] {
        background: #0C1726;
        border-right: 1px solid var(--line);
    }
    [data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p {
        color: #A9B7C8;
    }
    [data-testid="stSidebar"] hr {
        margin: 1.1rem 0;
        border-color: var(--line);
    }
    [data-testid="stTabs"] [role="tablist"] {
        gap: 0.35rem;
        border-bottom: 1px solid var(--line);
    }
    [data-testid="stTabs"] [role="tab"] {
        background: rgba(16, 28, 44, 0.70);
        border: 1px solid transparent;
        border-radius: 10px 10px 0 0;
        color: var(--muted);
        padding: 0.65rem 0.9rem;
        font-weight: 650;
    }
    [data-testid="stTabs"] [aria-selected="true"] {
        color: var(--brand);
        background: var(--brand-soft);
        border-bottom: 3px solid var(--brand);
    }
    [data-testid="stHeader"] {
        background: rgba(8, 17, 31, 0.92);
    }
    h1, h2, h3 {
        color: var(--ink);
        letter-spacing: -0.02em;
    }
    div[data-testid="stMetric"] {
        background: var(--surface);
        border: 1px solid var(--line);
        border-radius: 14px;
        padding: 1rem;
        box-shadow: 0 10px 28px rgba(0, 0, 0, 0.18);
    }
    div[data-testid="stMetric"] label {
        color: var(--muted);
    }
    div[data-testid="stMetric"] [data-testid="stMetricValue"] {
        color: var(--ink);
        font-size: 1.55rem;
    }
    .stButton > button, .stDownloadButton > button {
        border-radius: 10px;
        min-height: 42px;
        border: 1px solid var(--line);
        font-weight: 650;
        color: var(--ink);
        background: var(--surface);
    }
    .stButton > button[kind="primary"] {
        border: 0;
        background: linear-gradient(135deg, #38BDF8, #2563EB);
        color: #FFFFFF;
        box-shadow: 0 8px 22px rgba(14, 165, 233, 0.22);
    }
    [data-testid="stExpander"] {
        border: 1px solid var(--line) !important;
        border-radius: 12px;
        background: var(--surface);
    }
    [data-baseweb="textarea"] textarea,
    [data-baseweb="input"] input,
    [data-baseweb="select"] > div {
        border-radius: 9px !important;
        background: var(--surface-2) !important;
        color: var(--ink) !important;
    }
    [data-testid="stAlert"] {
        border-radius: 12px;
        border: 1px solid var(--line);
        background: var(--surface);
        color: var(--ink);
    }
    .workflow-card {
        background: linear-gradient(145deg, #101C2C, #0D1828);
        border: 1px solid var(--line);
        border-radius: 14px;
        padding: 1rem;
        min-height: 112px;
        box-shadow: 0 10px 28px rgba(0, 0, 0, 0.16);
    }
    .workflow-card.done {
        border-color: rgba(56, 189, 248, 0.50);
        background: linear-gradient(145deg, #11243A, #0D1A2A);
    }
    .workflow-step {
        color: #38BDF8;
        font-size: 0.75rem;
        font-weight: 800;
        text-transform: uppercase;
        letter-spacing: 0.08em;
    }
    .workflow-title {
        color: #F8FAFC;
        font-size: 1rem;
        font-weight: 750;
        margin-top: 0.35rem;
    }
    .workflow-detail {
        color: #94A3B8;
        font-size: 0.84rem;
        margin-top: 0.25rem;
    }
    [data-testid="stVerticalBlockBorderWrapper"] {
        border: 1px solid #203149 !important;
        border-radius: 18px !important;
        background: linear-gradient(145deg, rgba(16, 28, 44, 0.92), rgba(10, 20, 34, 0.96));
        box-shadow: 0 16px 42px rgba(0, 0, 0, 0.20);
    }
    [data-testid="stDataFrame"], [data-testid="stTable"] {
        border: 1px solid var(--line);
        border-radius: 12px;
        overflow: hidden;
    }
    .workflow-card {
        transition: transform 160ms ease, border-color 160ms ease, box-shadow 160ms ease;
    }
    .workflow-card:hover {
        transform: translateY(-2px);
        border-color: rgba(56, 189, 248, 0.55);
        box-shadow: 0 14px 30px rgba(0, 0, 0, 0.24);
    }
    @media (max-width: 720px) {
        .block-container {
            padding-left: 1rem;
            padding-right: 1rem;
        }
        .workflow-card {
            min-height: 96px;
            padding: 0.75rem;
        }
    }
    </style>
    """, unsafe_allow_html=True)
    px.defaults.template = "plotly_dark"
    if "profit_analysis" in st.session_state:
        _migrate_profit_analysis_result(st.session_state["profit_analysis"])
    
    # App introduction
    with st.container(border=True):
        header_logo, header_title = st.columns([1, 10], gap="small", vertical_alignment="center")
        with header_logo:
            st.image("assets/consulting-agent-icon-round.png", width=76)
        with header_title:
            st.markdown(
                '<div style="padding: 0.3rem 0;">'
                '<div style="color:#38BDF8;font-size:0.72rem;font-weight:800;letter-spacing:0.14em;'
                'text-transform:uppercase;margin-bottom:0.22rem;">Business case workspace</div>'
                '<h1 style="margin:0;color:#F8FAFC;font-size:2.15rem;line-height:1.15;'
                'letter-spacing:-0.035em;">AI Consulting Agent</h1>'
                '<div style="margin-top:0.38rem;color:#A9B7C8;font-size:0.98rem;">'
                'Structure a case, pressure-test assumptions, and turn analysis into action.</div>'
                '</div>',
                unsafe_allow_html=True,
            )
    st.caption("Public demo  ·  Illustrative figures  ·  No data is saved")

    # Compact workflow status
    workflow_items = [
        ("1", "Define", "Problem & objective", "structured_problem" in st.session_state),
        ("2", "Analyze", "Financials & market", "profit_analysis" in st.session_state or "tam_analysis" in st.session_state),
        ("3", "Benchmark", "Competitors & trends", "competitor_data" in st.session_state),
        ("4", "Recommend", "Insights & export", "recommendations" in st.session_state),
    ]
    workflow_cols = st.columns(4)
    for col, (step, title, detail, done) in zip(workflow_cols, workflow_items):
        with col:
            state = "done" if done else ""
            status = "Complete" if done else "Next"
            st.markdown(
                f'<div class="workflow-card {state}">'
                f'<div class="workflow-step">Step {step} · {status}</div>'
                f'<div class="workflow-title">{title}</div>'
                f'<div class="workflow-detail">{detail}</div>'
                '</div>',
                unsafe_allow_html=True,
            )

    # Sidebar
    with st.sidebar:
        st.header("Workspace")
        
        # Integrated Sample Data Selector
        st.subheader("Quick demo")
        st.caption("Sample figures and competitor data are illustrative, not company-reported facts.")
        
        # Define complete integrated scenarios
        integrated_scenarios = {
            "Food Delivery Expansion": {
                "problem": "A food delivery startup wants to expand to Tier-2 Indian cities next year. Current operations are profitable in metro cities but uncertain about smaller markets.",
                "objective": "Assess viability and strategy for Tier-2 expansion with 20% revenue growth target",
                "frameworks": ["Market Entry", "Profitability"],
                "financials": {
                    "price": 250.0, "volume": 50000, "var_cost": 180.0, "fixed_cost": 4000000.0,
                    "population": 15.0, "penetration": 12.0, "orders_per_user": 2.5, "aov": 250.0
                },
                "competitors": pd.DataFrame({
                    "name": ["Zomato", "Swiggy", "Uber Eats", "Dunzo", "Shadowfax", "Others"],
                    "market_share": [35.2, 28.8, 15.4, 8.6, 6.2, 5.8],
                    "revenue": [12000000000, 9800000000, 5200000000, 2900000000, 2100000000, 1950000000],
                    "users": [9000000, 7200000, 3800000, 2100000, 1500000, 1400000],
                    "growth": [18.5, 22.3, 12.8, 28.4, 15.2, 8.9]
                })
            },
            "E-commerce Fashion": {
                "problem": "An online fashion retailer faces 35% return rates, significantly impacting profitability and customer satisfaction.",
                "objective": "Reduce return rates to under 20% while maintaining customer satisfaction and improving gross margins by 5%",
                "frameworks": ["Operations", "Profitability"],
                "financials": {
                    "price": 1500.0, "volume": 8000, "var_cost": 900.0, "fixed_cost": 2500000.0,
                    "population": 25.0, "penetration": 8.0, "orders_per_user": 1.2, "aov": 1500.0
                },
                "competitors": pd.DataFrame({
                    "name": ["Myntra", "Ajio", "Amazon Fashion", "Flipkart Fashion", "Nykaa Fashion", "Others"],
                    "market_share": [42.1, 18.7, 16.3, 12.4, 6.8, 3.7],
                    "revenue": [8400000000, 3740000000, 3260000000, 2480000000, 1360000000, 740000000],
                    "users": [5000000, 2200000, 1900000, 1450000, 800000, 450000],
                    "growth": [15.2, 28.6, 12.4, 18.9, 35.7, 6.3]
                })
            },
            "SaaS Pricing Strategy": {
                "problem": "A B2B SaaS company wants to revamp pricing strategy to improve customer acquisition and retention.",
                "objective": "Increase monthly recurring revenue by 30% and improve customer lifetime value",
                "frameworks": ["Growth Strategy", "Profitability"],
                "financials": {
                    "price": 2000.0, "volume": 500, "var_cost": 200.0, "fixed_cost": 1500000.0,
                    "population": 0.5, "penetration": 15.0, "orders_per_user": 1.0, "aov": 2000.0
                },
                "competitors": pd.DataFrame({
                    "name": ["Zoho", "Freshworks", "Chargebee", "Postman", "Razorpay", "Others"],
                    "market_share": [28.5, 22.3, 15.8, 12.4, 11.2, 9.8],
                    "revenue": [1140000000, 892000000, 632000000, 496000000, 448000000, 392000000],
                    "users": [850000, 670000, 475000, 370000, 335000, 295000],
                    "growth": [25.4, 32.1, 28.7, 45.2, 38.9, 15.6]
                })
            },
            "Fintech Market Entry": {
                "problem": "A digital payments company wants to enter the small business lending market to diversify revenue streams.",
                "objective": "Launch lending product with $10M loan portfolio in first year while maintaining risk levels",
                "frameworks": ["Market Entry", "Growth Strategy"],
                "financials": {
                    "price": 25.0, "volume": 200000, "var_cost": 15.0, "fixed_cost": 3000000.0,
                    "population": 50.0, "penetration": 20.0, "orders_per_user": 8.0, "aov": 25.0
                },
                "competitors": pd.DataFrame({
                    "name": ["Paytm", "PhonePe", "Google Pay", "Razorpay", "CRED", "BharatPe"],
                    "market_share": [32.4, 28.1, 18.7, 12.3, 5.2, 3.3],
                    "revenue": [10800000000, 9400000000, 6200000000, 4100000000, 1700000000, 1100000000],
                    "users": [40000000, 35000000, 23000000, 15000000, 6000000, 4000000],
                    "growth": [22.8, 28.4, 15.6, 35.2, 45.7, 38.9]
                })
            }
        }
        
        # Scenario selector
        current_scenario = st.session_state.get("current_scenario", "None")
        scenario_options = ["None"] + list(integrated_scenarios.keys())
        
        selected_scenario = st.selectbox(
            "Choose Demo Scenario",
            scenario_options,
            index=scenario_options.index(current_scenario) if current_scenario in scenario_options else 0,
            help="This will populate ALL sections with related data"
        )
        
        if selected_scenario != "None" and selected_scenario != current_scenario:
            if st.button("Load Demo Scenario", type="primary", use_container_width=True):
                scenario_data = integrated_scenarios[selected_scenario]
                for key in ("structured_problem", "profit_analysis", "tam_analysis"):
                    st.session_state.pop(key, None)
                _invalidate_generated_recommendations()
                
                # Store all scenario data in session state
                st.session_state["current_scenario"] = selected_scenario
                st.session_state["sample_problem"] = scenario_data["problem"]
                st.session_state["sample_objective"] = scenario_data["objective"]
                
                # Store financial data
                for key, value in scenario_data["financials"].items():
                    st.session_state[f"sample_{key}"] = value
                
                # Store competitor data
                st.session_state["competitor_data"] = scenario_data["competitors"]
                
                # Set frameworks
                st.session_state["selected_frameworks"] = scenario_data["frameworks"]
                
                st.success(f"✅ Demo scenario loaded: {selected_scenario}")
                st.rerun()
        
        if current_scenario != "None":
            st.info(f"📊 **Active Scenario**: {current_scenario}")
            
            # Quick action buttons
            col1, col2 = st.columns(2)
            with col1:
                if st.button("⚡ Run All Analyses", help="Automatically run problem structure, profitability, and TAM analysis", use_container_width=True):
                    _invalidate_generated_recommendations()
                    # Run problem structuring
                    problem = st.session_state.get("sample_problem", "")
                    objective = st.session_state.get("sample_objective", "")
                    selected_frameworks = st.session_state.get("selected_frameworks", ["Profitability", "Market Entry"])
                    if problem and objective:
                        structured = structure_problem_mece(problem, selected_frameworks)
                        structured["problem"] = problem
                        structured["issue_tree"] = {"Buckets": structured.get("Buckets", {})}
                        structured["objective"] = objective
                        structured["frameworks"] = selected_frameworks
                        st.session_state["structured_problem"] = structured
                    
                    # Run profitability analysis
                    price = st.session_state.get("sample_price", 0)
                    volume = st.session_state.get("sample_volume", 0)
                    var_cost = st.session_state.get("sample_var_cost", 0)
                    fixed_cost = st.session_state.get("sample_fixed_cost", 0)
                    if price and volume:
                        profit_results = quick_profitability_calc(price, volume, var_cost, fixed_cost)
                        st.session_state["profit_analysis"] = profit_results
                    
                    # Run TAM analysis
                    population = st.session_state.get("sample_population", 0)
                    penetration = st.session_state.get("sample_penetration", 0)
                    orders_per_user = st.session_state.get("sample_orders_per_user", 0)
                    aov = st.session_state.get("sample_aov", 0)
                    if population and penetration:
                        tam_results = quick_tam_calc(population, penetration, orders_per_user, aov)
                        st.session_state["tam_analysis"] = tam_results
                    
                    st.success("⚡ All analyses completed! Go to Recommendations tab.")
                    
            with col2:
                if st.button("🔄 Clear All Data", help="Reset all sections", use_container_width=True):
                    keys_to_clear = [
                        "current_scenario", "sample_problem", "sample_objective", 
                        "sample_price", "sample_volume", "sample_var_cost", "sample_fixed_cost",
                        "sample_population", "sample_penetration", "sample_orders_per_user", "sample_aov",
                        "competitor_data", "selected_frameworks", "structured_problem", 
                        "profit_analysis", "tam_analysis", "recommendations", "analysis"
                    ]
                    for key in keys_to_clear:
                        st.session_state.pop(key, None)
                    st.success("🔄 All data cleared!")
                    st.rerun()
        
        st.divider()
        
        # API Configuration
        provider_sel = st.selectbox(
            "LLM Provider", ["rule-based", "openai", "gemini", "nvidia"]
        )
        if provider_sel == "openai":
            openai_key = st.text_input(
                "OpenAI API Key",
                type="password",
                value=_configured_api_key("OPENAI_API_KEY"),
            )
            if openai_key:
                st.session_state["openai_api_key"] = openai_key
        elif provider_sel == "gemini":
            gemini_key = st.text_input(
                "Gemini API Key",
                type="password",
                value=_configured_api_key("GOOGLE_API_KEY") or _configured_api_key("GEMINI_API_KEY"),
            )
            if gemini_key:
                st.session_state["gemini_api_key"] = gemini_key
        elif provider_sel == "nvidia":
            nvidia_key = st.text_input(
                "NVIDIA API Key",
                type="password",
                value=_configured_api_key("NVIDIA_API_KEY"),
            )
            if nvidia_key:
                st.session_state["nvidia_api_key"] = nvidia_key
            st.text_input(
                "NVIDIA Model",
                value="nvidia/nemotron-3.5-bolt-e4b",
                key="nvidia_model_id_current",
                help="Use a model ID available in your NVIDIA API catalog.",
            )
        
        st.session_state["llm_provider"] = provider_sel
        
        # Frameworks (use selected from scenario or default)
        st.divider()
        default_frameworks = st.session_state.get("selected_frameworks", ["Profitability", "Market Entry"])
        frameworks = st.multiselect(
            "Analysis Frameworks",
            ["Profitability", "Market Entry", "Growth Strategy", "Operations"],
            default=default_frameworks
        )

    # Main content tabs with enhanced features
    tab1, tab2, tab3, tab4, tab_more = st.tabs([
        "📋 Case",
        "🧮 Financials",
        "🏢 Competitors",
        "📊 Recommendations",
        "➕ More tools",
    ])
    with tab_more:
        tab5, tab6, tab7, tab8, tab9, tab10, tab11 = st.tabs([
            "📈 Advanced Analytics",
            "🎯 Scenario Planning",
            "📊 Executive Dashboard",
            "📊 Industry Benchmarks",
            "🔍 SWOT Analysis",
            "❓ Help",
            "🌍 Market Context",
        ])
    
    with tab1:
        st.header("Problem Structuring (MECE)")
        
        # Show current scenario status
        current_scenario = st.session_state.get("current_scenario", "None")
        if current_scenario != "None":
            st.success(f"📊 **Loaded from scenario**: {current_scenario}")
        else:
            st.info("💡 **Tip**: Load a demo scenario from the sidebar or enter your own case.")
        
        # Problem input with sample data
        default_problem = st.session_state.get("sample_problem", "")
        default_objective = st.session_state.get("sample_objective", "")
        
        problem_statement = st.text_area(
            "Problem Statement",
            value=default_problem,
            placeholder="Example: A food delivery startup wants to expand to Tier-2 cities but is uncertain about market viability and profitability...",
            height=100
        )
        
        objective = st.text_area(
            "Objective",
            value=default_objective,
            placeholder="Example: Assess expansion viability and develop strategy to achieve 20% revenue growth...",
            height=100
        )
        
        # Framework suggestions
        if current_scenario != "None":
            selected_frameworks = st.session_state.get("selected_frameworks", [])
            st.info(f"💡 **Recommended Frameworks for {current_scenario}**: {', '.join(selected_frameworks)}")
        else:
            st.info("💡 **Framework Suggestions**: Select relevant frameworks from the sidebar. For expansion problems, use 'Market Entry' + 'Profitability'. For operational issues, use 'Operations' + 'Growth Strategy'.")
        
        if st.button("🎯 Structure Problem", type="primary"):
            if problem_statement and objective:
                _invalidate_generated_recommendations()
                structured = structure_problem_mece(problem_statement, frameworks)
                structured["problem"] = problem_statement
                structured["issue_tree"] = {"Buckets": structured.get("Buckets", {})}
                structured["objective"] = objective
                structured["frameworks"] = frameworks
                st.session_state["structured_problem"] = structured
                st.success("Problem structured successfully!")
                
                # Display structured output in a more readable format
                st.subheader("📊 MECE Analysis Results")
                
                for key, value in structured.items():
                    if key in ("Problem", "Buckets"):
                        st.write(f"**{key.replace('_', ' ').title()}:**")
                        if isinstance(value, list):
                            for item in value:
                                st.write(f"• {item}")
                        else:
                            st.write(value)
                        st.write("")
                
                # Also show raw JSON for reference
                with st.expander("View Raw JSON Output", expanded=False):
                    st.json(structured)
            else:
                st.warning("Please provide both problem statement and objective.")
    
    with tab2:
        st.header("Financial Analysis")
        
        # Show current scenario status
        current_scenario = st.session_state.get("current_scenario", "None")
        if current_scenario != "None":
            st.success(f"📊 **Loaded from scenario**: {current_scenario}")
        else:
            st.info("💡 **Tip**: Load a demo scenario from the sidebar or enter your own assumptions.")
        
        col1, col2 = st.columns(2)
        
        with col1:
            st.subheader("Profitability Analysis")
            
            # Get sample values if available
            sample_price = st.session_state.get("sample_price", 250.0)
            sample_volume = st.session_state.get("sample_volume", 50000)
            sample_var_cost = st.session_state.get("sample_var_cost", 180.0)
            sample_fixed_cost = st.session_state.get("sample_fixed_cost", 4000000.0)
            
            price = st.number_input("Price per Unit (₹)", value=sample_price, min_value=0.0, 
                                  help="Average selling price per order/unit")
            volume = st.number_input("Monthly Volume", value=int(sample_volume), min_value=0,
                                   help="Number of orders/units sold per month")
            var_cost = st.number_input("Variable Cost per Unit (₹)", value=sample_var_cost, min_value=0.0,
                                     help="Direct costs per unit (materials, delivery, etc.)")
            fixed_cost = st.number_input("Fixed Costs (₹)", value=sample_fixed_cost, min_value=0.0,
                                       help="Monthly fixed expenses (rent, salaries, etc.)")
            
            st.info("💡 **Profitability Tips**: \n• Gross Margin should be >20% for healthy business \n• Breakeven volume shows minimum sales needed \n• Focus on improving unit economics")
            
            if st.button("Calculate Profitability", type="primary"):
                _invalidate_generated_recommendations()
                profit_results = quick_profitability_calc(price, volume, var_cost, fixed_cost)
                st.session_state["profit_analysis"] = profit_results
                
                col_a, col_b, col_c, col_d = st.columns(4)
                with col_a:
                    st.metric("Revenue", f"₹{profit_results['revenue']:,.0f}")
                with col_b:
                    st.metric("Gross Profit", f"₹{profit_results['gross_profit']:,.0f}")
                with col_c:
                    st.metric(
                        "Profit after Fixed Costs",
                        f"₹{profit_results['profit_after_fixed_costs']:,.0f}",
                    )
                with col_d:
                    st.metric("Gross Margin %", f"{profit_results['gross_margin_pct']:.1f}%")
                
                # Additional insights
                if profit_results['gross_margin_pct'] > 30:
                    st.success("✅ Excellent margins! Strong unit economics.")
                elif profit_results['gross_margin_pct'] > 20:
                    st.info("✅ Good margins. Room for optimization.")
                else:
                    st.warning("⚠️ Low margins. Consider cost reduction or pricing strategy.")
        
        with col2:
            st.subheader("Market Size (TAM)")
            
            # Get sample values if available
            sample_population = st.session_state.get("sample_population", 15.0)
            sample_penetration = st.session_state.get("sample_penetration", 12.0)
            sample_orders_per_user = st.session_state.get("sample_orders_per_user", 2.5)
            sample_aov = st.session_state.get("sample_aov", 250.0)
            
            population = st.number_input("Population (millions)", value=sample_population, min_value=0.0,
                                       help="Target addressable population in millions")
            penetration = st.number_input("Penetration %", value=sample_penetration, min_value=0.0, max_value=100.0,
                                        help="Expected market penetration percentage")
            orders_per_user = st.number_input("Orders per User/Month", value=sample_orders_per_user, min_value=0.0,
                                            help="Average monthly orders per customer")
            aov = st.number_input("Average Order Value (₹)", value=sample_aov, min_value=0.0,
                                help="Average value per transaction")
            
            st.info("💡 **TAM Tips**: \n• Be conservative with penetration rates (2-15% typical) \n• Consider market maturity and competition \n• Validate assumptions with market research")
            
            if st.button("Calculate TAM", type="primary"):
                _invalidate_generated_recommendations()
                tam_results = quick_tam_calc(population, penetration, orders_per_user, aov)
                st.session_state["tam_analysis"] = tam_results
                
                col_a, col_b = st.columns(2)
                with col_a:
                    st.metric("Monthly TAM", f"₹{tam_results['tam_monthly_inr']:,.0f}")
                with col_b:
                    st.metric("Yearly TAM", f"₹{tam_results['tam_yearly_inr']:,.0f}")
                
                # Market size insights
                yearly_tam_cr = tam_results['tam_yearly_inr'] / 10000000  # Convert to crores
                if yearly_tam_cr > 1000:
                    st.success(f"🎯 Large market opportunity: ₹{yearly_tam_cr:,.0f} Cr annually")
                elif yearly_tam_cr > 100:
                    st.info(f"📈 Significant market: ₹{yearly_tam_cr:,.0f} Cr annually")
                else:
                    st.warning(f"📊 Niche market: ₹{yearly_tam_cr:,.0f} Cr annually")
    
    with tab3:
        st.header("Competitor Analysis")
        
        # Show current scenario status
        current_scenario = st.session_state.get("current_scenario", "None")
        if current_scenario != "None":
            st.success(f"📊 **Loaded from scenario**: {current_scenario}")
        else:
            st.info("💡 **Tip**: Load a demo scenario from the sidebar to populate competitor data.")
        
        # File upload option
        st.subheader("Upload Your Data")
        uploaded_file = st.file_uploader(
            "Upload Competitor CSV", 
            type=['csv'],
            help="Include a name/company/brand column and at least one numeric metric. Market share is entered as 0-100."
        )
        
        if uploaded_file:
            try:
                df = normalize_competitor_data(pd.read_csv(uploaded_file))
            except (UnicodeDecodeError, pd.errors.EmptyDataError, pd.errors.ParserError, ValueError) as exc:
                st.error(f"Could not use this CSV: {exc}")
            else:
                _invalidate_generated_recommendations()
                st.session_state["competitor_data"] = df
                st.success("✅ Competitor data validated and uploaded successfully!")
        
        # Display current competitor data
        if "competitor_data" in st.session_state:
            st.subheader("📊 Current Competitor Data")
            df = st.session_state["competitor_data"]
            st.dataframe(df, use_container_width=True)
            
            # Basic analysis
            if "market_share" in df.columns:
                col1, col2, col3 = st.columns(3)
                with col1:
                    total_share = df["market_share"].sum()
                    st.metric("Total Market Share", f"{total_share:.1f}%")
                with col2:
                    top_player = df.loc[df["market_share"].idxmax(), "name"]
                    top_share = df["market_share"].max()
                    st.metric("Market Leader", f"{top_player} ({top_share:.1f}%)")
                with col3:
                    hhi = (df["market_share"] ** 2).sum()
                    concentration = "High" if hhi > 2500 else "Medium" if hhi > 1500 else "Low"
                    st.metric("Market Concentration", f"{concentration} (HHI: {hhi:.0f})")
                
                # Market insights
                if hhi > 2500:
                    st.warning("⚠️ **Highly concentrated market** - Dominated by few players. Entry barriers likely high.")
                elif hhi > 1500:
                    st.info("📊 **Moderately concentrated market** - Some competition, opportunities exist.")
                else:
                    st.success("✅ **Competitive market** - Many players, good opportunities for differentiation.")
            else:
                numeric_columns = df.select_dtypes(include=[np.number]).columns.tolist()
                metric_column = st.selectbox("Rank competitors by", numeric_columns)
                ranked_competitors = df.nlargest(min(10, len(df)), metric_column)
                st.subheader(f"Top competitors by {metric_column.replace('_', ' ')}")
                st.dataframe(ranked_competitors[["name", metric_column]], use_container_width=True)
        else:
            st.info("👆 Upload competitor data or use sample data to see analysis")
            
            # Template download
            template_df = pd.DataFrame({
                "name": ["Company A", "Company B", "Company C"],
                "market_share": [35.5, 28.2, 15.8],
                "revenue": [1000000000, 750000000, 420000000],
                "users": [5000000, 3800000, 2100000],
                "growth": [15.2, 22.8, 8.5]
            })
            
            st.download_button(
                "📥 Download CSV Template",
                data=template_df.to_csv(index=False),
                file_name="competitor_template.csv",
                mime="text/csv",
                help="Download this template and fill with your competitor data"
            )
    
    with tab4:
        st.header("Recommendations")
        
        # Check if we have analysis data
        has_analysis = any(key in st.session_state for key in ["structured_problem", "profit_analysis", "tam_analysis"])
        
        if not has_analysis:
            st.warning("⚠️ **Complete at least one analysis first**")
            st.info("💡 **Quick Start Guide**: \n1. Go to **Problem Structure** tab and use a sample problem \n2. Go to **Financial Analysis** tab and use sample data \n3. Return here to generate AI recommendations")
            
            # Show sample recommendation preview
            with st.expander("👀 Preview: Sample Recommendation Output", expanded=False):
                sample_rec = """
## Executive Summary
Based on the food delivery expansion analysis, entering Tier-2 cities presents a **moderate-risk, high-reward opportunity** with potential for 20% revenue growth.

## Strategic Options
1. **Phased Market Entry** - Start with 3-5 cities, test unit economics
2. **Partnership Strategy** - Collaborate with local restaurants and delivery partners
3. **Localized Pricing** - Adjust pricing for local purchasing power
4. **Technology Adaptation** - Optimize app for lower-end devices and slower internet

## Key Risks & Mitigation
- **Risk**: Lower order frequency in Tier-2 cities
- **Mitigation**: Focus on customer education and loyalty programs

## 30-60-90 Day Plan
- **30 Days**: Market research and partner identification
- **60 Days**: Pilot launch in 2 cities
- **90 Days**: Performance evaluation and expansion decision

## Target KPIs
- Monthly Active Users: 50,000 per city
- Average Order Value: ₹180-220
- Customer Acquisition Cost: <₹150
- Monthly Revenue per City: ₹2.5 Cr
                """
                st.markdown(sample_rec)
        else:
            # Analysis summary
            st.subheader("📊 Analysis Summary")
            analysis_items = []
            if "structured_problem" in st.session_state:
                analysis_items.append("✅ Problem Structure (MECE)")
            if "profit_analysis" in st.session_state:
                analysis_items.append("✅ Profitability Analysis")
            if "tam_analysis" in st.session_state:
                analysis_items.append("✅ Market Size (TAM)")
            if "competitor_data" in st.session_state:
                analysis_items.append("✅ Competitor Data")
            
            st.write(" • ".join(analysis_items))
            
            col1, col2 = st.columns([3, 1])
            
            with col2:
                st.subheader("🎯 Generate & Export")
                
                # LLM provider info
                provider = st.session_state.get("llm_provider", "rule-based")
                if provider == "openai" and st.session_state.get("openai_api_key"):
                    st.success("🤖 Using OpenAI GPT")
                elif provider == "gemini" and st.session_state.get("gemini_api_key"):
                    st.success("🤖 Using Google Gemini")
                elif provider == "nvidia" and st.session_state.get("nvidia_api_key"):
                    st.success("🤖 Using NVIDIA API")
                else:
                    st.info("🔧 Using Rule-based Logic")
                    st.caption("💡 Add API key in sidebar for AI-powered insights")
                
                if st.button("🤖 Generate Recommendations", type="primary", use_container_width=True):
                    # Compile analysis data
                    analysis = {}
                    if "structured_problem" in st.session_state:
                        analysis.update(st.session_state["structured_problem"])
                    if "profit_analysis" in st.session_state:
                        analysis["profit"] = st.session_state["profit_analysis"]
                    if "tam_analysis" in st.session_state:
                        analysis["tam"] = st.session_state["tam_analysis"]
                    if "competitor_data" in st.session_state:
                        analysis["competitors"] = st.session_state["competitor_data"].to_dict('records')
                    analysis["frameworks"] = frameworks
                    saved_market_context = st.session_state.get("world_bank_context")
                    selected_market_country = st.session_state.get("world_bank_country")
                    if (
                        saved_market_context
                        and saved_market_context.get("country") == selected_market_country
                    ):
                        market_summary = _summarize_world_bank_context(
                            saved_market_context
                        )
                        if market_summary["indicators"]:
                            analysis["market_context"] = market_summary
                    
                    # Generate recommendations
                    with st.spinner("🧠 Analyzing data and generating strategic insights..."):
                        provider = st.session_state.get("llm_provider", "rule-based")
                        if provider == "openai" and st.session_state.get("openai_api_key"):
                            recs = _gen_recommendations_openai(analysis, st.session_state["openai_api_key"])
                        elif provider == "gemini" and st.session_state.get("gemini_api_key"):
                            recs = _gen_recommendations_gemini(analysis, st.session_state["gemini_api_key"])
                        elif provider == "nvidia" and st.session_state.get("nvidia_api_key"):
                            recs = _gen_recommendations_nvidia(
                                analysis,
                                st.session_state["nvidia_api_key"],
                                st.session_state["nvidia_model_id_current"],
                            )
                        else:
                            recs = generate_recommendations(analysis)
                        if analysis.get("market_context"):
                            recs = _append_market_context_snapshot(
                                recs,
                                analysis["market_context"],
                            )
                        
                        st.session_state["recommendations"] = recs
                        st.session_state["analysis"] = analysis
                        st.success("✅ Recommendations generated!")
                        if analysis.get("market_context"):
                            st.caption(
                                "Latest World Bank context for "
                                f"{analysis['market_context']['country']} was included "
                                "with observation years and source links."
                            )
                
                # Export section
                if "recommendations" in st.session_state:
                    st.divider()
                    st.subheader("📤 Export Options")
                    
                    export_name = st.text_input("Export Name", value="business_analysis", help="Name for your exported files")
                    try:
                        export_file_stem = sanitize_export_name(export_name)
                    except ValueError as exc:
                        export_file_stem = ""
                        st.error(str(exc))
                    
                    # PowerPoint Export
                    if st.button("📊 Export to PowerPoint", use_container_width=True, help="Create professional presentation", disabled=not export_file_stem):
                        try:
                            analysis = st.session_state["analysis"]
                            recommendations = st.session_state["recommendations"]
                            ppt_context = None
                            if "competitor_data" in st.session_state:
                                comp_df = st.session_state["competitor_data"]
                                numeric_cols = comp_df.select_dtypes(include=[np.number]).columns.tolist()
                                metric_name = "market_share" if "market_share" in numeric_cols else (numeric_cols[0] if numeric_cols else None)
                                ppt_context = {}
                                if "name" in comp_df.columns and metric_name:
                                    top_rows = comp_df.nlargest(min(10, len(comp_df)), metric_name)
                                    ppt_context["name_col"] = "name"
                                    ppt_context["metric"] = metric_name
                                    ppt_context["topN"] = top_rows.to_dict("records")
                                if "market_share" in comp_df.columns:
                                    share_rows = comp_df.nlargest(min(8, len(comp_df)), "market_share")
                                    ppt_context["market_share_pie"] = [
                                        (str(row["name"]), float(row["market_share"]))
                                        for _, row in share_rows.iterrows()
                                        if "name" in row
                                    ]
                                    hhi = float((comp_df["market_share"] ** 2).sum())
                                    ppt_context["hhi"] = hhi
                                    ppt_context["hhi_conc"] = (
                                        "Highly concentrated" if hhi > 2500
                                        else "Moderately concentrated" if hhi > 1500
                                        else "Fragmented market"
                                    )
                                if {"market_share", "growth", "revenue"}.issubset(comp_df.columns):
                                    ppt_context["positioning"] = {
                                        "x_metric": "Market Share (%)",
                                        "y_metric": "Growth Rate (%)",
                                        "size_metric": "Revenue",
                                        "points": [
                                            {
                                                "name": str(row["name"]),
                                                "x": float(row["market_share"]),
                                                "y": float(row["growth"]),
                                                "size": float(row["revenue"]),
                                            }
                                            for _, row in comp_df.iterrows()
                                        ],
                                    }
                            output_path = export_to_ppt(export_file_stem, analysis, recommendations, context=ppt_context)
                            st.success(f"✅ **PowerPoint Created!** \n📁 {output_path}")
                            
                            # Download button
                            with open(output_path, "rb") as f:
                                st.download_button(
                                    "📥 Download PPT File",
                                    data=f.read(),
                                    file_name=f"{export_file_stem}.pptx",
                                    mime="application/vnd.openxmlformats-officedocument.presentationml.presentation",
                                    use_container_width=True
                                )
                        except Exception as e:
                            st.error(f"❌ Export failed: {e}")
                            st.info("💡 Try using a simpler export name without special characters")
                    
                    # Markdown Export
                    if st.button("📄 Download Markdown Report", use_container_width=True, help="Get text-based report", disabled=not export_file_stem):
                        recommendations = st.session_state["recommendations"]
                        st.download_button(
                            "📥 Download MD File",
                            data=recommendations,
                            file_name=f"{export_file_stem}.md",
                            mime="text/markdown",
                            use_container_width=True
                        )
                    
                    # JSON Export
                    if st.button("📋 Download Analysis JSON", use_container_width=True, help="Get raw analysis data", disabled=not export_file_stem):
                        analysis_json = json.dumps(st.session_state["analysis"], indent=2, default=str)
                        st.download_button(
                            "📥 Download JSON File",
                            data=analysis_json,
                            file_name=f"{export_file_stem}_data.json",
                            mime="application/json",
                            use_container_width=True
                        )
            
            with col1:
                if "recommendations" in st.session_state:
                    st.markdown("### 📋 Strategic Recommendations")
                    st.markdown(st.session_state["recommendations"])
                    
                    # Quick insights
                    st.divider()
                    st.subheader("🎯 Quick Insights")
                    
                    insights = []
                    if "profit_analysis" in st.session_state:
                        profit = st.session_state["profit_analysis"]
                        margin = profit.get("gross_margin_pct", 0)
                        if margin > 30:
                            insights.append("💰 **Strong unit economics** - High profit margins indicate healthy business model")
                        elif margin > 15:
                            insights.append("📈 **Moderate profitability** - Room for margin improvement through cost optimization")
                        else:
                            insights.append("⚠️ **Margin pressure** - Focus on pricing strategy or cost reduction")
                    
                    if "tam_analysis" in st.session_state:
                        tam = st.session_state["tam_analysis"]
                        yearly_tam = tam.get("tam_yearly_inr", 0) / 10000000  # Convert to crores
                        if yearly_tam > 1000:
                            insights.append("🎯 **Large market opportunity** - Significant revenue potential")
                        elif yearly_tam > 100:
                            insights.append("📊 **Substantial market** - Good growth potential")
                        else:
                            insights.append("🔍 **Niche market** - Focus on market share capture")
                    
                    if "competitor_data" in st.session_state:
                        df = st.session_state["competitor_data"]
                        if "market_share" in df.columns:
                            hhi = (df["market_share"] ** 2).sum()
                            if hhi > 2500:
                                insights.append("🏰 **Concentrated market** - High barriers to entry, focus on differentiation")
                            elif hhi > 1500:
                                insights.append("⚖️ **Balanced competition** - Opportunities for strategic positioning")
                            else:
                                insights.append("🌊 **Fragmented market** - Multiple entry strategies possible")
                    
                    for insight in insights:
                        st.write(insight)
                        
                else:
                    st.info("👆 **Click 'Generate Recommendations' to create strategic insights**")
                    st.markdown("### 🎯 What You'll Get:")
                    st.write("• **Executive Summary** - Key findings and recommendations")
                    st.write("• **Strategic Options** - 4-5 actionable strategies")
                    st.write("• **Risk Analysis** - Potential challenges and mitigation")
                    st.write("• **Implementation Plan** - 30-60-90 day roadmap")
                    st.write("• **Success Metrics** - KPIs to track progress")
                    st.write("• **Financial Projections** - Revenue and cost implications")
    
    with tab5:
        st.header("📈 Advanced Analytics")
        
        # Check if we have data for advanced analytics
        has_financial_data = "profit_analysis" in st.session_state
        has_competitor_data = "competitor_data" in st.session_state
        has_tam_data = "tam_analysis" in st.session_state
        
        if not (has_financial_data or has_competitor_data or has_tam_data):
            st.warning("⚠️ **Run analyses first to unlock advanced analytics**")
            st.info("💡 Complete financial analysis and competitor analysis to see advanced visualizations and insights")
        else:
            # Financial Performance Dashboard
            if has_financial_data:
                st.subheader("💰 Financial Performance Dashboard")
                profit_data = st.session_state["profit_analysis"]
                
                # Key metrics in a dashboard layout
                col1, col2, col3, col4, col5 = st.columns(5)
                with col1:
                    st.metric(
                        "Revenue", 
                        f"₹{profit_data['revenue']:,.0f}",
                        delta=f"{profit_data['gross_margin_pct']:.1f}% margin"
                    )
                with col2:
                    st.metric(
                        "Gross Profit", 
                        f"₹{profit_data['gross_profit']:,.0f}",
                        delta="Monthly"
                    )
                with col3:
                    st.metric(
                        "Profit after Fixed Costs",
                        f"₹{profit_data['profit_after_fixed_costs']:,.0f}",
                        delta="Monthly",
                    )
                with col4:
                    st.metric(
                        "Breakeven Volume", 
                        f"{profit_data.get('breakeven_volume', 0):,.0f}",
                        delta="Units/month"
                    )
                with col5:
                    margin_pct = profit_data['gross_margin_pct']
                    margin_status = "↗️" if margin_pct > 25 else "→" if margin_pct > 15 else "↘️"
                    st.metric(
                        "Margin Health", 
                        f"{margin_pct:.1f}%",
                        delta=margin_status
                    )
                
                # Profitability Analysis Chart
                st.subheader("📊 Profitability Breakdown")
                
                # Create waterfall-style data
                revenue = profit_data['revenue']
                var_costs = profit_data.get('variable_cost_total', revenue * 0.6)
                fixed_costs = profit_data.get('fixed_cost', revenue * 0.2)
                gross_profit = profit_data['gross_profit']
                profit_after_fixed_costs = profit_data['profit_after_fixed_costs']
                
                # Create a simple bar chart showing cost breakdown
                breakdown_data = pd.DataFrame({
                    'Category': [
                        'Revenue',
                        'Variable Costs',
                        'Gross Profit',
                        'Fixed Costs',
                        'Profit after Fixed Costs',
                    ],
                    'Amount': [
                        revenue,
                        -var_costs,
                        gross_profit,
                        -fixed_costs,
                        profit_after_fixed_costs,
                    ],
                    'Color': ['#2E8B57', '#DC143C', '#32CD32', '#FF6347', '#2E8B57']
                })
                
                fig = px.bar(
                    breakdown_data, 
                    x='Category', 
                    y='Amount',
                    color='Color',
                    color_discrete_map={color: color for color in breakdown_data['Color']},
                    title="Financial Breakdown (₹)"
                )
                fig.update_layout(showlegend=False, height=400)
                st.plotly_chart(fig, use_container_width=True)
            
            # Market Analysis Dashboard
            if has_tam_data:
                st.subheader("🎯 Market Opportunity Analysis")
                tam_data = st.session_state["tam_analysis"]
                
                col1, col2 = st.columns(2)
                with col1:
                    yearly_tam_cr = tam_data['tam_yearly_inr'] / 10000000
                    st.metric(
                        "Total Addressable Market", 
                        f"₹{yearly_tam_cr:,.0f} Cr",
                        delta="Yearly potential"
                    )
                with col2:
                    if has_financial_data:
                        current_revenue = profit_data['revenue'] * 12  # Yearly
                        st.metric(
                            "Current Market Share", 
                            f"{(current_revenue / tam_data['tam_yearly_inr'] * 100):.2f}%"
                            if tam_data['tam_yearly_inr'] > 0 else "N/A",
                            delta="Of total TAM"
                        )
                
                # TAM Visualization
                if has_financial_data:
                    current_yearly = profit_data['revenue'] * 12
                    remaining_tam = max(0, tam_data['tam_yearly_inr'] - current_yearly)
                    
                    tam_viz_data = pd.DataFrame({
                        'Segment': ['Current Business', 'Remaining Opportunity'],
                        'Value': [current_yearly, remaining_tam],
                        'Color': ['#4CAF50', '#E0E0E0']
                    })
                    
                    fig = px.pie(
                        tam_viz_data, 
                        values='Value', 
                        names='Segment',
                        title="Market Share vs Opportunity",
                        color_discrete_map={'Current Business': '#4CAF50', 'Remaining Opportunity': '#E0E0E0'}
                    )
                    st.plotly_chart(fig, use_container_width=True)
            
            # Competitive Intelligence Dashboard
            if has_competitor_data:
                st.subheader("🏆 Competitive Intelligence")
                comp_data = st.session_state["competitor_data"]
                
                if "market_share" in comp_data.columns:
                    # Market concentration analysis
                    hhi = (comp_data["market_share"] ** 2).sum()
                    top_3_share = comp_data.nlargest(3, "market_share")["market_share"].sum()
                    
                    col1, col2, col3 = st.columns(3)
                    with col1:
                        concentration = "High" if hhi > 2500 else "Medium" if hhi > 1500 else "Low"
                        st.metric("Market Concentration", concentration, delta=f"HHI: {hhi:.0f}")
                    with col2:
                        st.metric("Top 3 Market Share", f"{top_3_share:.1f}%", delta="Combined")
                    with col3:
                        leader = comp_data.loc[comp_data["market_share"].idxmax(), "name"]
                        leader_share = comp_data["market_share"].max()
                        st.metric("Market Leader", leader, delta=f"{leader_share:.1f}%")
                    
                    # Competitive positioning chart
                    if "growth" in comp_data.columns and "revenue" in comp_data.columns:
                        st.subheader("📈 Competitive Positioning Matrix")
                        
                        fig = px.scatter(
                            comp_data,
                            x="market_share",
                            y="growth",
                            size="revenue",
                            hover_name="name",
                            title="Market Share vs Growth Rate",
                            labels={
                                "market_share": "Market Share (%)",
                                "growth": "Growth Rate (%)",
                                "revenue": "Revenue (₹)"
                            }
                        )
                        
                        # Add quadrant lines
                        avg_share = comp_data["market_share"].mean()
                        avg_growth = comp_data["growth"].mean()
                        
                        fig.add_hline(y=avg_growth, line_dash="dash", line_color="gray", opacity=0.5)
                        fig.add_vline(x=avg_share, line_dash="dash", line_color="gray", opacity=0.5)
                        
                        # Add quadrant labels
                        fig.add_annotation(x=avg_share*1.5, y=avg_growth*1.5, text="Stars", showarrow=False, font=dict(size=12, color="green"))
                        fig.add_annotation(x=avg_share*0.5, y=avg_growth*1.5, text="Question Marks", showarrow=False, font=dict(size=12, color="orange"))
                        fig.add_annotation(x=avg_share*1.5, y=avg_growth*0.5, text="Cash Cows", showarrow=False, font=dict(size=12, color="blue"))
                        fig.add_annotation(x=avg_share*0.5, y=avg_growth*0.5, text="Dogs", showarrow=False, font=dict(size=12, color="red"))
                        
                        st.plotly_chart(fig, use_container_width=True)
            
            # Risk Assessment
            st.subheader("⚠️ Risk Assessment")
            
            risk_factors = []
            if has_financial_data:
                margin = profit_data['gross_margin_pct']
                if margin < 15:
                    risk_factors.append("🔴 **Low Margins**: Gross margin below 15% indicates pricing pressure")
                elif margin < 25:
                    risk_factors.append("🟡 **Moderate Margins**: Room for improvement in cost structure")
                else:
                    risk_factors.append("🟢 **Healthy Margins**: Strong unit economics")
            
            if has_competitor_data and "market_share" in comp_data.columns:
                if hhi > 2500:
                    risk_factors.append("🔴 **High Market Concentration**: Dominated by few players, high entry barriers")
                elif hhi > 1500:
                    risk_factors.append("🟡 **Moderate Competition**: Balanced competitive landscape")
                else:
                    risk_factors.append("🟢 **Fragmented Market**: Multiple opportunities for differentiation")
            
            if has_tam_data and has_financial_data:
                if tam_data['tam_yearly_inr'] > 0:
                    penetration = (profit_data['revenue'] * 12 / tam_data['tam_yearly_inr']) * 100
                    if penetration > 10:
                        risk_factors.append("🟡 **High Market Penetration**: Limited room for organic growth")
                    else:
                        risk_factors.append("🟢 **Growth Opportunity**: Significant untapped market potential")
                else:
                    risk_factors.append("⚪ **Market Size Unavailable**: TAM is zero; validate the market assumptions")
            
            for risk in risk_factors:
                st.write(risk)
            
            if not risk_factors:
                st.info("Complete more analyses to see risk assessment")
    
    with tab6:
        st.header("🎯 Scenario Planning")
        
        st.subheader("📊 Scenario Comparison")
        
        # Create multiple scenarios for comparison
        if "profit_analysis" in st.session_state:
            st.write("**Compare different business scenarios:**")
            
            base_data = st.session_state["profit_analysis"]
            base_revenue = base_data['revenue']
            base_margin = base_data['gross_margin_pct']
            fixed_cost = base_data.get("fixed_cost", 0)
            
            # Scenario inputs
            col1, col2, col3 = st.columns(3)
            
            with col1:
                st.subheader("🎯 Optimistic Scenario")
                opt_revenue_growth = st.slider("Revenue Growth %", 0, 100, 25, key="opt_rev")
                opt_margin_improvement = st.slider("Margin Improvement %", 0, 20, 5, key="opt_margin")
                
                opt_revenue = base_revenue * (1 + opt_revenue_growth/100)
                opt_margin = base_margin + opt_margin_improvement
                opt_profit = opt_revenue * (opt_margin/100) - fixed_cost
                
                st.metric("Revenue", f"₹{opt_revenue:,.0f}", delta=f"+{opt_revenue_growth}%")
                st.metric("Margin", f"{opt_margin:.1f}%", delta=f"+{opt_margin_improvement}%")
                st.metric("Profit after Fixed Costs", f"₹{opt_profit:,.0f}")
            
            with col2:
                st.subheader("📊 Base Scenario")
                st.metric("Revenue", f"₹{base_revenue:,.0f}", delta="Current")
                st.metric("Margin", f"{base_margin:.1f}%", delta="Current")
                st.metric(
                    "Profit after Fixed Costs",
                    f"₹{base_data['profit_after_fixed_costs']:,.0f}",
                )
            
            with col3:
                st.subheader("⚠️ Pessimistic Scenario")
                pess_revenue_decline = st.slider("Revenue Decline %", 0, 50, 15, key="pess_rev")
                pess_margin_decline = st.slider("Margin Decline %", 0, 15, 3, key="pess_margin")
                
                pess_revenue = base_revenue * (1 - pess_revenue_decline/100)
                pess_margin = max(0, base_margin - pess_margin_decline)
                pess_profit = pess_revenue * (pess_margin/100) - fixed_cost
                
                st.metric("Revenue", f"₹{pess_revenue:,.0f}", delta=f"-{pess_revenue_decline}%")
                st.metric("Margin", f"{pess_margin:.1f}%", delta=f"-{pess_margin_decline}%")
                st.metric("Profit after Fixed Costs", f"₹{pess_profit:,.0f}")
            
            # Scenario comparison chart
            st.subheader("📈 Scenario Comparison")
            
            scenario_data = pd.DataFrame({
                'Scenario': ['Pessimistic', 'Base', 'Optimistic'],
                'Revenue': [pess_revenue, base_revenue, opt_revenue],
                'Profit after Fixed Costs': [
                    pess_profit,
                    base_data['profit_after_fixed_costs'],
                    opt_profit,
                ],
                'Margin': [pess_margin, base_margin, opt_margin]
            })
            
            # Revenue comparison
            fig1 = px.bar(
                scenario_data, 
                x='Scenario', 
                y='Revenue',
                title="Revenue Comparison Across Scenarios",
                color='Scenario',
                color_discrete_map={
                    'Pessimistic': '#FF6B6B',
                    'Base': '#4ECDC4', 
                    'Optimistic': '#45B7D1'
                }
            )
            st.plotly_chart(fig1, use_container_width=True)
            
            # Profit comparison
            fig2 = px.bar(
                scenario_data, 
                x='Scenario', 
                y='Profit after Fixed Costs',
                title="Profit after Fixed Costs Across Scenarios",
                color='Scenario',
                color_discrete_map={
                    'Pessimistic': '#FF6B6B',
                    'Base': '#4ECDC4', 
                    'Optimistic': '#45B7D1'
                }
            )
            st.plotly_chart(fig2, use_container_width=True)
            
            # Sensitivity Analysis
            st.subheader("🎛️ Sensitivity Analysis")
            st.write("**How sensitive is profit to key variables?**")
            
            # Price sensitivity
            price_changes = np.arange(-20, 21, 5)
            current_price = base_data.get("price", st.session_state.get("sample_price", 100))
            current_volume = base_data.get("volume", st.session_state.get("sample_volume", 1000))
            current_var_cost = base_data.get("variable_cost_per_unit", st.session_state.get("sample_var_cost", 50))
            fixed_cost = base_data.get("fixed_cost", 0)
            
            price_sensitivity = []
            for change in price_changes:
                new_price = current_price * (1 + change/100)
                new_profit = (new_price - current_var_cost) * current_volume - fixed_cost
                price_sensitivity.append({
                    'Price Change (%)': change,
                    'Profit': new_profit
                })
            
            sensitivity_df = pd.DataFrame(price_sensitivity)
            
            fig3 = px.line(
                sensitivity_df,
                x='Price Change (%)',
                y='Profit',
                title="Profit Sensitivity to Price Changes",
                markers=True
            )
            fig3.add_vline(x=0, line_dash="dash", line_color="red", opacity=0.7)
            st.plotly_chart(fig3, use_container_width=True)
            
        else:
            st.info("💡 **Complete financial analysis first** to unlock scenario planning features")
            st.write("Scenario planning will help you:")
            st.write("• Compare optimistic, base, and pessimistic scenarios")
            st.write("• Analyze sensitivity to key variables")
            st.write("• Plan for different market conditions")
            st.write("• Make data-driven strategic decisions")
    
    with tab7:
        st.header("📊 Executive Dashboard")
        
        # Executive Summary Section
        st.subheader("📊 Executive Summary")
        
        # Check if there is analysis data for the executive dashboard
        has_financial_data = "profit_analysis" in st.session_state
        has_competitor_data = "competitor_data" in st.session_state
        has_tam_data = "tam_analysis" in st.session_state
        
        if not (has_financial_data or has_competitor_data or has_tam_data):
            st.warning("⚠️ **Run an analysis or load a scenario to populate this dashboard**")
            st.info("💡 Use the sidebar to load a business scenario and run analyses")
            st.caption("This dashboard uses the values and assumptions entered in this session; it does not fetch live market data.")
        else:
            # Business Health Score
            st.subheader("🎯 Business Health Score")
            
            # Calculate composite business health score
            health_score = 0
            score_components = []
            
            if has_financial_data:
                profit_data = st.session_state["profit_analysis"]
                margin = profit_data['gross_margin_pct']
                
                # Margin health (0-40 points)
                if margin > 30:
                    margin_score = 40
                    margin_status = "Excellent"
                elif margin > 20:
                    margin_score = 30
                    margin_status = "Good"
                elif margin > 15:
                    margin_score = 25
                    margin_status = "Fair"
                else:
                    margin_score = 10
                    margin_status = "Poor"
                
                health_score += margin_score
                score_components.append(f"Profitability: {margin_status} ({margin_score}/40)")
            
            if has_tam_data and has_financial_data:
                tam_data = st.session_state["tam_analysis"]
                profit_data = st.session_state["profit_analysis"]
                
                if tam_data['tam_yearly_inr'] > 0:
                    current_revenue = profit_data['revenue'] * 12
                    market_penetration = (current_revenue / tam_data['tam_yearly_inr']) * 100

                    if market_penetration < 5:
                        opportunity_score = 30
                        opportunity_status = "High Growth Potential"
                    elif market_penetration < 15:
                        opportunity_score = 20
                        opportunity_status = "Moderate Growth"
                    else:
                        opportunity_score = 10
                        opportunity_status = "Market Mature"

                    health_score += opportunity_score
                    score_components.append(f"Market Opportunity: {opportunity_status} ({opportunity_score}/30)")
                else:
                    score_components.append("Market Opportunity: unavailable because TAM is zero")
            
            if has_competitor_data:
                comp_data = st.session_state["competitor_data"]
                if "market_share" in comp_data.columns:
                    hhi = (comp_data["market_share"] ** 2).sum()
                    
                    # Competitive position (0-30 points)
                    if hhi < 1500:
                        comp_score = 30
                        comp_status = "Fragmented Market"
                    elif hhi < 2500:
                        comp_score = 20
                        comp_status = "Competitive Market"
                    else:
                        comp_score = 10
                        comp_status = "Concentrated Market"
                    
                    health_score += comp_score
                    score_components.append(f"Competition: {comp_status} ({comp_score}/30)")
            
            # Display health score
            max_score = 100
            health_percentage = (health_score / max_score) * 100
            
            col1, col2, col3, col4 = st.columns(4)
            with col1:
                if health_percentage >= 80:
                    st.metric("Business Health", f"{health_percentage:.0f}/100", delta="🟢 Excellent")
                elif health_percentage >= 60:
                    st.metric("Business Health", f"{health_percentage:.0f}/100", delta="🟡 Good")
                else:
                    st.metric("Business Health", f"{health_percentage:.0f}/100", delta="🔴 Needs Attention")
            
            with col2:
                if has_financial_data:
                    revenue_cr = profit_data['revenue'] * 12 / 10000000  # Convert to crores
                    st.metric("Annual Revenue", f"₹{revenue_cr:.1f} Cr", delta="Projected")
            
            with col3:
                if has_tam_data:
                    tam_cr = tam_data['tam_yearly_inr'] / 10000000
                    st.metric("Market Size", f"₹{tam_cr:.0f} Cr", delta="TAM")
            
            with col4:
                if has_competitor_data and "market_share" in comp_data.columns:
                    leader = comp_data.loc[comp_data["market_share"].idxmax(), "name"]
                    st.metric("Market Leader", leader, delta=f"{comp_data['market_share'].max():.1f}%")
            
            # Health score breakdown
            with st.expander("📊 Health Score Breakdown", expanded=False):
                for component in score_components:
                    st.write(f"• {component}")
            
            # Key Performance Indicators
            st.subheader("📈 Key Performance Indicators")
            
            if has_financial_data:
                profit_data = st.session_state["profit_analysis"]
                
                # Financial KPIs
                st.markdown("**💰 Financial Performance**")
                kpi_col1, kpi_col2, kpi_col3, kpi_col4 = st.columns(4)
                
                with kpi_col1:
                    st.metric("Gross Margin", f"{profit_data['gross_margin_pct']:.1f}%")
                    st.caption("Industry Avg: 25%")
                
                with kpi_col2:
                    revenue = profit_data['revenue']
                    profit = profit_data['profit_after_fixed_costs']
                    st.metric("Monthly Profit after Fixed Costs", f"₹{profit:,.0f}")
                    st.caption(f"Revenue: ₹{revenue:,.0f}")
                
                with kpi_col3:
                    breakeven = profit_data.get('breakeven_volume', 0)
                    st.metric("Breakeven Volume", f"{breakeven:,.0f}")
                    st.caption("Units per month")
                
                with kpi_col4:
                    # Calculate unit economics
                    price = st.session_state.get("sample_price", 100)
                    var_cost = st.session_state.get("sample_var_cost", 50)
                    unit_profit = price - var_cost
                    st.metric("Unit Economics", f"₹{unit_profit:.0f}")
                    st.caption("Profit per unit")
            
            # Market Intelligence
            if has_tam_data:
                st.markdown("**🎯 Market Intelligence**")
                tam_data = st.session_state["tam_analysis"]
                
                market_col1, market_col2, market_col3, market_col4 = st.columns(4)
                
                with market_col1:
                    penetration = st.session_state.get("sample_penetration", 10)
                    st.metric("Market Penetration", f"{penetration:.1f}%")
                    st.caption("Current capture rate")
                
                with market_col2:
                    if has_financial_data:
                        current_share = (
                            (profit_data['revenue'] * 12 / tam_data['tam_yearly_inr']) * 100
                            if tam_data['tam_yearly_inr'] > 0 else None
                        )
                        st.metric("Market Share", f"{current_share:.2f}%" if current_share is not None else "N/A")
                        st.caption("Of total TAM")
                
                with market_col3:
                    tam_monthly_cr = tam_data['tam_monthly_inr'] / 10000000
                    st.metric("Monthly TAM", f"₹{tam_monthly_cr:.1f} Cr")
                    st.caption("Market opportunity")
                
                with market_col4:
                    # Calculate growth potential
                    if has_financial_data:
                        current_revenue = profit_data['revenue'] * 12
                        remaining_tam = max(0, tam_data['tam_yearly_inr'] - current_revenue)
                        growth_potential = remaining_tam / current_revenue if current_revenue > 0 else None
                        st.metric("Growth Potential", f"{growth_potential:.0f}x" if growth_potential is not None else "N/A")
                        st.caption("Remaining opportunity")
            
            # Competitive Intelligence
            if has_competitor_data:
                st.markdown("**🏆 Competitive Intelligence**")
                comp_data = st.session_state["competitor_data"]
                
                comp_col1, comp_col2, comp_col3, comp_col4 = st.columns(4)
                
                with comp_col1:
                    if "market_share" in comp_data.columns:
                        hhi = (comp_data["market_share"] ** 2).sum()
                        st.metric("Market HHI", f"{hhi:.0f}")
                        concentration = "High" if hhi > 2500 else "Medium" if hhi > 1500 else "Low"
                        st.caption(f"{concentration} concentration")
                
                with comp_col2:
                    if "market_share" in comp_data.columns:
                        top_3 = comp_data.nlargest(3, "market_share")["market_share"].sum()
                        st.metric("Top 3 Share", f"{top_3:.1f}%")
                        st.caption("Market dominance")
                
                with comp_col3:
                    if "growth" in comp_data.columns:
                        avg_growth = comp_data["growth"].mean()
                        st.metric("Industry Growth", f"{avg_growth:.1f}%")
                        st.caption("Average rate")
                
                with comp_col4:
                    competitors_count = len(comp_data)
                    st.metric("Active Players", f"{competitors_count}")
                    st.caption("Market participants")
            
            # Strategic Recommendations Summary
            st.subheader("🎯 Strategic Priorities")
            
            priorities = []
            
            if has_financial_data:
                margin = profit_data['gross_margin_pct']
                if margin < 20:
                    priorities.append("🔴 **Urgent:** Improve profit margins through pricing or cost optimization")
                elif margin < 30:
                    priorities.append("🟡 **Important:** Optimize cost structure for better margins")
                else:
                    priorities.append("🟢 **Maintain:** Strong profitability, focus on growth")
            
            if has_tam_data and has_financial_data:
                if tam_data['tam_yearly_inr'] <= 0:
                    priorities.append("⚪ **Validate:** TAM is zero; review the market-size inputs")
                else:
                    penetration = (profit_data['revenue'] * 12 / tam_data['tam_yearly_inr']) * 100
                    if penetration < 5:
                        priorities.append("🟢 **Opportunity:** Significant market expansion potential")
                    elif penetration < 15:
                        priorities.append("🟡 **Growth:** Moderate expansion opportunities available")
                    else:
                        priorities.append("🔴 **Challenge:** Market saturation, consider new segments")
            
            if has_competitor_data and "market_share" in comp_data.columns:
                hhi = (comp_data["market_share"] ** 2).sum()
                if hhi > 2500:
                    priorities.append("🔴 **Strategic:** High competition, focus on differentiation")
                elif hhi > 1500:
                    priorities.append("🟡 **Tactical:** Balanced competition, strategic positioning needed")
                else:
                    priorities.append("🟢 **Advantage:** Fragmented market, multiple growth strategies viable")
            
            for priority in priorities:
                st.write(priority)
            
            if not priorities:
                st.info("Complete more analyses to see strategic priorities")
            
            # ROI Calculator
            st.subheader("💰 ROI Calculator")
            
            col1, col2 = st.columns(2)
            
            with col1:
                st.markdown("**Investment Scenario**")
                investment_amount = st.number_input("Investment Amount (₹)", value=10000000, min_value=0, step=1000000)
                investment_period = st.selectbox("Investment Period", ["6 months", "1 year", "2 years", "3 years"])
                expected_growth = st.slider("Expected Revenue Growth %", 0, 100, 25)
            
            with col2:
                if has_financial_data:
                    current_revenue = profit_data['revenue'] * 12
                    current_profit = profit_data['profit_after_fixed_costs'] * 12
                    
                    # Calculate ROI
                    new_revenue = current_revenue * (1 + expected_growth/100)
                    additional_revenue = new_revenue - current_revenue
                    margin_rate = profit_data['gross_margin_pct'] / 100
                    additional_profit = additional_revenue * margin_rate
                    
                    period_multiplier = {"6 months": 0.5, "1 year": 1, "2 years": 2, "3 years": 3}[investment_period]
                    total_additional_profit = additional_profit * period_multiplier
                    
                    roi = (
                        ((total_additional_profit - investment_amount) / investment_amount) * 100
                        if investment_amount > 0 else None
                    )
                    payback_months = investment_amount / (additional_profit / 12) if additional_profit > 0 else None
                    
                    st.metric("Projected ROI", f"{roi:.1f}%" if roi is not None else "N/A for zero investment", delta=f"{investment_period}")
                    st.metric("Payback Period", f"{payback_months:.1f} months" if payback_months is not None else "N/A")
                    st.metric("Additional Profit", f"₹{additional_profit:,.0f}", delta="Annual")
                else:
                    st.info("Complete financial analysis to see ROI calculations")
    
    with tab8:
        st.header("📊 Industry Benchmarks")
        
        # Industry benchmarking system
        st.subheader("🎯 Industry Performance Benchmarks")
        
        # Industry selector
        industry_options = [
            "Food Delivery", "E-commerce", "SaaS", "Fintech"
        ]
        
        selected_industry = st.selectbox("Select Industry for Benchmarking", industry_options)
        st.caption("Benchmark figures below are illustrative and are not linked to a live or independently sourced dataset.")
        
        # Define comprehensive industry benchmarks
        industry_benchmarks = {
            "Food Delivery": {
                "gross_margin": {"excellent": 35, "good": 25, "average": 18, "poor": 12},
                "customer_acquisition_cost": {"excellent": 150, "good": 250, "average": 400, "poor": 600},
                "order_frequency": {"excellent": 8, "good": 5, "average": 3, "poor": 1.5},
                "market_penetration": {"excellent": 20, "good": 12, "average": 8, "poor": 4},
                "delivery_time": {"excellent": 25, "good": 35, "average": 45, "poor": 60},
                "customer_retention": {"excellent": 85, "good": 70, "average": 55, "poor": 35}
            },
            "E-commerce": {
                "gross_margin": {"excellent": 45, "good": 35, "average": 25, "poor": 15},
                "conversion_rate": {"excellent": 5, "good": 3, "average": 2, "poor": 1},
                "cart_abandonment": {"excellent": 60, "good": 70, "average": 80, "poor": 90},
                "return_rate": {"excellent": 8, "good": 15, "average": 25, "poor": 40},
                "customer_lifetime_value": {"excellent": 500, "good": 300, "average": 200, "poor": 100},
                "market_penetration": {"excellent": 15, "good": 10, "average": 6, "poor": 3}
            },
            "SaaS": {
                "gross_margin": {"excellent": 85, "good": 75, "average": 65, "poor": 50},
                "monthly_churn": {"excellent": 2, "good": 5, "average": 8, "poor": 15},
                "customer_acquisition_cost": {"excellent": 500, "good": 1000, "average": 2000, "poor": 4000},
                "ltv_cac_ratio": {"excellent": 5, "good": 3.5, "average": 2.5, "poor": 1.5},
                "net_revenue_retention": {"excellent": 120, "good": 110, "average": 100, "poor": 85},
                "market_penetration": {"excellent": 25, "good": 15, "average": 8, "poor": 3}
            },
            "Fintech": {
                "gross_margin": {"excellent": 70, "good": 55, "average": 40, "poor": 25},
                "transaction_volume": {"excellent": 1000000, "good": 500000, "average": 200000, "poor": 50000},
                "user_engagement": {"excellent": 25, "good": 15, "average": 8, "poor": 3},
                "compliance_score": {"excellent": 98, "good": 95, "average": 90, "poor": 80},
                "fraud_rate": {"excellent": 0.1, "good": 0.3, "average": 0.8, "poor": 2.0},
                "market_penetration": {"excellent": 30, "good": 18, "average": 10, "poor": 4}
            }
        }
        
        # Get benchmarks for selected industry
        if selected_industry in ["Food Delivery", "E-commerce", "SaaS", "Fintech"]:
            benchmarks = industry_benchmarks[selected_industry]
            
            st.subheader(f"📈 {selected_industry} Industry Benchmarks")
            
            # Display benchmarks in a structured way
            col1, col2 = st.columns(2)
            
            with col1:
                st.markdown("**📊 Performance Metrics**")
                
                for metric, values in list(benchmarks.items())[:3]:
                    metric_name = metric.replace("_", " ").title()
                    
                    # Create a visual benchmark scale
                    st.markdown(f"**{metric_name}**")
                    
                    benchmark_col1, benchmark_col2, benchmark_col3, benchmark_col4 = st.columns(4)
                    
                    with benchmark_col1:
                        st.metric("🟢 Excellent", f"{values['excellent']}")
                    with benchmark_col2:
                        st.metric("🔵 Good", f"{values['good']}")
                    with benchmark_col3:
                        st.metric("🟡 Average", f"{values['average']}")
                    with benchmark_col4:
                        st.metric("🔴 Poor", f"{values['poor']}")
                    
                    st.divider()
            
            with col2:
                st.markdown("**📊 Additional Metrics**")
                
                for metric, values in list(benchmarks.items())[3:]:
                    metric_name = metric.replace("_", " ").title()
                    
                    st.markdown(f"**{metric_name}**")
                    
                    benchmark_col1, benchmark_col2, benchmark_col3, benchmark_col4 = st.columns(4)
                    
                    with benchmark_col1:
                        st.metric("🟢 Excellent", f"{values['excellent']}")
                    with benchmark_col2:
                        st.metric("🔵 Good", f"{values['good']}")
                    with benchmark_col3:
                        st.metric("🟡 Average", f"{values['average']}")
                    with benchmark_col4:
                        st.metric("🔴 Poor", f"{values['poor']}")
                    
                    st.divider()
            
            # Performance comparison if we have data
            if "profit_analysis" in st.session_state:
                st.subheader("🎯 Your Performance vs Industry")
                
                profit_data = st.session_state["profit_analysis"]
                your_margin = profit_data['gross_margin_pct']
                
                # Compare gross margin
                margin_benchmarks = benchmarks["gross_margin"]
                
                if your_margin >= margin_benchmarks["excellent"]:
                    performance = "🟢 Excellent"
                    advice = "Outstanding performance! Maintain competitive advantage."
                elif your_margin >= margin_benchmarks["good"]:
                    performance = "🔵 Good"
                    advice = "Strong performance. Look for optimization opportunities."
                elif your_margin >= margin_benchmarks["average"]:
                    performance = "🟡 Average"
                    advice = "Room for improvement. Focus on cost optimization."
                else:
                    performance = "🔴 Below Average"
                    advice = "Urgent attention needed. Review pricing and cost structure."
                
                col1, col2 = st.columns(2)
                with col1:
                    st.metric("Your Gross Margin", f"{your_margin:.1f}%", delta=performance)
                with col2:
                    st.info(f"💡 **Recommendation:** {advice}")
        
        else:
            st.info(f"📊 Benchmarks for {selected_industry} coming soon! Currently available for Food Delivery, E-commerce, SaaS, and Fintech.")
        
        # Industry insights and trends
        st.subheader("📈 Industry Insights & Trends")
        st.caption("These are general prompts for analysis, not current market research.")
        
        industry_insights = {
            "Food Delivery": [
                "📈 **Growth Driver:** Quick commerce (10-15 min delivery) is the new standard",
                "💰 **Profitability Focus:** Unit economics optimization through route efficiency",
                "🎯 **Market Trend:** Expansion to Tier-2/3 cities with localized offerings",
                "⚠️ **Challenge:** Rising delivery costs and driver retention"
            ],
            "E-commerce": [
                "📈 **Growth Driver:** Social commerce and live streaming sales",
                "💰 **Profitability Focus:** Reducing return rates through AR/VR try-ons",
                "🎯 **Market Trend:** Sustainable packaging and eco-friendly products",
                "⚠️ **Challenge:** Customer acquisition costs rising across all channels"
            ],
            "SaaS": [
                "📈 **Growth Driver:** AI-powered features and automation capabilities",
                "💰 **Profitability Focus:** Product-led growth and self-service onboarding",
                "🎯 **Market Trend:** Vertical-specific solutions over horizontal platforms",
                "⚠️ **Challenge:** Increased competition leading to pricing pressure"
            ],
            "Fintech": [
                "📈 **Growth Driver:** Embedded finance and API-first solutions",
                "💰 **Profitability Focus:** Cross-selling and ecosystem monetization",
                "🎯 **Market Trend:** Regulatory compliance as competitive advantage",
                "⚠️ **Challenge:** Rising fraud rates and security concerns"
            ]
        }
        
        if selected_industry in industry_insights:
            insights = industry_insights[selected_industry]
            for insight in insights:
                st.write(insight)
        
        # Competitive benchmarking
        if "competitor_data" in st.session_state:
            st.subheader("🏆 Competitive Benchmarking")
            
            comp_data = st.session_state["competitor_data"]
            
            if "market_share" in comp_data.columns and "growth" in comp_data.columns:
                # Create competitive positioning
                fig = px.scatter(
                    comp_data,
                    x="market_share",
                    y="growth",
                    size="revenue" if "revenue" in comp_data.columns else None,
                    hover_name="name",
                    title=f"{selected_industry} Competitive Landscape",
                    labels={
                        "market_share": "Market Share (%)",
                        "growth": "Growth Rate (%)"
                    }
                )
                
                # Add industry average lines
                avg_share = comp_data["market_share"].mean()
                avg_growth = comp_data["growth"].mean()
                
                fig.add_hline(y=avg_growth, line_dash="dash", line_color="red", 
                             annotation_text=f"Industry Avg Growth: {avg_growth:.1f}%")
                fig.add_vline(x=avg_share, line_dash="dash", line_color="red",
                             annotation_text=f"Industry Avg Share: {avg_share:.1f}%")
                
                st.plotly_chart(fig, use_container_width=True)
                
                # Performance summary
                st.markdown("**📊 Competitive Analysis Summary:**")
                
                leader = comp_data.loc[comp_data["market_share"].idxmax()]
                fastest_growing = comp_data.loc[comp_data["growth"].idxmax()]
                
                summary_col1, summary_col2 = st.columns(2)
                
                with summary_col1:
                    st.write(f"🏆 **Market Leader:** {leader['name']} ({leader['market_share']:.1f}% share)")
                    st.write(f"📈 **Fastest Growing:** {fastest_growing['name']} ({fastest_growing['growth']:.1f}% growth)")
                
                with summary_col2:
                    hhi = (comp_data["market_share"] ** 2).sum()
                    concentration = "High" if hhi > 2500 else "Medium" if hhi > 1500 else "Low"
                    st.write(f"🎯 **Market Concentration:** {concentration} (HHI: {hhi:.0f})")
                    st.write(f"🔢 **Active Players:** {len(comp_data)} companies analyzed")
    
    with tab9:
        
        # Quick Start Section
        st.subheader("Quick Start (30 seconds)")
        
        with st.expander("⚡ Super Quick Demo", expanded=True):
            st.markdown("""
            **Get a complete business analysis in 4 clicks:**
            
            1. **Sidebar** → Select "Food Delivery Expansion" from the demo dropdown
            2. **Sidebar** → Click "Load Demo Scenario"
            3. **Sidebar** → Click "⚡ Run All Analyses"
            4. **Recommendations** → Click "🤖 Generate Recommendations"
            
            **Done!** You now have a professional business analysis with charts, insights, and export-ready presentation.
            """)
        
        # Detailed User Guide
        st.subheader("📖 Complete User Guide")
        
        # Overview
        with st.expander("🎯 What is the Consulting AI Agent?", expanded=False):
            st.markdown("""
            The **Consulting AI Agent** is a lightweight decision-support prototype that helps you:
            
            - **Structure complex business problems** using MECE (Mutually Exclusive, Collectively Exhaustive) frameworks
            - **Analyze financial performance** with profitability and market sizing calculations
            - **Understand competitive landscape** through market share and positioning analysis
            - **Draft recommendations** using built-in rules or an optional configured AI provider
            - **Export reports** with charts, assumptions, and strategic recommendations
            - **Plan scenarios** with sensitivity analysis and risk assessment
            
            Outputs depend on user-provided assumptions and should be reviewed before use. The app does not provide authentication, shared storage, or live market data.
            """)
        
        # Tab-by-Tab Guide
        st.subheader("📚 Tab-by-Tab Guide")
        
        with st.expander("📋 Problem Structure Tab", expanded=False):
            st.markdown("""
            **Purpose:** Structure your business problem using proven consulting frameworks
            
            **How to Use:**
            1. **Load Sample Data:** Use sidebar scenarios or enter your own problem
            2. **Problem Statement:** Describe the main business challenge (e.g., "Should we expand to new markets?")
            3. **Objective:** Define what you want to achieve (e.g., "Increase revenue by 20%")
            4. **Select Frameworks:** Choose relevant analysis frameworks from sidebar
            5. **Structure Problem:** Click button to get MECE breakdown
            
            **What You Get:**
            - Structured problem breakdown
            - Issue tree with sub-problems
            - Framework-based analysis approach
            - JSON output for reference
            
            **Tips:**
            - Be specific in problem statements
            - Use quantifiable objectives
            - Select 2-3 relevant frameworks maximum
            """)
        
        with st.expander("🧮 Financial Analysis Tab", expanded=False):
            st.markdown("""
            **Purpose:** Analyze business profitability and market opportunity
            
            **Profitability Analysis:**
            - **Price per Unit:** Average selling price
            - **Monthly Volume:** Number of units/orders sold
            - **Variable Cost:** Direct costs per unit (materials, delivery, etc.)
            - **Fixed Costs:** Monthly overhead (rent, salaries, etc.)
            
            **Market Size (TAM) Analysis:**
            - **Population:** Target market size in millions
            - **Penetration:** Expected market penetration % (be conservative: 2-15%)
            - **Orders per User:** Monthly frequency per customer
            - **Average Order Value:** Revenue per transaction
            
            **What You Get:**
            - Revenue, profit, and margin calculations
            - Breakeven analysis
            - Total Addressable Market sizing
            - Automatic insights on business health
            
            **Industry Benchmarks:**
            - **Healthy Margins:** >25% (excellent), 15-25% (good), <15% (concerning)
            - **Penetration Rates:** SaaS (10-20%), E-commerce (5-15%), Food Delivery (8-18%)
            """)
        
        with st.expander("🏢 Competitor Analysis Tab", expanded=False):
            st.markdown("""
            **Purpose:** Understand competitive landscape and market dynamics
            
            **Data Requirements:**
            Upload CSV with columns: `name`, `market_share`, `revenue`, `users`, `growth`
            
            **What You Get:**
            - Market concentration analysis (HHI calculation)
            - Market leader identification
            - Competitive insights and recommendations
            - CSV template for your own data
            
            **Market Concentration Interpretation:**
            - **HHI > 2500:** Highly concentrated (monopolistic)
            - **HHI 1500-2500:** Moderately concentrated
            - **HHI < 1500:** Competitive/fragmented market
            
            **Sample Data Available:**
            - Food Delivery (Zomato, Swiggy, Uber Eats...)
            - E-commerce Fashion (Myntra, Ajio, Amazon...)
            - SaaS B2B (Zoho, Freshworks, Chargebee...)
            """)
        
        with st.expander("📊 Recommendations Tab", expanded=False):
            st.markdown("""
            **Purpose:** Generate AI-powered strategic recommendations
            
            **Prerequisites:**
            Complete at least one analysis (Problem Structure, Financial, or Competitor)
            
            **AI Providers:**
            - **OpenAI GPT:** Advanced reasoning, detailed insights (requires API key)
            - **Google Gemini:** Fast analysis, good recommendations (requires API key)
            - **Rule-based:** Built-in logic, always available (no API key needed)
            
            **What You Get:**
            - Executive summary
            - 4-5 strategic options
            - Risk analysis and mitigation
            - 30-60-90 day implementation plan
            - Success metrics and KPIs
            - Financial implications
            
            **Export Options:**
            - **PowerPoint:** Professional presentation with charts
            - **Markdown:** Text-based report
            - **JSON:** Raw analysis data
            """)
        
        with st.expander("📈 Advanced Analytics Tab", expanded=False):
            st.markdown("""
            **Purpose:** Deep-dive analysis with advanced visualizations
            
            **Financial Performance Dashboard:**
            - Executive KPI metrics
            - Profitability breakdown charts
            - Margin health indicators
            
            **Market Opportunity Analysis:**
            - TAM visualization (current vs. remaining opportunity)
            - Market share calculations
            - Growth potential assessment
            
            **Competitive Intelligence:**
            - BCG Matrix positioning (Stars, Cash Cows, Question Marks, Dogs)
            - Market concentration analysis
            - Competitive quadrant mapping
            
            **Risk Assessment:**
            - Automated risk factor identification
            - Margin pressure analysis
            - Market penetration risks
            - Growth opportunity assessment
            
            **Requirements:** Complete Financial and/or Competitor analysis first
            """)
        
        with st.expander("🎯 Scenario Planning Tab", expanded=False):
            st.markdown("""
            **Purpose:** Model different business scenarios and conduct sensitivity analysis
            
            **Three-Scenario Modeling:**
            - **Optimistic:** Best-case revenue growth and margin improvement
            - **Base:** Current performance baseline
            - **Pessimistic:** Downside risk with revenue/margin decline
            
            **Interactive Features:**
            - Adjustable sliders for each scenario
            - Real-time metric calculations
            - Side-by-side comparison charts
            
            **Sensitivity Analysis:**
            - Price sensitivity curves
            - Profit impact visualization
            - Breakeven point analysis
            
            **Use Cases:**
            - Investment decision making
            - Risk planning and mitigation
            - Strategic option evaluation
            - Board presentation preparation
            
            **Requirements:** Complete Financial Analysis first
            """)
        
        # Sidebar Features
        st.subheader("🔧 Sidebar Features")
        
        with st.expander("📊 Demo Scenarios", expanded=False):
            st.markdown("""
            **Integrated Sample Data:** One-click loading of complete business cases
            
            **Available Scenarios:**
            1. **Food Delivery Expansion** - Tier-2 city market entry strategy
            2. **E-commerce Fashion** - Return rate reduction and margin improvement
            3. **SaaS Pricing Strategy** - Revenue optimization and customer retention
            4. **Fintech Market Entry** - Small business lending product launch
            
            **What Gets Loaded:**
            - Problem statement and objective
            - Complete financial data (pricing, costs, market size)
            - Industry-specific competitor data
            - Recommended analysis frameworks
            
            **Quick Actions:**
            - **⚡ Run All Analyses:** Auto-executes all calculations
            - **🔄 Clear All Data:** Reset everything to start fresh
            """)
        
        with st.expander("🤖 AI Configuration", expanded=False):
            st.markdown("""
            **LLM Provider Options:**
            
            **OpenAI (Recommended):**
            - Most advanced reasoning capabilities
            - Detailed strategic insights
            - Requires API key from OpenAI
            - Models: GPT-4, GPT-3.5-turbo
            
            **Google Gemini:**
            - Fast processing
            - Good analytical capabilities
            - Requires API key from Google AI
            - Model: Gemini Pro
            
            **Rule-based (Default):**
            - Always available
            - No API key required
            - Built-in business logic
            - Good for basic recommendations
            
            **Getting API Keys:**
            - OpenAI: https://platform.openai.com/api-keys
            - Google AI: https://makersuite.google.com/app/apikey
            """)
        
        # Tips and Best Practices
        st.subheader("💡 Tips & Best Practices")
        
        with st.expander("🎯 Getting the Best Results", expanded=False):
            st.markdown("""
            **Problem Structuring:**
            - Be specific and quantifiable in objectives
            - Use real business language, not generic terms
            - Focus on one main problem at a time
            
            **Financial Analysis:**
            - Use realistic, conservative estimates
            - Validate assumptions with market research
            - Consider seasonal variations in volume
            - Include all relevant costs (don't forget overhead)
            
            **Competitor Analysis:**
            - Use recent, accurate market data
            - Include both direct and indirect competitors
            - Consider market share in revenue terms, not just units
            
            **AI Recommendations:**
            - Provide complete context in problem statements
            - Use specific, measurable objectives
            - Review and customize AI outputs for your specific situation
            
            **Scenario Planning:**
            - Base scenarios on realistic assumptions
            - Consider external factors (economy, regulation, technology)
            - Use sensitivity analysis to identify key risk factors
            """)
        
        with st.expander("⚠️ Common Mistakes to Avoid", expanded=False):
            st.markdown("""
            **Data Input Errors:**
            - Don't use percentages and decimals inconsistently
            - Ensure market share data adds up to ~100%
            - Validate that revenue figures are realistic
            
            **Analysis Mistakes:**
            - Don't ignore fixed costs in profitability analysis
            - Avoid overly optimistic penetration rates (>20% is usually unrealistic)
            - Don't forget to consider competitive response to your strategies
            
            **Interpretation Errors:**
            - High margins don't always mean good business (consider volume)
            - Low market concentration doesn't mean easy entry
            - Growth rates should be sustainable and justified
            
            **Presentation Issues:**
            - Always validate AI recommendations before presenting
            - Include assumptions and limitations in your analysis
            - Customize outputs for your specific audience
            """)
        
        # Troubleshooting
        st.subheader("🔧 Troubleshooting")
        
        with st.expander("❌ Common Issues & Solutions", expanded=False):
            st.markdown("""
            **"No data available" messages:**
            - Solution: Load a demo scenario from the sidebar or run analyses first
            
            **AI recommendations not generating:**
            - Check if API key is entered correctly
            - Ensure you have completed at least one analysis
            - Try switching to rule-based provider as fallback
            
            **Charts not displaying:**
            - Refresh the page and try again
            - Ensure you have completed the required analyses
            - Check that your data has numeric values
            
            **Export not working:**
            - Use simple names without special characters
            - Ensure recommendations are generated first
            - Try downloading individual sections if full export fails
            
            **Performance issues:**
            - Clear browser cache and refresh
            - Use smaller datasets for competitor analysis
            - Close other browser tabs to free up memory
            """)
        
        # Contact and Support
        st.subheader("📞 Support & Contact")
        
        with st.expander("🤝 Get Help & Support", expanded=False):
            st.markdown("""
            **Need Additional Help?**
            
            **Developer Contact:**
            - **GitHub:** [Joshua8-18](https://github.com/Joshua8-18)
            - **LinkedIn:** [Joshua D'Souza](https://www.linkedin.com/in/joshua-dsouza-82a38133b)
            - **Email:** joushvadsouza@gmail.com
            
            **Feature Requests:**
            - Submit issues or feature requests on GitHub
            - Provide detailed descriptions of desired functionality
            - Include sample data or use cases when relevant
            
            **Bug Reports:**
            - Include steps to reproduce the issue
            - Mention your browser and operating system
            - Attach screenshots if helpful
            
            **Consulting Services:**
            - Custom business analysis and strategy development
            - Training on consulting frameworks and methodologies
            - Enterprise deployment and customization
            """)
        
        # Version Information
        st.divider()
        st.caption("**Consulting AI Agent v2.0** • Enterprise Edition • Built with Streamlit & Python")
        st.caption("© 2024 Joshua D'Souza • Open Source Business Intelligence Platform")

    with tab11:
        st.header("Country Market Context")
        st.caption(
            "Explore public macroeconomic indicators from the World Bank. "
            "Use these as context—not as forecasts or company-specific data."
        )
        countries = {
            "India": "IND",
            "United States": "USA",
            "United Kingdom": "GBR",
            "Germany": "DEU",
            "Brazil": "BRA",
            "Indonesia": "IDN",
            "Japan": "JPN",
            "Mexico": "MEX",
            "Nigeria": "NGA",
            "Singapore": "SGP",
            "South Africa": "ZAF",
        }
        selector_col, history_col = st.columns([2, 1])
        with selector_col:
            selected_country = st.selectbox(
                "Country",
                list(countries),
                key="world_bank_country",
            )
        with history_col:
            history_years = st.selectbox(
                "History",
                [10, 15, 20],
                index=1,
                format_func=lambda years: f"Last {years} years",
                key="world_bank_history",
            )

        if st.button(
            "Load country indicators",
            type="primary",
            key="load_world_bank_context",
        ):
            start_year = pd.Timestamp.now().year - history_years
            country_code = countries[selected_country]
            with st.spinner("Loading public indicators from the World Bank…"):
                results, failures = _fetch_world_bank_market_context(
                    country_code,
                    start_year,
                )
            st.session_state["world_bank_context"] = {
                "country": selected_country,
                "country_code": country_code,
                "indicators": results,
                "failures": failures,
            }

        context = st.session_state.get("world_bank_context")
        if context and context["country"] == selected_country:
            st.divider()
            st.subheader(f"{selected_country} · Latest available observations")
            if context.get("failures"):
                failed_labels = ", ".join(context["failures"])
                st.warning(
                    f"Some indicators could not be loaded: {failed_labels}. "
                    "Successful results are shown below; press **Load country "
                    "indicators** again to retry the missing requests."
                )
                with st.expander("Failed request details"):
                    for label, error in context["failures"].items():
                        st.write(f"**{label}:** {error}")
            latest_values = {}
            metric_cols = st.columns(len(WORLD_BANK_INDICATORS))
            for col, label in zip(metric_cols, WORLD_BANK_INDICATORS):
                indicator = context["indicators"].get(label, {})
                observations = indicator.get("data", [])
                if observations:
                    latest = max(observations, key=lambda row: row["Year"])
                    value = latest["Value"]
                    unit = indicator["unit"]
                    if unit == "% annual" or unit == "% of population":
                        display_value = f"{value:,.1f}%"
                    elif unit == "current US$":
                        display_value = f"${value:,.0f}"
                    else:
                        display_value = f"{value:,.0f}"
                    latest_values[label] = {
                        "Year": latest["Year"],
                        "Value": value,
                        "Unit": unit,
                    }
                    col.metric(label, display_value, f"Year {latest['Year']}")
                elif indicator.get("error"):
                    col.metric(label, "Unavailable", "Request failed")
                else:
                    col.metric(label, "No data", "Not reported")

            available_series = [
                label for label, indicator in context["indicators"].items()
                if indicator["data"]
            ]
            if available_series:
                selected_indicator = st.selectbox(
                    "Trend to view",
                    available_series,
                    key="world_bank_indicator",
                )
                indicator = context["indicators"][selected_indicator]
                trend = pd.DataFrame(indicator["data"]).sort_values("Year")
                fig = px.line(
                    trend,
                    x="Year",
                    y="Value",
                    markers=True,
                    title=f"{selected_indicator} · {indicator['unit']}",
                )
                fig.update_layout(
                    paper_bgcolor="rgba(0,0,0,0)",
                    plot_bgcolor="rgba(0,0,0,0)",
                    margin=dict(l=12, r=12, t=55, b=12),
                    xaxis_title="Year",
                    yaxis_title=indicator["unit"],
                )
                st.plotly_chart(fig, use_container_width=True)
                st.markdown(
                    f"[Open {selected_country} data in the World Bank API]"
                    f"(https://api.worldbank.org/v2/country/{context['country_code']}"
                    f"/indicator/{indicator['code']}?format=json)"
                )
                if latest_values:
                    export_rows = [
                        {
                            "Country": selected_country,
                            "Indicator": label,
                            **values,
                        }
                        for label, values in latest_values.items()
                    ]
                    st.download_button(
                        "Download indicator summary (CSV)",
                        data=pd.DataFrame(export_rows).to_csv(index=False),
                        file_name=f"{context['country_code'].lower()}_market_context.csv",
                        mime="text/csv",
                    )
            elif not context.get("failures"):
                st.warning(
                    "The World Bank returned no observations for this country "
                    "and time range. Try a longer history window."
                )
        elif context:
            st.info("Load indicators for the selected country to refresh this view.")


if __name__ == "__main__":
    main()
