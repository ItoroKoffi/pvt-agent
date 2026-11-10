#!/usr/bin/env python3
"""
build_slides.py - the CSC 7700 presentation as a PowerPoint file.

    python docs/slides/build_slides.py      # -> docs/slides/PVT_Agent_CSC7700.pptx

Needs python-pptx (`pip install -e ".[report]"`). Every number on a slide
is a constant below, with the file it comes from, so it can be checked
against results/final/ (official) and docs/error_analysis.md (post-hoc).
Charts are native PowerPoint charts, so their numbers stay editable. Each
system keeps one color on every slide: agent teal, RAG amber, direct slate.
"""

from __future__ import annotations

from pathlib import Path

from lxml import etree
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Pt

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "slides" / "PVT_Agent_CSC7700.pptx"
ASSETS = ROOT / "docs" / "slides" / "assets"

# --------------------------------------------------------------------------
# Numbers (and where each comes from)
# --------------------------------------------------------------------------

# results/final/overall.md: micro-averaged over 3,198 labeled values (1,066 x 3 runs)
OVERALL = {  # recall, precision, value, unit, page, submit rate
    "Agent": (79.6, 89.9, 97.2, 74.8, 99.3, 79.2),
    "RAG": (58.8, 83.3, 98.7, 83.9, 98.5, 100.0),
    "Direct": (20.5, 86.1, 92.4, 87.3, 98.0, 91.7),
}
# results/final/injection.md: recovery rate by corruption type
RECOVERY_TYPES = ["Decimal shift", "Digit swap", "DL / corrected\nbasis swap", "psig / psia\nmix-up",
                  "Unit swap", "All types"]
RECOVERY_WITH = [40.0, 38.9, 40.0, 56.5, 35.7, 42.5]
RECOVERY_WITHOUT = [26.7, 5.0, 0.0, 54.5, 33.3, 21.8]
# results/final/per_property_recall.md: recall by property (labeled values in brackets)
PER_PROPERTY = [  # name, labeled values, agent, RAG, direct
    ("Relative volume", 231, 98.7, 71.1, 41.8), ("Oil viscosity", 148, 77.0, 59.9, 36.5),
    ("Solution GOR", 144, 75.9, 53.2, 3.2), ("Oil FVF", 131, 70.2, 31.8, 3.1),
    ("Oil density", 112, 83.6, 51.5, 5.7), ("Gas gravity", 102, 80.4, 68.6, 7.2),
    ("Gas Z factor", 64, 91.1, 75.0, 3.6), ("Oil compressibility", 47, 22.7, 54.6, 35.5),
    ("Bubble point", 27, 77.8, 82.7, 60.5), ("Gas FVF", 23, 68.1, 34.8, 0.0),
    ("Stock-tank API/density", 16, 41.7, 50.0, 4.2), ("Reservoir temperature", 11, 75.8, 87.9, 51.5),
    ("Reservoir pressure", 10, 86.7, 56.7, 40.0)]
# analysis/out/dev_vs_test.md
DEV_VS_TEST = [
    ("Recall", "94.7", "79.6"), ("Precision", "95.7", "89.9"), ("Value accuracy", "99.6", "97.2"),
    ("Unit accuracy", "96.7", "74.8"), ("Submitted", "2 of 2", "19 of 24"),
    ("Injected errors recovered", "70.8%", "42.5%"), ("Clean values flagged by a check", "4.4%", "52.0%"),
    ("Label units the checker doesn't know", "0.0%", "16.8%")]
# analysis/out/sensitivity_15_9_19A.md (15/9-19 A, 3 runs pooled: recall / precision)
SENSITIVITY = [
    ("Official labels", "48.9 / 46.8", "57.8 / 45.6", "6.7 / 27.3", "79.6 / 89.9"),
    ("+ p.33 reservoir temperature", "50.0 / 51.1", "60.4 / 50.9", "10.4 / 45.5", "79.6 / 90.0"),
    ("Strict: drop flowing pressures", "42.9 / 38.3", "57.1 / 42.9", "11.9 / 45.5", "79.5 / 89.8"),
    ("Inclusive: add flowing temperatures", "51.0 / 55.3", "62.7 / 56.1", "9.8 / 45.5", "79.6 / 90.1")]
# Costs: run summaries in results/final/runs (agent tool-loop model; the extractor is free),
# runs/llm_calls.jsonl by model, and the OpenRouter balance printed 2026-11-09.
COSTS = [
    ("Agent, clean runs (24)", "$0.76", "$0.032 per run"),
    ("Agent, error injection (24)", "$0.85", "$0.035 per run"),
    ("RAG and direct (144 runs)", "$0.00", "free extractor"),
    ("Final evaluation, all 192 runs", "$1.61", ""),
    ("Agent loop, whole project (2,910 calls)", "$2.49", "qwen3.8-flash"),
    ("Reader B labels (77 calls)", "$3.05", "gemini-4-argon"),
    ("Mistral Large trial, dropped (33 calls)", "$1.77", "tuning round 2"),
    ("Whole project, OpenRouter balance", "$7.85", "of the $25 course key")]

# --------------------------------------------------------------------------
# Look
# --------------------------------------------------------------------------

NAVY, INK, MUTED, LINE = "14213D", "1F2937", "5B6474", "D5DBE3"
CARD, CARD2, WHITE = "EEF3F7", "E3EEF0", "FFFFFF"
AGENT, RAG, DIRECT, AGENT_LIGHT = "0E7C7B", "D98E04", "7C8796", "8CCBC9"
ACCENT = "C2410C"  # warnings and caveats
FONT = "Calibri"
W, H = 13.333, 7.5
LEFT, TOP, CONTENT_W = 0.6, 1.75, 13.333 - 1.2


def rgb(hex_: str) -> RGBColor:
    return RGBColor.from_string(hex_)


# --------------------------------------------------------------------------
# Building blocks
# --------------------------------------------------------------------------


def blank(prs: Presentation, dark: bool = False):
    """A blank slide with a white (or navy) background."""
    s = prs.slides.add_slide(prs.slide_layouts[6])
    s.background.fill.solid()
    s.background.fill.fore_color.rgb = rgb(NAVY if dark else WHITE)
    return s


def _run_style(run, size: float, bold: bool, color: str, italic: bool = False) -> None:
    run.font.name, run.font.size, run.font.bold, run.font.italic = FONT, Pt(size), bold, italic
    run.font.color.rgb = rgb(color)


