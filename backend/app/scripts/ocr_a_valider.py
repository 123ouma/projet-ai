"""SA-44 / SA-46 : OCR d'un PDF scanné, à RELIRE avant de le déposer.

    python -m app.scripts.ocr_a_valider brochure.pdf            # écrit brochure.ocr-a-valider.md
    python -m app.scripts.ocr_a_valider brochure.pdf -o out.md

Le script n'écrit rien dans la base et n'indexe rien. Le responsable corrige le fichier produit,
supprime la ligne d'avertissement, puis le dépose comme nouvelle version du document : c'est ce
dépôt qui vaut validation.
"""
import argparse
import sys
from pathlib import Path

AVERTISSEMENT = "<!-- OCR NON VALIDÉ : relire et corriger chaque page, puis supprimer cette ligne -->"


def convertir(data: bytes) -> tuple[str, list[dict]]:
    from app.services.documents.extraction.service import extract

    blocs, avertissements = extract(data, "pdf", enable_ocr=True)
    lignes, page = [AVERTISSEMENT], None
    for b in blocs:
        if not b.get("review_required"):
            continue  # le texte natif est déjà indexable, seul l'OCR est à relire
        if b["page"] != page:
            page = b["page"]
            lignes.append(f"## Page {page} (OCR)")
        lignes.append(b["text"])
    return "\n\n".join(lignes) + "\n", avertissements


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("pdf", type=Path)
    parser.add_argument("-o", "--sortie", type=Path)
    args = parser.parse_args(argv)
    texte, avertissements = convertir(args.pdf.read_bytes())
    for a in avertissements:
        print(a, file=sys.stderr)
    if "(OCR)" not in texte:
        print("Aucune page à relire (pas de page scannée, ou Tesseract absent).", file=sys.stderr)
        return 1
    sortie = args.sortie or args.pdf.with_suffix(".ocr-a-valider.md")
    sortie.write_text(texte, encoding="utf-8")
    print(f"{sortie} : à relire avant dépôt.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
