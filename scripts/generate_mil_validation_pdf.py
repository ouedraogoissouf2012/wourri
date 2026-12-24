"""Génère le formulaire PDF remplissable de pré-validation native mil (#55).

Format cible : identique aux PDF déjà remplis par le validateur
(arachide/igname/manioc/cacao). Pour chaque entrée mil :
  - Français de référence
  - VERSION A · Brouillon consolidé (draft v3)
  - VERSION B · Ancienne PR (PR #74 fermée)
  - Alerte de l'audit (mots maliens, incohérences)
  - Repère vérifié (termes attestés)
  - Décision : cases A exacte / B exacte / Correction nécessaire
  - Champ Correction dioula complète (remplissable)
  - Champ Commentaire (remplissable)

Le fichier source contient uniquement des brouillons. Ce script ne modifie
jamais le corpus IVR de production ni les drafts.

La mécanique de mise en page (fontes Unicode ɛ ɔ ɲ, paragraphes mesurés, boîtes
teintées, champs AcroForm) vit dans `scripts/pdf_validation_commun.py`, partagée avec les
générateurs hévéa et culture (#671). Ce fichier ne porte plus que ce qui lui est propre :
la page de garde, la page d'entrée et l'assemblage.

Usage :
    uv run --with reportlab --with pypdf \
        python scripts/generate_mil_validation_pdf.py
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
    AMBER_INK,
    BLUE_INK,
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
    champ_texte,
    configure_unicode_form_font,
    draw_box,
    draw_footer,
    draw_labeled_block,
    forcer_glyphes,
    paragraph,
    parse_args,
    register_fonts,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT = PROJECT_ROOT / "data" / "issue_55_mil_validation_draft.json"
DEFAULT_OUTPUT = (
    PROJECT_ROOT
    / "output"
    / "pdf"
    / "issue-55-validation-mil-dioula-remplissable.pdf"
)
FOOTER_LABEL = "Wourri - Issue #55 - Brouillon, ne pas intégrer avant validation native"
EXPECTED_ITEM_COUNT = 8
CONTENT_WIDTH = PAGE_WIDTH - 2 * MARGIN_X
CHAMPS_REQUIS = ("french", "version_a", "version_b", "alerte_audit", "repere_verifie")

# Les encadrés de la page de garde : même forme, seul le contenu change. `saut` est
# l'espace pris AVANT la section, `hauteur` celle de la boîte, `decalage` la descente du
# texte sous le haut de la boîte. Une section sans titre n'en dessine pas.
COUVERTURE = (
    {
        "saut": 11 * mm, "titre": None, "couleur": None,
        "hauteur": 25 * mm, "fond": PALE_AMBER, "decalage": 5 * mm,
        "taille": 10.5, "interligne": 14,
        "texte": "Important : les deux versions dioula (A = brouillon consolidé du draft v3, "
                 "B = ancienne PR #74 fermée) sont des propositions non validées. Elles ne "
                 "figurent pas dans le corpus IVR de production. Le validateur natif tranche "
                 "entrée par entrée.",
    },
    {
        "saut": 33 * mm, "titre": "Terme mil déjà retenu", "couleur": GREEN,
        "hauteur": 14 * mm, "fond": PALE_GREEN, "decalage": 4.5 * mm,
        "taille": 10.5, "interligne": 14,
        "texte": "mil = nyɔ (attesté An Ka Taa). Vérifiez son emploi dans chaque phrase.",
    },
)

# Les blocs étiquetés d'une page d'entrée : (étiquette, clé du brouillon, couleur de
# l'étiquette, fond, taille du corps, interligne).
BLOCS = (
    ("FRANÇAIS DE RÉFÉRENCE", "french", INK, PALE_GREY, 9.5, 12.5),
    ("VERSION A · BROUILLON CONSOLIDÉ (draft v3)", "version_a", GREEN, PALE_GREEN, 9.5, 12.5),
    ("VERSION B · ANCIENNE PR (PR #74)", "version_b", BLUE_INK, PALE_BLUE, 9.5, 12.5),
    ("ALERTE DE L'AUDIT", "alerte_audit", AMBER_INK, PALE_AMBER, 8.8, 11.8),
    ("REPÈRE VÉRIFIÉ", "repere_verifie", MUTED, white, 8.8, 11.8),
)

# Les trois décisions possibles : (valeur du bouton, libellé, abscisse).
DECISIONS = (
    ("a_exacte", "Version A exacte", MARGIN_X),
    ("b_exacte", "Version B exacte", MARGIN_X + 55 * mm),
    ("correction", "Correction nécessaire", MARGIN_X + 110 * mm),
)

# Les champs libres : (titre, suffixe du nom, début de l'infobulle, hauteur, espace après).
CHAMPS = (
    ("CORRECTION DIOULA COMPLÈTE :", "correction", "Correction dioula complète de",
     26 * mm, 4 * mm),
    ("COMMENTAIRE :", "commentaire", "Commentaire du validateur pour", 20 * mm, 0),
)

MODE_EMPLOI = (
    "1. Pour chaque entrée, choisir UNE décision : A exacte, B exacte ou "
    "Correction nécessaire.",
    "2. Si une correction est nécessaire, écrire la formulation dioula CI "
    "complète dans le champ prévu.",
    "3. Utiliser le commentaire pour justifier (mot malien, sens, grammaire SOV, "
    "orthographe).",
    "4. Les champs sont remplissables dans un lecteur PDF compatible AcroForm.",
)


def section(pdf: canvas.Canvas, y: float, bloc: dict) -> float:
    """Dessine un encadré de la page de garde. Retourne l'ordonnée du HAUT de sa boîte,
    comme l'attend le `saut` de la section suivante."""
    y -= bloc["saut"]
    if bloc["titre"]:
        pdf.setFillColor(bloc["couleur"])
        pdf.setFont("Wourri-Bold", 15)
        pdf.drawString(MARGIN_X, y, bloc["titre"])
        y -= 7 * mm
    draw_box(pdf, x=MARGIN_X, y_top=y, width=CONTENT_WIDTH,
             height=bloc["hauteur"], fill=bloc["fond"])
    paragraph(pdf, bloc["texte"], x=MARGIN_X + 5 * mm, y_top=y - bloc["decalage"],
              width=CONTENT_WIDTH - 10 * mm,
              font_size=bloc["taille"], leading=bloc["interligne"])
    return y