def _bullet(paragraph, level_in: float = 0.32) -> None:
    """A real bullet (not a typed '•'), with a hanging indent."""
    pPr = paragraph._p.get_or_add_pPr()
    pPr.set("marL", str(Emu(Inches(level_in))))
    pPr.set("indent", str(-Emu(Inches(level_in))))
    font = etree.SubElement(pPr, qn("a:buFont"))
    font.set("typeface", "Arial")
    char = etree.SubElement(pPr, qn("a:buChar"))
    char.set("char", "•")


def text(slide, x, y, w, h, paras, size=20, color=INK, bold=False, bullets=False,
         align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, space_after=8, name=None):
    """A text box. `paras` is a list of strings or of lists of (text, options) runs."""
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    if name:
        box.name = name
    tf = box.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = Inches(0.05)
    tf.margin_top = tf.margin_bottom = Inches(0.03)
    for i, para in enumerate(paras):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.space_after = Pt(space_after)
        runs = [(para, {})] if isinstance(para, str) else para
        for t, opt in runs:
            r = p.add_run()
            r.text = t
            _run_style(r, opt.get("size", size), opt.get("bold", bold), opt.get("color", color),
                       opt.get("italic", False))
        if bullets:
            _bullet(p)
    return box


def title(slide, words: str, dark: bool = False, size: float = 30) -> None:
    """The slide title: a full-sentence takeaway, same place on every content slide."""
    text(slide, LEFT, 0.38, CONTENT_W, 1.2, [words], size=size, bold=True,
         color=WHITE if dark else NAVY, anchor=MSO_ANCHOR.MIDDLE, space_after=0, name="Title")


def footer(slide, n: int, dark: bool = False) -> None:
    text(slide, W - 4.6, H - 0.45, 4.0, 0.3, [f"Itoro Koffi · CSC 7700 · {n}"], size=11,
         color="9AA3B2" if dark else MUTED, align=PP_ALIGN.RIGHT, space_after=0)


def card(slide, x, y, w, h, fill=CARD, line=None, shape=MSO_SHAPE.ROUNDED_RECTANGLE):
    sh = slide.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
    sh.fill.solid()
    sh.fill.fore_color.rgb = rgb(fill)
    if line:
        sh.line.color.rgb = rgb(line)
        sh.line.width = Pt(1.25)
    else:
        sh.line.fill.background()
    sh.shadow.inherit = False
    if shape == MSO_SHAPE.ROUNDED_RECTANGLE:
        sh.adjustments[0] = 0.08
    return sh


def label_in(shape, paras, size=18, color=INK, bold=False, align=PP_ALIGN.CENTER,
             anchor=MSO_ANCHOR.MIDDLE):
    """Text inside a shape."""
    tf = shape.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    for m in ("margin_left", "margin_right"):
        setattr(tf, m, Inches(0.1))
    tf.margin_top = tf.margin_bottom = Inches(0.05)
    for i, para in enumerate(paras):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        runs = [(para, {})] if isinstance(para, str) else para
        for t, opt in runs:
            r = p.add_run()
            r.text = t
            _run_style(r, opt.get("size", size), opt.get("bold", bold), opt.get("color", color),
                       opt.get("italic", False))


def dot(slide, x, y, d, fill, label, size=18):
    """A numbered circle: the deck's visual motif."""
    c = slide.shapes.add_shape(MSO_SHAPE.OVAL, Inches(x), Inches(y), Inches(d), Inches(d))
    c.fill.solid()
    c.fill.fore_color.rgb = rgb(fill)
    c.line.fill.background()
    c.shadow.inherit = False
    label_in(c, [label], size=size, color=WHITE, bold=True)
    c.text_frame.margin_left = c.text_frame.margin_right = Inches(0)
    return c


def arrow(slide, x1, y1, x2, y2, color=MUTED, width=2.0):
    con = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    con.line.color.rgb = rgb(color)
    con.line.width = Pt(width)
    ln = con.line._get_or_add_ln()
    tail = etree.SubElement(ln, qn("a:tailEnd"))
    tail.set("type", "triangle")
    tail.set("w", "med")
    tail.set("len", "med")
    return con


def notes(slide, words: str) -> None:
    slide.notes_slide.notes_text_frame.text = " ".join(words.split())


def table(slide, x, y, w, rows, col_w, size=18, header_fill=NAVY, row_h=0.46, first_bold=False,
          col_colors=None):
    """A plain table: header row in navy, light banding."""
    shape = slide.shapes.add_table(len(rows), len(rows[0]), Inches(x), Inches(y), Inches(w),
                                   Inches(row_h * len(rows)))
    tbl = shape.table
    for j, cw in enumerate(col_w):
        tbl.columns[j].width = Inches(cw)
    for i, row in enumerate(rows):
        tbl.rows[i].height = Inches(row_h)
        for j, val in enumerate(row):
            cell = tbl.cell(i, j)
            cell.fill.solid()
            cell.fill.fore_color.rgb = rgb(header_fill if i == 0 else (CARD if i % 2 else WHITE))
            cell.margin_left = cell.margin_right = Inches(0.08)
            cell.margin_top = cell.margin_bottom = Inches(0.03)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            tf = cell.text_frame
            tf.word_wrap = True
            p = tf.paragraphs[0]
            p.alignment = PP_ALIGN.LEFT if j == 0 else PP_ALIGN.CENTER
            r = p.add_run()
            r.text = str(val)
            color = WHITE if i == 0 else INK
            if i > 0 and j == 0 and col_colors:
                color = col_colors.get(str(val), INK)
            _run_style(r, size, i == 0 or (first_bold and j == 0), color)
    return shape


def bar_chart(slide, x, y, w, h, categories, series, colors, kind=XL_CHART_TYPE.COLUMN_CLUSTERED,
              labels=True, label_size=14, axis_size=16, legend=True, gap=70, max_=100):
    data = CategoryChartData()
    data.categories = categories
    for name, values in series:
        data.add_series(name, values)
    gf = slide.shapes.add_chart(kind, Inches(x), Inches(y), Inches(w), Inches(h), data)
    ch = gf.chart
    ch.font.name = FONT
    ch.font.size = Pt(axis_size)
    ch.font.color.rgb = rgb(INK)
    ch.has_legend = legend
    if legend:
        ch.legend.position = XL_LEGEND_POSITION.TOP
        ch.legend.include_in_layout = False
        ch.legend.font.size = Pt(16)
    plot = ch.plots[0]
    plot.gap_width = gap
    plot.overlap = -8
    if labels:
        plot.has_data_labels = True
        dl = plot.data_labels
        dl.number_format = "0.0"
        dl.number_format_is_linked = False
        dl.position = XL_LABEL_POSITION.OUTSIDE_END
        dl.font.size = Pt(label_size)
        dl.font.color.rgb = rgb(INK)
    for s, c in zip(plot.series, colors):
        s.format.fill.solid()
        s.format.fill.fore_color.rgb = rgb(c)
        s.format.line.fill.background()
    va = ch.value_axis
    va.minimum_scale, va.maximum_scale = 0, max_
    va.has_major_gridlines = True
    va.major_gridlines.format.line.color.rgb = rgb(LINE)
    va.major_gridlines.format.line.width = Pt(0.75)
    va.format.line.fill.background()
    va.tick_labels.font.size = Pt(14)
    va.tick_labels.font.color.rgb = rgb(MUTED)
    ca = ch.category_axis
    ca.format.line.color.rgb = rgb(LINE)
    ca.tick_labels.font.size = Pt(axis_size)
    ca.tick_labels.font.color.rgb = rgb(INK)
    return ch


