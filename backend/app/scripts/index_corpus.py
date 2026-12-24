"""SA-45 / SA-53 : construire l'index FAISS du corpus hybride livré par Islem.

    python -m app.scripts.index_corpus chemin/vers/corpus --controle       # vérifie les fichiers, n'écrit rien
    python -m app.scripts.index_corpus chemin/vers/corpus                  # index servi par l'API : passages validés
    python -m app.scripts.index_corpus chemin/vers/corpus --experimental --sortie storage/faiss_corpus_eval

--sans-modele saute la comparaison texte / vecteur (déconseillé : c'est elle qui détecte un mapping décalé).
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from app.core.config import get_settings
from app.services.rag.avance.corpus_hybride import MODELE_CORPUS, CorpusInvalide, CorpusHybride, construire_index, publiable


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dossier", type=Path)
    parser.add_argument("--sortie", type=Path)
    parser.add_argument("--controle", action="store_true")
    parser.add_argument("--experimental", action="store_true")
    parser.add_argument("--sans-modele", action="store_true")
    args = parser.parse_args(argv)
    if args.experimental and not args.sortie and not args.controle:
        parser.error("--experimental demande --sortie, pour ne pas remplacer l'index de l'API.")
    try:
        corpus = CorpusHybride.lire(args.dossier)
        print(f"Corpus {corpus.version}, relectures à faire : {', '.join(corpus.relectures_manquantes) or 'aucune'}")
        print(f"Provenances : {dict(Counter(p['provenance'] or 'INCONNUE' for p in corpus.passages))}")
        print(f"{len(corpus.passages)} childs, {len({p['parent_id'] for p in corpus.passages})} parents, dim {corpus.vecteurs.shape[1]}")
        print(f"Statuts : {corpus.statuts} -> {sum(map(publiable, titre_seul, corpus.passages))} publiable(s)")
        print(f"Titres seuls écartés : {sum(map(titre_seul, corpus.passages))}")
        if not args.sans_modele:
            from app.services.vector.embeddings import SentenceTransformerEmbedder

            print(f"Alignement texte / vecteur : cosinus minimum {corpus.verifier_alignement(SentenceTransformerEmbedder(MODELE_CORPUS)):.4f}")
        if args.controle:
            return 0
        manifest = construire_index(corpus, args.sortie or get_settings().rag_corpus_index_dir, experimental=args.experimental)
    except CorpusInvalide as exc:
        print(f"REFUSÉ : {exc}", file=sys.stderr)
        return 1
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
