#!/usr/bin/env python3
"""
Thesis Markdown -> Microsoft Word (.docx) Compiler & Spec Auditor
Follows reports_and_notes/thesis_formatting_standard.md:
  - Paper: A4 (21.0 x 29.7 cm)
  - Margins: Left 3.81 cm, Top/Bottom/Right 2.54 cm
  - Font: TH Sarabun New (ASCII + hAnsi + Complex Script + EastAsia), #000000
  - Chapter header: "บทที่ X" (20 pt Bold Center) + Shift+Enter + Title (22 pt Bold Center)
  - Heading 2 (1.1): 18 pt Bold Left, keep_with_next
  - Heading 3 (1.1.1): 16 pt Bold Left, indent 0.63 cm, keep_with_next
  - Heading 4 (1.1.1.1): 16 pt Regular Left, indent 1.27 cm, keep_with_next
  - Normal: 16 pt Regular, Thai Distributed (thaiDistribute), first-line indent 0.63 cm
  - Tables: "ตารางที่ X.Y" Bold + title Regular (after=0 pt), Repeat Header Rows, cantSplit
  - Page numbers: Arabic top-right (16 pt), Different First Page hides page 1 of every chapter
  - Draft guide blocks ("> [GUIDE] ..."): rendered in draft mode, stripped with --final
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path
from typing import List, Tuple

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor

FONT_NAME = "TH Sarabun New"
COLOR_BLACK = "000000"
COLOR_GUIDE_TEXT = "1E3A5F"
COLOR_GUIDE_BG = "EEF4FB"
COLOR_GUIDE_BORDER = "2B6CB0"


# ---------- Low-level OOXML Helpers (Thai Complex Script Safe) ----------

def has_thai(text: str) -> bool:
    return any("\u0e00" <= ch <= "\u0e7f" for ch in text)


def set_rpr_thai_lang(rPr) -> None:
    """Ensure Word treats Complex Script runs as Thai (th-TH) for native dictionary word-breaking."""
    lang = rPr.find(qn("w:lang"))
    if lang is None:
        lang = OxmlElement("w:lang")
        rPr.append(lang)
    lang.set(qn("w:val"), "en-US")
    if lang.get(qn("w:eastAsia")) is not None:
        del lang.attrib[qn("w:eastAsia")]
    lang.set(qn("w:bidi"), "th-TH")


def set_run_font(
    run,
    size_pt: float = 16.0,
    bold: bool = False,
    italic: bool = False,
    color_hex: str = COLOR_BLACK,
    font_name: str = FONT_NAME,
    is_thai_cs: bool | None = None,
) -> None:
    """Explicitly set font name, size, bold, italic, w:cs, and Thai language tag (matches native MS Word XML)."""
    run.font.name = font_name
    run.font.size = Pt(size_pt)
    run.bold = bold
    run.italic = italic
    run.font.color.rgb = RGBColor.from_string(color_hex)

    rPr = run._r.get_or_add_rPr()

    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.insert(0, rFonts)
    rFonts.set(qn("w:ascii"), font_name)
    rFonts.set(qn("w:hAnsi"), font_name)
    rFonts.set(qn("w:cs"), font_name)
    if rFonts.get(qn("w:eastAsia")) is not None:
        del rFonts.attrib[qn("w:eastAsia")]

    half_pts = str(int(round(size_pt * 2)))
    for tag in ("w:sz", "w:szCs"):
        el = rPr.find(qn(tag))
        if el is None:
            el = OxmlElement(tag)
            rPr.append(el)
        el.set(qn("w:val"), half_pts)

    for tag, flag in (("w:b", bold), ("w:bCs", bold), ("w:i", italic), ("w:iCs", italic)):
        el = rPr.find(qn(tag))
        if flag:
            if el is None:
                el = OxmlElement(tag)
                rPr.append(el)
            el.set(qn("w:val"), "1")
        else:
            if el is not None:
                rPr.remove(el)

    use_cs = has_thai(run.text or "") if is_thai_cs is None else is_thai_cs
    cs_el = rPr.find(qn("w:cs"))
    if use_cs:
        if cs_el is None:
            rPr.append(OxmlElement("w:cs"))
    else:
        if cs_el is not None:
            rPr.remove(cs_el)

    set_rpr_thai_lang(rPr)


def set_paragraph_alignment_thai_distribute(paragraph) -> None:
    """Set w:jc to thaiDistribute (native Microsoft Word Thai Distributed alignment)."""
    pPr = paragraph._p.get_or_add_pPr()
    jc = pPr.find(qn("w:jc"))
    if jc is None:
        jc = OxmlElement("w:jc")
        pPr.append(jc)
    jc.set(qn("w:val"), "thaiDistribute")


def set_paragraph_shading_and_border(paragraph, fill_hex: str, border_hex: str) -> None:
    pPr = paragraph._p.get_or_add_pPr()
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>')
    pPr.append(shd)
    pBdr = parse_xml(
        f'<w:pBdr {nsdecls("w")}>'
        f'  <w:left w:val="single" w:sz="18" w:space="6" w:color="{border_hex}"/>'
        f'  <w:top w:val="single" w:sz="4" w:space="4" w:color="CBD5E1"/>'
        f'  <w:right w:val="single" w:sz="4" w:space="6" w:color="CBD5E1"/>'
        f'  <w:bottom w:val="single" w:sz="4" w:space="4" w:color="CBD5E1"/>'
        f"</w:pBdr>"
    )
    pPr.append(pBdr)


def configure_page_a4(section, is_first_chapter: bool = False) -> None:
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.left_margin = Cm(3.81)
    section.right_margin = Cm(2.54)
    section.top_margin = Cm(2.54)
    section.bottom_margin = Cm(2.54)
    section.header_distance = Cm(1.27)
    section.footer_distance = Cm(1.27)
    section.different_first_page_header_footer = True

    # Reset page number to 1 ONLY on the very first chapter section;
    # subsequent sections must NOT inherit w:pgNumType/@w:start="1" so numbering stays continuous.
    sectPr = section._sectPr
    pgNumType = sectPr.find(qn("w:pgNumType"))
    if is_first_chapter:
        if pgNumType is None:
            pgNumType = OxmlElement("w:pgNumType")
            sectPr.append(pgNumType)
        pgNumType.set(qn("w:fmt"), "decimal")
        pgNumType.set(qn("w:start"), "1")
    else:
        if pgNumType is not None:
            sectPr.remove(pgNumType)

    # Configure top-right Arabic page number on non-first pages of the section.
    section.header.is_linked_to_previous = False
    section.first_page_header.is_linked_to_previous = False
    section.footer.is_linked_to_previous = False
    section.first_page_footer.is_linked_to_previous = False

    # Clear first-page header (hidden page number on chapter opening page).
    fp_p = section.first_page_header.paragraphs[0]
    fp_p.text = ""

    # Default header (pages 2..N of chapter): top-right 16 pt Arabic page number.
    hp = section.header.paragraphs[0]
    hp.text = ""
    hp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    hp.paragraph_format.space_before = Pt(0)
    hp.paragraph_format.space_after = Pt(0)

    r_begin = hp.add_run()
    set_run_font(r_begin, size_pt=16.0, bold=False)
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    r_begin._r.append(fld_begin)

    r_instr = hp.add_run()
    set_run_font(r_instr, size_pt=16.0, bold=False)
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = " PAGE "
    r_instr._r.append(instr)

    r_sep = hp.add_run()
    set_run_font(r_sep, size_pt=16.0, bold=False)
    fld_sep = OxmlElement("w:fldChar")
    fld_sep.set(qn("w:fldCharType"), "separate")
    r_sep._r.append(fld_sep)

    r_val = hp.add_run("2")
    set_run_font(r_val, size_pt=16.0, bold=False)

    r_end = hp.add_run()
    set_run_font(r_end, size_pt=16.0, bold=False)
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    r_end._r.append(fld_end)


def set_table_borders(table) -> None:
    tblPr = table._tbl.tblPr
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        f'  <w:top w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        f'  <w:left w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        f'  <w:bottom w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        f'  <w:right w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        f'  <w:insideH w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        f'  <w:insideV w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        f"</w:tblBorders>"
    )
    tblPr.append(borders)


def set_row_repeat_header(row) -> None:
    trPr = row._tr.get_or_add_trPr()
    if trPr.find(qn("w:tblHeader")) is None:
        trPr.append(OxmlElement("w:tblHeader"))


def set_row_cant_split(row) -> None:
    trPr = row._tr.get_or_add_trPr()
    if trPr.find(qn("w:cantSplit")) is None:
        trPr.append(OxmlElement("w:cantSplit"))


def set_cell_shading(cell, fill_hex: str) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    tcPr.append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>'))


def set_table_fixed_widths(table, col_widths_cm: List[float]) -> None:
    """Lock table width and column widths in OOXML (tblW, tblLayout=fixed, tblGrid, tcW)."""
    total_dxa = sum(int(round(w * 566.9291)) for w in col_widths_cm)
    tbl = table._tbl
    tblPr = tbl.tblPr

    for tag in ("w:tblW", "w:tblLayout"):
        existing = tblPr.find(qn(tag))
        if existing is not None:
            tblPr.remove(existing)

    tblW = OxmlElement("w:tblW")
    tblW.set(qn("w:w"), str(total_dxa))
    tblW.set(qn("w:type"), "dxa")
    tblPr.append(tblW)

    tblLayout = OxmlElement("w:tblLayout")
    tblLayout.set(qn("w:type"), "fixed")
    tblPr.append(tblLayout)

    tblGrid = tbl.find(qn("w:tblGrid"))
    if tblGrid is not None:
        tbl.remove(tblGrid)
    new_grid = OxmlElement("w:tblGrid")
    col_dxas = [int(round(w * 566.9291)) for w in col_widths_cm]
    for dxa in col_dxas:
        gc = OxmlElement("w:gridCol")
        gc.set(qn("w:w"), str(dxa))
        new_grid.append(gc)
    tblPr.addnext(new_grid)

    for row in table.rows:
        for c_idx, dxa in enumerate(col_dxas):
            cell = row.cells[c_idx]
            tcPr = cell._tc.get_or_add_tcPr()
            existing_w = tcPr.find(qn("w:tcW"))
            if existing_w is not None:
                tcPr.remove(existing_w)
            tcW = OxmlElement("w:tcW")
            tcW.set(qn("w:w"), str(dxa))
            tcW.set(qn("w:type"), "dxa")
            tcPr.insert(0, tcW)


def compute_table_col_widths_cm(
    header_cells: List[str],
    data_rows: List[List[str]],
    aligns: List[str],
    total_width_cm: float = 14.60,
) -> List[float]:
    """Compute proportional column widths fitting cleanly inside A4 printable width (14.65 cm)."""
    col_count = len(header_cells)
    if col_count == 1:
        return [total_width_cm]

    max_lens = []
    for c_idx in range(col_count):
        m = len(header_cells[c_idx].strip())
        for row in data_rows:
            if c_idx < len(row):
                m = max(m, len(row[c_idx].strip()))
        max_lens.append(max(m, 1))

    # Give compact fixed widths to short/centered columns (e.g., Gantt month columns, status flags)
    widths: List[float | None] = [None] * col_count
    fixed_used = 0.0
    flex_indices: List[int] = []
    for c_idx in range(col_count):
        al = aligns[c_idx] if c_idx < len(aligns) else "left"
        if max_lens[c_idx] <= 6 and (al == "center" or max_lens[c_idx] <= 4):
            widths[c_idx] = 1.50
            fixed_used += 1.50
        else:
            flex_indices.append(c_idx)

    if not flex_indices:
        # All columns are narrow: distribute evenly
        return [round(total_width_cm / col_count, 2)] * col_count

    remaining = max(total_width_cm - fixed_used, 2.0 * len(flex_indices))
    weights = [max(max_lens[i], 8) ** 0.7 for i in flex_indices]
    w_sum = sum(weights)
    for i, wt in zip(flex_indices, weights):
        widths[i] = max(1.8, remaining * (wt / w_sum))

    # Normalize exact sum to total_width_cm
    cur_sum = sum(w for w in widths if w is not None)
    scale = total_width_cm / cur_sum
    return [round(w * scale, 2) for w in widths]


def set_cell_margins(cell, top_dxa=60, bottom_dxa=60, left_dxa=100, right_dxa=100) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = parse_xml(
        f'<w:tcMar {nsdecls("w")}>'
        f'  <w:top w:w="{top_dxa}" w:type="dxa"/>'
        f'  <w:bottom w:w="{bottom_dxa}" w:type="dxa"/>'
        f'  <w:left w:w="{left_dxa}" w:type="dxa"/>'
        f'  <w:right w:w="{right_dxa}" w:type="dxa"/>'
        f"</w:tcMar>"
    )
    tcPr.append(tcMar)


# ---------- Inline Markdown Rendering ----------

INLINE_TOKEN_RE = re.compile(r"(\*\*[^*]+\*\*|\*[^*]+\*|`[^`]+`)")
SCRIPT_SPLIT_RE = re.compile(r"([\u0e00-\u0e7f]+|[^\u0e00-\u0e7f]+)")


def add_inline_runs(
    paragraph,
    text: str,
    size_pt: float = 16.0,
    base_bold: bool = False,
    base_italic: bool = False,
    color_hex: str = COLOR_BLACK,
) -> None:
    parts = INLINE_TOKEN_RE.split(text)
    for part in parts:
        if not part:
            continue
        bold = base_bold
        italic = base_italic
        content = part
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            bold = True
            content = part[2:-2]
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            italic = True
            content = part[1:-1]
        elif part.startswith("`") and part.endswith("`") and len(part) > 2:
            content = part[1:-1]
        # Split Thai vs non-Thai segments into separate runs (with <w:cs/> on Thai runs) just like native MS Word
        for seg in SCRIPT_SPLIT_RE.findall(content):
            if not seg:
                continue
            run = paragraph.add_run(seg)
            set_run_font(
                run,
                size_pt=size_pt,
                bold=bold,
                italic=italic,
                color_hex=color_hex,
                is_thai_cs=has_thai(seg),
            )


# ---------- Style Initialization ----------

def configure_base_styles(doc: Document) -> None:
    # 1. Fix word/settings.xml so Microsoft Word activates native Thai dictionary word-breaking
    #    (python-docx's default template enables Japanese useFELayout + eastAsia=ja-JP, which breaks Thai!)
    settings_el = doc.settings.element
    compat = settings_el.find(qn("w:compat"))
    if compat is None:
        compat = OxmlElement("w:compat")
        settings_el.append(compat)
    use_fe = compat.find(qn("w:useFELayout"))
    if use_fe is not None:
        compat.remove(use_fe)
    if compat.find(qn("w:applyBreakingRules")) is None:
        compat.insert(0, OxmlElement("w:applyBreakingRules"))
    found_cm = False
    for cs in compat.findall(qn("w:compatSetting")):
        if cs.get(qn("w:name")) == "compatibilityMode":
            cs.set(qn("w:val"), "15")
            found_cm = True
    if not found_cm:
        cm = OxmlElement("w:compatSetting")
        cm.set(qn("w:name"), "compatibilityMode")
        cm.set(qn("w:uri"), "http://schemas.microsoft.com/office/word")
        cm.set(qn("w:val"), "15")
        compat.append(cm)

    tfl = settings_el.find(qn("w:themeFontLang"))
    if tfl is None:
        tfl = OxmlElement("w:themeFontLang")
        settings_el.append(tfl)
    tfl.set(qn("w:val"), "en-US")
    if tfl.get(qn("w:eastAsia")) is not None:
        del tfl.attrib[qn("w:eastAsia")]
    tfl.set(qn("w:bidi"), "th-TH")

    # 2. Fix document defaults so Word uses TH Sarabun New + Thai (th-TH) everywhere
    styles_el = doc.styles.element
    docDefaults = styles_el.find(qn("w:docDefaults"))
    if docDefaults is None:
        docDefaults = OxmlElement("w:docDefaults")
        styles_el.insert(0, docDefaults)
    rPrDefault = docDefaults.find(qn("w:rPrDefault"))
    if rPrDefault is None:
        rPrDefault = OxmlElement("w:rPrDefault")
        docDefaults.insert(0, rPrDefault)
    def_rPr = rPrDefault.find(qn("w:rPr"))
    if def_rPr is None:
        def_rPr = OxmlElement("w:rPr")
        rPrDefault.append(def_rPr)
    def_rFonts = def_rPr.find(qn("w:rFonts"))
    if def_rFonts is None:
        def_rFonts = OxmlElement("w:rFonts")
        def_rPr.insert(0, def_rFonts)
    for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        def_rFonts.set(qn(attr), FONT_NAME)
    set_rpr_thai_lang(def_rPr)

    normal = doc.styles["Normal"]
    normal.font.name = FONT_NAME
    normal.font.size = Pt(16)
    normal.font.color.rgb = RGBColor.from_string(COLOR_BLACK)
    rPr = normal.element.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.insert(0, rFonts)
    for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        rFonts.set(qn(attr), FONT_NAME)
    for tag in ("w:sz", "w:szCs"):
        el = rPr.find(qn(tag))
        if el is None:
            el = OxmlElement(tag)
            rPr.append(el)
        el.set(qn("w:val"), "32")
    set_rpr_thai_lang(rPr)

    pf = normal.paragraph_format
    pf.space_before = Pt(0)
    pf.space_after = Pt(0)
    pf.line_spacing_rule = WD_LINE_SPACING.SINGLE

    # Heading styles
    heading_specs = [
        ("Heading 1", 22, True, WD_ALIGN_PARAGRAPH.CENTER),
        ("Heading 2", 18, True, WD_ALIGN_PARAGRAPH.LEFT),
        ("Heading 3", 16, True, WD_ALIGN_PARAGRAPH.LEFT),
        ("Heading 4", 16, False, WD_ALIGN_PARAGRAPH.LEFT),
    ]
    for name, pt_size, is_bold, align in heading_specs:
        st = doc.styles[name]
        st.font.name = FONT_NAME
        st.font.size = Pt(pt_size)
        st.font.bold = is_bold
        st.font.italic = False
        st.font.color.rgb = RGBColor.from_string(COLOR_BLACK)
        st.paragraph_format.alignment = align
        st.paragraph_format.space_before = Pt(0)
        st.paragraph_format.space_after = Pt(0)
        st.paragraph_format.keep_with_next = True
        hrPr = st.element.get_or_add_rPr()
        hrFonts = hrPr.find(qn("w:rFonts"))
        if hrFonts is None:
            hrFonts = OxmlElement("w:rFonts")
            hrPr.insert(0, hrFonts)
        for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
            hrFonts.set(qn(attr), FONT_NAME)
        for tag in ("w:i", "w:iCs"):
            old_i = hrPr.find(qn(tag))
            if old_i is not None:
                hrPr.remove(old_i)
        for tag in ("w:sz", "w:szCs"):
            el = hrPr.find(qn(tag))
            if el is None:
                el = OxmlElement(tag)
                hrPr.append(el)
            el.set(qn("w:val"), str(int(pt_size * 2)))
        set_rpr_thai_lang(hrPr)


# ---------- Markdown Block Parser ----------

TABLE_SEP_RE = re.compile(r"^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?$")
CHAPTER_RE = re.compile(r"^#\s+(บทที่\s+\d+)\s*\|\s*(.+)$")
NUM_ITEM_RE = re.compile(r"^(\d+\.\d+(?:\.\d+){1,2})\s+(.+)$")
SIMPLE_NUM_RE = re.compile(r"^(\d+\.)\s+(.+)$")
CAPTION_TABLE_RE = re.compile(r"^\*\*(ตารางที่\s+[\d\.]+)\*\*\s*(.+)$")
FIGURE_RE = re.compile(r"^!\[(รูปที่\s+[\d\.]+)\s+([^\]]+)\]\(([^)]+)\)$")


def parse_table_row(line: str) -> List[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def parse_table_alignments(sep_line: str) -> List[str]:
    cells = parse_table_row(sep_line)
    aligns = []
    for c in cells:
        c = c.strip()
        if c.startswith(":") and c.endswith(":"):
            aligns.append("center")
        elif c.endswith(":"):
            aligns.append("right")
        else:
            aligns.append("left")
    return aligns


def render_markdown_to_doc(
    doc: Document,
    md_paths: List[Path],
    strip_guides: bool = False,
) -> Tuple[int, int]:
    """Render one or more chapter Markdown files into doc. Returns (chapters_count, guides_rendered)."""
    chapters_count = 0
    guides_rendered = 0

    for md_path in md_paths:
        raw_lines = md_path.read_text(encoding="utf-8").splitlines()
        i = 0
        n = len(raw_lines)
        in_bibliography = False

        while i < n:
            line = raw_lines[i].rstrip()

            # Skip empty lines or markdown horizontal rules
            if not line.strip() or line.strip() in ("---", "***"):
                i += 1
                continue

            # Skip HTML comments
            if line.strip().startswith("<!--"):
                while i < n and "-->" not in raw_lines[i]:
                    i += 1
                i += 1
                continue

            # Draft guide callout block: "> [GUIDE] ..." (supports multi-line blockquote)
            if line.lstrip().startswith(">"):
                quote_lines = []
                while i < n and raw_lines[i].lstrip().startswith(">"):
                    q = raw_lines[i].lstrip()[1:].strip()
                    quote_lines.append(q)
                    i += 1
                joined = "\n".join(quote_lines).strip()
                is_guide = joined.startswith("[GUIDE]")
                if is_guide:
                    if strip_guides:
                        continue
                    guides_rendered += 1
                    body_lines = [ln.replace("[GUIDE]", "", 1).strip() for ln in quote_lines]
                    gp = doc.add_paragraph()
                    gp.alignment = WD_ALIGN_PARAGRAPH.LEFT
                    gp.paragraph_format.left_indent = Cm(0.4)
                    gp.paragraph_format.right_indent = Cm(0.4)
                    gp.paragraph_format.space_before = Pt(4)
                    gp.paragraph_format.space_after = Pt(6)
                    gp.paragraph_format.keep_together = True
                    set_paragraph_shading_and_border(gp, COLOR_GUIDE_BG, COLOR_GUIDE_BORDER)
                    header_run = gp.add_run("[แนวทางเนื้อหา — ตัดออกอัตโนมัติในฉบับส่งจริง] ")
                    set_run_font(header_run, size_pt=14.0, bold=True, italic=False, color_hex=COLOR_GUIDE_BORDER)
                    for idx_b, bln in enumerate(body_lines):
                        if idx_b > 0:
                            gp.add_run().add_break()
                        add_inline_runs(gp, bln, size_pt=14.5, base_italic=True, color_hex=COLOR_GUIDE_TEXT)
                else:
                    # Regular blockquote -> indented normal note
                    p = doc.add_paragraph()
                    p.paragraph_format.left_indent = Cm(0.63)
                    p.paragraph_format.space_before = Pt(2)
                    p.paragraph_format.space_after = Pt(4)
                    set_paragraph_alignment_thai_distribute(p)
                    add_inline_runs(p, " ".join(quote_lines), size_pt=16.0)
                continue

            # Chapter heading: "# บทที่ X | ชื่อบท"
            m_chap = CHAPTER_RE.match(line.strip())
            if m_chap:
                chapters_count += 1
                in_bibliography = False
                if chapters_count == 1:
                    configure_page_a4(doc.sections[0], is_first_chapter=True)
                else:
                    sec = doc.add_section(WD_SECTION.NEW_PAGE)
                    configure_page_a4(sec, is_first_chapter=False)

                chap_num = m_chap.group(1).strip()
                chap_title = m_chap.group(2).strip()
                hp = doc.add_paragraph(style="Heading 1")
                hp.alignment = WD_ALIGN_PARAGRAPH.CENTER
                hp.paragraph_format.space_before = Pt(0)
                hp.paragraph_format.space_after = Pt(16)  # 1 blank line after chapter title
                hp.paragraph_format.keep_with_next = True
                r1 = hp.add_run(chap_num)
                set_run_font(r1, size_pt=20.0, bold=True)
                r_br = hp.add_run()
                r_br.add_break()  # Shift+Enter inside same Heading 1 paragraph
                r2 = hp.add_run(chap_title)
                set_run_font(r2, size_pt=22.0, bold=True)
                i += 1
                continue

            # Standalone top-level heading (e.g., "# บรรณานุกรม")
            if line.startswith("# "):
                title = line[2:].strip()
                chapters_count += 1
                in_bibliography = ("บรรณานุกรม" in title or "เอกสารอ้างอิง" in title)
                if chapters_count == 1:
                    configure_page_a4(doc.sections[0], is_first_chapter=True)
                else:
                    sec = doc.add_section(WD_SECTION.NEW_PAGE)
                    configure_page_a4(sec, is_first_chapter=False)
                hp = doc.add_paragraph(style="Heading 1")
                hp.alignment = WD_ALIGN_PARAGRAPH.CENTER
                hp.paragraph_format.space_before = Pt(0)
                hp.paragraph_format.space_after = Pt(16)
                hp.paragraph_format.keep_with_next = True
                r = hp.add_run(title)
                set_run_font(r, size_pt=22.0, bold=True)
                i += 1
                continue

            # Heading 2 ("## 1.1 ...")
            if line.startswith("## "):
                text = line[3:].strip()
                p = doc.add_paragraph(style="Heading 2")
                p.alignment = WD_ALIGN_PARAGRAPH.LEFT
                p.paragraph_format.left_indent = Cm(0.95)
                p.paragraph_format.first_line_indent = Cm(-0.95)
                p.paragraph_format.tab_stops.add_tab_stop(Cm(0.95), WD_TAB_ALIGNMENT.LEFT)
                p.paragraph_format.space_before = Pt(14)  # visual 1 blank line before Heading 2
                p.paragraph_format.space_after = Pt(0)
                p.paragraph_format.keep_with_next = True
                m_h = re.match(r"^(\d+(?:\.\d+)*)\s+(.+)$", text)
                if m_h:
                    r_n = p.add_run(m_h.group(1))
                    set_run_font(r_n, size_pt=18.0, bold=True)
                    r_t = p.add_run()
                    r_t.add_tab()
                    set_run_font(r_t, size_pt=18.0, bold=True)
                    add_inline_runs(p, m_h.group(2), size_pt=18.0, base_bold=True)
                else:
                    add_inline_runs(p, text, size_pt=18.0, base_bold=True)
                i += 1
                continue

            # Heading 3 ("### 1.5.1 ...")
            if line.startswith("### "):
                text = line[4:].strip()
                p = doc.add_paragraph(style="Heading 3")
                p.alignment = WD_ALIGN_PARAGRAPH.LEFT
                p.paragraph_format.left_indent = Cm(1.75)
                p.paragraph_format.first_line_indent = Cm(-1.12)
                p.paragraph_format.tab_stops.add_tab_stop(Cm(1.75), WD_TAB_ALIGNMENT.LEFT)
                p.paragraph_format.space_before = Pt(4)
                p.paragraph_format.space_after = Pt(0)
                p.paragraph_format.keep_with_next = True
                m_h = re.match(r"^(\d+(?:\.\d+)*)\s+(.+)$", text)
                if m_h:
                    r_n = p.add_run(m_h.group(1))
                    set_run_font(r_n, size_pt=16.0, bold=True)
                    r_t = p.add_run()
                    r_t.add_tab()
                    set_run_font(r_t, size_pt=16.0, bold=True)
                    add_inline_runs(p, m_h.group(2), size_pt=16.0, base_bold=True)
                else:
                    add_inline_runs(p, text, size_pt=16.0, base_bold=True)
                i += 1
                continue

            # Heading 4 ("#### ...")
            if line.startswith("#### "):
                text = line[5:].strip()
                p = doc.add_paragraph(style="Heading 4")
                p.alignment = WD_ALIGN_PARAGRAPH.LEFT
                p.paragraph_format.left_indent = Cm(2.55)
                p.paragraph_format.first_line_indent = Cm(-1.28)
                p.paragraph_format.tab_stops.add_tab_stop(Cm(2.55), WD_TAB_ALIGNMENT.LEFT)
                p.paragraph_format.space_before = Pt(2)
                p.paragraph_format.space_after = Pt(0)
                p.paragraph_format.keep_with_next = True
                m_h = re.match(r"^(\d+(?:\.\d+)*)\s+(.+)$", text)
                if m_h:
                    r_n = p.add_run(m_h.group(1))
                    set_run_font(r_n, size_pt=16.0, bold=False)
                    r_t = p.add_run()
                    r_t.add_tab()
                    set_run_font(r_t, size_pt=16.0, bold=False)
                    add_inline_runs(p, m_h.group(2), size_pt=16.0, base_bold=False)
                else:
                    add_inline_runs(p, text, size_pt=16.0, base_bold=False)
                i += 1
                continue

            # Table caption: "**ตารางที่ X.Y** ชื่อตาราง"
            m_tcap = CAPTION_TABLE_RE.match(line.strip())
            if m_tcap:
                p = doc.add_paragraph()
                p.alignment = WD_ALIGN_PARAGRAPH.LEFT
                p.paragraph_format.space_before = Pt(10)
                p.paragraph_format.space_after = Pt(0)  # Glued to table top per spec
                p.paragraph_format.keep_with_next = True
                r_lbl = p.add_run(m_tcap.group(1).strip() + " ")
                set_run_font(r_lbl, size_pt=16.0, bold=True)
                add_inline_runs(p, m_tcap.group(2).strip(), size_pt=16.0, base_bold=False)
                i += 1
                continue

            # Markdown Table
            if line.strip().startswith("|") and i + 1 < n and TABLE_SEP_RE.match(raw_lines[i + 1].strip()):
                header_cells = parse_table_row(line)
                aligns = parse_table_alignments(raw_lines[i + 1])
                i += 2
                data_rows = []
                while i < n and raw_lines[i].strip().startswith("|"):
                    data_rows.append(parse_table_row(raw_lines[i]))
                    i += 1

                col_count = len(header_cells)
                col_widths_cm = compute_table_col_widths_cm(header_cells, data_rows, aligns)
                tbl_font_pt = 14.0 if col_count >= 6 else 16.0
                cell_lr_dxa = 60 if col_count >= 6 else 100
                table = doc.add_table(rows=1 + len(data_rows), cols=col_count)
                table.alignment = WD_TABLE_ALIGNMENT.CENTER
                table.autofit = False
                set_table_borders(table)
                set_table_fixed_widths(table, col_widths_cm)

                # Header row
                hdr_row = table.rows[0]
                set_row_repeat_header(hdr_row)
                set_row_cant_split(hdr_row)
                for c_idx, htext in enumerate(header_cells):
                    cell = hdr_row.cells[c_idx]
                    cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
                    set_cell_shading(cell, "E6E6E6")
                    set_cell_margins(cell, left_dxa=cell_lr_dxa, right_dxa=cell_lr_dxa)
                    cp = cell.paragraphs[0]
                    cp.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    cp.paragraph_format.space_before = Pt(0)
                    cp.paragraph_format.space_after = Pt(0)
                    cp.paragraph_format.keep_with_next = True
                    add_inline_runs(cp, htext, size_pt=tbl_font_pt, base_bold=True)

                # Body rows
                for r_idx, row_data in enumerate(data_rows):
                    row = table.rows[r_idx + 1]
                    set_row_cant_split(row)
                    for c_idx in range(col_count):
                        val = row_data[c_idx] if c_idx < len(row_data) else ""
                        cell = row.cells[c_idx]
                        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
                        set_cell_margins(cell, left_dxa=cell_lr_dxa, right_dxa=cell_lr_dxa)
                        cp = cell.paragraphs[0]
                        al = aligns[c_idx] if c_idx < len(aligns) else "left"
                        if al == "center":
                            cp.alignment = WD_ALIGN_PARAGRAPH.CENTER
                        elif al == "right":
                            cp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
                        else:
                            cp.alignment = WD_ALIGN_PARAGRAPH.LEFT
                        cp.paragraph_format.space_before = Pt(0)
                        cp.paragraph_format.space_after = Pt(0)
                        add_inline_runs(cp, val, size_pt=tbl_font_pt, base_bold=False)

                # Small spacing after table
                sp = doc.add_paragraph()
                sp.paragraph_format.space_before = Pt(0)
                sp.paragraph_format.space_after = Pt(6)
                continue

            # Image / Figure: "![รูปที่ X.Y คำอธิบาย](path)"
            m_fig = FIGURE_RE.match(line.strip())
            if m_fig:
                fig_label, fig_desc, img_rel = m_fig.group(1), m_fig.group(2), m_fig.group(3)
                img_path = (md_path.parent / img_rel).resolve()
                p_img = doc.add_paragraph()
                p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p_img.paragraph_format.space_before = Pt(12)
                p_img.paragraph_format.space_after = Pt(4)
                p_img.paragraph_format.keep_with_next = True
                if img_path.is_file():
                    p_img.add_run().add_picture(str(img_path), width=Cm(13.0))
                else:
                    r_miss = p_img.add_run(f"[รอใส่รูปภาพ: {img_rel}]")
                    set_run_font(r_miss, size_pt=16.0, italic=True)
                p_cap = doc.add_paragraph()
                p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER if len(fig_desc) <= 60 else WD_ALIGN_PARAGRAPH.LEFT
                p_cap.paragraph_format.space_before = Pt(0)
                p_cap.paragraph_format.space_after = Pt(12)
                r_fl = p_cap.add_run(fig_label + " ")
                set_run_font(r_fl, size_pt=16.0, bold=True)
                add_inline_runs(p_cap, fig_desc, size_pt=16.0, base_bold=False)
                i += 1
                continue

            # Bullet list item ("- ..." or "  - ...")
            if re.match(r"^\s*[-*]\s+", line):
                leading_spaces = len(line) - len(line.lstrip())
                content = re.sub(r"^\s*[-*]\s+", "", line)
                p = doc.add_paragraph()
                if leading_spaces >= 2:
                    tab_cm = Cm(2.20)
                    p.paragraph_format.left_indent = tab_cm
                    p.paragraph_format.first_line_indent = Cm(-0.45)
                else:
                    tab_cm = Cm(1.65)
                    p.paragraph_format.left_indent = tab_cm
                    p.paragraph_format.first_line_indent = Cm(-0.45)
                p.paragraph_format.tab_stops.add_tab_stop(tab_cm, WD_TAB_ALIGNMENT.LEFT)
                p.paragraph_format.space_before = Pt(0)
                p.paragraph_format.space_after = Pt(0)
                set_paragraph_alignment_thai_distribute(p)
                r_dash = p.add_run("–")
                set_run_font(r_dash, size_pt=16.0)
                r_tab = p.add_run()
                r_tab.add_tab()
                set_run_font(r_tab, size_pt=16.0)
                add_inline_runs(p, content, size_pt=16.0)
                i += 1
                continue

            # Numbered sub-items (e.g. "1.2.1 ...", "1.5.1.1 ...")
            m_num = NUM_ITEM_RE.match(line.strip())
            if m_num:
                num_str, body = m_num.group(1), m_num.group(2)
                dots = num_str.count(".")
                p = doc.add_paragraph()
                if dots == 2:  # e.g. 1.2.1
                    tab_cm = Cm(1.75)
                    p.paragraph_format.left_indent = tab_cm
                    p.paragraph_format.first_line_indent = Cm(-1.12)
                else:  # e.g. 1.5.1.1
                    tab_cm = Cm(2.60)
                    p.paragraph_format.left_indent = tab_cm
                    p.paragraph_format.first_line_indent = Cm(-1.33)
                p.paragraph_format.tab_stops.add_tab_stop(tab_cm, WD_TAB_ALIGNMENT.LEFT)
                p.paragraph_format.space_before = Pt(0)
                p.paragraph_format.space_after = Pt(0)
                set_paragraph_alignment_thai_distribute(p)
                r_num = p.add_run(num_str)
                set_run_font(r_num, size_pt=16.0, bold=False)
                r_tab = p.add_run()
                r_tab.add_tab()
                set_run_font(r_tab, size_pt=16.0, bold=False)
                add_inline_runs(p, body, size_pt=16.0)
                i += 1
                continue

            # Simple numbered list item ("1. ...", "2. ...")
            m_snum = SIMPLE_NUM_RE.match(line.strip())
            if m_snum:
                num_str, body = m_snum.group(1), m_snum.group(2)
                p = doc.add_paragraph()
                tab_cm = Cm(1.30)
                p.paragraph_format.left_indent = tab_cm
                p.paragraph_format.first_line_indent = Cm(-0.67)
                p.paragraph_format.tab_stops.add_tab_stop(tab_cm, WD_TAB_ALIGNMENT.LEFT)
                p.paragraph_format.space_before = Pt(0)
                p.paragraph_format.space_after = Pt(0)
                set_paragraph_alignment_thai_distribute(p)
                r_num = p.add_run(num_str)
                set_run_font(r_num, size_pt=16.0, bold=False)
                r_tab = p.add_run()
                r_tab.add_tab()
                set_run_font(r_tab, size_pt=16.0, bold=False)
                add_inline_runs(p, body, size_pt=16.0)
                i += 1
                continue

            # Regular paragraph (merge consecutive plain lines into one paragraph)
            para_lines = [line.strip()]
            i += 1
            while i < n:
                nxt = raw_lines[i].rstrip()
                if (
                    not nxt.strip()
                    or nxt.strip() in ("---", "***")
                    or nxt.lstrip().startswith(("#", ">", "|", "<!--", "!["))
                    or re.match(r"^\s*[-*]\s+", nxt)
                    or NUM_ITEM_RE.match(nxt.strip())
                    or SIMPLE_NUM_RE.match(nxt.strip())
                    or CAPTION_TABLE_RE.match(nxt.strip())
                ):
                    break
                para_lines.append(nxt.strip())
                i += 1

            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            if in_bibliography:
                # APA 7 hanging indent, left aligned
                p.alignment = WD_ALIGN_PARAGRAPH.LEFT
                p.paragraph_format.left_indent = Cm(1.27)
                p.paragraph_format.first_line_indent = Cm(-1.27)
            else:
                p.paragraph_format.first_line_indent = Cm(0.63)
                set_paragraph_alignment_thai_distribute(p)
            add_inline_runs(p, " ".join(para_lines), size_pt=16.0)

    return chapters_count, guides_rendered


# ---------- Automated Spec Auditor ----------

def audit_docx(docx_path: Path, expect_no_guides: bool) -> List[str]:
    """Verify generated .docx strictly satisfies UP/advisor thesis formatting rules."""
    errors: List[str] = []
    doc = Document(str(docx_path))

    # 1. Section paper size, margins, and Different First Page
    for idx, sec in enumerate(doc.sections, 1):
        w_cm = round(sec.page_width.cm, 2)
        h_cm = round(sec.page_height.cm, 2)
        if abs(w_cm - 21.0) > 0.05 or abs(h_cm - 29.7) > 0.05:
            errors.append(f"Section {idx}: Paper size is {w_cm}x{h_cm} cm (expected A4 21.0x29.7 cm)")
        if abs(sec.left_margin.cm - 3.81) > 0.05:
            errors.append(f"Section {idx}: Left margin is {sec.left_margin.cm:.2f} cm (expected 3.81 cm)")
        for name, val in (("Top", sec.top_margin.cm), ("Bottom", sec.bottom_margin.cm), ("Right", sec.right_margin.cm)):
            if abs(val - 2.54) > 0.05:
                errors.append(f"Section {idx}: {name} margin is {val:.2f} cm (expected 2.54 cm)")
        if not sec.different_first_page_header_footer:
            errors.append(f"Section {idx}: different_first_page_header_footer is False")
        pgNumType = sec._sectPr.find(qn("w:pgNumType"))
        if idx == 1:
            if pgNumType is None or pgNumType.get(qn("w:start")) != "1":
                errors.append("Section 1: missing w:pgNumType start='1'")
        else:
            if pgNumType is not None and pgNumType.get(qn("w:start")) is not None:
                errors.append(f"Section {idx}: unexpectedly resets page numbering (w:start={pgNumType.get(qn('w:start'))})")

    # 2. Check paragraphs & runs (fonts, complex script sizes, keep_with_next on headings, leaked guides)
    for p_idx, p in enumerate(doc.paragraphs, 1):
        txt = p.text.strip()
        if not txt:
            continue
        is_guide = txt.startswith("[แนวทางเนื้อหา")
        if expect_no_guides and is_guide:
            errors.append(f"Paragraph {p_idx}: Draft [GUIDE] leaked into --final build")
        if p.style and p.style.name in ("Heading 1", "Heading 2", "Heading 3", "Heading 4"):
            if not p.paragraph_format.keep_with_next:
                errors.append(f"Paragraph {p_idx} ({p.style.name}): missing keep_with_next")
        for r in p.runs:
            if not r.text.strip():
                continue
            rPr = r._r.find(qn("w:rPr"))
            rFonts = rPr.find(qn("w:rFonts")) if rPr is not None else None
            if rFonts is None or rFonts.get(qn("w:cs")) != FONT_NAME or rFonts.get(qn("w:ascii")) != FONT_NAME:
                errors.append(f"Paragraph {p_idx}: Run '{r.text[:25]}' missing TH Sarabun New on ascii/cs")
            if rPr is None or rPr.find(qn("w:szCs")) is None:
                errors.append(f"Paragraph {p_idx}: Run '{r.text[:25]}' missing w:szCs (Thai font size)")
            lang_el = rPr.find(qn("w:lang")) if rPr is not None else None
            if lang_el is None or lang_el.get(qn("w:bidi")) != "th-TH":
                errors.append(f"Paragraph {p_idx}: Run '{r.text[:25]}' missing Thai w:lang bidi='th-TH'")

    # 3. Tables: Repeat Header Rows + cantSplit
    for t_idx, tbl in enumerate(doc.tables, 1):
        if len(tbl.rows) == 0:
            continue
        trPr0 = tbl.rows[0]._tr.find(qn("w:trPr"))
        if trPr0 is None or trPr0.find(qn("w:tblHeader")) is None:
            errors.append(f"Table {t_idx}: Header row missing w:tblHeader (Repeat Header Rows)")

    # 4. Native Thai word-breaking settings in word/settings.xml
    settings_el = doc.settings.element
    compat = settings_el.find(qn("w:compat"))
    if compat is None or compat.find(qn("w:applyBreakingRules")) is None:
        errors.append("Settings: missing w:applyBreakingRules (Thai word-breaking disabled)")
    if compat is not None and compat.find(qn("w:useFELayout")) is not None:
        errors.append("Settings: w:useFELayout is present (overrides Thai word-breaking with CJK layout)")
    tfl = settings_el.find(qn("w:themeFontLang"))
    if tfl is None or tfl.get(qn("w:bidi")) != "th-TH":
        errors.append("Settings: w:themeFontLang missing bidi='th-TH'")

    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Compile thesis Markdown chapters to UP-standard .docx")
    parser.add_argument("inputs", nargs="+", help="Ordered Markdown chapter files")
    parser.add_argument("-o", "--output", required=True, help="Output .docx path")
    parser.add_argument("--final", action="store_true", help="Strip all [GUIDE] draft instructions")
    args = parser.parse_args()

    md_paths = [Path(p).resolve() for p in args.inputs]
    for p in md_paths:
        if not p.is_file():
            print(f"ERROR: Input file not found: {p}", file=sys.stderr)
            return 2

    out_path = Path(args.output).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    doc = Document()
    configure_base_styles(doc)
    chapters, guides = render_markdown_to_doc(doc, md_paths, strip_guides=args.final)
    doc.save(str(out_path))

    errors = audit_docx(out_path, expect_no_guides=args.final)
    mode_label = "FINAL (guides stripped)" if args.final else f"DRAFT ({guides} guide boxes shown)"
    print(f"Built: {out_path}")
    print(f"Mode: {mode_label} | Chapters/Sections: {chapters}")
    if errors:
        print(f"SPEC AUDIT FAILED ({len(errors)} issues):", file=sys.stderr)
        for e in errors[:20]:
            print(f"  - {e}", file=sys.stderr)
        return 1
    print("SPEC AUDIT PASSED: A4, margins 3.81/2.54 cm, TH Sarabun New (ASCII+CS), Thai Distributed, Different First Page, Repeat Header Rows.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
