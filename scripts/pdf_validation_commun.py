"""Socle commun des generateurs de PDF de validation native (#671).

Trois generateurs produisent le meme type de formulaire remplissable :
`generate_mil_validation_pdf.py`, `generate_issue_40_hevea_validation_pdf.py` et
`generate_culture_validation_pdf.py`. Chacun portait sa copie de la meme boite a outils
de mise en page — fontes Unicode, paragraphes mesures, boites teintees, pied de page,
champs AcroForm.

Verifie par comparaison fonction par fonction AVANT extraction, pas suppose :
`find_font_file`, `register_fonts` et `paragraph` etaient IDENTIQUES dans les trois ;
`measure_paragraph` et `draw_labeled_block` dans les deux ou ils existent ;
`configure_unicode_form_font` ne differait que par un mot de sa docstring ; `draw_box` et
`draw_footer` par un seul parametre, deja generalise dans l'un des trois.

Ce qui reste propre a chaque generateur : sa page de garde, sa page d'entree et son
`build_pdf` — le CONTENU du formulaire, pas sa mecanique.

Aucun texte de validation ici : tout le contenu vient des brouillons
`data/issue_*_validation_draft.json`.
"""
from __future__ import annotations

import argparse
import html
import os
import shutil
import subprocess
from pathlib import Path

import reportlab
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DictionaryObject, NameObject, TextStringObject
from reportlab.lib.colors import HexColor, white
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph

PAGE_WIDTH, PAGE_HEIGHT = A4
MARGIN_X = 18 * mm
FOOTER_Y = 10 * mm

INK = HexColor("#172033")
MUTED = HexColor("#607089")
GREEN = HexColor("#137553")
BLUE_INK = HexColor("#1E5FBF")
AMBER_INK = HexColor("#8A5B00")
PALE_GREEN = HexColor("#EAF6F1")
PALE_BLUE = HexColor("#EEF4FF")
PALE_AMBER = HexColor("#FFF7E8")
PALE_GREY = HexColor("#F2F5FA")
BORDER = HexColor("#CBD7E8")
FORM_FONT_NAME = "/Wourri"
FORM_DEFAULT_APPEARANCE = f"{FORM_FONT_NAME} 9 Tf 0 g"

# Glyphes usuels du dioula. Ecrits en blanc 1 pt hors de la zone utile, ils forcent leur
# inclusion dans la fonte TrueType sous-ensemblee : sans eux, les champs remplissables ne
# savent pas afficher ɛ, ɔ ni ɲ. Chaine reprise telle quelle du generateur d'origine — un
# seul caractere different changerait le sous-ensemble embarque.
GLYPHES_DIOULA = (
    "a \xe0 \xe1 \xe2 \xe4 e \xe8 \xe9 \xea \xeb \u025b \u025b\u0300 \u025b\u0301 i \xec \xed \xee \xef n \u0272 \u014b o \xf2 \xf3 \xf4 \xf6 \u0254 \u0254\u0300 \u0254\u0301 u \xf9 \xfa \xfb \xfc A \xc0 \xc1 E \u0190 I \u019d \u014a O \u0186 U"
)


def find_font_file(*, bold: bool, explicit: Path | None) -> Path:
    """Trouve une fonte Unicode sans imposer un chemin propre au dépôt."""
    if explicit:
        path = explicit.expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(path)
        return path

    windows_dir = os.environ.get("WINDIR")
    if windows_dir:
        filename = "arialbd.ttf" if bold else "arial.ttf"
        path = Path(windows_dir) / "Fonts" / filename
        if path.is_file():
            return path

    fc_match = shutil.which("fc-match")
    if fc_match:
        family = "DejaVu Sans:style=Bold" if bold else "DejaVu Sans"
        result = subprocess.run(
            [fc_match, "-f", "%{file}", family],
            check=True,
            capture_output=True,
            text=True,
        )
        path = Path(result.stdout.strip())
        if path.is_file():
            return path

    fonts_dir = Path(reportlab.__file__).resolve().parent / "fonts"
    fallback = fonts_dir / ("VeraBd.ttf" if bold else "Vera.ttf")
    if fallback.is_file():
        return fallback
    raise FileNotFoundError("Aucune fonte Unicode utilisable n'a été trouvée.")


