# Refonte de DocAgent

DocAgent organise le travail autour d’un document ouvert. La feuille occupe l’espace principal. La navigation donne accès à la bibliothèque et aux versions. Le panneau DocAgent relie la demande, la sélection, les résultats et leur validation.

## Audit et décisions

| Observation sur l’interface précédente | Décision | Effet sur le parcours |
|---|---|---|
| Le bandeau produit et le bandeau du document occupaient deux rangées | Un seul bandeau clair avec titre modifiable, sauvegarde et export | Davantage d’espace vertical pour la feuille |
| L’éditeur ressemblait à un panneau de même importance que les autres | Une feuille blanche centrée sur un fond neutre, avec sa propre barre d’outils | La lecture et la rédaction deviennent le point d’entrée visuel |
| Les actions IA étaient partagées entre la barre du haut, un menu contextuel et des onglets | Les demandes courantes sont dans l’assistant. Le menu de sélection présente trois actions et un menu complémentaire | On peut commencer depuis le texte ou depuis le panneau |
| La portée d’un message dépendait implicitement de la sélection | Le compositeur affiche un contrôle de contexte et l’extrait concerné | L’utilisateur sait quel contenu accompagne la demande |
| Une correction ciblée renvoyait vers la liste complète des suggestions | L’assistant affiche l’original et la proposition au même endroit, avec le diff accessible à la demande | La comparaison et la validation demandent moins de déplacements |
| Le traitement en lot pouvait se déclencher immédiatement | Une confirmation affiche le nombre de modifications directes avant le traitement | L’étendue de l’action est visible avant décision |
| La restructuration quittait l’espace de travail | La comparaison s’ouvre dans l’éditeur. Le lien direct vers une proposition reste pris en charge | Le document et ses outils restent dans le contexte de travail |
| Le volet assistant occupait une largeur imposée sur ordinateur | Navigation rétractable, assistant masquable et réglable au pointeur ou au clavier | La place de la feuille s’adapte au travail en cours |
| Certains échecs disparaissaient dans une notification ou un indicateur | Les erreurs de création, d’import et de requête IA restent près des contrôles concernés | On retrouve la cause au moment de réessayer |

## Architecture UX et navigation

| Espace | Contenu et accès |
|---|---|
| Connexion | Authentification et inscription sur un même écran |
| Accueil et bibliothèque | Créer par collage, importer, essayer l’exemple, rechercher et trier les documents |
| Espace de travail | Titre, sauvegarde, éditeur, assistant, résultats et export |
| Menu latéral | Accueil, nouveau document, bibliothèque, historique et documents récents |
| Paramètres | Thème clair ou sombre et raccourcis clavier dans une boîte de dialogue |
| Versions et restructuration | Liste, comparaison et restauration dans des boîtes de dialogue. L’ancien lien vers une proposition ouvre la même comparaison |

Le panneau de travail propose **Assistant**, **Analyse**, **Suggestions** et **Synthèse**. La synthèse donne aussi accès à la restructuration et à l’extraction JSON. Les actions secondaires restent à proximité du document.

## Parcours principaux

1. **Créer ou importer** → ouvrir l’accueil → coller un texte ou choisir un fichier → ouvrir le document dans l’éditeur.
2. **Corriger un passage** → sélectionner du texte → choisir Corriger, Reformuler ou Simplifier → comparer l’original et la proposition → accepter ou refuser.
3. **Interroger DocAgent** → vérifier le contexte affiché → saisir une question ou une instruction → consulter la réponse et ses sources → ouvrir, si nécessaire, la suggestion associée.
4. **Analyser le document** → lancer Analyser → suivre la progression → consulter la qualité, le plan et les remarques → accéder au passage concerné ou au détail de la vérification.
5. **Valider des modifications en lot** → filtrer les suggestions → demander l’application → vérifier le décompte → confirmer. L’historique permet de comparer ou restaurer une version.
6. **Exploiter le contenu** → générer une synthèse, extraire les données ou comparer une restructuration → examiner les résultats → exporter le document ou le JSON.

## Espace de travail et responsive

