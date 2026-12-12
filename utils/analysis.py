import math
import textwrap


def structure_problem_mece(problem: str, frameworks: list):
    """Return a simple MECE-style issue tree based on selected frameworks."""
    tree = {"Problem": problem, "Buckets": {}}
    if "Profitability" in frameworks:
        tree["Buckets"]["Profitability"] = {
            "Revenue": ["Price", "Volume", "Mix"],
            "Costs": ["Variable costs (delivery, discounts)", "Fixed costs (ops, SG&A)"]
        }
    if "Market Entry" in frameworks:
        tree["Buckets"]["Market Entry"] = {
            "Market": ["Size (TAM/SAM)", "Growth", "Segments"],
            "Competition": ["Share", "Differentiation", "Barriers"],
            "Go-to-Market": ["Pricing", "Channels", "Partnerships"]
        }
    if "Growth Strategy" in frameworks:
        tree["Buckets"]["Growth Strategy"] = {
            "Acquire": ["New users", "New cities", "Marketing"],
            "Monetize": ["Upsell", "Frequency", "Cross-sell"]
        }
    if "Operations" in frameworks:
        tree["Buckets"]["Operations"] = {
            "Logistics": ["Delivery SLAs", "Fleet utilization"],
            "Quality": ["NPS", "On-time %"],
            "Cost": ["Route optimization", "Dark stores/kitchens"]
        }
    return tree


def quick_profitability_calc(price, volume, var_cost, fixed_cost):
    revenue = price * volume
    var_total = var_cost * volume
    gross_profit = revenue - var_total
    profit_after_fixed_costs = gross_profit - fixed_cost
    gross_margin_pct = ((revenue - var_total) / revenue * 100) if revenue else 0.0
    breakeven_volume = (fixed_cost / max(1e-9, (price - var_cost))) if price > var_cost else float("inf")
    return {
        "revenue": revenue,
        "variable_cost_total": var_total,
        "fixed_cost": fixed_cost,
        "price": price,
        "volume": volume,
        "variable_cost_per_unit": var_cost,
        "gross_profit": gross_profit,
        "profit_after_fixed_costs": profit_after_fixed_costs,
        "gross_margin_pct": gross_margin_pct,
        "breakeven_volume": breakeven_volume
    }


def quick_tam_calc(population_millions, penetration_pct, orders_per_user_per_month, aov_inr):
    users = population_millions * 1_000_000 * (penetration_pct / 100.0)
    monthly_orders = users * orders_per_user_per_month
    tam_monthly_inr = monthly_orders * aov_inr
    return {
        "users": users,
        "monthly_orders": monthly_orders,
        "tam_monthly_inr": tam_monthly_inr,
        "tam_yearly_inr": tam_monthly_inr * 12
    }


