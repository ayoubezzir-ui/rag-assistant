# Assistant Avocat

Un site local qui aide un avocat à retrouver une clause, une date, un montant ou un article de loi, toujours avec sa source.
Tout fonctionne sur l'ordinateur : les documents et les questions ne sont envoyés à aucun service extérieur.

> **Aide à la recherche, pas un avis juridique.** Vérifiez toujours le passage original et la version en vigueur de la loi.

## Ce qu'il fait

**Dossiers**
- Un dossier par affaire, sans mélange entre les dossiers.
- Import de fichiers PDF, Word (.docx), texte, et photos (.jpg, .png).
- Lecture des documents scannés en français, sur l'ordinateur. Un scan peu net est signalé, une page illisible est ignorée.
- Réponse avec le document et l'article, et la page pour les PDF. Un clic ouvre le passage original.
- Aux questions d'appréciation (« à temps ? », « valable ? »), il cite les phrases des documents sans conclure.

**Textes de loi**
- Maroc : obligations et contrats, famille, travail, commerce, procédure civile, pénal.
- France : codes civil, du travail, de commerce, de procédure civile, pénal, de la consommation, et loi du 6 juillet 1989 sur les baux d'habitation.
- Il affiche le texte exact des articles et la date de leur version. Il ne résume pas la loi : le modèle oubliait des cas.

## Installation (Windows)

Il faut [Python 3.12](https://www.python.org/downloads/) et [Ollama](https://ollama.com/download). Une carte graphique avec 6 Go de mémoire est conseillée.

```powershell
git clone https://github.com/ayoubezzir-ui/rag-assistant.git
cd rag-assistant
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
ollama pull qwen2.5:3b
ollama pull bge-m3
```

Puis double-cliquez sur `Lancer Assistant.bat`. Le site s'ouvre sur http://127.0.0.1:8765.

Pour l'essayer, créez un dossier et ajoutez les documents fictifs de `exemples/avocat/dossier-martin`.

### Ajouter les textes de loi

Les lois ne sont pas dans ce dépôt. Elles se téléchargent depuis les sources officielles :

```powershell
# Maroc : quelques minutes
.venv\Scripts\python.exe -m src.lois_maroc
.venv\Scripts\python.exe -m src.lois maroc

# France : 1,2 Go à télécharger, puis une longue lecture et environ 20 minutes d'indexation
.venv\Scripts\python.exe -m src.lois_france
.venv\Scripts\python.exe -m src.lois france
```

Un téléchargement ou une indexation interrompus reprennent là où ils s'étaient arrêtés.

## Comment ça marche

1. Les documents sont découpés par article ou par titre, en gardant le numéro de page.
2. `bge-m3` transforme chaque passage en vecteur, pour chercher par le sens. Cette recherche est croisée avec les mots exacts (BM25).
3. Pour un dossier, `qwen2.5:3b` rédige la réponse à partir des passages trouvés. Pour la loi, les articles sont affichés tels quels.

| Fichier | Rôle |
|---|---|
| `src/web.py`, `web/` | Serveur local et interface |
| `src/dossiers.py` | Import, découpage et recherche dans les dossiers |
| `src/ocr.py` | Lecture des scans avec la reconnaissance de texte de Windows |
| `src/avocat.py` | Réponses, citations et refus |
| `src/lois.py` | Index et recherche des articles de loi |
| `src/lois_maroc.py`, `src/lois_france.py` | Import des textes officiels |

## Tests

```powershell
.venv\Scripts\python.exe -m eval.eval_avocat
.venv\Scripts\python.exe -m eval.eval_lois maroc
.venv\Scripts\python.exe -m eval.eval_lois france
```

| Évaluation | Résultat |
|---|---|
| Dossiers fictifs, élément attendu dans la réponse | 16/16 |
| Dossiers fictifs, refus quand l'information est absente | 4/4 |
| Droit marocain, bon article parmi les 3 affichés | 20/23 |
| Droit français, bon article parmi les 3 affichés | 16/21 |

Ces tests sont petits et ont servi à régler la recherche : ils donnent une idée, pas une garantie.

## Limites

- Les scans ne sont lus que sous Windows et en français, pas en arabe. Il faut au moins 150 points par pouce, idéalement 300. L'écriture manuscrite n'a pas été testée.
- Les questions larges (« quels montants sont prévus ? ») peuvent recevoir une réponse incomplète.
- Les versions marocaines disponibles en français sont parfois anciennes : 2011 pour le Code du travail, 2016 pour celui de la famille.
- Pas de jurisprudence.
- Pas de mot de passe ni de chiffrement : le site n'est pas prêt pour de vrais dossiers de clients.
- Testé uniquement sur un PC Windows 11.

## Sources des textes

- Maroc : [portail juridique du ministère de la Justice](https://adala.justice.gov.ma/fr)
- France : [base LEGI de la DILA](https://www.data.gouv.fr/datasets/legi-codes-lois-et-reglements-consolides), Licence Ouverte

## Assistant de documentation Python

Le projet a commencé par un assistant sur la documentation Python, toujours utilisable dans le terminal. Placez la documentation au format texte dans `data/raw/python-3.15-docs-text`, puis :

```powershell
.venv\Scripts\python.exe -m src.loader
.venv\Scripts\python.exe -m src.chunker
.venv\Scripts\python.exe -m src.indexer
.venv\Scripts\python.exe -m src.rag
```

Le notebook `notebooks/colab.ipynb` correspond à une ancienne version et ne fonctionne plus tel quel.
