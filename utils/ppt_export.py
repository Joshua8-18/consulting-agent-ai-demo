import os
import re
from datetime import datetime
from typing import Dict, Any, List, Optional
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.enum.text import PP_ALIGN
from pptx.dml.color import RGBColor
from pptx.chart.data import CategoryChartData, ChartData, XyChartData, BubbleChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.shapes import MSO_AUTO_SHAPE_TYPE
from pptx.enum.shapes import MSO_SHAPE


# -----------------------------
# Theme colors & style constants
# -----------------------------
ACCENT_COLOR = RGBColor(0x38, 0xBD, 0xF8)   # Sky
ACCENT_DARK = RGBColor(0x0E, 0x74, 0xA0)
TEXT_DARK = RGBColor(0x0F, 0x17, 0x2A)       # Slate-900
TEXT_MUTED = RGBColor(0x64, 0x74, 0x8B)      # Slate-500
GRAY_LIGHT = RGBColor(0xF1, 0xF5, 0xF9)      # Slate-100
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
NAVY = RGBColor(0x0B, 0x1F, 0x33)
CARD_WHITE = RGBColor(0xFA, 0xFB, 0xFC)


# -----------------------------
# Formatting helpers
# -----------------------------

def _truncate(text: str, max_chars: int) -> str:
    if text is None:
        return ""
    text = str(text)
    return text if len(text) <= max_chars else text[: max(0, max_chars - 1)].rstrip() + "…"


def sanitize_export_name(name: str) -> str:
    """Return a simple filename stem safe for export paths and downloads."""
    if not isinstance(name, str):
        raise ValueError("Enter a valid export name.")

    safe_name = re.sub(r"[^A-Za-z0-9_-]+", "_", name.strip()).strip("_-")[:80]
    if not safe_name:
        raise ValueError("Use at least one letter or number in the export name.")
    return safe_name


def _set_paragraph_font(paragraph, size: int, bold: bool = False):
    for run in paragraph.runs:
        run.font.size = Pt(size)
        run.font.bold = bold
        run.font.color.rgb = TEXT_DARK


def _set_run(run, text: str, bold: bool = False, size: int = 18, color: RGBColor | None = None):
    run.text = text
    run.font.bold = bold
    run.font.size = Pt(size)
    run.font.color.rgb = TEXT_DARK if color is None else color


def _apply_title_style(title_shape, size: int = 34):
    if not title_shape:
        return
    tf = title_shape.text_frame
    if not tf.paragraphs:
        return
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.LEFT
    for run in p.runs:
        run.font.size = Pt(size)
        run.font.bold = True
        run.font.color.rgb = TEXT_DARK


def _set_slide_background(slide, color=WHITE):
    fill = slide.background.fill
    fill.solid()
    fill.fore_color.rgb = color


def _add_slide_title(slide, title: str, kicker: str | None = None, size: int = 28):
    _set_slide_background(slide)
    if kicker:
        kicker_box = slide.shapes.add_textbox(Inches(0.65), Inches(0.38), Inches(3.0), Inches(0.28))
        tk = kicker_box.text_frame
        tk.clear()
        p = tk.paragraphs[0]
        r = p.add_run()
        _set_run(r, kicker.upper(), bold=True, size=9, color=ACCENT_DARK)
    title_box = slide.shapes.add_textbox(Inches(0.65), Inches(0.68), Inches(12.0), Inches(0.62))
    tf = title_box.text_frame
    tf.clear()
    p = tf.paragraphs[0]
    r = p.add_run()
    _set_run(r, title, bold=True, size=size, color=TEXT_DARK)


def _add_card(slide, left, top, width, height, fill=WHITE, accent=ACCENT_COLOR):
    card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, left, top, width, height)
    card.fill.solid()
    card.fill.fore_color.rgb = fill
    card.line.color.rgb = RGBColor(0xE2, 0xE8, 0xF0)
    accent_bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, left, top, Inches(0.08), height)
    accent_bar.fill.solid()
    accent_bar.fill.fore_color.rgb = accent
    accent_bar.line.fill.background()
    return card


def _add_accent_header(slide):
    # Thin accent bar across the top
    left, top, width, height = Inches(0), Inches(0), Inches(13.333), Inches(0.08)
    bar = slide.shapes.add_shape(MSO_AUTO_SHAPE_TYPE.RECTANGLE, left, top, width, height)
    bar.fill.solid()
    bar.fill.fore_color.rgb = ACCENT_COLOR
    try:
        bar.line.fill.background()
    except Exception:
        pass