- **À partir de 920 px** · Barre latérale rétractable, feuille centrale et panneau assistant parallèle. Le séparateur vertical se règle au glisser ou avec les flèches, **Début** et **Fin**.
- **Sur tablette** · Le document garde la largeur principale. La navigation et l’assistant s’ouvrent par-dessus la feuille.
- **Sous 768 px** · L’assistant devient un panneau inférieur. Une barre rend l’analyse, les suggestions, la conversation et les paramètres accessibles. L’export reste dans le bandeau.
- **Dans la feuille** · Le titre et la sauvegarde sont visibles en haut. Les commandes gèrent les types de bloc, les listes et l’historique de frappe. Une sélection dans un bloc textuel ouvre les actions contextuelles.
- **Dans le panneau** · Le contexte indique « Document entier » ou « Passage sélectionné ». Une demande de résumé ou de cohérence sur un passage prépare une instruction dans le compositeur. Le contrôle **Envoyer** la soumet avec le passage affiché.

## Design System

### Fondations

| Domaine | Valeurs |
|---|---|
| Neutres clairs | Feuille `#FFFFFF` · surface `#F5F7FA` · navigation `#ECF0F6` · bordure `#D8E1EE` · texte `#1D293B` · texte secondaire `#425571` |
| Accent | Indigo `#4C3FE5` · survol `#3F32CD` · accent pâle `#ECECFF` · focus `#5146E9` |
| Sémantique | Ocre pour les corrections · rouge pour les contradictions · indigo pour les informations manquantes · vert pour les ajouts et la réussite |
| Thème sombre | Feuille `#0B1120` · surface `#0F172A` · navigation `#141E2E` · texte `#E2E8F0` · accent `#818CF8` |
| Typographie | Inter Variable dans l’interface et la feuille · JetBrains Mono pour les raccourcis et données techniques. Corps du document à 16 px, interligne 1,7 |
| Espacement | Grille de base à 4 px, avec 8, 12, 16, 24 et 32 px selon la densité. Les largeurs et marges de feuille s’adaptent à l’écran |
| Rayons | Contrôles compacts de 4 à 6 px, cartes de 6 à 10 px, cadre et dialogues autour de 12 px |

Les variables sont centralisées dans [globals.css](../../frontend/src/styles/globals.css). Les règles de composition sont dans [workspace.css](../../frontend/src/styles/workspace.css). Les changements de thème s’appliquent aussi aux dialogues et aux états sémantiques.

### Composants et états

| Composant | Comportement |
|---|---|
| Boutons et liens | Accent pour l’action principale, bordure pour l’action secondaire, fond léger au survol. Focus visible. Libellé accessible pour les icônes. Désactivation et indicateur de chargement pendant les actions concernées |
| Champs, menus et aide | Libellé, bordure au repos, contour de focus, erreurs lisibles. Menus clavier Radix. Le titre des commandes iconiques expose leur fonction |
| Dialogues | Focus contenu dans la boîte, titre accessible, fermeture et confirmation explicites. Comparaisons à deux colonnes sur ordinateur et empilées sur mobile |
| Navigation, panneaux et onglets | Indication de la page ou de l’onglet actif. Contrôles de fermeture identifiables. Le panneau conserve la saisie pendant les changements d’onglet |
| Suggestions | Type, source, motif et statut distincts. Comparaison intitulée **Texte original** / **Texte proposé**, diff détaillé et décisions séparées |
| Analyse et progression | Étapes textuelles, indicateur de qualité, plan et contrôles. Les états en cours, partiels et échoués sont signalés |
| Éditeur | Feuille lisible, blocs structurés et annotations avec formes ou libellés. Sauvegarde et conflits visibles dans le bandeau |
| Notifications et erreurs | Confirmation après application, erreur reportée près de l’action, possibilité de réessayer lorsque l’opération le permet |
| Import et export | Formats indiqués, contrôle du fichier, état occupé et erreurs. Export configuré dans un dialogue avec état de préparation |

## Règles de confiance

- Les demandes IA lisent la révision enregistrée et renvoient une réponse, une analyse ou des propositions. Une sélection est envoyée avec l’identifiant du bloc, le texte et ses positions.
- Pour les demandes conversationnelles sur une sélection, le serveur borne les suggestions au bloc et à l’intervalle sélectionnés. Les actions suggérées sur le document entier sont écartées dans ce contexte.
- Une correction ou une restructuration demande une décision explicite. Le serveur vérifie de nouveau la source pour une correction et la révision d’origine pour une restructuration. Les décisions apparaissent dans le filtre d’état des suggestions.
- Le traitement en lot concerne les modifications directes. Les contradictions à arbitrer et les réponses à compléter demandent une décision propre. Le serveur enregistre une version avant l’application en lot.
- L’annulation de frappe, la comparaison de versions et la restauration ont des fonctions distinctes. Une restauration s’effectue après confirmation et la copie courante est sauvegardée par le serveur.
- La qualité est une estimation. Le type documentaire issu de l’analyse est présenté comme estimé. Les sources, incertitudes et points non résolus restent accessibles.
- Le bandeau indique le mode simulé lorsqu’il est actif. Les captures ci-dessous utilisent des documents fictifs et le fournisseur de test.