# --------------------------------------------------------------------------
# Slides
# --------------------------------------------------------------------------


def s01_title(prs):
    s = blank(prs, dark=True)
    text(s, 0.9, 1.7, 11.5, 2.4, ["PVT-Agent: Self-Correcting Extraction of Fluid Properties "
                                  "from Legacy Lab Reports"], size=40, bold=True, color=WHITE)
    text(s, 0.9, 4.25, 11.5, 0.6, ["An LLM agent that reads scanned PVT reports, checks every value "
                                   "against reservoir-engineering rules, and goes back to the page "
                                   "when a check fails"], size=20, color="C9D3E0")
    text(s, 0.9, 5.55, 11.5, 1.0, [[("Itoro Koffi", {"bold": True, "color": WHITE})],
                                   "CSC 7700 · AI & LLM Development · Louisiana State University"],
         size=20, color="C9D3E0", space_after=4)
    for i, c in enumerate((AGENT, RAG, DIRECT)):
        dot(s, 11.15 + i * 0.45, 5.75, 0.3, c, "", size=10)
    notes(s, """Hello everyone. My project is PVT-Agent: an AI agent that pulls fluid-property
    data out of old, scanned laboratory reports and checks it before anyone uses it. PVT stands for
    pressure, volume and temperature: the lab measurements that tell a reservoir engineer how the
    oil and gas in a reservoir behave. In the next ten minutes I will show why this data is hard to
    get at, how the agent works, what its engineering checks are, and how it compares with two
    simpler approaches on eight reports it never saw during development. About four minutes of the
    talk is a demo built from replays of real test runs. I will also be honest about what went
    wrong, because the error analysis taught me as much as the headline numbers.""")


def s02_problem(prs):
    s = blank(prs)
    title(s, "Decades of fluid-property data sit in scanned reports that engineers still retype by hand")
    text(s, LEFT, TOP + 0.1, 6.3, 4.6, [
        "Norway's Sodir FactPages list 99 PVT-type documents from 47 wellbores, all drilled 1968–1984",
        "Bubble point, Rs, Bo and viscosity feed reserves estimates, material balance and facility design",
        "Retyping is slow, and one misplaced decimal travels into every model downstream",
        "Goal: every value with its unit as printed, test, conditions and source page, then checked",
    ], size=20, bullets=True, space_after=14)
    pic = s.shapes.add_picture(str(ASSETS / "dev_34_10_7_p12_dl_table.png"), Inches(7.45), Inches(1.65),
                               height=Inches(5.0))
    pic.line.color.rgb = rgb(LINE)
    pic.line.width = Pt(1)
    text(s, 7.45, 6.68, 5.4, 0.4, ["Dev report 34/10-7: differential-depletion table (PDF page 12)"],
         size=12, color=MUTED, space_after=0)
    footer(s, 2)
    notes(s, """The Norwegian Offshore Directorate publishes well data on its FactPages site. Its
    document index lists 99 PVT-type documents from 47 wellbores, all drilled between 1968 and 1984,
    and the reports are mostly scans of typewritten lab studies. On the right is a real page from one of my
    development reports: a differential depletion table with formation volume factor, solution
    gas-oil ratio and density at each pressure. These numbers drive reserves estimates, material
    balance and the design of separators and pipelines. Today an engineer typically retypes them by
    hand, which is slow, and a single misplaced decimal point travels into every model built on top.
    So the goal is to extract every value with its unit exactly as printed, the test and the
    conditions, and the page it came from, and then to check it like an engineer would.""")


def s03_prior(prs):
    s = blank(prs)
    title(s, "LLMs can read documents, but the extracted numbers are rarely checked against engineering knowledge")
    cards = [
        ("RAG", "Lewis et al. (2020)", "Retrieve relevant passages, then generate: grounding, not checking"),
        ("Well records", "Ma et al. (2024), Sci. Reports", "LLM extraction from historical well records; "
                                                           "harder on degraded scans"),
        ("Agentic AI", "SPE-793947-MS (2025)\nSPE-792905 (2025)", "Physics-informed and tool-guided "
                                                                "agents for petroleum engineering"),
        ("Correlations", "Standing (1947); Vasquez & Beggs (1980)", "Estimate Pb, Rs and Bo from "
                                                                   "GOR, gravities and temperature"),
    ]
    cw, gap, y = 2.85, 0.27, TOP + 0.05
    for i, (head, ref, body) in enumerate(cards):
        x = LEFT + i * (cw + gap)
        card(s, x, y, cw, 3.15)
        text(s, x + 0.2, y + 0.18, cw - 0.4, 0.5, [head], size=22, bold=True, color=NAVY, space_after=0)
        text(s, x + 0.2, y + 0.72, cw - 0.4, 0.75, ref.split("\n"), size=16, color=AGENT, bold=True,
             space_after=0)
        text(s, x + 0.2, y + 1.45, cw - 0.4, 1.6, [body], size=18, color=INK, space_after=0)
    gap_box = card(s, LEFT, 5.2, CONTENT_W, 1.3, fill=NAVY)
    label_in(gap_box, [[("The gap: ", {"bold": True, "color": "8CCBC9"}),
                        ("extracted values are used as read. Nothing asks whether a bubble point fits "
                         "the correlations, whether Bo falls with pressure, or whether a unit is psig "
                         "or psia.", {"color": WHITE})]], size=20, align=PP_ALIGN.LEFT)
    footer(s, 3)
    notes(s, """Four lines of work meet here. Retrieval-augmented generation, from Lewis and
    colleagues in 2020, grounds a language model in retrieved text, but it grounds; it does not
    check. Ma and colleagues in 2024 used an LLM to extract information from historical well records
    and found degraded scans much harder. Two 2025 SPE papers explore agentic AI in petroleum
    engineering: a physics-informed assistant for production, and tool-guided agents for numerical
    precision. And the classic correlations, Standing from 1947 and Vasquez and Beggs from 1980,
    estimate bubble point, solution GOR and formation volume factor from a few inputs. What I did not
    find is work that takes extracted PVT values and checks them against that engineering knowledge:
    does the bubble point fit the correlations, does Bo fall below the bubble point, is a pressure
    gauge or absolute. That is the gap this project targets.""")


