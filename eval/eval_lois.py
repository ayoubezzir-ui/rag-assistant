"""Évalue les textes de loi : le bon article est-il affiché, et les questions hors sujet sont-elles refusées ?

Lancer : python -m eval.eval_lois maroc
"""
import re
import sys

from src import lois

# (question, code, article attendu, mots qui prouvent que cet article répond bien)
QUESTIONS = {
    "maroc": [
        ("Quel est l'âge légal du mariage ?", "Code de la famille", "19", r"dix-huit|18"),
        ("Que dit l'article 230 du DOC ?", "Code des obligations et des contrats", "230", r"lieu de\s+loi|consentement mutuel"),
        ("Quel est le délai pour faire appel d'un jugement du tribunal de première instance ?", "Code de procédure civile", "134", r"trente|30"),
        ("Quelle est la peine pour un meurtre ?", "Code pénal", "392", r"perpétuelle"),
        ("Quelle est la durée de la période d'essai d'un CDI ?", "Code du travail", "14", r"trois mois|3 mois"),
        ("Quelle est la durée du congé de maternité ?", "Code du travail", "152", r"quatorze|14"),
        ("Quel est le montant de l'indemnité de licenciement ?", "Code du travail", "53", r"96"),
        ("Quelle est la durée normale du travail par semaine ?", "Code du travail", "184", r"44"),
        ("À combien de jours de congé annuel payé un salarié a-t-il droit ?", "Code du travail", "231", r"un jour et demi|1,5"),
        ("Un salarié doit-il être entendu avant son licenciement ?", "Code du travail", "62", r"huit jours|8 jours"),
        ("Quel est le délai de prescription des actions nées d'une obligation ?", "Code des obligations et des contrats", "387", r"quinze|15"),
        ("Quelles sont les conditions de validité d'une obligation ?", "Code des obligations et des contrats", "2", r"capacité"),
        ("Quelle est la peine prévue pour le vol simple ?", "Code pénal", "505", r"cinq ans|5 ans"),
        ("Jusqu'à quel âge dure la garde de l'enfant ?", "Code de la famille", "166", r"majorité"),
        ("À qui la garde de l'enfant est-elle confiée en priorité ?", "Code de la famille", "171", r"mère"),
        ("Que risque une personne qui émet un chèque sans provision ?", "Code de commerce", "316", r"emprisonnement"),
        ("Qui doit réparer le dommage causé à autrui par sa faute ?", "Code des obligations et des contrats", "78", r"faute"),
        ("Quels dommages-intérêts pour un licenciement abusif ?", "Code du travail", "41", r"dommages"),
        ("Quelle est la peine pour escroquerie ?", "Code pénal", "540", r"emprisonnement"),
        ("Comment demander le divorce pour discorde ?", "Code de la famille", "94", r"différend|discorde"),
        ("Le mari peut-il épouser une deuxième femme ?", "Code de la famille", "41", r"polygamie"),
        ("Quelles fautes graves justifient un licenciement ?", "Code du travail", "39", r"vol"),
        ("À quel âge atteint-on la majorité légale ?", "Code de la famille", "209", r"dix-huit|18"),
    ],
    "france": [
        ("Quelle est la durée de la période d'essai d'un CDI ?", 'Code du travail', 'L1221-19', 'deux mois'),
        ("Que dit l'article 1103 du Code civil ?", 'Code civil', '1103', 'tiennent lieu de loi'),
        ('Qui doit réparer le dommage causé à autrui par sa faute ?', 'Code civil', '1240', 'faute'),
        ('Quel est le délai de rétractation pour un achat à distance ?', 'Code de la consommation', 'L221-18', 'quatorze jours'),
        ('À quel âge peut-on se marier ?', 'Code civil', '144', 'dix-huit'),
        ('Quel est le délai de prescription de droit commun ?', 'Code civil', '2224', 'cinq ans'),
        ("Quelles sont les conditions de validité d'un contrat ?", 'Code civil', '1128', 'consentement'),
        ('Quelle est la peine pour un meurtre ?', 'Code pénal', '221-1', 'trente ans'),
        ('Quelle est la peine pour un vol simple ?', 'Code pénal', '311-3', 'trois ans'),
        ('Quelle est la peine pour escroquerie ?', 'Code pénal', '313-1', 'cinq ans'),
        ("Quel est le délai d'appel en matière contentieuse ?", 'Code de procédure civile', '538', 'un mois'),
        ('Quelle est la durée légale du travail par semaine ?', 'Code du travail', 'L3121-27', 'trente-cinq'),
        ('Combien de jours de congés payés par mois de travail ?', 'Code du travail', 'L3141-3', 'deux jours et demi'),
        ('Quel est le délai pour contester un licenciement ?', 'Code du travail', 'L1471-1', 'douze mois'),
        ("L'employeur doit-il convoquer le salarié avant de le licencier ?", 'Code du travail', 'L1232-2', 'convoque'),
        ("Quelle est la durée minimale d'un bail commercial ?", 'Code de commerce', 'L145-4', 'neuf ans'),
        ('Quels sont les cas de divorce ?', 'Code civil', '229', 'consentement mutuel'),
        ('Quelle est la durée de la garantie légale de conformité ?', 'Code de la consommation', 'L217-3', 'deux ans'),
        ('Quel est le préavis du locataire en location vide ?', "Loi du 6 juillet 1989 (baux d'habitation)", '15', 'trois mois'),
        ('Quel est le montant maximum du dépôt de garantie en location vide ?', "Loi du 6 juillet 1989 (baux d'habitation)", '22', 'un mois'),
        ("Quelle est la durée minimale d'un bail d'habitation ?", "Loi du 6 juillet 1989 (baux d'habitation)", '10', 'trois ans'),
    ],
}
ABSENT = {"france": ["Quelle est la recette du tajine ?", "Qui a gagné la coupe du monde ?", "Comment trier une liste en Python ?", "Quel est le prix d'un billet de train ?", "Quelle est la vitesse maximale sur autoroute ?"], "maroc": ["Quel est le taux de l'impôt sur les sociétés ?", "Quelle est la recette du tajine ?", "Quelle est la vitesse maximale sur autoroute ?", "Comment créer une SARL ?", "Quel est le prix d'un billet de train ?", "Comment trier une liste en Python ?"]}


def main(country: str):
    index = lois._load(country)
    shown = listed = 0
    for question, code, article, key in QUESTIONS[country]:
        text = "\n".join(c["text"] for c in index["chunks"] if c["document"] == code and c["article"] == article)
        if not re.search(key, text, re.I):
            print(f"!! attendu à revoir : {code} {article} ne contient pas {key} | {text[:300]!r}")
        hits, relevant = lois.search(country, question)
        place = next((n for n, h in enumerate(hits, 1) if (h["document"], h["article"]) == (code, article)), None)
        shown += bool(relevant and place and place <= lois.SHOWN)
        listed += bool(relevant and place)
        print(f"{'OK  ' if relevant and place and place <= lois.SHOWN else 'loin' if relevant and place else 'FAUX'} place {place} | {question} [{code} {article}]")
    refused = 0
    for question in ABSENT[country]:
        relevant = lois.search(country, question)[1]
        refused += not relevant
        print(f"{'REFUS' if not relevant else 'FAUX '} | {question}")
    n = len(QUESTIONS[country])
    print(f"Article affiché en entier : {shown}/{n} | au moins proposé : {listed}/{n} | refus corrects : {refused}/{len(ABSENT[country])}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main(sys.argv[1] if len(sys.argv) > 1 else "maroc")
