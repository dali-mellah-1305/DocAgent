"""Recherche lexicale sur des extraits documentaires, avec provenance restaurable."""

import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass

from ai.context import RenderedDocument, block_text

MIN_DOCUMENT_WORDS = 600
MAX_CONTEXT_WORDS = 650
# Sections nommées explicitement par l'utilisateur : transmises entières jusqu'à ce plafond.
SCOPED_CONTEXT_WORDS = 2500
MAX_PASSAGES = 7
MAX_REFERENCES = 3
CHUNK_WORDS = 160
OVERLAP_WORDS = 32
STOP_WORDS = set("""
a afin ai ainsi apres au aucun aussi autre aux avec avoir bon ca car ce ceci cela celle celles celui ces cet cette
chaque chez comme comment dans de des donc dont du elle elles en encore est etaient et etait etre eu fait fois
font general ici il ils je la le les leur leurs lui ma mais me meme mes moi moins mon notre nous on ou par pas
peut peu plus pour pourquoi quand que quel quelle quelles quels qui quoi sa sans se selon sera ses si sinon
son sont sous sur ta te tes toi ton tous tout toute toutes tres tu un une vers via voici vos votre vous y
dis donne expose indique identifie mentionne precise presente retrouve sais trouve veux voudrais
answer are can could did do does document for from had has have how is it its me might my of on our paper
please should so than that the their them then there these they this those to was we were what when where
which who why will with would you your documents
""".split())


# Pont lexical français ↔ anglais : une question en français doit retrouver un document en anglais, et
# inversement. Chaque groupe réunit des termes interchangeables pour la recherche (forme singulière).
BRIDGES = """
projet project initiative | idee idea concept | objectif objective goal aim purpose | sujet subject topic theme
resume synthese summary overview | contexte context background | probleme problem issue challenge
equipe team | developpeur developer | cout cost budget investment financement funding | prix price
debut debute commence start started began begin launch launched lancement | fin end | delai deadline
livraison delivery | duree duration | planning schedule timeline calendrier | etape step phase
risque risk | resultat result outcome | fonctionnalite feature functionality | utilisateur user
client customer | ville city urban municipality municipalite | donnee data | securite security
deploiement deployment | technologie technology | avantage benefit advantage | limite limitation
recommandation recommendation | competence skill | langue language | formation education training
diplome degree | stage internship | entreprise company | responsable owner lead manager
methode method methodology approach | statut status | trafic traffic | energie energy | dechet waste
partenaire partner | personne person people | conclusion conclusion | architecture architecture
"""


def _normalize(word: str) -> str:
    text = unicodedata.normalize("NFKD", word.casefold())
    word = "".join(ch for ch in text if not unicodedata.combining(ch))
    return word[:-1] if len(word) >= 5 and word.endswith("s") else word


_BRIDGE: dict[str, set[str]] = {}
for _group in BRIDGES.replace("\n", "|").split("|"):
    _words = {_normalize(word) for word in _group.split()}
    for _word in _words:
        _BRIDGE.setdefault(_word, set()).update(_words)


def terms(value: str) -> set[str]:
    text = unicodedata.normalize("NFKD", value.casefold())
    words = re.findall(r"[^\W_]+", "".join(ch for ch in text if not unicodedata.combining(ch)))
    return {word[:-1] if len(word) >= 5 and word.endswith("s") else word
            for word in words if len(word) >= 3 and word not in STOP_WORDS}


def bridged(keywords: set[str]) -> set[str]:
    """Équivalents dans l'autre langue (ou synonymes proches) des mots de la question."""
    return {term for word in keywords for term in _BRIDGE.get(word, ())} - keywords


@dataclass(frozen=True)
class Source:
    document_id: str
    title: str
    revision: int
    blocks: list[dict]


@dataclass
class Match:
    source: Source
    block_id: str
    text: str
    section: str
    word_count: int
    keywords: set[str]

    def citation(self, quote: str, current_id: str) -> dict:
        data = {"block_id": self.block_id, "quote": quote}
        if self.source.document_id != current_id:
            data.update(document_id=self.source.document_id, document_title=self.source.title,
                        document_revision=self.source.revision)
        return data


def _passages(source: Source):
    section = ""
    for block in source.blocks:
        text = block_text(block)
        if block["type"] == "heading":
            section = text
        words = list(re.finditer(r"\S+", text))
        for offset in range(0, len(words), CHUNK_WORDS - OVERLAP_WORDS):
            end = min(offset + CHUNK_WORDS, len(words))
            passage = text[words[offset].start():words[end - 1].end()]
            yield Match(source, block["id"], passage, section, end - offset, terms(passage))
            if end == len(words):
                break


def search(sources: list[Source], query: str, *, require_sources: bool = False) -> list[Match]:
    keywords = terms(query)
    if not keywords:
        return []
    extra = bridged(keywords)
    vocabulary = keywords | extra
    passages = [passage for source in sources for passage in _passages(source)]
    frequencies = Counter(word for paragraph in passages for word in paragraph.keywords & vocabulary)
    weights = {word: 1 + math.log((len(passages) + 1) / (count + 1)) for word, count in frequencies.items()}
    ranked = []
    for index, passage in enumerate(passages):
        overlap = vocabulary & passage.keywords
        context = vocabulary & (terms(passage.section) | terms(passage.source.title))
        if not overlap:
            continue
        # Un mot de la question compte plus que son équivalent apporté par le pont lexical.
        score = sum(weights[word] * (0.8 if word in extra else 1) for word in overlap) + 0.35 * len(context)
        ranked.append((score, index, passage))
    ranked.sort(key=lambda item: (-item[0], item[1]))
    selected = []
    words = 0
    seen = set()
    covered = set()

    def include(passage):
        nonlocal words
        key = (passage.source.document_id if require_sources else "", " ".join(passage.text.casefold().split()))
        if key in seen or words + passage.word_count > MAX_CONTEXT_WORDS or len(selected) >= MAX_PASSAGES:
            return
        seen.add(key)
        covered.add(passage.source.document_id)
        words += passage.word_count
        selected.append(passage)

    if require_sources:
        for _, _, passage in ranked:
            if passage.source.document_id not in covered:
                include(passage)
    for _, _, passage in ranked:
        include(passage)
    return selected


def lead(source: Source) -> list[Match]:
    """Début du document (titre, résumé, introduction), dans le même budget que la recherche."""
    selected, words = [], 0
    for passage in _passages(source):
        if selected and passage.text == passage.section:
            continue  # les intertitres n'occupent pas les places réservées au texte ; le titre est gardé
        if words + passage.word_count > MAX_CONTEXT_WORDS or len(selected) >= MAX_PASSAGES:
            break
        selected.append(passage)
        words += passage.word_count
    return selected


def as_document(doc: RenderedDocument, matches: list[Match]) -> tuple[RenderedDocument, dict[str, Match]]:
    # Les identifiants locaux de deux documents peuvent être identiques.
    index = {f"b_pass{number:03}": item for number, item in enumerate(matches, 1)}
    blocks = [{"id": key, "type": "paragraph", "text": reference.text} for key, reference in index.items()]
    return RenderedDocument(doc.id, blocks, doc.language, doc.template_id), index