def s04_data(prs):
    s = blank(prs)
    title(s, "Eleven real reports and 1,066 double-read test labels make the evaluation honest")
    stats = [("11", "reports from Sodir FactPages,\n1968–1998", NAVY), ("3 / 8", "dev / test split,\nfixed before tuning", AGENT),
             ("1,066", "test labels, value + unit\n+ conditions + page", RAG), ("0", "numeric disagreements\nbetween the two readers", ACCENT)]
    cw, gap = 2.85, 0.27
    for i, (big, small, color) in enumerate(stats):
        x = LEFT + i * (cw + gap)
        card(s, x, TOP + 0.05, cw, 2.25)
        text(s, x, TOP + 0.2, cw, 0.95, [big], size=46, bold=True, color=color, align=PP_ALIGN.CENTER,
             space_after=0)
        text(s, x + 0.1, TOP + 1.15, cw - 0.2, 1.0, small.split("\n"), size=17, color=INK,
             align=PP_ALIGN.CENTER, space_after=0)
    text(s, LEFT, 4.35, CONTENT_W, 2.4, [
        "Typewritten Core Lab and Flopetrol studies, OCR'd with Tesseract; NLOD 2.0 open licence",
        "Double read: Reader A (Claude, from page images) and Reader B (Gemini), two model families",
        "I adjudicated 374 review rows: reader differences and check questions on units, test types",
        "Test pages stayed closed during development; the agent was frozen before any test run",
    ], size=19, bullets=True, space_after=10)
    footer(s, 4)
    notes(s, """The data are eleven real reports from Sodir FactPages, from 1968 to 1998,
    typewritten studies from labs like Core Lab and Flopetrol. Three are for development and eight
    are held out for testing; I fixed that split before any tuning, and I never opened a test page
    while developing. The labels were double-read by two different model families: Claude reading
    the page images, and Gemini. Where they differed, or a check raised a question, I adjudicated:
    374 review rows in total, about units, test types and which printed numbers count as values. Notably, the two readers
    never disagreed on a single number in the test set. That gives 1,066 test labels, each with its
    value, unit as printed, test type, conditions and page. One caveat: these are model-read labels
    with human adjudication, not fully manual labels.""")


def s05_architecture(prs):
    s = blank(prs)
    title(s, "The pipeline turns a scanned PDF into a validated record where every value has a source")
    boxes = [("Scanned PDF", "FactPages report"), ("OCR + page images", "Tesseract text,\nPNG per page"),
             ("Page index", "table pages,\nheadings, PVT terms"), ("Agent loop", "tool calls,\nvision extractor"),
             ("Validated record", "value, unit as printed,\ntest, conditions, page"),
             ("Scorer", "against the\n1,066 labels")]
    bw, bh, y = 1.78, 1.75, 2.45
    gap = (CONTENT_W - 6 * bw) / 5
    centers = []
    for i, (head, sub) in enumerate(boxes):
        x = LEFT + i * (bw + gap)
        fill = AGENT if head == "Agent loop" else (NAVY if head == "Validated record" else CARD)
        b = card(s, x, y, bw, bh, fill=fill)
        dark = fill in (AGENT, NAVY)
        label_in(b, [[(head, {"bold": True, "size": 18, "color": WHITE if dark else NAVY})],
                     [(sub, {"size": 15, "color": "E6F2F2" if dark else MUTED})]], size=16)
        centers.append((x, x + bw))
    for (a0, a1), (b0, b1) in zip(centers, centers[1:]):
        arrow(s, a1 + 0.04, y + bh / 2, b0 - 0.04, y + bh / 2)
    # validation rules under the agent loop
    ax0, ax1 = centers[3]
    rules = card(s, ax0 - 0.35, 5.0, (ax1 - ax0) + 0.7, 1.1, fill=CARD2, line=AGENT)
    label_in(rules, [[("Checks R1–R12", {"bold": True, "color": AGENT})],
                     [("units · ranges · trends · correlations", {"size": 14, "color": INK})]], size=17)
    mid = (ax0 + ax1) / 2
    arrow(s, mid - 0.25, y + bh + 0.05, mid - 0.25, 4.95, color=AGENT)
    arrow(s, mid + 0.25, 4.95, mid + 0.25, y + bh + 0.05, color=AGENT)
    text(s, LEFT, 5.15, 4.9, 1.3, ["Models: qwen3.8-flash runs the tool loop; nemotron-3.5-super-vl "
                                   "(free) reads one page image per call, with its OCR text as a hint"],
         size=16, color=MUTED, space_after=0)
    footer(s, 5)
    notes(s, """Here is the whole pipeline. A scanned PDF from FactPages is OCR'd with Tesseract and
    each page is rendered as an image. A page index, built only from the OCR text, lists the pages
    that look like data tables, with their headings and PVT terms, so the agent knows what it must
    cover before it may submit. Then the agent loop runs. A small model, qwen3.8-flash, decides which
    tool to call next; a vision model, Nemotron, reads one page image at a time, with the page's OCR
    text as a hint. Every value goes through the engineering checks, R1 to R12, and comes back with
    findings. The output is a validated record: each value with its unit as printed, test type,
    conditions and source page. Finally a scorer compares it with the labels. The same extractor and
    scorer are used for the two baselines.""")


