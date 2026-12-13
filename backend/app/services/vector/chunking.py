"""Extraction du texte des documents et découpage en passages (utilisé par SA-46 / SA-49).

- PDF : texte page par page (pypdf). Un PDF scanné (images sans texte) est refusé : il
  faudrait un OCR, hors périmètre du prototype.
- TXT / MD : texte entier (pas de numéro de page).
- Découpage : passages d'environ CHUNK_SIZE caractères, coupés entre deux phrases, avec un
  chevauchement de CHUNK_OVERLAP caractères (les dernières phrases du passage précédent),
  pour ne pas perdre une information à cheval sur deux passages. Un passage ne déborde
  jamais d'une page : la page citée comme source est donc exacte.
"""
import hashlib
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path


class ExtractionError(ValueError):
    """Le texte du document ne peut pas être extrait."""


@dataclass(frozen=True)
class Morceau:
    contenu: str
    page_start: int | None
    page_end: int | None


def extraire_pages(chemin: Path, type_mime: str) -> list[tuple[int | None, str]]:
    """[(numéro de page ou None, texte)] ; lève ExtractionError si aucun texte exploitable."""
    chemin = Path(chemin)
    if not chemin.is_file():
        raise ExtractionError(f"Fichier introuvable : {chemin.name}")
    if type_mime == "application/pdf":
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError

        try:
            lecteur = PdfReader(str(chemin))
            if lecteur.is_encrypted:
                lecteur.decrypt("")
            pages = [(i, page.extract_text() or "") for i, page in enumerate(lecteur.pages, start=1)]
        except (PdfReadError, ValueError, KeyError, NotImplementedError) as exc:
            raise ExtractionError(f"PDF illisible : {exc}") from exc
    elif type_mime in ("text/plain", "text/markdown"):
        brut = chemin.read_bytes()
        try:
            texte = brut.decode("utf-8-sig")
        except UnicodeDecodeError:
            texte = brut.decode("cp1252", errors="replace")
        pages = [(None, texte)]
    else:
        raise ExtractionError(f"Format non pris en charge : {type_mime}")

    pages = [(n, nettoyer(t)) for n, t in pages]
    pages = [(n, t) for n, t in pages if t]
    if not pages:
        raise ExtractionError("Aucun texte trouvé (PDF scanné ? l'OCR n'est pas pris en charge).")
    return pages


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