def _add_footer(slide, page_num: int):
    # Date on left
    left_box = slide.shapes.add_textbox(Inches(0.65), Inches(7.12), Inches(4.0), Inches(0.28)).text_frame
    left_box.clear()
    p1 = left_box.paragraphs[0]
    _set_paragraph_font(p1, 8)
    p1.text = datetime.now().strftime('%d %b %Y')
    # Page number on right
    right_box = slide.shapes.add_textbox(Inches(11.5), Inches(7.12), Inches(1.2), Inches(0.28)).text_frame
    right_box.clear()
    p2 = right_box.paragraphs[0]
    p2.alignment = PP_ALIGN.RIGHT
    _set_paragraph_font(p2, 8)
    p2.text = f"Page {page_num}"


def _decorate_slide(slide, page_num: int):
    _set_slide_background(slide)
    _add_accent_header(slide)
    _add_footer(slide, page_num)


def _style_table_header(table):
    # Header row styling
    for c in range(len(table.columns)):
        cell = table.cell(0, c)
        cell.fill.solid()
        cell.fill.fore_color.rgb = ACCENT_COLOR
        tf = cell.text_frame
        tf.word_wrap = True
        for p in tf.paragraphs:
            for run in p.runs:
                run.font.bold = True
                run.font.size = Pt(16)
                run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)


def _zebra_table_rows(table, start_row: int = 1):
    for r in range(start_row, len(table.rows)):
        if r % 2 == 1:
            for c in range(len(table.columns)):
                cell = table.cell(r, c)
                cell.fill.solid()
                cell.fill.fore_color.rgb = GRAY_LIGHT


def _add_kv_table(slide, title: str, rows: Dict[str, Any]):
    slide.shapes.title.text = title
    rows_items = list(rows.items())
    nrows = max(1, len(rows_items)) + 1
    ncols = 2

    left, top = Inches(0.5), Inches(1.5)
    width = Inches(9.0)
    row_height_in = min(0.6, 5.0 / float(nrows))
    height = Inches(0.5 + row_height_in * nrows)

    table_shape = slide.shapes.add_table(nrows, ncols, left, top, width, height)
    table = table_shape.table

    table.columns[0].width = Inches(3.8)
    table.columns[1].width = Inches(5.2)

    table.cell(0, 0).text = "Metric"
    table.cell(0, 1).text = "Value"

    for i, (k, v) in enumerate(rows_items, start=1):
        table.cell(i, 0).text = str(k)
        table.cell(i, 1).text = str(v)

    _style_table_header(table)
    _zebra_table_rows(table, start_row=1)

    # style font sizes and wrapping for all cells
    for r in range(nrows):
        for c in range(ncols):
            tf = table.cell(r, c).text_frame
            tf.word_wrap = True
            for p in tf.paragraphs:
                _set_paragraph_font(p, 16 if r == 0 else 13, bold=(r == 0))


def _add_table(slide, title: str, headers: List[str], rows: List[List[Any]], left=Inches(0.5), top=Inches(1.5), width=Inches(9.0), height=Inches(4.8)):
    slide.shapes.title.text = title
    nrows = len(rows) + 1
    ncols = len(headers)
    table_shape = slide.shapes.add_table(nrows, ncols, left, top, width, height)
    table = table_shape.table
    for j, h in enumerate(headers):
        table.cell(0, j).text = str(h)
    for i, row in enumerate(rows, start=1):
        for j, val in enumerate(row):
            table.cell(i, j).text = str(val)

    _style_table_header(table)
    _zebra_table_rows(table, start_row=1)

    for r in range(nrows):
        for c in range(ncols):
            tf = table.cell(r, c).text_frame
            tf.word_wrap = True
            for p in tf.paragraphs:
                _set_paragraph_font(p, 16 if r == 0 else 12, bold=(r == 0))