## Architecture React et intégration

```mermaid
flowchart LR
  Home["Accueil et bibliothèque"] --> Work["Espace de travail"]
  Work --> Edit["Éditeur et sauvegarde"]
  Work --> AI["Panneau assistant"]
  Work --> Review["Comparaison et versions"]
  AI --> Context["Actions ciblées et contexte"]
  AI --> Results["Analyse, suggestions et synthèse"]
  Context --> API["Services Django existants"]
  Results --> API
  Edit --> API
  Review --> API
  API --> DB["MongoDB"]
```

| Couche | Responsabilité |
|---|---|
| Pages et cadre | `HomePage`, `LoginPage`, `DocumentPage`, `AppFrame` et `WorkspaceNav` composent les écrans. L’éditeur et la comparaison sont chargés à la demande |
| Contexte de travail | `WorkspaceContext` expose le document, la sauvegarde, le focus d’un passage et l’application des blocs renvoyés par le serveur |
| Éditeur | TipTap et les fonctions de sérialisation gardent des blocs stables. `useAutosave` coordonne les révisions et le brouillon local |
| Assistant et résultats | `WorkspaceAssistant` assemble les vues. `useTargetedAction` mutualise les demandes ciblées. `useSummary` mutualise la synthèse |
| Révision | `SuggestionCard`, `SuggestionPanel`, `VersionsDialog` et `ProposalReview` présentent les propositions et les décisions |
| État | React Query conserve les données serveur et Zustand les préférences et affordances locales de l’éditeur. Les états transitoires restent dans les composants concernés |
| Transport | `lib/api.ts` centralise le transport et les erreurs. Les routes Django et le schéma MongoDB sont réutilisés. L’évolution côté IA concerne le contrôle de portée d’une sélection |

## Plan de refonte et d’intégration

1. Auditer les routes et interactions existantes avant de modifier le code.
2. Poser la composition du cadre, les jetons communs et la navigation.
3. Relier le panneau au contexte de sélection et simplifier les actions fréquentes.
4. Reprendre les décisions, le traitement en lot, les versions et la comparaison en place.
5. Vérifier les parcours et les erreurs. Capturer l’interface à partir des parcours exécutés.
6. Pour une mise en production, valider les réponses et latences de chaque fournisseur réel sur un corpus métier et compléter l’audit avec un lecteur d’écran.

## Maquettes haute fidélité et prototype

Les maquettes sont des captures du prototype fonctionnel React. Elles montrent les états atteints pendant les tests.

| Écran | Maquette |
|---|---|
| Connexion | [Connexion](maquettes/connexion.png) |
| Accueil et bibliothèque | [Accueil](maquettes/accueil.png) |
| Analyse dans l’espace de travail | [Analyse](maquettes/espace-analyse.png) |
| Comparaison d’une correction ciblée | [Correction contextualisée](maquettes/correction.png) |
| Discussion sourcée | [Assistant](maquettes/assistant.png) |
| Comparaison d’une restructuration | [Restructuration](maquettes/restructuration.png) |
| Versions et export | [Versions](maquettes/versions.png) · [Export](maquettes/export.png) |
| Paramètres et mobile | [Paramètres](maquettes/parametres.png) · [Assistant mobile](maquettes/mobile.png) |

Le prototype correspond à l’application locale. Les commandes de démarrage et de test figurent dans le [README](../../README.md).

## Checklist de validation

| Vérification | Couverture |
|---|---|
| Connexion, création, édition, sauvegarde et rechargement | Parcours navigateur et tests d’intégration |
| Import, fichier invalide, export et téléchargement | Tests API et parcours d’export navigateur |
| Sélection, contexte, comparaison originale/proposée, décision explicite | Parcours navigateur et contrôle d’ancrage côté serveur |
| Analyse, cohérence, questions de complétude, synthèse et extraction | Parcours navigateur avec fournisseur simulé |
| Lot avec confirmation, historique, annulation, restructuration et restauration | Parcours navigateur et tests de version sur le backend |
| Révisions incompatibles et ancres périmées | Tests de conflits et de solutions non destructives |
| Navigation clavier, focus, axe, thème sombre et viewport mobile | Parcours navigateur sur les écrans principaux |
| Qualité et latence d’un fournisseur IA réel, test avec lecteur d’écran | Évaluation terrain à compléter |
