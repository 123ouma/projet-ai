"""Extraction du texte des documents et découpage en passages (utilisé par SA-46 / SA-49).

- PDF / DOCX : extraction adaptative de SA-44 (Islem), texte + tableaux, page par page pour un PDF.
  Un PDF scanné est refusé : l'OCR passe par app/scripts/ocr_a_valider.py puis une relecture.
- TXT / MD : texte entier (pas de numéro de page).
- Découpage : passages d'environ CHUNK_SIZE caractères, coupés entre deux phrases, avec un
  chevauchement de CHUNK_OVERLAP caractères (les dernières phrases du passage précédent),
  pour ne pas perdre une information à cheval sur deux passages. Un passage ne déborde
  jamais d'une page : la page citée comme source est donc exacte.
"""
import hashlib
import logging
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger("smartcampus.extraction")


class ExtractionError(ValueError):
    """Le texte du document ne peut pas être extrait."""


@dataclass(frozen=True)
class Morceau:
    contenu: str
    page_start: int | None
    page_end: int | None


MARQUE_OCR = "<!-- OCR NON VALIDÉ"  # voir app/scripts/ocr_a_valider.py

# Type MIME stocké (SA-41) -> format attendu par l'extraction adaptative d'Islem (SA-44).
FORMATS_SA44 = {
    "application/pdf": "pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
}


def extraire_pages(chemin: Path, type_mime: str) -> list[tuple[int | None, str]]:
    """[(numéro de page ou None, texte)] ; lève ExtractionError si aucun texte exploitable."""
    chemin = Path(chemin)
    if not chemin.is_file():
        raise ExtractionError(f"Fichier introuvable : {chemin.name}")
    if type_mime in FORMATS_SA44:
        pages = _extraire_sa44(chemin.read_bytes(), FORMATS_SA44[type_mime])
    elif type_mime in ("text/plain", "text/markdown"):
        brut = chemin.read_bytes()
        try:
            texte = brut.decode("utf-8-sig")
        except UnicodeDecodeError:
            texte = brut.decode("cp1252", errors="replace")
        if MARQUE_OCR in texte:
            raise ExtractionError("Texte OCR non validé : relire le fichier, supprimer la ligne d'avertissement et le redéposer.")
        pages = [(None, texte)]
    else:
        raise ExtractionError(f"Format non pris en charge : {type_mime}")

    pages = [(n, nettoyer(t)) for n, t in pages]
    pages = [(n, t) for n, t in pages if t]
    if not pages:
        raise ExtractionError(
            "Aucun texte trouvé (PDF scanné ?). Lancer « python -m app.scripts.ocr_a_valider <fichier> », "
            "relire le résultat, puis déposer le texte corrigé comme nouvelle version."
        )
    return pages


def _extraire_sa44(data: bytes, fmt: str) -> list[tuple[int | None, str]]:
    """Appelle extract() de SA-44, OCR désactivé : un texte OCR doit être relu avant indexation."""
    from app.services.documents.extraction.service import extract

    try:
        blocs, avertissements = extract(data, fmt, enable_ocr=False)
    except Exception as exc:  # noqa: BLE001 - fichier abîmé, chiffré... : une seule erreur côté worker
        raise ExtractionError(f"{fmt.upper()} illisible : {exc}") from exc
    if avertissements:
        logger.warning("Extraction SA-44 : %s", avertissements)
    return blocs_en_pages(blocs)


