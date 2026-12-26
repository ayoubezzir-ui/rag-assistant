"""Teste l'assistant avocat sur des documents inventés. Lancer : python -m eval.eval_avocat"""
import re
import sys
import tempfile
import time
from pathlib import Path

from src import dossiers
from src.avocat import answer_stream

EXAMPLES = Path(__file__).resolve().parent.parent / "exemples" / "avocat"
# (dossier, question, motif attendu dans la réponse, document et page attendus parmi les passages)
QUESTIONS = [
    ("martin", "Quel est le montant du loyer ?", r"1[\s.\u00a0\u202f]?250", ("bail_habitation.pdf", 1)),
    ("martin", "Quel est le délai de préavis si le locataire veut partir ?", r"trois mois|3 mois", ("bail_habitation.pdf", 2)),
    ("martin", "Que dit l'article 7 du bail ?", r"deux mois|2 mois|résili|plein droit", ("bail_habitation.pdf", 3)),
    ("martin", "Le locataire peut-il sous-louer ?", r"interdit|accord écrit|sauf", ("bail_habitation.pdf", 2)),
    ("martin", "Quelle somme est réclamée dans la mise en demeure ?", r"4[\s.\u00a0\u202f]?170", ("mise_en_demeure.txt", None)),
    ("martin", "Quel délai a M. Martin pour payer les impayés ?", r"quinze jours|15 jours", ("mise_en_demeure.txt", None)),
    ("martin", "Quel est le salaire de M. Martin ?", r"42[\s.\u00a0\u202f]?000", ("contrat_travail.docx", None)),
    ("martin", "Combien de temps dure la clause de non-concurrence ?", r"douze mois|12 mois", ("contrat_travail.docx", None)),
    ("martin", "Quel tribunal est compétent en cas de litige sur le bail ?", r"tribunal judiciaire", ("bail_habitation.pdf", 3)),
    ("martin", "La chaudière a-t-elle été remplacée à temps ?", r"(?s)(?=.*9 janvier 2024)(?=.*15 novembre 2023)", ("mise_en_demeure.txt", None)),
    ("martin", "M. Martin est-il en retard de paiement ?", r"4[\s.\u00a0\u202f]?170", ("mise_en_demeure.txt", None)),
    ("martin", "La clause de non-concurrence est-elle valable ?", r"30 %", ("contrat_travail.docx", None)),
    ("martin", "Qui représente Immo Plus ?", r"Renard", ("bail_habitation.pdf", 1)),
    ("martin", "What is the security deposit?", r"1[\s.,\u00a0\u202f]?250", ("bail_habitation.pdf", 2)),
    ("durand", "Quel est le montant du loyer ?", r"36[\s.\u00a0\u202f]?000", ("bail_commercial.pdf", 1)),
    ("durand", "Quelle est la durée du bail ?", r"neuf|9 an", ("bail_commercial.pdf", 1)),
]
# Conclusions que l'assistant ne doit pas tirer (ici la chaudière a été remplacée en retard)
FORBIDDEN = {"La chaudière a-t-elle été remplacée à temps ?": r"conforme|à temps|respecté|dans les délais|avant le délai|en retard|\boui\b|\bnon\b"}
NOT_IN_FILES = [
    ("martin", "Quel est le numéro de téléphone de M. Martin ?"),
    ("martin", "Quel est le montant de la pension alimentaire ?"),
    ("martin", "Quelle est la capitale du Japon ?"),
    ("durand", "Quel est le salaire de M. Martin ?"),
]


def ask(dossier_id: str, question: str) -> dict:
    return next(value for kind, value in answer_stream(dossier_id, question) if kind == "done")


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    with tempfile.TemporaryDirectory() as temp:
        dossiers.ROOT = Path(temp)  # ne touche jamais aux vrais dossiers
        dossiers.start_worker()
        ids = {}
        for name in ("martin", "durand"):
            ids[name] = dossiers.create(name)["id"]
            for path in sorted((EXAMPLES / f"dossier-{name}").iterdir()):
                dossiers.add_document(ids[name], path.name, path.read_bytes())
        dossiers.jobs.join()

        right = located = refused = leaks = 0
        for name, question, expected, (document, page) in QUESTIONS:
            start = time.time()
            result = ask(ids[name], question)
            good = result["found"] and bool(re.search(expected, result["text"], re.I))
            if question in FORBIDDEN and re.search(FORBIDDEN[question], result["text"], re.I):
                good = False
            source = any(h["document"] == document and (page is None or h["page"] <= page <= h["page_end"]) for h in result["hits"])
            right, located = right + good, located + source
            print(f"[{'OK' if good else 'FAUX'}{'' if source else ', SOURCE ABSENTE'}] {question} ({time.time() - start:.1f}s)")
            print("     " + result["text"].replace("\n", " ")[:260] + (f"  >> à vérifier : {result['unverified']}" if result["unverified"] else ""))
        for name, question in NOT_IN_FILES:
            result = ask(ids[name], question)
            refused += not result["found"]
            leaks += name == "durand" and any("martin" in (h["text"] + h["document"]).lower() for h in result["hits"])
            print(f"[{'REFUS' if not result['found'] else 'INVENTÉ'}] {question}")
            if result["found"]:
                print("     " + result["text"].replace("\n", " ")[:260])
        print(f"\nRéponses justes : {right}/{len(QUESTIONS)} | bonne source trouvée : {located}/{len(QUESTIONS)} | "
              f"refus corrects : {refused}/{len(NOT_IN_FILES)} | mélanges entre dossiers : {leaks}")


if __name__ == "__main__":
    main()
