# -*- coding: utf-8 -*-
"""把 Markdown 报告合成 docx：pandoc 转换 + python-docx 版式后处理。"""
import subprocess
import sys
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
OUT_DIR = ROOT.parent.parent / "交付物"
OUT_DIR.mkdir(parents=True, exist_ok=True)

parts = [DOCS / "report_part1.md", DOCS / "report_part2.md", DOCS / "report_part3.md"]
md = "\n\n".join(p.read_text(encoding="utf-8") for p in parts if p.exists())
full_md = DOCS / "晓事SEU_创意报告.md"
full_md.write_text(md, encoding="utf-8")

tmp = DOCS / "_report_raw.docx"
subprocess.run(["pandoc", str(full_md), "-f", "gfm", "-t", "docx", "-o", str(tmp)],
               check=True)

doc = Document(str(tmp))
sec = doc.sections[0]
sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)
for attr in ("left_margin", "right_margin"):
    setattr(sec, attr, Cm(2.6))
sec.top_margin = Cm(2.5)
sec.bottom_margin = Cm(2.5)

def set_font(style, name, size=None, bold=None):
    style.font.name = name
    if size:
        style.font.size = Pt(size)
    if bold is not None:
        style.font.bold = bold
    rpr = style.element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = rpr.makeelement(qn("w:rFonts"), {})
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), name)
    rfonts.set(qn("w:ascii"), "Times New Roman" if name != "Microsoft YaHei" else name)
    rfonts.set(qn("w:hAnsi"), "Times New Roman" if name != "Microsoft YaHei" else name)

styles = doc.styles
set_font(styles["Normal"], "宋体", 10.5)
set_font(styles["Heading 1"], "黑体", 16, True)
set_font(styles["Heading 2"], "黑体", 13.5, True)
set_font(styles["Heading 3"], "黑体", 12, True)
for name in ("Title", "Subtitle"):
    if name in [s.name for s in styles]:
        set_font(styles[name], "黑体", 20 if name == "Title" else 13, True)

for p in doc.paragraphs:
    if p.style.name.startswith("Heading") or p.style.name in ("Title", "Subtitle"):
        p.paragraph_format.space_before = Pt(12)
        p.paragraph_format.space_after = Pt(6)
    else:
        p.paragraph_format.line_spacing = 1.4
        p.paragraph_format.space_after = Pt(4)

for table in doc.tables:
    try:
        table.style = "Table Grid"
    except KeyError:
        pass
    for row in table.rows:
        for cell in row.cells:
            for p in cell.paragraphs:
                p.paragraph_format.space_after = Pt(1)
                for r in p.runs:
                    r.font.size = Pt(9)

out = OUT_DIR / "晓事SEU_创意报告.docx"
doc.save(str(out))
chars = len([c for c in md if "\u4e00" <= c <= "\u9fff"])
print("wrote", out)
print("chinese_chars", chars, "bytes", out.stat().st_size)