def _add_bullets(text_frame, lines: List[str], base_size: int = 18, max_chars_each: int = 200):
    text_frame.clear()
    text_frame.word_wrap = True
    # tighten margins to reduce overflow risk
    try:
        text_frame.margin_top = Inches(0.04)
        text_frame.margin_bottom = Inches(0.04)
    except Exception:
        pass
    first = True
    for line in lines:
        stripped = _truncate(line.strip(), max_chars_each)
        if first and not text_frame.paragraphs[0].text:
            p = text_frame.paragraphs[0]
            first = False
        else:
            p = text_frame.add_paragraph()
        level = 0
        if stripped.startswith("--- "):
            level = 3
            stripped = stripped[4:]
        elif stripped.startswith("-- "):
            level = 2
            stripped = stripped[3:]
        elif stripped.startswith(("- ", "• ")):
            level = 1
            stripped = stripped[2:]
        elif len(stripped) >= 2 and stripped[:2].isdigit() and stripped[1] in [".", ")"]:
            level = 1
        p.text = stripped
        p.level = min(level, 1)
        # tighten spacing
        try:
            p.line_spacing = 1.0
            p.space_after = Pt(0)
        except Exception:
            pass
        size = base_size - (level * 2)
        size = max(12, size)
        _set_paragraph_font(p, size, bold=(level == 0))


def _add_bullets_paginated(prs: Presentation, title: str, lines: List[str], layout_index: int = 1, max_lines: int = 12, base_size: int = 16, max_chars_each: int = 140, page_no_start: int = 1) -> int:
    page_no = page_no_start
    chunk: List[str] = []
    slide_idx = 0
    for ln in lines:
        chunk.append(ln)
        if len(chunk) >= max_lines:
            slide = prs.slides.add_slide(prs.slide_layouts[layout_index])
            slide.shapes.title.text = title if slide_idx == 0 else f"{title} (cont.)"
            _apply_title_style(slide.shapes.title)
            tf = slide.placeholders[1].text_frame
            _add_bullets(tf, chunk, base_size=base_size, max_chars_each=max_chars_each)
            _decorate_slide(slide, page_no)
            page_no += 1
            chunk = []
            slide_idx += 1
    if chunk or slide_idx == 0:
        slide = prs.slides.add_slide(prs.slide_layouts[layout_index])
        slide.shapes.title.text = title if slide_idx == 0 else f"{title} (cont.)"
        _apply_title_style(slide.shapes.title)
        tf = slide.placeholders[1].text_frame
        _add_bullets(tf, chunk, base_size=base_size, max_chars_each=max_chars_each)
        _decorate_slide(slide, page_no)
        page_no += 1
    return page_no


