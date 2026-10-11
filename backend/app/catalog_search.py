"""Deterministic, host-neutral retrieval over the currently registered tools.

No model is used. Localized aliases are declared by trusted modules; a hit is
only a candidate, never an execution or scientific eligibility decision.
"""
import hashlib
import json
import re
import unicodedata

from pydantic import Field, field_validator
from .schemas import StrictModel


class ToolSearchInput(StrictModel):
    query: str = Field(default='', max_length=500, strict=True)
    limit: int = Field(default=30, ge=1, le=100, strict=True)

    @field_validator('query')
    @classmethod
    def safe_query(cls, value):
        if any(unicodedata.category(char) == 'Cc' and char not in (chr(10), chr(13), chr(9)) for char in value):
            raise ValueError('query contains control characters')
        return value


STOP_WORDS = frozenset('a an and are as at be by can create explicit for from in into is it of on or requires selected source data dataset input output result results the to tool tools use with wgs84'.split())
ASCII_WORD = re.compile(r'[a-z][a-z0-9_]*')


def normalized(value):
    return ' '.join(unicodedata.normalize('NFKC', value).casefold().split())


def terms_for(spec):
    terms = {}
    def add(value, weight):
        value = normalized(value)
        if len(value) >= 2 and value not in STOP_WORDS:
            terms[value] = max(weight, terms.get(value, 0))
    add(spec.id, 20)
    add(spec.name, 10)
    for value in ASCII_WORD.findall(normalized(spec.id)):
        add(value, 5)
    for value in ASCII_WORD.findall(normalized(spec.name)):
        add(value, 4)
    for value in ASCII_WORD.findall(normalized(spec.description)):
        if len(value) >= 3: add(value, 1)
    for locale in spec.localizations.values():
        add(locale.name, 10)
        for alias in locale.aliases: add(alias, 7)
    return terms


def occurs(term, query):
    # ASCII token boundaries avoid e.g. SQL matching inside unrelated words.
    # CJK aliases match contiguous spans inside an ordinary Chinese sentence.
    left = r'(?<![a-z0-9_])' if term[0].isascii() and term[0].isalnum() else ''
    right = r'(?![a-z0-9_])' if term[-1].isascii() and term[-1].isalnum() else ''
    return re.search(left + re.escape(term) + right, query) is not None


def search_tools(specs, request):
    query = normalized(request.query)
    digest = hashlib.sha256(json.dumps([spec.model_dump(mode='json') for spec in specs],
        ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    hits = []
    for index, spec in enumerate(specs):
        terms = terms_for(spec)
        matched = [term for term in terms if query and occurs(term, query)]
        if query and not matched:
            continue
        score = sum(terms[term] for term in matched)
        if query in {normalized(spec.id), normalized(spec.name), *(normalized(v.name) for v in spec.localizations.values())}:
            score += 100
        hits.append((score, index, spec, matched))
    hits.sort(key=lambda value: (-value[0], value[1]))
    return {'tools': [{**spec.model_dump(mode='json', exclude={'input_schema'}),
            'retrieval': {'score': score, 'matched_terms': matched[:32]}}
            for score, index, spec, matched in hits[:request.limit]],
        'matching_count': len(hits), 'truncated': len(hits) > request.limit,
        'query': request.query, 'search_strategy': 'lexical-v1', 'catalog_version': 'sha256:' + digest}
