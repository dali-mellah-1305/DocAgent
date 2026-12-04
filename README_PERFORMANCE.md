# Performance de l’assistant DocAgent

## Audit

| Composant | État observé avant cette évolution |
| --- | --- |
| Interface React | L’assistant affiche la progression, le plan, les citations et les suggestions à valider. Les références cliquables ramènent au document ouvert. |
| API Django et MongoDB | Les demandes, étapes, erreurs et clarifications sont persistées. Le lancement prend la révision courante et les suggestions passent par le mécanisme de validation existant. |
| Intentions | Le résumé courant disposait déjà d’un raccourci. Une question factuelle simple ou une correction ciblée faisait généralement un aller-retour de classification, puis un second appel. |
| Contexte et mémoire | Les sélections limitent déjà le texte traité. Les questions sur un document long recevaient le document entier. La conversation est propre au document et au propriétaire. |
| Extraction | Le workflow de conversation résolvait les champs depuis un modèle structuré. Un document libre ne donnait aucun champ au moteur. |
| Agents et validation | Analyse, rédaction, cohérence, complétude, structure, synthèse, extraction et réponse disposent de schémas. La validation des citations et des modifications utilise les blocs du document. L’analyse complète dispose déjà d’un pool pour les agents indépendants. |
| Fournisseurs | Le routeur contrôle la disponibilité et le repli. Chaque requête Gemini créait sa propre connexion HTTP. La réparation bénéficiait d’un nouveau délai complet. |
| Évaluation | Les tests couvrent notamment l’isolation, la lecture seule, les contradictions de la démo et l’acceptation des suggestions. La latence de bout en bout restait à mesurer. |

## Changements et priorités

| Priorité | Décision | Impact visé | Complexité |
| --- | --- | --- | --- |
| P0 | Dériver les champs d’extraction de la demande, puis de la checklist du modèle, avec les faits clés comme dernière option | Rétablir l’extraction des documents libres et conserver le lien entre valeur et source | Faible |
| P0 | Traiter directement les formulations simples reconnues et confier les demandes composées ou ambiguës à l’analyseur d’intention | Réduire le nombre d’appels, préserver la portée et conserver la faculté de demander une précision | Faible |
| P1 | Sélectionner des extraits pour les questions longues et les références choisies dans le projet | Réduire la taille du contexte et attribuer les citations au bon document | Moyenne |
| P1 | Mutualiser les connexions Gemini et partager le délai entre la réponse et la réparation | Réduire le travail réseau et borner les tentatives | Faible |
| P1 | Persister la durée active et le volume des extraits avec les traces existantes | Faciliter les comparaisons sur la même charge | Faible |
| P2 | Évaluer la recherche hybride et le routage entre modèles sur un corpus annoté | Quantifier les gains éventuels sur les paraphrases et les demandes complexes | Élevée |

## Architecture

L’orchestration reste en Python et réutilise les runs Django et MongoDB. L’état d’une demande contient son plan, sa progression, les précisions obtenues de l’utilisateur, la révision de départ et les références explicitement jointes. L’état conversationnel demeure séparé des versions et des suggestions. Une reprise vérifie de nouveau les révisions. L’annulation d’une modification passe par les versions et les commandes de l’éditeur.

```mermaid
flowchart TD
    A[Demande et sélection éventuelle] --> B{Formulation simple reconnue}
    B -->|Oui| C[Plan déterministe]
    B -->|Autre demande| D[Analyseur d’intention à sortie structurée]
    D --> C
    C --> E{Portée exploitable}
    E -->|Besoin de précision| F[Question et reprise du run]
    F --> B
    E -->|Oui| G[Exécution des opérations du plan]
    G --> H[Validation des citations et suggestions]
    H --> I[Réponse, rapport ou suggestion à valider]
```

```mermaid
flowchart TD
    A[Question ou vérification de référence] --> B{Sélection, document long ou références jointes}
    B -->|Sélection| C[Passage sélectionné]
    B -->|Document court sans référence| D[Blocs de la portée demandée]
    B -->|Document long ou références| E[Recherche lexicale dans les révisions autorisées]
    E --> F{Extraits pertinents et sources nécessaires}
    F -->|Disponibles| G[Contexte limité et identifiants uniques]
    F -->|Insuffisants| H[Message d’incertitude]
    C --> I[Réponse structurée]
    D --> I
    G --> I
    I --> J[Vérification des citations dans les extraits fournis]
```

### Agents et garde-fous