def s06_loop(prs):
    s = blank(prs)
    title(s, "The agent works like an engineer: find the tables, extract, check, go back, then submit")
    steps = [("Find", ["page_index", "search_report", "read_page_text", "skip_page"]),
             ("Extract", ["extract_from_page", "add_values", "list_values"]),
             ("Check", ["run_checks", "convert_units", "correlation_estimate"]),
             ("Recover", ["targeted reread", "update_value", "remove_value"]),
             ("Submit", ["submit (checks again)", "ask_user"])]
    cw, gap, y = 2.3, 0.15, TOP + 0.05
    for i, (head, tools) in enumerate(steps):
        x = LEFT + i * (cw + gap)
        ch = s.shapes.add_shape(MSO_SHAPE.CHEVRON if i else MSO_SHAPE.PENTAGON, Inches(x), Inches(y),
                                Inches(cw), Inches(0.8))
        ch.fill.solid()
        ch.fill.fore_color.rgb = rgb(AGENT if head in ("Check", "Recover") else NAVY)
        ch.line.fill.background()
        ch.shadow.inherit = False
        label_in(ch, [head], size=20, color=WHITE, bold=True)
        card(s, x + 0.05, y + 1.0, cw - 0.1, 1.95)
        text(s, x + 0.1, y + 1.1, cw - 0.2, 1.8, tools, size=16, color=INK, space_after=4)
    text(s, LEFT, 4.95, CONTENT_W, 1.6, [
        "Custom Python harness, no LangChain: 40-step budget, $0.50 cost cap, every step traced",
        "The record lives in code: the model adds and fixes values by id and never retypes a number",
        "Every change is logged with its reason, so each value can be traced to a page and a decision",
    ], size=19, bullets=True, space_after=6)
    footer(s, 6)
    notes(s, """The agent follows the same routine an engineer would. First it finds the tables,
    using the page index, search and the OCR text. Then it extracts a page with the vision model and
    adds the values it wants to keep. Then it runs the checks. When a check fails, it recovers: it
    rereads exactly the row in question with a targeted extraction, and updates or removes the value.
    Finally it submits, and submit runs the checks again, so nothing slips through unchecked. I wrote
    the harness myself, without LangChain, with a forty-step budget and a fifty-cent cost cap. An
    important design choice is that the record lives in Python, not in the model's context. The model
    never retypes a number; it adds values by id and fixes them by id, and every change is logged with
    its reason.""")


def s07_checks(prs):
    s = blank(prs)
    title(s, "Twelve engineering checks catch what a reservoir engineer would catch at a glance")
    top = card(s, LEFT, TOP - 0.05, CONTENT_W, 0.85, fill=CARD2)
    label_in(top, [[("Units: ", {"bold": True, "color": AGENT}),
                    ("psia = psig + 14.7; Rs and Bo per residual-oil barrel (DL) or stock-tank barrel "
                     "(separator).   ", {}),
                    ("Correlations: ", {"bold": True, "color": AGENT}),
                    ("Standing (1947), Vasquez-Beggs (1980)", {})]], size=17, align=PP_ALIGN.LEFT)
    rules = [("R1 Units", "bare 'psi': gauge or absolute?"), ("R2 Ranges", "oil density 7.9 g/cc"),
             ("R3 DL trends", "density must rise below Pb"), ("R4 CCE", "V/Vsat must be < 1 above Pb"),
             ("R5 Pb vs reservoir", "Pb above reservoir pressure"), ("R6 Consistency", "DL Bo largest at Pb"),
             ("R7 Decimal shift", "Pb 59,900 = 11.5× Standing/VB"), ("R8 Correlations", "far from every estimate"),
             ("R9 Duplicates", "GOR 90 vs 111.8, same test"), ("R10 Basis", "DL Rs per stock-tank barrel"),
             ("R11 OCR cross-check", "0.274 not in the page text"), ("R12 Table consistency", "one row psia, rest psig")]
    cols, cw, rh, gap = 3, 3.95, 0.92, 0.13
    y0 = TOP + 1.0
    for i, (head, ex) in enumerate(rules):
        r, c = divmod(i, cols)
        x, y = LEFT + c * (cw + gap), y0 + r * (rh + 0.08)
        card(s, x, y, cw, rh)
        text(s, x + 0.15, y + 0.06, cw - 0.3, 0.42, [head], size=18, bold=True, color=NAVY, space_after=0)
        text(s, x + 0.15, y + 0.46, cw - 0.3, 0.42, [ex], size=17, color=INK, space_after=0)
    footer(s, 7)
    notes(s, """These are the twelve checks. Two ideas sit underneath. Units: a pressure in psig is
    14.7 psi less than in psia, and Rs and Bo mean different things per barrel of residual oil after a
    differential liberation than per stock-tank barrel after a separator test. Correlations: Standing
    and Vasquez-Beggs give independent estimates of bubble point, Rs and Bo. Each card shows a real
    example from the test runs. R2 catches an oil density of 7.9 grams per cc. R3 knows density must
    rise as pressure falls below the bubble point. R7 caught a bubble point of 59,900 psi because it is
    11.5 times the correlation estimate. R11 compares a vision reading with the OCR text. R12 notices
    one row in psia when the rest of the table is psig. Each finding comes with a suggested recovery
    action.""")


def s08_eval(prs):
    s = blank(prs)
    title(s, "All three systems share one extractor and one scorer, so the comparison is fair")
    systems = [("Direct LLM", DIRECT, "All OCR text of the report in one call (chunked if too long)"),
               ("Conventional RAG", RAG, "BM25 retrieves the top pages per property group; images + OCR"),
               ("Agent", AGENT, "Tool loop with checks and targeted rereads")]
    cw, gap = 3.9, 0.2
    for i, (name, color, body) in enumerate(systems):
        x = LEFT + i * (cw + gap)
        card(s, x, TOP, cw, 1.85)
        dot(s, x + 0.2, TOP + 0.22, 0.42, color, str(i + 1), size=16)
        text(s, x + 0.75, TOP + 0.18, cw - 0.9, 0.5, [name], size=22, bold=True, color=color, space_after=0)
        text(s, x + 0.2, TOP + 0.8, cw - 0.4, 1.0, [body], size=18, color=INK, space_after=0)
    text(s, LEFT, 3.95, 6.0, 2.8, [
        "Same extractor (nemotron-3.5-super-vl), prompt and scorer",
        "3 runs per test report per system: 72 clean runs",
        "Agent frozen at tag agent-freeze-v2 before any test run",
    ], size=19, bullets=True, space_after=10)
    box = card(s, 6.85, 3.95, 5.88, 2.75, fill=CARD2)
    text(s, 7.05, 4.05, 5.5, 2.6, [
        [("Error injection: 120 runs", {"bold": True, "color": AGENT, "size": 20})],
        "About 10% of first readings corrupted on purpose: decimal shift, digit swap, unit swap, "
        "psig/psia, DL/corrected basis",
        "Agent with recovery (2 seeds), without recovery (1 seed), and the rules alone on RAG and "
        "direct records",
    ], size=17, space_after=6)
    del box
    footer(s, 8)
    notes(s, """To compare fairly, all three systems use the same vision extractor, the same
    extraction prompt and the same scorer. Direct extraction sends all the report's OCR text to the
    model in one call. Conventional RAG retrieves the best pages for each group of properties with
    BM25 and sends their images. The agent is the tool loop with checks. Each system ran three times
    on each of the eight test reports: 72 clean runs. I froze the agent, with a git tag, before any
    test run. To test self-correction, I also corrupted about ten percent of the extractor's first
    readings on purpose, in five realistic ways, and ran the agent with recovery on two seeds and
    without recovery on one. For the baselines, the same corruption was applied to their records and
    the rules ran once, which measures detection alone.""")