def blocs_en_pages(blocs: list[dict]) -> list[tuple[int | None, str]]:
    """Regroupe les blocs SA-44 par page.

    - un bloc `review_required` (OCR) n'est JAMAIS gardé : il n'a pas été validé ;
    - dans un PDF, SA-44 donne le contenu d'un tableau deux fois (blocs de texte + bloc table) :
      on garde la version tableau (« Licence | 5200 DT ») et on retire les lignes en double.
    """
    blocs = [b for b in blocs if not b.get("review_required")]
    tableaux: dict[int | None, list[dict]] = {}
    for b in blocs:
        if b["kind"] == "table" and b.get("bbox"):
            tableaux.setdefault(b["page"], []).append(b)
    pages: dict[int | None, list[str]] = {}
    for b in blocs:
        texte = b["text"]
        if b["kind"] != "table" and b.get("bbox"):
            cellules: set[str] = set()
            for t in tableaux.get(b["page"], []):
                if _se_touchent(b["bbox"], t["bbox"]):
                    cellules |= {_compact(ligne) for rang in t["rows"] for c in rang for ligne in c.splitlines()}
            texte = "\n".join(ligne for ligne in texte.splitlines() if _compact(ligne) not in cellules or not ligne.strip())
        if texte.strip():
            pages.setdefault(b["page"], []).append(texte)
    return [(n, "\n\n".join(textes)) for n, textes in pages.items()]


def _compact(texte: str) -> str:
    return re.sub(r"\s+", " ", texte).strip()


def _se_touchent(a: list[float], b: list[float]) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def nettoyer(texte: str) -> str:
    texte = unicodedata.normalize("NFC", texte).replace("\r\n", "\n").replace("\r", "\n").replace(" ", " ")
    texte = re.sub(r"-\n(?=[a-zà-ÿ])", "", texte)  # mot coupé en fin de ligne dans un PDF
    lignes = [re.sub(r"[ \t\f\v]+", " ", ligne).strip() for ligne in texte.split("\n")]
    texte = "\n".join(lignes)
    return re.sub(r"\n{3,}", "\n\n", texte).strip()


_FIN_PHRASE = re.compile(r"(?<=[.!?;:])\s+|\n+")


def _phrases(texte: str, taille: int) -> list[str]:
    phrases: list[str] = []
    for p in _FIN_PHRASE.split(texte):
        p = p.strip()
        if not p:
            continue
        while len(p) > taille:  # phrase trop longue : coupure sur un espace
            coupure = p.rfind(" ", 0, taille)
            coupure = coupure if coupure > taille // 2 else taille
            phrases.append(p[:coupure].strip())
            p = p[coupure:].strip()
        if p:
            phrases.append(p)
    return phrases


def decouper(pages: list[tuple[int | None, str]], taille: int = 800, chevauchement: int = 120) -> list[Morceau]:
    if taille < 100 or not 0 <= chevauchement < taille // 2:
        raise ValueError("CHUNK_SIZE doit être >= 100 et CHUNK_OVERLAP < CHUNK_SIZE / 2.")
    morceaux: list[Morceau] = []
    for numero, texte in pages:
        courant: list[str] = []
        longueur = 0
        nouvelles = 0  # phrases ajoutées depuis le dernier passage émis (hors chevauchement)
        for phrase in _phrases(texte, taille):
            if courant and longueur + 1 + len(phrase) > taille:
                morceaux.append(Morceau(" ".join(courant), numero, numero))
                # Chevauchement : on reprend les dernières phrases tant qu'elles tiennent.
                reprise: list[str] = []
                total = 0
                for p in reversed(courant):
                    if total + len(p) + 1 > chevauchement:
                        break
                    reprise.insert(0, p)
                    total += len(p) + 1
                courant, longueur, nouvelles = reprise, max(total - 1, 0), 0
            courant.append(phrase)
            longueur += len(phrase) + (1 if longueur else 0)
            nouvelles += 1
        if courant and nouvelles:
            morceaux.append(Morceau(" ".join(courant), numero, numero))
    return morceaux


def empreinte(contenu: str) -> str:
    """Empreinte du contenu normalisé : deux passages identiques (même texte dans deux
    documents) ont la même empreinte -> dédoublonnage à la recherche (SA-53)."""
    normal = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", contenu).casefold()).strip()
    return hashlib.sha256(normal.encode()).hexdigest()