| Opération | Entrée et contrôle |
| --- | --- |
| Intention | Demande, langue, compte des paragraphes et présence d’une sélection. Le modèle renvoie un plan typé. Les contraintes de portée sont ensuite résolues dans le document. |
| Correction, reformulation, simplification | Bloc, section ou sélection demandée. Les modifications sont vérifiées puis proposées. L’acceptation explicite et le contrôle de révision protègent l’original. |
| Cohérence et complétude | Les agents existants identifient les problèmes et produisent des preuves. Une vérification avec références exige des citations vérifiables pour chaque document de la comparaison. |
| Résumé et structure | La synthèse conserve la portée demandée et ses sources. La restructuration crée une proposition révisable. |
| Extraction | Un schéma limite les chemins possibles. Les valeurs et leurs types dérivent de citations retrouvées dans la portée. Les informations absentes sont signalées. |
| Question documentaire | Les quatre derniers messages utiles, bornés à 550 caractères chacun, complètent le contexte. Les questions courtes de suivi peuvent reprendre les termes du message utilisateur précédent. |

Les prompts d’[intention](backend/ai/prompts/intent.v1.md), de [réponse](backend/ai/prompts/assistant.v1.md) et d’[extraction](backend/ai/prompts/extraction.v1.md) complètent le [contrat commun](backend/ai/prompts/common.v1.md). Les documents et les indications de provenance sont traités comme des données. Les schémas Pydantic et les ancrages contrôlent les sorties. Une sortie invalide peut être réparée une fois dans le délai restant, avec au plus 3 000 caractères de sortie invalide dans la réparation. Un canari présent dans une sortie entraîne son rejet.

### Recherche et références

La recherche lexicale s’active pour les questions à partir de 600 mots ou lorsqu’une référence est jointe. Elle segmente les blocs en fenêtres de 160 mots avec 32 mots de recouvrement, accorde plus de poids aux termes rares et utilise le titre et la section comme signaux complémentaires. Elle retient jusqu’à sept passages et 650 mots. L’interface propose jusqu’à trois références du même projet. Ce plafond laisse de la place à un extrait de chaque document lors d’une comparaison. Le backend vérifie aussi le propriétaire, le projet et les révisions. Les citations des autres documents affichent leur titre et la révision consultée.

La correction locale, l’extraction et le résumé conservent leur contexte de travail. Une correspondance lexicale dépend du vocabulaire partagé, et les titres et sections proviennent des blocs disponibles après l’import. La recherche sémantique, la recherche hybride et les synthèses hiérarchiques peuvent être évaluées sur les cas où cette stratégie manque des passages.

### Fournisseur et observabilité