def s09_results_clean(prs):
    s = blank(prs)
    title(s, "The agent finds 80% of labeled values: 21 points more than RAG and four times direct extraction")
    names = list(OVERALL)
    bar_chart(s, LEFT - 0.1, TOP - 0.1, 7.3, 5.2, ["Recall", "Precision", "Value accuracy"],
              [(("Agent" if n == "Agent" else "Conventional RAG" if n == "RAG" else "Direct LLM"),
                OVERALL[n][:3]) for n in names], [AGENT, RAG, DIRECT])
    rows = [["", "Agent", "RAG", "Direct"]]
    for k, idx in (("Recall", 0), ("Precision", 1), ("Value acc.", 2), ("Unit acc.", 3), ("Page acc.", 4)):
        rows.append([k] + [f"{OVERALL[n][idx]:.1f}" for n in names])
    table(s, 7.75, TOP + 0.2, 4.95, rows, [1.65, 1.1, 1.1, 1.1], size=18)
    text(s, 7.75, TOP + 3.15, 4.95, 1.5, ["Micro-averaged over 3,198 labeled values (8 reports × 3 runs). "
                                          "Unit accuracy: see slide 11."], size=15, color=MUTED, space_after=0)
    footer(s, 9)
    notes(s, """Here are the clean results. Recall is the share of labeled values a system found.
    The agent found 79.6 percent; conventional RAG 58.8; direct extraction 20.5. Precision, the share
    of what a system reported that matches a label, is also highest for the agent, at 89.9 percent.
    Once a value is found, all three systems read the number right almost every time: value accuracy
    is above 92 percent for all of them, and page accuracy is about 98 to 99 percent. So the
    difference is mostly coverage: the agent goes through the report table by table and does not
    stop until the page index says everything is covered. There is one column where the agent is
    worst, unit accuracy at 74.8 percent. I will come back to that on the lessons slide, because it
    turned out to be an artifact of the unit checker.""")


def s10_results_injection(prs):
    s = blank(prs)
    title(s, "With recovery, twice as many injected errors end up fixed, and almost no correct number breaks")
    bar_chart(s, LEFT - 0.1, TOP - 0.1, 7.6, 5.2, RECOVERY_TYPES,
              [("Agent, with recovery", RECOVERY_WITH), ("Agent, no recovery", RECOVERY_WITHOUT)],
              [AGENT, AGENT_LIGHT], label_size=13, axis_size=14, gap=55)
    stats = [("42.5% vs 21.8%", "of recoverable injected errors fixed, with vs without recovery"),
             ("205 of 206", "\"false fixes\" were the same unit respelled (e.g. centipoises → cP)"),
             ("+20 and +27", "net values fixed per seed, counting genuine harm (without recovery: −1)")]
    y = TOP
    for big, small in stats:
        card(s, 7.95, y, 4.78, 1.55)
        text(s, 8.1, y + 0.08, 4.5, 0.62, [big], size=28, bold=True, color=AGENT, space_after=0)
        text(s, 8.1, y + 0.7, 4.5, 0.8, [small], size=16, color=INK, space_after=0)
        y += 1.7
    footer(s, 10)
    notes(s, """Now the error-injection results. With recovery on, the agent ended with 42.5 percent
    of the recoverable injected errors fixed in its final record; with rereads blocked, 21.8 percent.
    Recovery roughly doubles the fix rate, and it helps most on digit swaps and DL basis swaps. The
    official metric also reports 206 'false fixes': correct values the agent changed. When I looked,
    205 of them were the same unit in a different spelling, like 'centipoises' rewritten as 'cP'.
    Only one correct number was actually broken. Counting genuine harm only, recovery gained 20 values
    on one seed and 27 on the other, while the agent without recovery came out at minus one. The
    without-recovery agent still fixed some errors itself, by comparing values with the page text
    before it ran any check.""")


def s11_lessons(prs):
    s = blank(prs)
    title(s, "The biggest weakness was the unit checker's vocabulary, not the agent's reading")
    lessons = [
        ("1", "The R1 unit list came from the dev reports", "R1 alone flagged 47% of the uncorrupted test "
         "values, and the agent 'over-fixed' spellings like Gms/Cc → g/cm3"),
        ("2", "Scans print their own page numbers", "PDF page 12 prints '- 10 -': pages must come from "
         "the image position, not the text"),
        ("3", "OCR can't catch a shared misread", "When the extractor copies an OCR digit error, both "
         "readings agree and R11 passes it"),
        ("4", "A rotated table page was missed", "7/12-6 p.12 never entered the page index: 69 DL labels "
         "lost in 4 of 6 runs"),
    ]
    y = TOP
    for n, head, body in lessons:
        dot(s, LEFT, y + 0.1, 0.55, ACCENT if n == "1" else NAVY, n, size=20)
        text(s, LEFT + 0.75, y, 7.1, 0.45, [head], size=20, bold=True, color=NAVY, space_after=0)
        text(s, LEFT + 0.75, y + 0.45, 7.1, 0.75, [body], size=17, color=INK, space_after=0)
        y += 1.24
    callout = card(s, 8.85, TOP, 3.88, 4.75, fill=NAVY)
    del callout
    text(s, 9.05, TOP + 0.3, 3.5, 1.2, ["~95%"], size=60, bold=True, color="8CCBC9",
         align=PP_ALIGN.CENTER, space_after=0)
    text(s, 9.05, TOP + 1.6, 3.5, 2.9, [
        "unit accuracy for all three systems when spelling variants count as correct",
        [("Agent 95.0 · RAG 95.2 · Direct 95.6 (post-hoc)", {"size": 15, "color": "C9D3E0"})]],
        size=18, color=WHITE, align=PP_ALIGN.CENTER, space_after=10)
    footer(s, 11)
    notes(s, """Here is what the error analysis taught me. First, the unit checker's vocabulary came
    from the three dev reports. The test reports spell units differently, like 'centipoises' or 'Gms
    per cc'. The unit rule alone flagged 47 percent of the values that were not corrupted, and the
    agent spent effort rewriting spellings. That is behind its low official unit score: counted by meaning, all three
    systems get about 95 percent of units right. Second, scanned pages print their own page numbers,
    which differ from the PDF's, so the page must come from the image position. Third, comparing a
    vision reading with OCR cannot catch an error both share, because the extractor sees the OCR text
    as a hint. Fourth, one rotated table page never entered the page index, which cost 69 labels in
    four of six runs on that report.""")