def register_fonts(
    regular_font: Path | None = None,
    bold_font: Path | None = None,
) -> None:
    """Enregistre les fontes Unicode utilisées pour le texte statique."""
    pdfmetrics.registerFont(
        TTFont("Wourri", find_font_file(bold=False, explicit=regular_font))
    )
    pdfmetrics.registerFont(
        TTFont("Wourri-Bold", find_font_file(bold=True, explicit=bold_font))
    )


def paragraph(
    pdf: canvas.Canvas,
    text: str,
    *,
    x: float,
    y_top: float,
    width: float,
    font_size: float = 10.5,
    leading: float = 14,
    color=INK,
    bold_prefix: str | None = None,
) -> float:
    """Dessine un paragraphe et retourne sa hauteur."""
    if bold_prefix and text.startswith(bold_prefix):
        body = html.escape(text[len(bold_prefix) :])
        markup = f"<b>{html.escape(bold_prefix)}</b>{body}"
    else:
        markup = html.escape(text)
    style = ParagraphStyle(
        name="wourri",
        fontName="Wourri",
        fontSize=font_size,
        leading=leading,
        textColor=color,
        alignment=TA_LEFT,
        spaceAfter=0,
    )
    block = Paragraph(markup, style)
    _, height = block.wrap(width, PAGE_HEIGHT)
    block.drawOn(pdf, x, y_top - height)
    return height


def measure_paragraph(
    text: str,
    *,
    width: float,
    font_size: float,
    leading: float,
) -> float:
    """Mesure la hauteur d'un paragraphe sans le dessiner."""
    style = ParagraphStyle(
        name="wourri-measure",
        fontName="Wourri",
        fontSize=font_size,
        leading=leading,
        alignment=TA_LEFT,
        spaceAfter=0,
    )
    block = Paragraph(html.escape(text), style)
    _, height = block.wrap(width, PAGE_HEIGHT)
    return height


def draw_box(
    pdf: canvas.Canvas,
    *,
    x: float,
    y_top: float,
    width: float,
    height: float,
    fill,
    stroke=BORDER,
) -> None:
    pdf.setFillColor(fill)
    pdf.setStrokeColor(stroke)
    pdf.setLineWidth(0.6)
    pdf.rect(x, y_top - height, width, height, fill=1, stroke=1)


def draw_labeled_block(
    pdf: canvas.Canvas,
    *,
    label: str,
    body: str,
    label_color,
    fill,
    x: float,
    y_top: float,
    width: float,
    body_font_size: float = 9.5,
    body_leading: float = 12.5,
) -> float:
    """Dessine un bloc étiqueté (label en gras + corps) dans une boîte teintée.

    Retourne la hauteur totale consommée.
    """
    inner_pad = 3 * mm
    inner_width = width - 2 * inner_pad
    label_height = 4.4 * mm
    body_height = measure_paragraph(
        body,
        width=inner_width,
        font_size=body_font_size,
        leading=body_leading,
    )
    box_height = label_height + body_height + 3.5 * mm

    draw_box(pdf, x=x, y_top=y_top, width=width, height=box_height, fill=fill)

    pdf.setFillColor(label_color)
    pdf.setFont("Wourri-Bold", 8.4)
    pdf.drawString(x + inner_pad, y_top - 4 * mm, label)

    paragraph(
        pdf,
        body,
        x=x + inner_pad,
        y_top=y_top - label_height - 1 * mm,
        width=inner_width,
        font_size=body_font_size,
        leading=body_leading,
    )
    return box_height


