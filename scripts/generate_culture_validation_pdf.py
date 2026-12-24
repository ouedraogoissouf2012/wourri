"""Génère un formulaire PDF remplissable de pré-validation native par culture.

Généralisation paramétrable du générateur mil (#55). Un même moteur de mise en
page produit un PDF par culture (coton, banane, tomate, ...), au format validé :
  - Français de référence
  - VERSION A · Brouillon consolidé (draft v3)
  - VERSION B · Ancienne PR (optionnelle : absente = format mono-version hévéa)
  - Alerte de l'audit (mots maliens, incohérences)
  - Repère vérifié (termes attestés)
  - Décision : cases A exacte / B exacte / Correction nécessaire
  - Champ Correction dioula complète (remplissable)
  - Champ Commentaire (remplissable)

Le fichier source (JSON draft) contient uniquement des brouillons. Ce script ne
modifie jamais le corpus IVR de production ni les drafts.

Réutilise le socle du générateur mil : police Unicode (ɛ ɔ ɲ ŋ), champs de
formulaire AcroForm via reportlab + pypdf.

Différences avec le générateur mil :
  - Aucun nombre d'entrées codé en dur : le JSON déclare son propre décompte.
  - VERSION B optionnelle par entrée (mono-version propre quand absente).
  - Textes de couverture / pied de page / préfixe de champ pilotés par le JSON.

Usage :
    uv run --with reportlab --with pypdf \
        python scripts/generate_culture_validation_pdf.py \
        --input data/issue_56_coton_validation_draft.json \
        --output "C:/.../issue-56-coton-prevalidation.pdf"
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from reportlab.lib.colors import HexColor, white
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

sys.path.insert(0, str(Path(__file__).resolve().parent))

from pdf_validation_commun import (  # noqa: E402
    AMBER_INK,
    BORDER,
    GREEN,
    INK,
    MARGIN_X,
    MUTED,
    PAGE_HEIGHT,
    PAGE_WIDTH,
    PALE_AMBER,
    PALE_BLUE,
    PALE_GREEN,
    PALE_GREY,
    configure_unicode_form_font,
    draw_box,
    draw_footer,
    draw_labeled_block,
    find_font_file,
    measure_paragraph,
    paragraph,
    parse_args,
    register_fonts,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]




def draw_cover(pdf: canvas.Canvas, data: dict, page_number: int) -> None:
    content_width = PAGE_WIDTH - 2 * MARGIN_X
    issue = data["issue"]
    crop_label = data["crop_label"]
    crop_term = data.get("crop_term", "")
    items = data["items"]
    has_version_b = any(item.get("version_b") for item in items)
    footer_label = data["footer_label"]

    y = PAGE_HEIGHT - 24 * mm

    pdf.setFillColor(INK)
    pdf.setFont("Wourri-Bold", 24)
    pdf.drawString(MARGIN_X, y, f"Issue #{issue} - Pré-validation {crop_label}")
    y -= 12 * mm
    pdf.setFont("Wourri", 12)
    pdf.setFillColor(MUTED)
    if has_version_b:
        subtitle = (
            f"{len(items)} entrées {crop_label}"
            + (f" ({crop_term})" if crop_term else "")
            + " : comparaison Version A / Version B"
        )
    else:
        subtitle = (
            f"{len(items)} entrées {crop_label}"
            + (f" ({crop_term})" if crop_term else "")
            + " : Version A (brouillon consolidé)"
        )
    pdf.drawString(MARGIN_X, y, subtitle)

    y -= 11 * mm
    draw_box(
        pdf,
        x=MARGIN_X,
        y_top=y,
        width=content_width,
        height=25 * mm,
        fill=PALE_AMBER,
    )
    if has_version_b:
        important = (
            "Important : les deux versions dioula (A = brouillon consolidé du draft "
            "v3, B = ancienne PR proposée) sont des propositions non validées. Elles "
            "ne figurent pas dans le corpus IVR de production. Le validateur natif "
            "dioula CI tranche entrée par entrée."
        )
    else:
        important = (
            "Important : la version dioula A (brouillon consolidé du draft v3) est une "
            "proposition non validée. Elle ne figure pas dans le corpus IVR de "
            "production. Le validateur natif dioula CI tranche entrée par entrée."
        )
    paragraph(
        pdf,
        important,
        x=MARGIN_X + 5 * mm,
        y_top=y - 5 * mm,
        width=content_width - 10 * mm,
        font_size=10.5,
        leading=14,
    )

    y -= 33 * mm
    pdf.setFillColor(GREEN)
    pdf.setFont("Wourri-Bold", 15)
    pdf.drawString(MARGIN_X, y, f"Terme {crop_label} déjà retenu")
    y -= 7 * mm
    draw_box(
        pdf,
        x=MARGIN_X,
        y_top=y,
        width=content_width,
        height=14 * mm,
        fill=PALE_GREEN,
    )
    paragraph(
        pdf,
        data.get(
            "crop_term_note",
            f"{crop_label} = {crop_term}. Vérifiez son emploi dans chaque phrase.",
        ),
        x=MARGIN_X + 5 * mm,
        y_top=y - 4.5 * mm,
        width=content_width - 10 * mm,
        font_size=10.5,
        leading=14,
    )

    y -= 24 * mm
    pdf.setFillColor(AMBER_INK)
    pdf.setFont("Wourri-Bold", 15)
    pdf.drawString(MARGIN_X, y, "Mots maliens bannis à repérer")
    y -= 7 * mm
    draw_box(
        pdf,
        x=MARGIN_X,
        y_top=y,
        width=content_width,
        height=20 * mm,
        fill=PALE_AMBER,
    )
    bans = data.get("audit_basis", {}).get("mots_maliens_bannis", {})
    ban_text = " ; ".join(f"{k} {v}" for k, v in bans.items())
    paragraph(
        pdf,
        ban_text or "karo→kalo ; sugu→lɔgɔ ; waati→tuma ; kosɛbɛ→caman",
        x=MARGIN_X + 5 * mm,
        y_top=y - 4.5 * mm,
        width=content_width - 10 * mm,
        font_size=9.6,
        leading=13,
    )

    y -= 30 * mm
    pdf.setFillColor(GREEN)
    pdf.setFont("Wourri-Bold", 15)
    pdf.drawString(MARGIN_X, y, "Mode d'emploi")
    y -= 8 * mm
    if has_version_b:
        instructions = [
            "1. Pour chaque entrée, choisir UNE décision : A exacte, B exacte ou "
            "Correction nécessaire.",
            "2. Si une correction est nécessaire, écrire la formulation dioula CI "
            "complète dans le champ prévu.",
            "3. Utiliser le commentaire pour justifier (mot malien, sens, grammaire "
            "SOV, orthographe).",
            "4. Les champs sont remplissables dans un lecteur PDF compatible AcroForm.",
        ]
    else:
        instructions = [
            "1. Pour chaque entrée, choisir UNE décision : A exacte ou "
            "Correction nécessaire (aucune ancienne PR pour cette culture).",
            "2. Si une correction est nécessaire, écrire la formulation dioula CI "
            "complète dans le champ prévu.",
            "3. Utiliser le commentaire pour justifier (mot malien, sens, grammaire "
            "SOV, orthographe).",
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

    draw_footer(pdf, page_number, footer_label)


def draw_item_page(
    pdf: canvas.Canvas,
    item: dict,
    *,
    sequence: int,
    total: int,
    page_number: int,
    crop_label: str,
    field_prefix_base: str,
    footer_label: str,
) -> None:
    content_width = PAGE_WIDTH - 2 * MARGIN_X
    has_version_b = bool(item.get("version_b"))

    # En-tête de page
    pdf.setFillColor(GREEN)
    pdf.setFont("Wourri-Bold", 16)
    pdf.drawString(
        MARGIN_X, PAGE_HEIGHT - 18 * mm, f"{crop_label.capitalize()} - {item['id']}"
    )
    pdf.setFillColor(MUTED)
    pdf.setFont("Wourri", 8.8)
    pdf.drawRightString(
        PAGE_WIDTH - MARGIN_X,
        PAGE_HEIGHT - 18 * mm,
        f"{item['intent']}   -   Entrée {sequence} sur {total}",
    )
    pdf.setStrokeColor(BORDER)
    pdf.setLineWidth(0.6)
    pdf.line(
        MARGIN_X,
        PAGE_HEIGHT - 20 * mm,
        PAGE_WIDTH - MARGIN_X,
        PAGE_HEIGHT - 20 * mm,
    )

    y = PAGE_HEIGHT - 26 * mm
    gap = 3 * mm

    # Français de référence
    y -= draw_labeled_block(
        pdf,
        label="FRANÇAIS DE RÉFÉRENCE",
        body=item["french"],
        label_color=INK,
        fill=PALE_GREY,
        x=MARGIN_X,
        y_top=y,
        width=content_width,
    )
    y -= gap

    # Version A · brouillon consolidé
    y -= draw_labeled_block(
        pdf,
        label="VERSION A · BROUILLON CONSOLIDÉ (draft v3)",
        body=item["version_a"],
        label_color=GREEN,
        fill=PALE_GREEN,
        x=MARGIN_X,
        y_top=y,
        width=content_width,
    )
    y -= gap

    # Version B · ancienne PR (optionnelle)
    if has_version_b:
        version_b_label = "VERSION B · ANCIENNE PR"
        if item.get("version_b_pr"):
            version_b_label = f"VERSION B · ANCIENNE PR ({item['version_b_pr']})"
        y -= draw_labeled_block(
            pdf,
            label=version_b_label,
            body=item["version_b"],
            label_color=HexColor("#1E5FBF"),
            fill=PALE_BLUE,
            x=MARGIN_X,
            y_top=y,
            width=content_width,
        )
        y -= gap

    # Alerte de l'audit
    y -= draw_labeled_block(
        pdf,
        label="ALERTE DE L'AUDIT",
        body=item["alerte_audit"],
        label_color=AMBER_INK,
        fill=PALE_AMBER,
        x=MARGIN_X,
        y_top=y,
        width=content_width,
        body_font_size=8.8,
        body_leading=11.8,
    )
    y -= gap

    # Repère vérifié
    y -= draw_labeled_block(
        pdf,
        label="REPÈRE VÉRIFIÉ",
        body=item["repere_verifie"],
        label_color=MUTED,
        fill=white,
        x=MARGIN_X,
        y_top=y,
        width=content_width,
        body_font_size=8.8,
        body_leading=11.8,
    )
    y -= gap + 1 * mm

    # Décision du validateur : cases A exacte / (B exacte) / Correction
    field_prefix = f"{field_prefix_base}_{sequence:02d}"
    pdf.setFillColor(INK)
    pdf.setFont("Wourri-Bold", 9.6)
    pdf.drawString(MARGIN_X, y, "DÉCISION DU VALIDATEUR :")
    y -= 6 * mm

    radio_size = 3.6 * mm
    radio_y = y
    if has_version_b:
        choices = [
            ("a_exacte", "Version A exacte", MARGIN_X),
            ("b_exacte", "Version B exacte", MARGIN_X + 55 * mm),
            ("correction", "Correction nécessaire", MARGIN_X + 110 * mm),
        ]
    else:
        choices = [
            ("a_exacte", "Version A exacte", MARGIN_X),
            ("correction", "Correction nécessaire", MARGIN_X + 55 * mm),
        ]
    pdf.setFont("Wourri", 9)
    for value, label, cx in choices:
        pdf.acroForm.radio(
            name=f"{field_prefix}_decision",
            value=value,
            selected=False,
            x=cx,
            y=radio_y - 1.2 * mm,
            buttonStyle="check",
            shape="square",
            borderColor=MUTED,
            fillColor=white,
            textColor=GREEN,
            size=radio_size,
        )
        pdf.setFillColor(INK)
        pdf.drawString(cx + radio_size + 1.5 * mm, radio_y, label)
    y -= 9 * mm

    # Champ Correction dioula complète
    pdf.setFillColor(INK)
    pdf.setFont("Wourri-Bold", 8.8)
    pdf.drawString(MARGIN_X, y, "CORRECTION DIOULA COMPLÈTE :")
    y -= 3 * mm
    correction_height = 26 * mm
    pdf.acroForm.textfield(
        name=f"{field_prefix}_correction",
        tooltip=f"Correction dioula complète de {item['id']}",
        x=MARGIN_X,
        y=y - correction_height,
        width=content_width,
        height=correction_height,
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
    y -= correction_height + 4 * mm

    # Champ Commentaire
    pdf.setFillColor(INK)
    pdf.setFont("Wourri-Bold", 8.8)
    pdf.drawString(MARGIN_X, y, "COMMENTAIRE :")
    y -= 3 * mm
    comment_height = 20 * mm
    pdf.acroForm.textfield(
        name=f"{field_prefix}_commentaire",
        tooltip=f"Commentaire du validateur pour {item['id']}",
        x=MARGIN_X,
        y=y - comment_height,
        width=content_width,
        height=comment_height,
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

    draw_footer(pdf, page_number, footer_label)


def build_pdf(
    input_path: Path,
    output_path: Path,
    *,
    regular_font: Path | None = None,
    bold_font: Path | None = None,
) -> None:
    data = json.loads(input_path.read_text(encoding="utf-8"))
    if data.get("status") != "pending_native_validation":
        raise ValueError("Le générateur attend un brouillon en validation native.")
    items = data["items"]
    if not items:
        raise ValueError("Le formulaire ne contient aucune entrée.")
    declared = data.get("item_count")
    if declared is not None and declared != len(items):
        raise ValueError(
            f"item_count déclaré ({declared}) != entrées réelles ({len(items)})."
        )
    for item in items:
        for key in ("id", "intent", "french", "version_a", "alerte_audit", "repere_verifie"):
            if not item.get(key):
                raise ValueError(f"Champ '{key}' manquant pour {item.get('id')}.")

    register_fonts(regular_font, bold_font)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    crop_label = data["crop_label"]
    pdf = canvas.Canvas(str(output_path), pagesize=A4, pageCompression=1)
    pdf.setTitle(
        f"Issue {data['issue']} - Pré-validation {crop_label} dioula - "
        "formulaire remplissable"
    )
    pdf.setAuthor("Projet Wourri")
    pdf.setSubject(
        f"Pré-validation native de {len(items)} entrées IVR {crop_label}"
    )
    pdf.setKeywords(
        f"Wourri, Dioula, {crop_label}, validation, corpus, formulaire PDF"
    )

    footer_label = data["footer_label"]
    field_prefix_base = data["field_prefix_base"]

    draw_cover(pdf, data, page_number=1)
    pdf.showPage()

    total = len(items)
    for index, item in enumerate(items):
        draw_item_page(
            pdf,
            item,
            sequence=index + 1,
            total=total,
            page_number=index + 2,
            crop_label=crop_label,
            field_prefix_base=field_prefix_base,
            footer_label=footer_label,
        )
        pdf.showPage()

    pdf.save()
    configure_unicode_form_font(output_path)


if __name__ == "__main__":
    arguments = parse_args()
    build_pdf(
        arguments.input.resolve(),
        arguments.output.resolve(),
        regular_font=arguments.font_regular,
        bold_font=arguments.font_bold,
    )
    print(arguments.output.resolve())