def s12_demo(prs):
    s = blank(prs)
    title(s, "Demo: the agent catches a bad reading, goes back to the page, and fixes it")
    replays = [
        ("1", "A clean test run", "7/8-3: 97.6% of labeled values found; every number, unit and page right"),
        ("2", "Check, reread, fix", "An injected density of 0.07176 g/cc fails R2, R3 and R7; a targeted "
         "reread gives 0.7176"),
        ("3", "DL vs separator basis", "7/12-6: Rs and Bo kept per residual-oil or stock-tank barrel; "
         "DL 24 of 25, separator 16 of 16"),
        ("4", "A correlation check", "A bubble point of 59,900 psi is 11.5× the Standing/VB estimate; "
         "the reread gives 5,990"),
    ]
    y = TOP
    for n, head, body in replays:
        card(s, LEFT, y, CONTENT_W, 1.02)
        dot(s, LEFT + 0.22, y + 0.24, 0.55, AGENT, n, size=20)
        text(s, LEFT + 1.0, y + 0.08, 3.6, 0.85, [head], size=21, bold=True, color=NAVY,
             anchor=MSO_ANCHOR.MIDDLE, space_after=0)
        text(s, LEFT + 4.6, y + 0.08, 7.4, 0.85, [body], size=18, color=INK, anchor=MSO_ANCHOR.MIDDLE,
             space_after=0)
        y += 1.15
    text(s, LEFT, 6.4, CONTENT_W, 0.45, ["Replays of saved test runs (python demo/replay.py): "
                                         "no live model calls"], size=15, color=MUTED, space_after=0)
    footer(s, 12)
    notes(s, """Now the demo, about four minutes. Everything is a replay of saved runs from the
    final evaluation, so no model is called live. First, a clean run on report 7/8-3: the agent found
    97.6 percent of the labeled values, with every number, unit and page right. Second, the core idea:
    an injected error turns an oil density of 0.7176 into 0.07176; three checks flag it, the range
    check, the trend check and the decimal-shift check; the agent rereads exactly that row and fixes
    it. Third, the basis problem: on 7/12-6, Rs and Bo are kept per residual-oil barrel for the
    differential liberation and per stock-tank barrel for the separator tests. Fourth, a correlation
    check catches a bubble point of 59,900 psi as eleven and a half times the Standing and
    Vasquez-Beggs estimate. Let me switch to the terminal.""")


def s13_limits(prs):
    s = blank(prs)
    title(s, "The agent never asks for help, and a few report quirks still slip through")
    text(s, LEFT, TOP, 5.7, 0.5, ["Limitations"], size=22, bold=True, color=ACCENT, space_after=0)
    text(s, LEFT, TOP + 0.6, 5.7, 4.2, [
        "Never calls ask_user, even in interactive mode with a person there; it writes doubts into flags",
        "Misses an out-of-trend CCE value (2.0664): no rule checks that relative volume keeps rising",
        "Misses rotated table pages, and can't see a misread that the OCR text shares",
    ], size=19, bullets=True, space_after=12)
    card(s, 6.75, TOP - 0.05, 5.98, 4.1, fill=CARD2)
    text(s, 6.95, TOP, 5.6, 0.5, ["Future work"], size=22, bold=True, color=AGENT, space_after=0)
    text(s, 6.95, TOP + 0.6, 5.6, 4.2, [
        "Keep the printed unit immutable, add a normalized unit field, and build the vocabulary from real reports",
        "Detect page rotation before indexing",
        "Reread key values with a second model family",
        "Manual labels for a rigorous version of the evaluation",
    ], size=19, bullets=True, space_after=12)
    footer(s, 13)
    notes(s, """Some limitations. The agent never asks the user. In evaluation mode it is told
    nobody is there, but I also ran it once in interactive mode with a person available, and it still
    asked nothing; it records its doubts as flags instead. It also misses a CCE value printed as
    2.0664 that breaks the trend, because no rule checks that relative volume keeps rising as pressure
    falls, and it misses rotated pages. For future work, the biggest gain is in units: keep the printed
    unit untouched, add a separate normalized unit, and build the unit vocabulary from many real
    reports instead of three. Then page-rotation detection, rereading key values with a second model
    family so errors are not shared, and fully manual labels for a more rigorous evaluation.""")


def s14_conclusion(prs):
    s = blank(prs, dark=True)
    title(s, "Checking extractions against engineering rules makes legacy PVT data more complete and "
             "more trustworthy", dark=True)
    takeaways = [
        "An agent with checks found 80% of labeled values, against 59% for RAG and 21% for direct extraction",
        "Checking and rereading roughly doubled the share of injected errors fixed, with one genuine "
        "false fix in 16 runs",
        "Most remaining errors trace to the unit vocabulary, a fixable gap, not to reading",
    ]
    y = TOP + 0.1
    for i, t in enumerate(takeaways):
        dot(s, LEFT, y + 0.05, 0.55, (AGENT, RAG, "8CCBC9")[i], str(i + 1), size=20)
        text(s, LEFT + 0.8, y, 11.3, 0.9, [t], size=21, color=WHITE, space_after=0)
        y += 1.1
    text(s, LEFT, 5.45, CONTENT_W, 1.0, [[
        ("Cost: ", {"bold": True, "color": "8CCBC9"}),
        ("about $0.03 per report for the agent (the extractor is free); the final evaluation's "
         "192 runs cost $1.61, the whole project $7.85 of the $25 course budget.", {"color": "C9D3E0"})]],
        size=19, space_after=0)
    footer(s, 14, dark=True)
    notes(s, """To conclude, three takeaways. First, an agent that checks its own work found 80
    percent of the labeled values, against 59 percent for conventional RAG and 21 percent for direct
    extraction, with the best precision too. Second, checking and rereading roughly doubled the share
    of injected errors that ended up fixed, and in 16 runs it broke one correct number. Third, most of
    the remaining errors come from an incomplete unit vocabulary, which is a fixable engineering gap,
    not a failure to read the page. And it is cheap: about three cents per report for the agent's
    tool loop, because the extractor model is free. The whole final evaluation, 192 runs, cost
    $1.61, and the entire project used $7.85 of the 25-dollar course budget. Thank you; I am happy to
    take questions.""")


# -- backup -------------------------------------------------------------------