def generate_recommendations(analysis):
    """
    Sector-aware rule-based generator that produces slide-ready Markdown.
    - Detects sector from problem/objective text with keyword heuristics.
    - Blends generic financial levers with sector-specific strategic options, KPIs, and risks.
    """
    p = analysis.get("profit", {}) or {}
    t = analysis.get("tam", {}) or {}
    fw = analysis.get("frameworks", []) or []
    problem = analysis.get("problem", "") or ""
    objective = analysis.get("objective", "") or ""

    # Core metrics
    rev = float(p.get("revenue", 0) or 0)
    var_total = float(p.get("variable_cost_total", 0) or 0)
    gp = float(p.get("gross_profit", 0) or 0)
    fixed_cost = float(p.get("fixed_cost", 0) or 0)
    if "profit_after_fixed_costs" in p:
        profit_after_fixed_costs = float(p.get("profit_after_fixed_costs") or 0)
    else:
        profit_after_fixed_costs = gp
        gp += fixed_cost
    gm = float(p.get("gross_margin_pct", 0.0) or 0.0)
    be = p.get("breakeven_volume", float("inf"))
    tam_m = float(t.get("tam_monthly_inr", 0) or 0)
    tam_y = float(t.get("tam_yearly_inr", 0) or 0)

    def inr(x):
        try:
            return f"₹{x:,.0f}"
        except Exception:
            return str(x)

    def detect_sector(text: str):
        """Heuristic sector detection from free text."""
        text = (text or "").lower()
        sectors = {
            "food_delivery": ["food delivery", "restaurant", "qsr", "kitchen", "dark kitchen", "meal", "zomato", "swiggy", "quick commerce", "q-commerce", "grocery"],
            "clothing_fashion": ["fashion", "apparel", "clothing", "garment", "boutique", "retail", "footwear", "shoe", "athleisure", "dress", "denim", "fast fashion"],
            "ecommerce": ["e-commerce", "ecommerce", "online store", "marketplace", "checkout", "cart", "shopify", "seller"],
            "saas": ["saas", "subscription", "arr", "mrr", "nrr", "b2b software", "license", "seat"],
            "fintech": ["fintech", "payment", "payments", "upi", "wallet", "bnpl", "loan", "lending", "kyc", "risk", "fraud", "npas", "take rate"],
            "healthcare": ["health", "clinic", "hospital", "telemedicine", "telehealth", "doctor", "patient", "pharma", "diagnostic", "lab", "hipaa", "emr"],
            "edtech": ["edtech", "education", "learning", "course", "student", "teacher", "cohort", "mooc", "lms"],
            "mobility": ["ride", "rides", "ride-hailing", "cab", "taxi", "driver", "fleet", "scooter", "mobility", "ev"],
            "logistics": ["logistics", "courier", "warehouse", "fulfillment", "3pl", "supply chain", "line haul", "trucking", "last mile"],
            "travel_hospitality": ["hotel", "stay", "travel", "booking", "flight", "airbnb", "homestay", "adr", "revpar", "occupancy"],
            "real_estate": ["real estate", "proptech", "housing", "brokerage", "mortgage", "rental", "lease"],
            "manufacturing": ["factory", "manufacturing", "plant", "production", "oee", "yield", "downtime", "scrap"],
            "media_streaming": ["streaming", "ott", "media", "svod", "avod", "content", "subscriber"],
            "gaming": ["game", "gaming", "iap", "in-app", "arpu", "session", "retention", "guild"],
            "beauty_personal_care": ["beauty", "skincare", "cosmetic", "salon", "personal care", "hair", "makeup", "d2c"],
            "grocery_retail": ["grocery", "supermarket", "hypermarket", "kirana", "fmcg", "cpG", "store"],
        }
        scores = {k: 0 for k in sectors}
        for k, kws in sectors.items():
            for kw in kws:
                if kw in text:
                    scores[k] += 1
        # choose the highest scoring sector
        best = max(scores.items(), key=lambda x: x[1])
        return best[0] if best[1] > 0 else "generic"

    def sector_label(key: str) -> str:
        return {
            "food_delivery": "Food Delivery & Q-Commerce",
            "clothing_fashion": "Clothing, Fashion & Apparel",
            "ecommerce": "E-commerce & Marketplaces",
            "saas": "SaaS / B2B Software",
            "fintech": "Fintech & Payments",
            "healthcare": "Healthcare / Healthtech",
            "edtech": "Edtech",
            "mobility": "Mobility & Ride-hailing",
            "logistics": "Logistics & Fulfilment",
            "travel_hospitality": "Travel & Hospitality",
            "real_estate": "Real Estate / PropTech",
            "manufacturing": "Manufacturing & Ops",
            "media_streaming": "Media & Streaming",
            "gaming": "Gaming",
            "beauty_personal_care": "Beauty & Personal Care",
            "grocery_retail": "Grocery & Offline Retail",
            "generic": "General"
        }.get(key, "General")

    def sector_playbook(key: str):
        """Return sector-specific bullets for options, risks, plan, and KPIs."""
        # default generic
        generic = {
            "options": [
                "Market prioritization and phased entry based on TAM × unit economics",
                "Partnerships to accelerate distribution and reduce CAC/COGS",
                "Pricing and packaging experiments to lift GM% and ARPU",
                "Operational excellence: process automation, dashboards, and SLAs",
                "Growth loops: referrals, influencers, and lifecycle CRM"
            ],
            "risks": [
                "Competitive price wars and customer churn",
                "Execution complexity during scale-up",
                "Uncertain demand and budget constraints",
                "Regulatory and compliance exposure"
            ],
            "plan": [
                "30 days: Validate priority segments; design experiments; stand up KPI cockpit",
                "60 days: Pilot; iterate weekly on pricing/ops; partner onboarding",
                "90 days: Scale/kill by cohort performance; prepare next wave"
            ],
            "kpis": [
                "GM% (Gross Margin %)",
                "Breakeven volume / payback",
                "CAC, LTV, and payback",
                "Conversion rate and retention",
                "TAM capture %"
            ],
            "implications": [
                "Focus investments where GM% uplift and CAC payback improve cohort ROI",
            ]
        }
        pb = {
            "food_delivery": {
                "options": [
                    "Phased entry into dense zones; micro-zoning and fee ladders",
                    "Batching and route optimization to lower km/drop",
                    "Local partner onboarding (cloud kitchens, kirana) for coverage",
                    "Ambassador and refer-a-friend programs; merchant-funded promos",
                ],
                "risks": [
                    "Price wars and exclusivity battles",
                    "Demand volatility and peak-hour constraints",
                    "Regulatory limits on delivery windows and rider ops",
                ],
                "plan": [
                    "30 days: City shortlist; pricing and routing experiments; SLA dashboards",
                    "60 days: Pilot go-live; monitor AOV, GM%, on-time %, cancel %",
                    "90 days: Scale next wave if CM1 ≥ target and payback ≤ 3 months",
                ],
                "kpis": [
                    "GM% and CM1",
                    "On-time delivery % and cancel rate",
                    "Orders per zone and average delivery distance",
                    "AOV and promo burn %",
                ],
                "implications": [
                    "Batching and routing reduce variable cost per order → GM% uplift",
                ]
            },
            "clothing_fashion": {
                "options": [
                    "Assortment optimization and demand forecasting to reduce markdowns",
                    "Omnichannel (online + store) with click-and-collect and ship-from-store",
                    "Private labels and exclusive capsules to improve margin",
                    "Creator collaborations, live commerce, and UGC to lift conversion",
                ],
                "risks": [
                    "High return rates and size/fit issues",
                    "Inventory obsolescence and markdown pressure",
                    "Seasonality and supply delays",
                ],
                "plan": [
                    "30 days: Size/fit guide revamp; returns diagnosis; category heatmap",
                    "60 days: Launch size recommendation + prepaid returns; markdown rules",
                    "90 days: Roll out omnichannel and private label pilots",
                ],
                "kpis": [
                    "Sell-through % and inventory turns",
                    "Return rate % and reasons mix",
                    "Conversion %, AOV, and basket size",
                    "Gross margin after returns",
                ],
                "implications": [
                    "-2–4 pts return-rate reduction → GM% and cash cycle improve",
                ]
            },
            "ecommerce": {
                "options": [
                    "Checkout optimization and payment success rate uplift",
                    "Search, merchandising, and bundles to improve AOV",
                    "Seller quality scorecards and assortment expansion",
                ],
                "risks": [
                    "Cart abandonment and payment failures",
                    "Service quality variance across sellers",
                ],
                "plan": [
                    "30 days: Funnel instrumentation; A/B key checkout changes",
                    "60 days: Launch top-3 merchandising experiments; fix top payment declines",
                    "90 days: Expand high-ROAS channels; seller ops SOPs",
                ],
                "kpis": [
                    "Conversion %, AOV, repeat rate",
                    "Payment success %, decline reasons",
                    "GM% and fulfillment cost/order",
                ],
                "implications": [
                    "+1 pt conversion at current traffic → revenue and GP lift",
                ]
            },
            "saas": {
                "options": [
                    "ICP definition and verticalized GTM",
                    "Pricing/packaging revamp (seats, usage, tiers)",
                    "Retention programs and value realization (QBRs, success playbooks)",
                ],
                "risks": [
                    "High logo churn or low adoption",
                    "Lengthy enterprise sales cycles",
                ],
                "plan": [
                    "30 days: ICP and lead scoring; instrument activation",
                    "60 days: Pricing test (Good/Better/Best); success motions",
                    "90 days: Partner/channel build-out; expansion playbooks",
                ],
                "kpis": [
                    "MRR/ARR, NRR, GRR",
                    "CAC payback and pipeline velocity",
                    "Activation %, WAU/MAU, feature adoption",
                ],
                "implications": [
                    "NRR > 110% drives efficient growth; focus on expansion and churn",
                ]
            },
            "fintech": {
                "options": [
                    "Increase payment success; optimize routing and retries",
                    "Risk-based pricing and limits; fraud detection",
                    "New revenue lines: subscriptions, interchange, take-rate tweaks",
                ],
                "risks": [
                    "Fraud and chargebacks",
                    "Regulatory changes and compliance",
                ],
                "plan": [
                    "30 days: Payment routing optimization; KYC flow improvements",
                    "60 days: Risk segmentation; collections SOPs",
                    "90 days: New monetization pilots (subscriptions/add-ons)",
                ],
                "kpis": [
                    "TPV, take rate, net revenue",
                    "Delinquency %, fraud %, chargeback ratio",
                    "KYC completion %, approval rate",
                ],
                "implications": [
                    "+10 bps take rate on TPV → direct revenue uplift",
                ]
            },
            "healthcare": {
                "options": [
                    "Patient acquisition via referrals and provider partnerships",
                    "Clinical ops: show-rate, throughput, and adherence",
                    "Payer contracts and reimbursement optimization",
                ],
                "risks": [
                    "Compliance and clinical quality",
                    "No-shows impacting capacity utilization",
                ],
                "plan": [
                    "30 days: Provider mapping and referral pathways; EMR workflows",
                    "60 days: Care protocols and reminder systems; billing audits",
                    "90 days: Scale clinics/telehealth; payer expansion",
                ],
                "kpis": [
                    "Show rate %, patient throughput, wait time",
                    "Outcome measures and readmission %",
                    "Payer mix, denial rate",
                ],
                "implications": [
                    "+10 pts show-rate efficiently scales revenue without new capex",
                ]
            },
            "edtech": {
                "options": [
                    "Cohort-based programs with community and mentors",
                    "Placement/outcome partnerships; financing options",
                    "Engagement loops: streaks, leaderboards, certificates",
                ],
                "risks": [
                    "Low completion and weak outcomes",
                    "High CAC and seasonal demand",
                ],
                "plan": [
                    "30 days: Curriculum QA; engagement instrumentation",
                    "60 days: Mentor-led sessions; projects portfolio",
                    "90 days: Outcome reporting and partner pipeline",
                ],
                "kpis": [
                    "Completion %, NPS, cohort retention",
                    "ARPU, CAC payback",
                    "Placement/Outcome rate",
                ],
                "implications": [
                    "+10 pts completion lifts referrals and LTV",
                ]
            },
            "mobility": {
                "options": [
                    "Driver supply growth and utilization optimization",
                    "Dynamic pricing and pooling for efficiency",
                    "Insurance and safety programs",
                ],
                "risks": [
                    "Driver churn and safety incidents",
                    "Peak-hour surge backlash",
                ],
                "plan": [
                    "30 days: Heatmap dispatch; incentive realignment",
                    "60 days: Pooling pilots; safety SOPs",
                    "90 days: City expansion by utilization thresholds",
                ],
                "kpis": [
                    "Utilization %, cancellations %, ETA/on-time %",
                    "Incentive as % of GMV",
                ],
                "implications": [
                    "Pooling improves drop density → lower cost per trip",
                ]
            },
            "logistics": {
                "options": [
                    "Hub-and-spoke network and route planning",
                    "SLA-based contracts and dynamic capacity",
                    "WMS/TMS upgrades and scanning compliance",
                ],
                "risks": [
                    "SLA penalties and damage/loss",
                    "Demand variability across lanes",
                ],
                "plan": [
                    "30 days: Lane-level P&L; scan compliance audit",
                    "60 days: Routing and slot optimization; partner scorecards",
                    "90 days: Expand profitable lanes; automate reconciliation",
                ],
                "kpis": [
                    "On-time %, damage %, cost per drop",
                    "Fill rate, dock-to-stock time",
                ],
                "implications": [
                    "Higher drop density and fill rate reduce unit costs",
                ]
            },
            "travel_hospitality": {
                "options": [
                    "Revenue management (ADR, length-of-stay controls)",
                    "Direct booking engine and loyalty",
                    "OTA mix optimization and upsells (ancillaries)",
                ],
                "risks": [
                    "Seasonality and demand shocks",
                    "OTA dependency and commission drag",
                ],
                "plan": [
                    "30 days: RMS setup; rate fences",
                    "60 days: Loyalty and direct channels; upsell flows",
                    "90 days: Portfolio optimization; partner deals",
                ],
                "kpis": [
                    "Occupancy %, ADR, RevPAR",
                    "Direct vs OTA mix",
                ],
                "implications": [
                    "+₹ impact from ADR +3% at steady occupancy",
                ]
            },
            "real_estate": {
                "options": [
                    "Lead qualification and broker network productivity",
                    "Inventory digitization and virtual tours",
                    "Developer partnerships and financing options",
                ],
                "risks": [
                    "Regulatory and project delays",
                    "Cyclicality of demand",
                ],
                "plan": [
                    "30 days: Lead scoring; funnel instrumentation",
                    "60 days: Broker enablement; inventory onboarding",
                    "90 days: Financing partners; launch campaigns",
                ],
                "kpis": [
                    "Lead-to-visit %, visit-to-book %, days-on-market",
                    "Inventory coverage and quality",
                ],
                "implications": [
                    "Higher lead quality improves conversion and lowers CAC",
                ]
            },
            "manufacturing": {
                "options": [
                    "OEE improvement: reduce downtime and changeovers",
                    "Yield and scrap reduction via SPC/quality",
                    "Maintenance: predictive and TPM",
                ],
                "risks": [
                    "Equipment failures and supply constraints",
                    "Safety and compliance",
                ],
                "plan": [
                    "30 days: Loss tree; constraint mapping",
                    "60 days: SMED/5S pilots; SPC charts",
                    "90 days: Scale TPM; supplier quality",
                ],
                "kpis": [
                    "OEE (Availability×Performance×Quality)",
                    "Yield %, scrap %, throughput",
                ],
                "implications": [
                    "1 pt OEE → direct capacity and cost per unit improvement",
                ]
            },
            "media_streaming": {
                "options": [
                    "Content slate optimization and localization",
                    "Pricing bundles (AVOD/SVOD hybrid)",
                    "Engagement loops and recommendations",
                ],
                "risks": [
                    "Content costs and churn",
                    "Platform performance and piracy",
                ],
                "plan": [
                    "30 days: Churn cohort analysis; content ROI",
                    "60 days: Bundle experiments; referral program",
                    "90 days: Originals localization; CDN tuning",
                ],
                "kpis": [
                    "Subs growth, churn %, DAU/MAU, watch time",
                    "ARPU, ad fill rate",
                ],
                "implications": [
                    "Lower churn + higher ARPU drive efficient growth",
                ]
            },
            "gaming": {
                "options": [
                    "Onboarding funnel optimization and FTUE",
                    "Live-ops events and IAP offers",
                    "UA with ROAS guardrails",
                ],
                "risks": [
                    "Whale dependency and volatility",
                    "Platform policy changes",
                ],
                "plan": [
                    "30 days: FTUE and tutorial A/Bs",
                    "60 days: Live-ops calendar; economy balance",
                    "90 days: UA scale with cohort ROAS",
                ],
                "kpis": [
                    "D1/D7/D30 retention, ARPDAU, ARPPU",
                    "DAU/MAU ratio, sessions/DAU",
                ],
                "implications": [
                    "+D7 retention drives LTV and UA headroom",
                ]
            },
            "beauty_personal_care": {
                "options": [
                    "Hero SKU focus and regimen bundles",
                    "Sampling and reviews to reduce trial friction",
                    "Offline pop-ups and influencer-led launches",
                ],
                "risks": [
                    "High CAC and low repeat for new brands",
                    "Counterfeit and compliance",
                ],
                "plan": [
                    "30 days: Hero SKUs and reviews engine",
                    "60 days: CRM journeys; sampling partners",
                    "90 days: Offline pilots; retail partnerships",
                ],
                "kpis": [
                    "Repeat rate, subscription %, AOV",
                    "Return rate, GM% after returns",
                ],
                "implications": [
                    "Repeat lift compounds LTV and ROAS",
                ]
            },
            "grocery_retail": {
                "options": [
                    "On-shelf availability and planogram compliance",
                    "Supplier terms, private labels, and shrink control",
                    "Store ops: staffing, checkout speed, and NPS",
                ],
                "risks": [
                    "Perishables wastage and shrink",
                    "Price perception and promo addiction",
                ],
                "plan": [
                    "30 days: Availability audit; waste baseline",
                    "60 days: Private label pilots; dynamic promos",
                    "90 days: Ops SOP; loyalty program",
                ],
                "kpis": [
                    "On-shelf availability %, shrink %, basket size",
                    "GM% and wastage %",
                ],
                "implications": [
                    "Wastage reduction directly improves GM% and cash",
                ]
            },
        }
        return pb.get(key, generic)

    # Detect sector
    sector_key = detect_sector(problem + " " + objective)
    play = sector_playbook(sector_key)

    lines = []

    # Executive Summary
    lines.append("### Executive Summary")
    if problem:
        lines.append(f"- Problem: {problem}")
    if objective:
        lines.append(f"- Objective: {objective}")
    lines.append(f"- Sector: {sector_label(sector_key)}")

    if gm >= 30 and tam_y > 5e9:
        lines.append("- Attractive: healthy unit economics and sizable TAM enable profitable scale.")
    elif gm >= 20 and tam_y > 1e9:
        lines.append("- Conditionally attractive; prioritize unit-economics uplift and phased entry.")
    elif gm > 0:
        lines.append("- Unit economics are fragile; focus on margin improvement before broad roll-out.")
    else:
        lines.append("- Negative gross margin currently; defer expansion and run pricing/cost experiments.")

    be_text = f"{be:,.0f}" if isinstance(be, (int, float)) and be != float('inf') else "n/a"
    lines.append(f"- Current GM%: {gm:.1f}% | Breakeven volume: {be_text} orders/mo")
    lines.append(
        f"- Revenue: {inr(rev)} | Gross Profit: {inr(gp)} | "
        f"Profit after Fixed Costs: {inr(profit_after_fixed_costs)} | "
        f"TAM (Yearly): {inr(tam_y)}"
    )

    # Strategic Options
    lines.append("\n### Strategic Options")
    for i, opt in enumerate(play["options"], start=1):
        lines.append(f"{i}. {opt}")

    # Risks & Mitigations
    lines.append("\n### Risks & Mitigations")
    for r in play["risks"]:
        lines.append(f"- {r} → Mitigate via targeted SOPs, guardrails, and governance")

    # 30-60-90 Plan
    lines.append("\n### 30-60-90 Plan")
    for step in play["plan"]:
        lines.append(f"- {step}")

    # KPIs & Targets
    lines.append("\n### KPIs & Targets")
    target_gm = min(70.0, max(0.0, gm) + 5.0)
    be_target = be * 0.85 if isinstance(be, (int, float)) and be != float('inf') else be
    tam_capture_yr = tam_y * 0.01  # 1% capture year 1 baseline
    lines.append(f"- GM%: improve from {gm:.1f}% to {target_gm:.1f}% within 90 days of pilot.")
    if isinstance(be_target, (int, float)) and be_target != float('inf'):
        lines.append(f"- Breakeven volume: reduce from {be_text} to {be_target:,.0f} units/mo via margin levers.")
    if rev > 0:
        lines.append(f"- AOV/Price: +3–5% without hurting conversion; implies +{inr(rev*0.03)} to +{inr(rev*0.05)} monthly revenue.")
    if tam_y > 0:
        lines.append(f"- TAM capture: ≥ 1% in year 1 → {inr(tam_capture_yr)} annual GMV; path to 3–5% by year 2.")
    for k in play["kpis"]:
        lines.append(f"- {k}: set baseline and define Q/Q improvement targets.")

    # Financial Implications
    lines.append("\n### Financial Implications")

    def safe_pct(x, denom):
        return (x/denom*100.0) if denom else 0.0

    price_uplift = 0.05
    vol_uplift = 0.10
    var_cut = 0.10

    delta_rev_price = rev * price_uplift
    delta_gp_price = delta_rev_price  # var cost unchanged
    new_gm_price = safe_pct((rev + delta_rev_price - var_total), (rev + delta_rev_price))
    lines.append(f"- Price +5%: +{inr(delta_rev_price)} revenue/mo; +{inr(delta_gp_price)} gross profit; GM% → {new_gm_price:.1f}% (assumes stable volume).")

    delta_var = var_total * var_cut
    delta_gp_var = delta_var
    new_gm_var = safe_pct((rev - (var_total - delta_var)), rev)
    lines.append(f"- Variable cost -10%: +{inr(delta_gp_var)} gross profit/mo; GM% → {new_gm_var:.1f}%.")

    delta_rev_vol = rev * vol_uplift
    delta_var_vol = var_total * vol_uplift
    delta_gp_vol = delta_rev_vol - delta_var_vol
    new_gm_vol = safe_pct((rev + delta_rev_vol - (var_total + delta_var_vol)), (rev + delta_rev_vol))
    lines.append(f"- Volume +10%: +{inr(delta_rev_vol)} revenue/mo; +{inr(delta_gp_vol)} gross profit; GM% → {new_gm_vol:.1f}%.")

    for imp in play.get("implications", [])[:3]:
        lines.append(f"- {imp}")

    # Assumptions & Dependencies
    lines.append("\n### Assumptions & Dependencies")
    lines.append("- Price/volume elasticity not modeled; scenarios assume steady demand unless stated.")
    lines.append("- Variable cost reductions assume process improvements and vendor terms.")
    lines.append("- TAM reflects input adoption and frequency; capture rates are illustrative.")
    if "Market Entry" in fw:
        lines.append("- Entry sequencing depends on density, competition, and partner readiness.")
    if "Operations" in fw:
        lines.append("- Ops improvements depend on SLAs, tooling, and staffing.")
    if "Growth Strategy" in fw:
        lines.append("- Growth loops require budget and creative; track cohort retention and payback.")

    return "\n".join(lines)
