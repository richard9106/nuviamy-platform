"""Rebuild committed public PDFs locally (development dependency: reportlab).
Run: python -m ops.build_blog_resources
Production serves the generated files and needs no PDF-generation dependency.
"""

from pathlib import Path
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from apps.dashboard.blog_resources import RESOURCES

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "static" / "marketing" / "resources"
GREEN = colors.HexColor("#245548")
INK = colors.HexColor("#392d29")


def decorate(canvas, doc):
    width, height = A4
    canvas.setFillColor(colors.HexColor("#edf2e9"))
    canvas.rect(0, height - 56, width, 56, fill=1, stroke=0)
    canvas.setFillColor(GREEN)
    canvas.setFont("Helvetica-Bold", 17)
    canvas.drawString(44, height - 35, "NuviaMy")
    canvas.setFont("Helvetica", 9)
    canvas.drawRightString(width - 44, height - 33, "FREE PRACTICE RESOURCE")
    canvas.setStrokeColor(colors.HexColor("#cddac9"))
    canvas.line(44, 44, width - 44, 44)
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(GREEN)
    canvas.drawString(
        44, 30, "nuviamy.com | Prepared December 5, 2026 | Operational resource"
    )
    canvas.drawRightString(width - 44, 30, f"{doc.page}")
    canvas.linkURL("https://nuviamy.com/blog/", (44, 20, 380, 42), relative=0)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    styles = getSampleStyleSheet()
    styles.add(
        ParagraphStyle(
            name="ResourceTitle",
            fontName="Helvetica-Bold",
            fontSize=21,
            leading=25,
            textColor=GREEN,
            spaceAfter=12,
        )
    )
    styles.add(
        ParagraphStyle(
            name="ResourceBody",
            fontName="Helvetica",
            fontSize=10.4,
            leading=15,
            textColor=INK,
            spaceAfter=8,
        )
    )
    styles.add(
        ParagraphStyle(
            name="ResourceHeading",
            fontName="Helvetica-Bold",
            fontSize=13,
            leading=17,
            textColor=GREEN,
            spaceBefore=13,
            spaceAfter=8,
            keepWithNext=True,
        )
    )
    styles.add(
        ParagraphStyle(
            name="ResourceItem",
            parent=styles["ResourceBody"],
            leftIndent=12,
            firstLineIndent=-12,
            spaceAfter=7,
        )
    )
    for slug, resource in RESOURCES.items():
        doc = SimpleDocTemplate(
            str(OUT / f"{slug}.pdf"),
            pagesize=A4,
            rightMargin=44,
            leftMargin=44,
            topMargin=82,
            bottomMargin=65,
            title=resource["title"],
            author="NuviaMy",
            subject="Original practice-workflow resource",
        )
        story = [
            Paragraph(escape(resource["title"]), styles["ResourceTitle"]),
            Paragraph(escape(resource["intro"]), styles["ResourceBody"]),
        ]
        for title, items in resource["sections"]:
            story.append(Paragraph(escape(title), styles["ResourceHeading"]))
            for item in items:
                story.append(Paragraph("-  " + escape(item), styles["ResourceItem"]))
        story.extend(
            [
                Spacer(1, 12),
                Paragraph(escape(resource["closing"]), styles["ResourceBody"]),
                Paragraph(
                    'Explore the workflow: <link href="https://nuviamy.com/blog/">nuviamy.com/blog/</link>',
                    styles["ResourceBody"],
                ),
            ]
        )
        doc.build(story, onFirstPage=decorate, onLaterPages=decorate)
        print(OUT.relative_to(ROOT) / f"{slug}.pdf")


if __name__ == "__main__":
    main()