def b1_per_property(prs):
    s = blank(prs)
    title(s, "Backup: the agent leads on 9 of 13 properties; compressibility is its weak spot")
    # A horizontal bar chart draws the first category and series at the bottom;
    # reversing the category axis puts relative volume, and the agent, on top
    # (the value axis then sits above the bars).
    cats = [f"{n} ({k})" for n, k, *_ in PER_PROPERTY]
    series = [("Agent", [r[2] for r in PER_PROPERTY]), ("Conventional RAG", [r[3] for r in PER_PROPERTY]),
              ("Direct LLM", [r[4] for r in PER_PROPERTY])]
    ch = bar_chart(s, LEFT - 0.1, TOP - 0.15, CONTENT_W + 0.2, 5.3, cats, series, [AGENT, RAG, DIRECT],
                   kind=XL_CHART_TYPE.BAR_CLUSTERED, labels=False, axis_size=14, gap=45)
    ch.plots[0].overlap = 0
    ch.category_axis.reverse_order = True
    text(s, LEFT, 6.85, 8.0, 0.35, ["Recall (%) by property; labeled test values in brackets"],
         size=12, color=MUTED, space_after=0)
    footer(s, 15)
    notes(s, """This backup slide breaks recall down by property, pooled over all runs, with the number
    of labeled test values in brackets. The agent leads on nine of the thirteen properties, and its
    lead is largest on the long tables: relative volume, oil formation volume factor, solution GOR and
    density. Direct extraction, which only sees the OCR text, finds almost none of those. The agent's
    clear weak spot is oil compressibility: 22.7 percent against 54.6 for RAG. I have not analysed
    the cause in detail; it is a candidate for the next round. RAG also does a little better on bubble
    point, stock-tank API and reservoir temperature, but those have only 27, 16 and 11 labels, so a
    few values swing the percentages a lot. The relative-volume tables, the largest group, are where
    the agent is nearly perfect.""")


def b2_dev_vs_test(prs):
    s = blank(prs)
    title(s, "Backup: the drop from dev to test follows the unit vocabulary the checker had never seen")
    rows = [["Agent metric", "Dev (v2)", "Test"]] + [list(r) for r in DEV_VS_TEST]
    table(s, LEFT, TOP, 8.1, rows, [4.7, 1.7, 1.7], size=18, row_h=0.5)
    text(s, 9.0, TOP, 3.73, 4.8, [
        "Dev: 2 confirmation runs; test: 24 clean runs",
        "Dev label units were all known to the checker; on test, 16.8% were not",
        "That one gap drives the flags, the respellings and three of five non-submits",
    ], size=18, bullets=True, space_after=12)
    footer(s, 16)
    notes(s, """This compares the frozen agent on the development reports with the test set. On dev,
    recall was about 95 percent and precision 96; on test, 80 and 90. The clearest difference is in
    the last row: none of the dev labels had a unit the checker did not know, while on test 16.8
    percent did. That one gap explains a lot: the share of correct values flagged by a check went from
    4 percent to 52, unit accuracy fell because the agent rewrote spellings, recovery of injected
    errors fell from 71 to 43 percent, partly because the agent answered flags by respelling units
    instead of rereading, and three
    of the five runs that never submitted were stuck on unit spellings. Dev numbers are from only two
    confirmation runs, so treat them as indicative.""")


def b3_sensitivity(prs):
    s = blank(prs)
    title(s, "Backup: correcting three label issues on 15/9-19 A changes no overall result")
    rows = [["15/9-19 A labels (recall / precision)", "Agent", "RAG", "Direct", "All 8, agent"]] + \
           [list(r) for r in SENSITIVITY]
    table(s, LEFT, TOP, CONTENT_W, rows, [4.45, 1.9, 1.9, 1.9, 1.98], size=18, row_h=0.62)
    text(s, LEFT, TOP + 3.45, CONTENT_W, 1.7, [
        "Checked on the page images after the evaluation: the label's 720 kg/m3 is right (726 was a misread)",
        "Overall recall and precision move by at most 0.3 points; the ranking never changes",
    ], size=18, bullets=True, space_after=10)
    footer(s, 17)
    notes(s, """After the evaluation I checked three label questions on the completion report
    15/9-19 A against the page images. The oil density is printed as 720 in both columns, so the label
    was right and 726 was a misread. Page 33 states a reservoir temperature of 112.3 degrees Celsius
    that the labels did not have. And one table cell, bottom-hole flowing pressure and temperature,
    was labeled only for its pressure. I rescored every system against three corrected versions of
    the labels, without changing the official files. On this small report the precision moves a lot,
    because it has only fifteen labels. But over all eight reports, nothing moves by more than 0.3
    points, and the ranking of the systems is the same in every version.""")


def b4_costs(prs):
    s = blank(prs)
    title(s, "Backup: the whole project cost $7.85, and the final evaluation $1.61")
    rows = [["Item", "Cost", "Note"]] + [list(r) for r in COSTS]
    table(s, LEFT, TOP, 9.1, rows, [4.9, 1.3, 2.9], size=18, row_h=0.5)
    text(s, 9.95, TOP, 2.8, 4.6, ["The extractor (nemotron-3.5-super-vl) is a free model: 1,624 "
                                   "calls, $0. Its daily quota, not money, was the binding limit."],
         size=17, color=INK, space_after=0)
    footer(s, 18)
    notes(s, """For completeness, the costs. Only the agent's tool loop and the label checker cost
    money; the vision extractor is a free model. The agent's clean test runs cost about three cents
    each, the error-injection runs a little more, and the baselines nothing. The whole final
    evaluation, 192 runs, cost $1.61. Over the whole project, the agent loop cost $2.49, Reader B for
    the labels $3.05, and a trial of Mistral Large as the extractor, which I dropped in tuning, $1.77.
    The OpenRouter account shows $7.85 used of the 25-dollar course budget; about 55 cents of that is
    from calls outside my call log. The binding constraint was not money but the free model's daily
    request quota, which ran out once during the evaluation.""")


def main() -> None:
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(W), Inches(H)
    prs.core_properties.title = "PVT-Agent: Self-Correcting Extraction of Fluid Properties from Legacy Lab Reports"
    prs.core_properties.author = "Itoro Koffi"
    for build in (s01_title, s02_problem, s03_prior, s04_data, s05_architecture, s06_loop, s07_checks,
                  s08_eval, s09_results_clean, s10_results_injection, s11_lessons, s12_demo, s13_limits,
                  s14_conclusion, b1_per_property, b2_dev_vs_test, b3_sensitivity, b4_costs):
        build(prs)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    prs.save(OUT)
    print(f"{len(prs.slides)} slides -> {OUT}")


if __name__ == "__main__":
    main()
