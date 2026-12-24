"""Génère le formulaire PDF remplissable de validation native hévéa (#40).

Le fichier source contient uniquement des brouillons. Ce script ne modifie
jamais le corpus IVR de production.

Usage :
    uv run --with reportlab --with pypdf \
        python scripts/generate_issue_40_hevea_validation_pdf.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from reportlab.lib.colors import white
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

sys.path.insert(0, str(Path(__file__).resolve().parent))

from pdf_validation_commun import (  # noqa: E402
    GREEN,
    INK,
    MARGIN_X,
    MUTED,
    PAGE_HEIGHT,
    PAGE_WIDTH,
    PALE_AMBER,
    PALE_BLUE,
    PALE_GREEN,
    configure_unicode_form_font,
    draw_box,
    draw_footer,
    find_font_file,
    paragraph,
    parse_args,
    register_fonts,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT = PROJECT_ROOT / "data" / "issue_40_hevea_validation_draft.json"
DEFAULT_OUTPUT = (
    PROJECT_ROOT
    / "output"
    / "pdf"
    / "issue-40-validation-hevea-dioula-remplissable.pdf"
)

FOOTER_LABEL = "Wourri - Issue #40 - Brouillon, ne pas intégrer avant validation native"




def draw_cover(pdf: canvas.Canvas, data: dict, page_number: int) -> None:
    content_width = PAGE_WIDTH - 2 * MARGIN_X
    y = PAGE_HEIGHT - 24 * mm

    pdf.setFillColor(INK)
    pdf.setFont("Wourri-Bold", 24)
    pdf.drawString(MARGIN_X, y, "Issue #40 - Validation hévéa")
    y -= 12 * mm
    pdf.setFont("Wourri", 12)
    pdf.setFillColor(MUTED)
    pdf.drawString(
        MARGIN_X,
        y,
        "15 propositions dioula pour compléter le corpus IVR hévéa",
    )

    y -= 11 * mm
    draw_box(
        pdf,
        x=MARGIN_X,
        y_top=y,
        width=content_width,
        height=21 * mm,
        fill=PALE_AMBER,
    )
    paragraph(
        pdf,
        "Important : les phrases dioula sont des brouillons. Elles ne sont pas "
        "validées et ne figurent pas dans le corpus IVR de production.",
        x=MARGIN_X + 5 * mm,
        y_top=y - 5 * mm,
        width=content_width - 10 * mm,
        font_size=10.5,
        leading=14,
    )

    y -= 31 * mm
    pdf.setFillColor(GREEN)
    pdf.setFont("Wourri-Bold", 15)
    pdf.drawString(MARGIN_X, y, "Termes hévéa déjà validés")
    y -= 7 * mm
    draw_box(
        pdf,
        x=MARGIN_X,
        y_top=y,
        width=content_width,
        height=19 * mm,
        fill=PALE_GREEN,
    )
    paragraph(
        pdf,
        "mana su et mána yiri : deux synonymes valides, sans terme principal.",
        x=MARGIN_X + 5 * mm,
        y_top=y - 5 * mm,
        width=content_width - 10 * mm,
        font_size=10.5,
        leading=14,
    )

    y -= 29 * mm
    pdf.setFillColor(GREEN)
    pdf.setFont("Wourri-Bold", 15)
    pdf.drawString(MARGIN_X, y, "Mode d'emploi")
    y -= 8 * mm
    instructions = [
        "1. Pour chaque phrase, choisir une seule décision : Valide ou À corriger.",
        "2. Si la phrase est à corriger, écrire la formulation dioula CI recommandée.",
        "3. Vérifier le sens, la grammaire SOV, le registre et les emprunts techniques.",
        "4. Les champs sont remplissables dans un lecteur PDF compatible AcroForm.",
    ]
    for instruction in instructions:
        height = paragraph(
            pdf,
            instruction,
            x=MARGIN_X,
            y_top=y,
            width=content_width,
            font_size=10.2,
            leading=13,
        )
        y -= height + 2 * mm

    y -= 6 * mm
    pdf.setFillColor(GREEN)
    pdf.setFont("Wourri-Bold", 15)
    pdf.drawString(MARGIN_X, y, "Sources agronomiques")
    y -= 8 * mm
    for code, source in data["source_codes"].items():
        label = f"{code} : {source['title']} ({source['organization']})."
        height = paragraph(
            pdf,
            label,
            x=MARGIN_X,
            y_top=y,
            width=content_width,
            font_size=9.2,
            leading=12,
        )
        y -= height + 1.5 * mm

    y -= 4 * mm
    draw_box(
        pdf,
        x=MARGIN_X,
        y_top=y,
        width=content_width,
        height=23 * mm,
        fill=PALE_BLUE,
    )
    paragraph(
        pdf,
        "Les termes techniques empruntés (saignée, latex, coagulum, encoche "
        "sèche, mycélium, etc.) doivent eux aussi être confirmés ou remplacés "
        "par l'usage naturel en dioula ivoirien.",
        x=MARGIN_X + 5 * mm,
        y_top=y - 5 * mm,
        width=content_width - 10 * mm,
        font_size=9.6,
        leading=13,
    )

    # Force l'inclusion des glyphes usuels du dioula dans la fonte TrueType
    # sous-ensemblée. Le texte est blanc et placé hors de la zone utile.
    pdf.setFillColor(white)
    pdf.setFont("Wourri", 1)
    pdf.drawString(
        0,
        0,
        "a à á â ä e è é ê ë ɛ ɛ̀ ɛ́ i ì í î ï n ɲ ŋ o ò ó ô ö ɔ ɔ̀ ɔ́ "
        "u ù ú û ü A À Á E Ɛ I Ɲ Ŋ O Ɔ U",
    )

    draw_footer(pdf, page_number, FOOTER_LABEL)


def draw_item_card(
    pdf: canvas.Canvas,
    item: dict,
    *,
    sequence: int,
    x: float,
    y_top: float,
    width: float,
    height: float,
    fill,
) -> None:
    draw_box(pdf, x=x, y_top=y_top, width=width, height=height, fill=fill)
    inner_x = x + 5 * mm
    inner_width = width - 10 * mm
    y = y_top - 5 * mm

    header = (
        f"{sequence:02d} - {item['intent']} - "
        f"{item['source']} p.{item['source_page']}"
    )
    header_height = paragraph(
        pdf,
        header,
        x=inner_x,
        y_top=y,
        width=inner_width,
        font_size=8.2,
        leading=10.5,
        color=MUTED,
    )
    y -= header_height + 3 * mm

    french_height = paragraph(
        pdf,
        f"Français : {item['french']}",
        x=inner_x,
        y_top=y,
        width=inner_width,
        font_size=9.5,
        leading=12.5,
        bold_prefix="Français : ",
    )
    y -= french_height + 3 * mm

    dioula_height = paragraph(
        pdf,
        f"Dioula proposé : {item['dioula_draft']}",
        x=inner_x,
        y_top=y,
        width=inner_width,
        font_size=9.5,
        leading=12.5,
        bold_prefix="Dioula proposé : ",
    )
    y -= dioula_height + 4 * mm

    field_prefix = f"H_{sequence:02d}"
    radio_y = y - 1.2 * mm
    pdf.setFillColor(INK)
    pdf.setFont("Wourri", 9)
    pdf.drawString(inner_x, radio_y, "Décision :")

    valide_x = inner_x + 25 * mm
    radio_size = 3.5 * mm
    radio_bottom = radio_y - 1.2 * mm
    pdf.acroForm.radio(
        name=f"{field_prefix}_decision",
        value="valide",
        selected=False,
        x=valide_x,
        y=radio_bottom,
        buttonStyle="circle",
        shape="circle",
        borderColor=MUTED,
        fillColor=white,
        textColor=GREEN,
        size=radio_size,
    )
    pdf.drawString(valide_x + 5 * mm, radio_y, "Valide")

    correction_x = valide_x + 31 * mm
    pdf.acroForm.radio(
        name=f"{field_prefix}_decision",
        value="a_corriger",
        selected=False,
        x=correction_x,
        y=radio_bottom,
        buttonStyle="circle",
        shape="circle",
        borderColor=MUTED,
        fillColor=white,
        textColor=GREEN,
        size=radio_size,
    )
    pdf.drawString(correction_x + 5 * mm, radio_y, "À corriger")

    text_y = y - 15 * mm
    pdf.setFont("Wourri", 8.8)
    pdf.drawString(inner_x, text_y + 7 * mm, "Correction dioula :")
    pdf.acroForm.textfield(
        name=f"{field_prefix}_correction",
        tooltip=f"Correction dioula de {item['id']}",
        x=inner_x,
        y=text_y - 4 * mm,
        width=inner_width,
        height=10 * mm,
        borderStyle="underlined",
        borderColor=MUTED,
        fillColor=white,
        textColor=INK,
        forceBorder=True,
        fontName="Helvetica",
        fontSize=9,
        fieldFlags="multiline",
    )


def draw_items(pdf: canvas.Canvas, data: dict, first_page_number: int) -> int:
    content_width = PAGE_WIDTH - 2 * MARGIN_X
    items = data["items"]
    page_number = first_page_number
    items_per_page = 3
    card_height = 72 * mm
    card_gap = 4 * mm

    for page_start in range(0, len(items), items_per_page):
        page_items = items[page_start : page_start + items_per_page]
        pdf.setFillColor(GREEN)
        pdf.setFont("Wourri-Bold", 17)
        pdf.drawString(MARGIN_X, PAGE_HEIGHT - 19 * mm, "H - Hévéa")
        pdf.setFillColor(MUTED)
        pdf.setFont("Wourri", 8.8)
        pdf.drawRightString(
            PAGE_WIDTH - MARGIN_X,
            PAGE_HEIGHT - 19 * mm,
            f"Propositions {page_start + 1} à {page_start + len(page_items)} sur 15",
        )

        y_top = PAGE_HEIGHT - 29 * mm
        for offset, item in enumerate(page_items):
            sequence = page_start + offset + 1
            draw_item_card(
                pdf,
                item,
                sequence=sequence,
                x=MARGIN_X,
                y_top=y_top,
                width=content_width,
                height=card_height,
                fill=white if sequence % 2 else PALE_BLUE,
            )
            y_top -= card_height + card_gap

        draw_footer(pdf, page_number, FOOTER_LABEL)
        pdf.showPage()
        page_number += 1

    return page_number


def build_pdf(
    input_path: Path,
    output_path: Path,
    *,
    regular_font: Path | None = None,
    bold_font: Path | None = None,
) -> None:
    data = json.loads(input_path.read_text(encoding="utf-8"))
    if data["status"] != "pending_native_validation":
        raise ValueError("Le générateur attend un brouillon en validation native.")
    if len(data["items"]) != 15:
        raise ValueError("Le formulaire hévéa doit contenir exactement 15 propositions.")

    register_fonts(regular_font, bold_font)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    pdf = canvas.Canvas(str(output_path), pagesize=A4, pageCompression=1)
    pdf.setTitle("Issue 40 - Validation hévéa dioula - formulaire remplissable")
    pdf.setAuthor("Projet Wourri")
    pdf.setSubject("Validation native de 15 brouillons IVR hévéa")
    pdf.setKeywords("Wourri, Dioula, hévéa, validation, corpus, formulaire PDF")

    draw_cover(pdf, data, page_number=1)
    pdf.showPage()
    draw_items(pdf, data, first_page_number=2)
    pdf.save()
    configure_unicode_form_font(output_path)


if __name__ == "__main__":
    arguments = parse_args(defaut_entree=DEFAULT_INPUT, defaut_sortie=DEFAULT_OUTPUT)
    build_pdf(
        arguments.input.resolve(),
        arguments.output.resolve(),
        regular_font=arguments.font_regular,
        bold_font=arguments.font_bold,
    )
    print(arguments.output.resolve())