def configure_unicode_form_font(output_path: Path) -> None:
    """Réutilise la fonte TrueType embarquée pour les champs de texte."""
    reader = PdfReader(output_path)
    writer = PdfWriter()
    writer.clone_document_from_reader(reader)

    regular_font_reference = None
    for page in writer.pages:
        font_resources = page.get("/Resources", {}).get("/Font", {})
        for font_reference in font_resources.values():
            font = font_reference.get_object()
            base_font = str(font.get("/BaseFont", ""))
            if font.get("/Subtype") == "/TrueType" and "Bold" not in base_font:
                regular_font_reference = font_reference
                break
        if regular_font_reference is not None:
            break
    if regular_font_reference is None:
        raise ValueError("Fonte TrueType Unicode régulière introuvable dans le PDF.")

    acroform = writer.root_object["/AcroForm"].get_object()
    default_resources = acroform.setdefault(
        NameObject("/DR"),
        DictionaryObject(),
    )
    form_fonts = default_resources.setdefault(
        NameObject("/Font"),
        DictionaryObject(),
    )
    form_fonts[NameObject(FORM_FONT_NAME)] = regular_font_reference
    acroform[NameObject("/DA")] = TextStringObject(FORM_DEFAULT_APPEARANCE)

    for page in writer.pages:
        for annotation_reference in page.get("/Annots", []):
            annotation = annotation_reference.get_object()
            if annotation.get("/Subtype") != "/Widget":
                continue
            parent = (
                annotation["/Parent"].get_object()
                if annotation.get("/Parent")
                else annotation
            )
            if parent.get("/FT") == "/Tx":
                annotation[NameObject("/DA")] = TextStringObject(
                    FORM_DEFAULT_APPEARANCE
                )

    temporary_path = output_path.with_suffix(".unicode.pdf")
    with temporary_path.open("wb") as stream:
        writer.write(stream)
    temporary_path.replace(output_path)


def draw_footer(pdf: canvas.Canvas, page_number: int, footer_label: str) -> None:
    pdf.setStrokeColor(BORDER)
    pdf.setLineWidth(0.6)
    pdf.line(MARGIN_X, FOOTER_Y + 5 * mm, PAGE_WIDTH - MARGIN_X, FOOTER_Y + 5 * mm)
    pdf.setFont("Wourri", 7.8)
    pdf.setFillColor(MUTED)
    pdf.drawString(MARGIN_X, FOOTER_Y, footer_label)
    pdf.drawRightString(PAGE_WIDTH - MARGIN_X, FOOTER_Y, f"Page {page_number}")


def forcer_glyphes(pdf: canvas.Canvas) -> None:
    """Ecrit GLYPHES_DIOULA en blanc 1 pt hors zone utile."""
    pdf.setFillColor(white)
    pdf.setFont("Wourri", 1)
    pdf.drawString(0, 0, GLYPHES_DIOULA)


def champ_texte(
    pdf: canvas.Canvas,
    *,
    name: str,
    tooltip: str,
    x: float,
    y_bas: float,
    width: float,
    height: float,
) -> None:
    """Champ de texte multiligne remplissable, au style commun aux trois formulaires."""
    pdf.acroForm.textfield(
        name=name,
        tooltip=tooltip,
        x=x,
        y=y_bas,
        width=width,
        height=height,
        borderStyle="solid",
        borderColor=MUTED,
        borderWidth=0.6,
        fillColor=white,
        textColor=INK,
        forceBorder=True,
        fontName="Helvetica",
        fontSize=10,
        fieldFlags="multiline",
    )


def parse_args(
    *, defaut_entree: Path | None = None, defaut_sortie: Path | None = None
) -> argparse.Namespace:
    """Arguments communs aux trois generateurs. Un defaut absent rend l'option requise."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, default=defaut_entree,
                        required=defaut_entree is None)
    parser.add_argument("--output", type=Path, default=defaut_sortie,
                        required=defaut_sortie is None)
    parser.add_argument("--font-regular", type=Path)
    parser.add_argument("--font-bold", type=Path)
    return parser.parse_args()