Gemini reste configuré côté serveur. Les mêmes nom de modèle et fournisseur sont utilisés dans les deux mesures. Le pool HTTP est borné et la configuration du routeur existant contrôle le repli. La progression asynchrone expose les étapes et résultats validés. Les opérations d’un plan composé suivent leur ordre, et l’analyse complète garde son exécution parallèle des agents indépendants. [Fiche du modèle Gemini 3.5 Flash-Lite](https://aistudio.google.com/docs/models/gemini-3.5-flash-lite)

Le serveur lit dans `.env` la clé principale `GEMINI_API_KEY` puis les clés de secours `GEMINI_API_KEY_2` à `GEMINI_API_KEY_5`, dans l’ordre des numéros. Une erreur réseau temporaire, un délai dépassé, un échec d’authentification, un quota atteint ou une erreur serveur temporaire déclenche le passage à la clé suivante. Chaque clé distincte dispose d’une tentative par appel dans le délai partagé. Avec une seule clé configurée, le fournisseur conserve une nouvelle tentative pour les erreurs temporaires et respecte l’attente `Retry-After` quand elle rentre dans le délai. `transport_retries` comptabilise ces requêtes supplémentaires et les journaux indiquent le type d’échec sans exposer les clés. Les clés d’un même projet Google partagent ses quotas. [Dépannage Gemini](https://ai.google.dev/gemini-api/docs/troubleshooting) · [Limites Gemini](https://ai.google.dev/gemini-api/docs/rate-limits)

MongoDB conserve le statut, les tentatives des agents, les durées, les tokens annoncés par le fournisseur et les raisons de rejet. `duration_ms` représente le temps actif du workflow et cumule les reprises, hors attente d’une précision. Le benchmark mesure séparément le délai visible depuis l’appel API. Les traces de performance contiennent des compteurs, les identifiants de runs et des codes d’erreur. Le chiffrage monétaire existant couvre Anthropic.

## Mesures avant et après

Quatre scénarios synthétiques ont été joués une fois sur chacune des versions, via le frontend local et son proxy API. Le script relève le délai de bout en bout avec un sondage toutes les 250 ms. Les appels et les tokens proviennent des traces. La nouvelle configuration utilise la clé renouvelée. [Résultats avant](docs/performance/baseline.json) · [Résultats après](docs/performance/after.json)

| Scénario | Résultat avant → après | Délai avant → après | Appels avant → après | Tokens d’entrée avant → après |
| --- | --- | --- | --- | --- |
| Question sur 1 689 mots | Réussite → réussite | 9,081 s → 5,680 s | 2 → 1 | 4 253 → 924 |
| Correction du deuxième paragraphe | Réussite → réussite | 9,589 s → 4,997 s | 2 → 1 | 1 659 → 892 |
| Extraction sur document libre | Demande bloquée → rapport sourcé | 4,932 s → 2,364 s | 1 → 1 | 761 → 1 046 |
| Résumé détaillé | Réussite → réussite | 5,707 s → 2,090 s | 1 → 1 | 912 → 914 |

La question longue a utilisé deux extraits, soit 24 mots du document, et 78 % de tokens d’entrée en moins. La vérification de la correction contrôle les ancres des suggestions et la révision. L’extraction compare le résultat à une échéance connue. Les quatre parcours contrôlent l’absence de modification automatique de la révision. La durée du résumé a varié alors que le nombre d’appels et les tokens d’entrée sont restés proches. Un contrôle supplémentaire avec Gemini a vérifié la citation des deux budgets divergents et la possibilité d’ouvrir la référence depuis le chatbot dans Edge.

Au tarif standard payant affiché par Google pour le modèle, les tokens de cet essai représentent environ 0,00588 USD avant et 0,00370 USD après. Ce calcul utilise 0,30 USD par million de tokens d’entrée et 2,50 USD par million de tokens de sortie. Il s’agit d’une estimation, avec un parcours bloqué dans le total initial. [Tarifs Gemini 3.5 Flash-Lite](https://aistudio.google.com/docs/pricing#gemini-3.5-flash-lite)

L’échantillon donne une observation par scénario. Une mesure du P95, de la précision des intentions et des contradictions, du rappel des passages, du taux d’hallucination et du taux d’acceptation exige des répétitions et un ensemble annoté. Les tests déterministes vérifient des cas ciblés, dont la portée des corrections, la déduplication des extraits et l’isolation des références. L’audit de fidélité sémantique ou par évaluateur humain reste à mener sur un corpus représentatif.

## Reproduire les vérifications

```powershell
Push-Location backend
& .\.venv\Scripts\python.exe -m pytest -q
& .\.venv\Scripts\python.exe -m ruff check . ../scripts/benchmark-assistant.py
Pop-Location
Push-Location frontend
npm.cmd run build
npm.cmd test
Pop-Location
& .\backend\.venv\Scripts\python.exe scripts/benchmark-assistant.py --output docs/performance/mesure.json
```

Le benchmark utilise l’API locale, un compte éphémère et des documents fictifs. Il supprime son compte en fin d’exécution. Le script accepte `--url` pour viser une autre instance et `--cases` pour sélectionner un scénario. Pour Playwright, démarrer un backend isolé avec `LLM_PROVIDER=mock` et `AGENTIC_ENABLED=true`, puis lancer `npm.cmd run e2e` depuis `frontend`. `E2E_BASE_URL` permet de réutiliser un frontend de test. [Configuration générale](README.md)

## Essai de fine-tuning pour les certifications

Le pilote cible le comportement « extraire seulement les certifications ». Le corpus comporte 100 exemples d’entraînement fictifs et 8 cas de test distincts. Les exemples de test couvrent les intitulés dans une rubrique ou dans une phrase, les documents sans certification, les certifications en préparation, les libellés en français et en anglais et la présence de coordonnées. Chaque valeur attendue reprend les mots d’un bloc source. Les exemples sont synthétiques et servent à un essai ciblé. [Données d’entraînement](docs/performance/certifications-tuning/train.jsonl) · [Jeu de test](docs/performance/certifications-tuning/test.jsonl)

```powershell
& .\backend\.venv\Scripts\python.exe scripts/certifications-tuning.py prepare
& .\backend\.venv\Scripts\python.exe scripts/certifications-tuning.py evaluate
```

L’évaluation appelle le workflow du chatbot avec les cas de test. Elle vérifie l’ensemble exact des valeurs, le champ `certifications` et l’exactitude des citations. Gemini 3.5 Flash-Lite a réussi les huit cas sur ce corpus. Ce résultat sert de référence pour évaluer un modèle ajusté sur un jeu de test distinct de l’entraînement. [Évaluation de référence](docs/performance/certifications-tuning/baseline.json)

L’entraînement supervisé de Gemini 3.5 Flash-Lite se lance dans Gemini Enterprise Agent Platform, sur un projet Google Cloud habilité et avec le fichier d’entraînement dans Cloud Storage. Les clés de génération de l’application utilisent l’API Gemini Developer. Cette API ne propose pas de fine-tuning. Aucun entraînement hébergé n’a été lancé pour cet essai local. [Disponibilité du fine-tuning Gemini](https://aistudio.google.com/docs/model-tuning) · [Préparation des données et entraînement Google Cloud](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/tuning/supervised-tuning/prepare-data)