def draw_cover(pdf: canvas.Canvas, data: dict, page_number: int) -> None:
    y = PAGE_HEIGHT - 24 * mm

    pdf.setFillColor(INK)
    pdf.setFont("Wourri-Bold", 24)
    pdf.drawString(MARGIN_X, y, "Issue #55 - Pré-validation mil")
    y -= 12 * mm
    pdf.setFont("Wourri", 12)
    pdf.setFillColor(MUTED)
    pdf.drawString(
        MARGIN_X,
        y,
        "8 entrées mil (nyɔ) : comparaison Version A / Version B",
    )

    for bloc in COUVERTURE:
        y = section(pdf, y, bloc)

    bans = data.get("audit_basis", {}).get("mots_maliens_bannis", {})
    y = section(pdf, y, {
        "saut": 24 * mm, "titre": "Mots maliens bannis à repérer", "couleur": AMBER_INK,
        "hauteur": 20 * mm, "fond": PALE_AMBER, "decalage": 4.5 * mm,
        "taille": 9.6, "interligne": 13,
        "texte": " ; ".join(f"{k} {v}" for k, v in bans.items())
                 or "karo→kalo ; sugu→lɔgɔ ; waati→tuma ; kosɛbɛ→caman",
    })

    y -= 30 * mm
    pdf.setFillColor(GREEN)
    pdf.setFont("Wourri-Bold", 15)
    pdf.drawString(MARGIN_X, y, "Mode d'emploi")
    y -= 8 * mm
    for instruction in MODE_EMPLOI:
        height = paragraph(
            pdf,
            instruction,
            x=MARGIN_X,
            y_top=y,
            width=CONTENT_WIDTH,
            font_size=10.2,
            leading=13,
        )
        y -= height + 2 * mm

    forcer_glyphes(pdf)
    draw_footer(pdf, page_number, FOOTER_LABEL)


def draw_item_page(
    pdf: canvas.Canvas,
    item: dict,
    *,
    sequence: int,
    total: int,
    page_number: int,
) -> None:
    # En-tête de page
    pdf.setFillColor(GREEN)
    pdf.setFont("Wourri-Bold", 16)
    pdf.drawString(MARGIN_X, PAGE_HEIGHT - 18 * mm, f"Mil - {item['id']}")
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
    for label, cle, couleur, fond, taille, interligne in BLOCS:
        y -= draw_labeled_block(
            pdf,
            label=label,
            body=item[cle],
            label_color=couleur,
            fill=fond,
            x=MARGIN_X,
            y_top=y,
            width=CONTENT_WIDTH,
            body_font_size=taille,
            body_leading=interligne,
        )
        y -= gap
    y -= 1 * mm  # le dernier bloc respire un peu plus avant la zone de décision

    field_prefix = f"MIL_{sequence:02d}"
    pdf.setFillColor(INK)
    pdf.setFont("Wourri-Bold", 9.6)
    pdf.drawString(MARGIN_X, y, "DÉCISION DU VALIDATEUR :")
    y -= 6 * mm

    radio_size = 3.6 * mm
    radio_y = y
    pdf.setFont("Wourri", 9)
    for value, label, cx in DECISIONS:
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

    for titre, suffixe, infobulle, hauteur, apres in CHAMPS:
        pdf.setFillColor(INK)
        pdf.setFont("Wourri-Bold", 8.8)
        pdf.drawString(MARGIN_X, y, titre)
        y -= 3 * mm
        champ_texte(
            pdf,
            name=f"{field_prefix}_{suffixe}",
            tooltip=f"{infobulle} {item['id']}",
            x=MARGIN_X,
            y_bas=y - hauteur,
            width=CONTENT_WIDTH,
            height=hauteur,
        )
        y -= hauteur + apres

    draw_footer(pdf, page_number, FOOTER_LABEL)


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
    if len(items) != EXPECTED_ITEM_COUNT:
        raise ValueError(
            f"Le formulaire mil doit contenir exactement {EXPECTED_ITEM_COUNT} "
            f"entrées ({len(items)} trouvées)."
        )
    for item in items:
        for key in CHAMPS_REQUIS:
            if not item.get(key):
                raise ValueError(f"Champ '{key}' manquant pour {item.get('id')}.")

    register_fonts(regular_font, bold_font)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    pdf = canvas.Canvas(str(output_path), pagesize=A4, pageCompression=1)
    pdf.setTitle("Issue 55 - Pré-validation mil dioula - formulaire remplissable")
    pdf.setAuthor("Projet Wourri")
    pdf.setSubject("Pré-validation native de 8 entrées IVR mil (Version A / Version B)")
    pdf.setKeywords("Wourri, Dioula, mil, nyɔ, validation, corpus, formulaire PDF")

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
        )
        pdf.showPage()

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
