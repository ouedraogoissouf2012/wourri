"""Compare deux formulaires PDF de validation : la non-régression se prouve (#671).

Les octets du fichier diffèrent toujours d'une génération à l'autre (le PDF embarque une
date de création et des identifiants), donc comparer les fichiers ne dit rien. Ce script
compare trois choses, de la plus faible à la plus forte :

1. le **texte extrait**, page à page ;
2. les **champs de formulaire** : nom, type, apparence, valeur, drapeaux, rectangle ;
3. le **flux de dessin** de chaque page, octet pour octet.

Le point 3 est celui qui compte. Lors du découpage des générateurs (#671), les points 1
et 2 déclaraient « écart nul » alors que la taille de police du pied de page était passée
de 7,8 à 8 : le texte et les champs étaient identiques, le rendu non. Seule la
comparaison des flux l'a vu.

Usage :
    python scripts/comparer_pdf_validation.py reference.pdf candidat.pdf

Code retour : 0 si les trois comparaisons sont identiques, 1 sinon.
"""
from __future__ import annotations

import sys
from pathlib import Path

from pypdf import PdfReader

CITATION_MAX = 40  # nombre d'écarts cités avant de s'arrêter


def champs(lecteur: PdfReader) -> list[tuple]:
    """Les champs de formulaire, dans un ordre stable et comparable."""
    out = []
    for numero, page in enumerate(lecteur.pages, start=1):
        for annotation in page.get("/Annots") or []:
            objet = annotation.get_object()
            if objet.get("/Subtype") != "/Widget":
                continue
            rectangle = tuple(round(float(v), 3) for v in (objet.get("/Rect") or ()))
            out.append((
                numero,
                str(objet.get("/T")),
                str(objet.get("/FT")),
                str(objet.get("/DA")),
                str(objet.get("/V")),
                str(objet.get("/Ff")),
                rectangle,
            ))
    return sorted(out)


def ecarts(reference: Path, candidat: Path) -> list[str]:
    a, b = PdfReader(str(reference)), PdfReader(str(candidat))
    trouves: list[str] = []

    if len(a.pages) != len(b.pages):
        trouves.append(f"nombre de pages : {len(a.pages)} contre {len(b.pages)}")

    for i in range(min(len(a.pages), len(b.pages))):
        ta = a.pages[i].extract_text() or ""
        tb = b.pages[i].extract_text() or ""
        if ta != tb:
            trouves.append(f"page {i + 1} : texte différent")
            la, lb = ta.splitlines(), tb.splitlines()
            for j in range(max(len(la), len(lb))):
                x = la[j] if j < len(la) else "<absente>"
                y = lb[j] if j < len(lb) else "<absente>"
                if x != y:
                    trouves.append(f"    ligne {j + 1} : {x!r}")
                    trouves.append(f"              -> {y!r}")

    ca, cb = champs(a), champs(b)
    if ca != cb:
        trouves.append(f"champs de formulaire : {len(ca)} contre {len(cb)}")
        for champ in ca:
            if champ not in cb:
                trouves.append(f"    seulement dans la référence : {champ}")
        for champ in cb:
            if champ not in ca:
                trouves.append(f"    seulement dans le candidat  : {champ}")

    for i in range(min(len(a.pages), len(b.pages))):
        da = a.pages[i].get_contents().get_data()
        db = b.pages[i].get_contents().get_data()
        if da != db:
            trouves.append(
                f"page {i + 1} : flux de dessin différent ({len(da)} contre {len(db)} octets)"
            )
    return trouves


def main(reference: Path, candidat: Path) -> int:
    a, b = PdfReader(str(reference)), PdfReader(str(candidat))
    print(f"référence : {reference}  ({len(a.pages)} pages, {len(champs(a))} champs)")
    print(f"candidat  : {candidat}  ({len(b.pages)} pages, {len(champs(b))} champs)")

    trouves = ecarts(reference, candidat)
    if not trouves:
        print("ÉCART NUL : même texte, mêmes champs, et flux de dessin identiques "
              "octet pour octet.")
        return 0
    print(f"{len(trouves)} écart(s) :")
    for ecart in trouves[:CITATION_MAX]:
        print("  -", ecart)
    if len(trouves) > CITATION_MAX:
        print(f"  … et {len(trouves) - CITATION_MAX} de plus.")
    return 1


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__.split("Usage :")[1].strip(), file=sys.stderr)
        sys.exit(2)
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2])))