def _parse_recommendations_sections(md: str) -> List[tuple[str, List[str]]]:
    # Split markdown into sections by '### ' headers and convert content to bullet lines.
    sections: List[tuple[str, List[str]]] = []
    current_title = "Recommendations"
    current: List[str] = []
    for raw in (md or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("### "):
            if current:
                sections.append((current_title, current))
            current_title = line.lstrip("#").strip()
            current = []
            continue
        # Treat common bullet markers or numbered items as bullets
        if line.startswith(("- ", "• ", "* ")) or (len(line) > 2 and line[0].isdigit() and line[1] in [".", ")"]):
            current.append(line)
        else:
            # Break paragraphs into sentence-ish bullets
            parts = [p.strip() for p in line.replace(" - ", ". ").split(".") if p.strip()]
            for p in parts:
                current.append(f"- {p}")
    if current:
        sections.append((current_title, current))
    return sections


def _add_section_bullets_paginated(
    prs: Presentation,
    title: str,
    bullets: List[str],
    page_no_start: int,
    max_lines: int = 10,
    base_size: int = 16,
    max_chars_each: int = 120,
) -> int:
    page_no = page_no_start
    idx = 0
    while idx < len(bullets):
        chunk = bullets[idx: idx + max_lines]
        slide = prs.slides.add_slide(prs.slide_layouts[5])  # title only
        slide.shapes.title.text = title
        _apply_title_style(slide.shapes.title)
        # Full-width content box for better space
        tf = slide.shapes.add_textbox(Inches(0.5), Inches(1.2), Inches(9.0), Inches(5.3)).text_frame
        _add_bullets(tf, chunk, base_size=base_size, max_chars_each=max_chars_each)
        _decorate_slide(slide, page_no)
        page_no += 1
        idx += max_lines
    return page_no


# -----------------------------
# Chart helpers
# -----------------------------

def _add_column_chart(slide, title: str, categories: List[str], series_name: str, values: List[float], left=Inches(0.5), top=Inches(1.5), width=Inches(4.4), height=Inches(4.2)):
    slide.shapes.title.text = title or slide.shapes.title.text
    data = CategoryChartData()
    data.categories = categories
    data.add_series(series_name, values)
    chart = slide.shapes.add_chart(
        XL_CHART_TYPE.COLUMN_CLUSTERED, left, top, width, height, data
    ).chart
    chart.has_legend = False
    chart.chart_style = 2
    plot = chart.plots[0]
    plot.has_data_labels = True
    dlabels = plot.data_labels
    dlabels.number_format = '#,##0'
    dlabels.show_value = True
    try:
        dlabels.font.size = Pt(10)
        chart.value_axis.tick_labels.font.size = Pt(10)
        chart.category_axis.tick_labels.font.size = Pt(10)
        chart.has_title = bool(title)
        chart.value_axis.has_major_gridlines = True
        chart.value_axis.major_gridlines.format.line.color.rgb = RGBColor(0xE2, 0xE8, 0xF0)
    except Exception:
        pass
    return chart


def _add_pie_chart(slide, title: str, series_name: str, categories: List[str], values: List[float], left=Inches(5.0), top=Inches(1.5), width=Inches(4.4), height=Inches(4.2)):
    slide.shapes.title.text = title or slide.shapes.title.text
    data = ChartData()
    data.categories = categories
    data.add_series(series_name, values)
    chart = slide.shapes.add_chart(
        XL_CHART_TYPE.PIE, left, top, width, height, data
    ).chart
    chart.has_legend = True
    chart.chart_style = 2
    plot = chart.plots[0]
    plot.has_data_labels = True
    dlabels = plot.data_labels
    dlabels.number_format = '0%'
    dlabels.show_percentage = True
    try:
        dlabels.font.size = Pt(10)
    except Exception:
        pass
    return chart


def _add_xy_or_bubble(slide, title: str, points: List[Dict[str, Any]], x_title: str, y_title: str, use_bubble: bool = False, left=Inches(0.8), top=Inches(1.5), width=Inches(8.4), height=Inches(4.6)):
    slide.shapes.title.text = title or slide.shapes.title.text
    if use_bubble:
        data = BubbleChartData()
        for p in points:
            nm = str(p.get("name", ""))
            x = float(p.get("x", 0.0) or 0.0)
            y = float(p.get("y", 0.0) or 0.0)
            sz = float(p.get("size", 1.0) or 1.0)
            series = data.add_series(nm)
            series.add_data_point(x, y, sz)
        chart_type = XL_CHART_TYPE.BUBBLE
    else:
        data = XyChartData()
        for p in points:
            nm = str(p.get("name", ""))
            series = data.add_series(nm)
            x = float(p.get("x", 0.0) or 0.0)
            y = float(p.get("y", 0.0) or 0.0)
            series.add_data_point(x, y)
        chart_type = XL_CHART_TYPE.XY_SCATTER
    chart = slide.shapes.add_chart(chart_type, left, top, width, height, data).chart
    chart.has_legend = True
    try:
        chart.chart_style = 2
        chart.value_axis.tick_labels.font.size = Pt(10)
        chart.category_axis.tick_labels.font.size = Pt(10)
    except Exception:
        pass
    # Axes titles are not directly supported; add textboxes as labels
    tx = slide.shapes.add_textbox(left, top + height, width/2, Inches(0.4)).text_frame
    _add_bullets(tx, [x_title], base_size=12)
    ty = slide.shapes.add_textbox(left - Inches(0.6), top, Inches(0.6), Inches(0.4)).text_frame
    _add_bullets(ty, [y_title], base_size=12)
    return chart


def _add_market_context_slide(
    prs: Presentation, market_context: Dict[str, Any], page_no: int
) -> int:
    indicators = market_context.get("indicators") or []
    if not indicators:
        return page_no

    slide = prs.slides.add_slide(prs.slide_layouts[6])
    country = market_context.get("country", "Selected country")
    _add_slide_title(slide, f"{country} Market Context", "World Bank · Historical indicators")

    for index, indicator in enumerate(indicators[:4]):
        col = index % 2
        row = index // 2
        left = Inches(0.65 + col * 6.05)
        top = Inches(1.55 + row * 1.65)
        width = Inches(5.75)
        height = Inches(1.35)
        _add_card(slide, left, top, width, height, fill=CARD_WHITE)

        label = slide.shapes.add_textbox(
            left + Inches(0.28), top + Inches(0.16), Inches(5.15), Inches(0.25)
        ).text_frame
        label.clear()
        _set_run(
            label.paragraphs[0].add_run(),
            str(indicator.get("name", "Indicator")),
            bold=True,
            size=11,
            color=TEXT_MUTED,
        )

        value = float(indicator.get("value", 0) or 0)
        unit = indicator.get("unit", "")
        if unit in {"% annual", "% of population"}:
            display_value = f"{value:,.1f}%"
        elif unit == "current US$":
            display_value = f"${value:,.0f}"
        else:
            display_value = f"{value:,.0f}"
        value_box = slide.shapes.add_textbox(
            left + Inches(0.28), top + Inches(0.43), Inches(5.15), Inches(0.45)
        ).text_frame
        value_box.clear()
        _set_run(
            value_box.paragraphs[0].add_run(),
            display_value,
            bold=True,
            size=22,
            color=TEXT_DARK,
        )

        source_box = slide.shapes.add_textbox(
            left + Inches(0.28), top + Inches(0.94), Inches(5.15), Inches(0.22)
        ).text_frame
        source_box.clear()
        source_run = source_box.paragraphs[0].add_run()
        _set_run(
            source_run,
            f"Latest observation: {indicator.get('year', 'n/a')} · World Bank source",
            size=9,
            color=ACCENT_DARK,
        )
        source_url = indicator.get("source_url")
        if source_url:
            source_run.hyperlink.address = source_url

    note = slide.shapes.add_textbox(
        Inches(0.65), Inches(5.15), Inches(12.0), Inches(0.65)
    ).text_frame
    _add_bullets(
        note,
        [
            "Historical country-level context only; observation years can vary by indicator. "
            "Not a forecast or company-specific data."
        ],
        base_size=12,
        max_chars_each=220,
    )
    _decorate_slide(slide, page_no)
    return page_no + 1


# -----------------------------
# Export function
# -----------------------------

def export_to_ppt(name: str, analysis: dict, recommendations_md: str, context: Optional[Dict[str, Any]] = None) -> str:
    """Create a polished, executive-style PPT deck from analysis and recommendations."""
    name = sanitize_export_name(name)
    os.makedirs("exports", exist_ok=True)
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)

    page_no = 1

    # 1) Title Slide
    title_slide = prs.slides.add_slide(prs.slide_layouts[6])
    _set_slide_background(title_slide, NAVY)

    accent = title_slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(0.16), Inches(7.5))
    accent.fill.solid()
    accent.fill.fore_color.rgb = ACCENT_COLOR
    accent.line.fill.background()

    title_box = title_slide.shapes.add_textbox(Inches(0.85), Inches(1.25), Inches(11.6), Inches(1.35))
    tf = title_box.text_frame
    tf.clear()
    p = tf.paragraphs[0]
    r = p.add_run()
    _set_run(r, "Consulting AI Agent", bold=True, size=40, color=WHITE)
    p2 = tf.add_paragraph()
    r2 = p2.add_run()
    _set_run(r2, "Executive Brief", bold=False, size=24, color=ACCENT_COLOR)

    problem = _truncate(analysis.get('problem', ''), 220)
    objective = _truncate(analysis.get('objective', ''), 220)
    frameworks = ", ".join(analysis.get('frameworks', []))

    subtitle_lines = [
        f"Problem: {problem}",
        f"Objective: {objective}",
        f"Frameworks: {frameworks}",
        f"Date: {datetime.now().strftime('%d %b %Y')}"
    ]
    subtitle_box = title_slide.shapes.add_textbox(Inches(0.9), Inches(3.05), Inches(10.8), Inches(2.25))
    _add_bullets(subtitle_box.text_frame, subtitle_lines, base_size=16, max_chars_each=240)
    for para in subtitle_box.text_frame.paragraphs:
        for run in para.runs:
            run.font.color.rgb = RGBColor(0xD9, 0xE2, 0xF0)
    _add_accent_header(title_slide)
    page_no += 1

    # 1a) Agenda
    agenda = [
        "Executive Summary",
        "Issue Tree (MECE)",
        "Financial Highlights",
        "Key Charts",
    ]
    # Conditionally add based on data
    metrics = analysis.get("profit", {})
    tam = analysis.get("tam", {})
    revenue = float(metrics.get('revenue', 0) or 0)
    var_total = float(metrics.get('variable_cost_total', 0) or 0)
    if revenue > 0:
        agenda.append("Revenue Composition")
    if context and (context.get("topN") or context.get("market_share_pie") or context.get("positioning")):
        agenda.append("Competitor Intelligence")
    agenda += [
        "Recommendations",
        "Next Steps",
    ]
    slide_ag = prs.slides.add_slide(prs.slide_layouts[6])
    _add_slide_title(slide_ag, "Agenda", "Decision journey")
    card_w = Inches(2.82)
    card_h = Inches(1.05)
    for i, item in enumerate(agenda[:8]):
        row = i // 4
        col = i % 4
        left = Inches(0.65 + col * 3.05)
        top = Inches(1.55 + row * 1.35)
        _add_card(slide_ag, left, top, card_w, card_h)
        tf = slide_ag.shapes.add_textbox(left + Inches(0.28), top + Inches(0.18), card_w - Inches(0.45), Inches(0.68)).text_frame
        tf.clear()
        p = tf.paragraphs[0]
        r = p.add_run()
        _set_run(r, f"{i + 1:02d}", bold=True, size=12, color=ACCENT_DARK)
        p2 = tf.add_paragraph()
        r2 = p2.add_run()
        _set_run(r2, item, bold=True, size=15, color=TEXT_DARK)
    _decorate_slide(slide_ag, page_no)
    page_no += 1

    # 2) Executive Summary (Key KPIs)
    content_layout = prs.slide_layouts[5]  # title only
    slide_es = prs.slides.add_slide(prs.slide_layouts[6])
    _add_slide_title(slide_es, "Executive Summary", "Key performance indicators")
    kpis = {
        "Monthly Revenue (₹)": f"{metrics.get('revenue', 0):,.0f}",
        "Variable Cost Total (₹)": f"{metrics.get('variable_cost_total', 0):,.0f}",
        "Gross Profit (₹)": f"{metrics.get('gross_profit', 0):,.0f}",
        "Gross Margin (%)": f"{metrics.get('gross_margin_pct', 0.0):.1f}%",
        "Breakeven Volume (orders/mo)": f"{metrics.get('breakeven_volume', 0):,.0f}",
        "TAM Monthly (₹)": f"{tam.get('tam_monthly_inr', 0):,.0f}",
        "TAM Yearly (₹)": f"{tam.get('tam_yearly_inr', 0):,.0f}",
    }
    kpi_items = list(kpis.items())
    for i, (label, value) in enumerate(kpi_items):
        row = i // 4
        col = i % 4
        left = Inches(0.65 + col * 3.05)
        top = Inches(1.55 + row * 2.25)
        _add_card(slide_es, left, top, Inches(2.82), Inches(1.78), fill=CARD_WHITE)
        label_box = slide_es.shapes.add_textbox(left + Inches(0.25), top + Inches(0.22), Inches(2.32), Inches(0.55)).text_frame
        label_box.clear()
        p = label_box.paragraphs[0]
        _set_run(p.add_run(), label, bold=True, size=11, color=TEXT_MUTED)
        value_box = slide_es.shapes.add_textbox(left + Inches(0.25), top + Inches(0.78), Inches(2.32), Inches(0.70)).text_frame
        value_box.clear()
        p = value_box.paragraphs[0]
        _set_run(p.add_run(), value, bold=True, size=20, color=TEXT_DARK)
    _decorate_slide(slide_es, page_no)
    page_no += 1

    # 3) Issue Tree (MECE) with pagination
    lines_it: List[str] = []
    it = analysis.get("issue_tree")
    if isinstance(it, dict):
        lines_it.append("Top Buckets:")
        buckets = it.get("Buckets", {})
        if isinstance(buckets, dict):
            for k, v in buckets.items():
                lines_it.append(f"- {k}")
                if isinstance(v, dict):
                    for kk, vv in v.items():
                        items = vv if isinstance(vv, list) else [vv]
                        for it_item in items:
                            lines_it.append(f"-- {it_item}")
    page_no = _add_bullets_paginated(prs, "Issue Tree (MECE)", lines_it or ["No issue tree available."], layout_index=1, max_lines=14, base_size=18, max_chars_each=160, page_no_start=page_no)

    # 4) Financial Highlights
    slide_fh = prs.slides.add_slide(prs.slide_layouts[5])
    slide_fh.shapes.title.text = "Financial Highlights"
    _apply_title_style(slide_fh.shapes.title)
    left, top = Inches(0.5), Inches(1.5)
    txBox = slide_fh.shapes.add_textbox(left, top, Inches(9.0), Inches(5.0))
    tf = txBox.text_frame
    bullets = [
        f"Revenue: ₹{metrics.get('revenue', 0):,.0f}",
        f"Variable Cost Total: ₹{metrics.get('variable_cost_total', 0):,.0f}",
        f"Gross Profit: ₹{metrics.get('gross_profit', 0):,.0f}",
        f"Gross Margin: {metrics.get('gross_margin_pct', 0.0):.1f}%",
        f"Breakeven Volume: {metrics.get('breakeven_volume', 0):,.0f} orders/mo",
        f"TAM Monthly: ₹{tam.get('tam_monthly_inr', 0):,.0f}",
        f"TAM Yearly: ₹{tam.get('tam_yearly_inr', 0):,.0f}",
    ]
    _add_bullets(tf, bullets, base_size=18, max_chars_each=120)
    _decorate_slide(slide_fh, page_no)
    page_no += 1

    # 5) Key Charts
    slide_ch = prs.slides.add_slide(prs.slide_layouts[5])
    slide_ch.shapes.title.text = "Key Charts"
    _apply_title_style(slide_ch.shapes.title)
    categories = ["Revenue", "Variable Cost Total", "Gross Profit"]
    values = [
        float(metrics.get('revenue', 0) or 0),
        float(metrics.get('variable_cost_total', 0) or 0),
    ]
    _add_column_chart(slide_ch, "", categories, "Value", values, left=Inches(0.5), top=Inches(1.2), width=Inches(4.4), height=Inches(4.2))

    tam_values = [
        float(tam.get('tam_monthly_inr', 0) or 0),
        float(tam.get('tam_yearly_inr', 0) or 0),
    ]
    _add_column_chart(slide_ch, "", ["TAM Monthly", "TAM Yearly"], "Value", tam_values, left=Inches(5.0), top=Inches(1.2), width=Inches(4.4), height=Inches(4.2))
    _decorate_slide(slide_ch, page_no)
    page_no += 1

    # 6) Revenue Composition (if positive contribution)
    contribution = revenue - var_total
    if contribution > 0 and revenue > 0 and var_total >= 0:
        slide_pie = prs.slides.add_slide(prs.slide_layouts[5])
        slide_pie.shapes.title.text = "Revenue Composition"
        _apply_title_style(slide_pie.shapes.title)
        _add_pie_chart(
            slide_pie,
            "",
            "Share of Revenue",
            ["Variable Costs", "Contribution Margin"],
            [var_total / revenue, contribution / revenue],
            left=Inches(2.2), top=Inches(1.5), width=Inches(6.0), height=Inches(4.2)
        )
        cap = slide_pie.shapes.add_textbox(Inches(0.5), Inches(5.8), Inches(9.0), Inches(1.0)).text_frame
        _add_bullets(cap, ["Note: Contribution excludes fixed costs; Gross Profit = Contribution - Fixed Costs"], base_size=14, max_chars_each=160)
        _decorate_slide(slide_pie, page_no)
        page_no += 1

    # 7) Competitor Intelligence slides (if context provided)
    if context:
        try:
            name_col = context.get("name_col")
            metric_name = context.get("metric")
            topN = context.get("topN") or []
            if name_col and metric_name and topN:
                rows = []
                for i, rec in enumerate(topN, start=1):
                    rows.append([i, _truncate(rec.get(name_col, ''), 40), f"{rec.get(metric_name, '')}"])
                slide_ct = prs.slides.add_slide(prs.slide_layouts[5])
                _add_table(slide_ct, f"Top Competitors by {metric_name}", ["Rank", "Name", metric_name], rows, height=Inches(4.6))
                _apply_title_style(slide_ct.shapes.title)
                _decorate_slide(slide_ct, page_no)
                page_no += 1

            pie_data = context.get("market_share_pie")
            hhi = context.get("hhi")
            conc = context.get("hhi_conc")
            if pie_data and isinstance(pie_data, list):
                slide_mkt = prs.slides.add_slide(prs.slide_layouts[5])
                slide_mkt.shapes.title.text = "Market Structure"
                _apply_title_style(slide_mkt.shapes.title)
                cats = [k for k, _ in pie_data]
                vals_raw = [float(v) for _, v in pie_data]
                total = sum(vals_raw)
                vals = [v / total if total else 0 for v in vals_raw]
                _add_pie_chart(slide_mkt, "", "Market Share", cats, vals, left=Inches(0.5), top=Inches(1.4), width=Inches(5.0), height=Inches(4.2))
                tx = slide_mkt.shapes.add_textbox(Inches(5.7), Inches(1.4), Inches(3.8), Inches(1.0)).text_frame
                lines = [f"HHI: {hhi:,.0f}" if hhi is not None else "HHI: n/a", conc or ""]
                _add_bullets(tx, [ln for ln in lines if ln], base_size=18)
                _decorate_slide(slide_mkt, page_no)
                page_no += 1

            pos = context.get("positioning")
            if pos and isinstance(pos, dict):
                pts = pos.get("points") or []
                x_m = pos.get("x_metric", "X")
                y_m = pos.get("y_metric", "Y")
                size_m = pos.get("size_metric")
                if pts:
                    slide_pos = prs.slides.add_slide(prs.slide_layouts[5])
                    title = "Competitive Positioning"
                    slide_pos.shapes.title.text = title
                    _apply_title_style(slide_pos.shapes.title)
                    _add_xy_or_bubble(slide_pos, title, pts, x_m, y_m, use_bubble=bool(size_m))
                    _decorate_slide(slide_pos, page_no)
                    page_no += 1
        except Exception:
            # Silently continue if context malformed
            pass

    page_no = _add_market_context_slide(
        prs,
        analysis.get("market_context") or {},
        page_no,
    )

    # 8) Recommendations — sectioned and overflow-safe
    sections = [
        (title, bullets)
        for title, bullets in _parse_recommendations_sections(recommendations_md)
        if not title.startswith("Market Context Snapshot")
    ]
    if not sections:
        sections = [("Recommendations", ["- No recommendations generated."])]

    # Summary slide: top bullets across sections (up to 6)
    summary_bullets: List[str] = []
    for title, blts in sections:
        for b in blts:
            if b.strip().startswith(("- ", "• ")) and len(summary_bullets) < 6:
                summary_bullets.append(b)
            if len(summary_bullets) >= 6:
                break
        if len(summary_bullets) >= 6:
            break
    if summary_bullets:
        slide_rs = prs.slides.add_slide(prs.slide_layouts[5])
        slide_rs.shapes.title.text = "Recommendations — Summary"
        _apply_title_style(slide_rs.shapes.title)
        tx = slide_rs.shapes.add_textbox(Inches(0.5), Inches(1.2), Inches(9.0), Inches(5.3)).text_frame
        _add_bullets(tx, summary_bullets, base_size=16, max_chars_each=120)
        _decorate_slide(slide_rs, page_no)
        page_no += 1

    # Detailed slides per section
    for title, blts in sections:
        page_no = _add_section_bullets_paginated(prs, title, blts, page_no_start=page_no, max_lines=10, base_size=16, max_chars_each=120)

    # 9) Next Steps
    slide_ns = prs.slides.add_slide(prs.slide_layouts[5])
    slide_ns.shapes.title.text = "Next Steps"
    _apply_title_style(slide_ns.shapes.title)
    tx = slide_ns.shapes.add_textbox(Inches(0.5), Inches(1.5), Inches(9.0), Inches(5.0))
    tf2 = tx.text_frame
    fw = analysis.get("frameworks", [])
    next_steps: List[str] = []
    if "Profitability" in fw:
        next_steps.append("- Validate unit economics with sensitivity testing and refine pricing/cost levers.")
    if "Market Entry" in fw:
        next_steps.append("- Prioritize target segments and pilot in 1–2 Tier-2 cities with phased rollout criteria.")
    if "Growth Strategy" in fw:
        next_steps.append("- Define acquisition channels, retention programs, and KPI targets per cohort.")
    if "Operations" in fw:
        next_steps.append("- Quantify ops capacity needs and SLAs; plan vendor logistics and org ramp.")
    if not next_steps:
        next_steps = ["- Define hypotheses, data needs, and a 2–4 week sprint plan for validation."]
    _add_bullets(tf2, next_steps, base_size=18, max_chars_each=160)
    _decorate_slide(slide_ns, page_no)
    page_no += 1

    out_path = os.path.join("exports", f"{name}.pptx")
    prs.save(out_path)
    return out_path
