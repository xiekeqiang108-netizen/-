"""Standalone, standard-library Listing draft validator; no network or publishing."""
import argparse
import hashlib
import json
import re
import unicodedata
from pathlib import Path

FIELDS = {'title', 'bullets', 'description', 'search_terms'}


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def normalize(value):
    return unicodedata.normalize('NFKC', value).casefold()


def contains(text, term):
    return bool(re.search(r'(?<!\w)' + re.escape(normalize(term)) + r'(?!\w)', normalize(text)))


def validate(product, listing):
    # Facts are human-confirmed literal phrases, not inferred from competitors.
    if not isinstance(product, dict) or set(product) != {'approved_phrases', 'core_keywords', 'blocked_terms'}:
        raise ValueError('Invalid product schema')
    for key in product:
        if not isinstance(product[key], list) or len(product[key]) > 100 or any(not isinstance(v, str) or not v.strip() or len(v)>300 for v in product[key]):
            raise ValueError('Invalid product phrase list')
    if not product['approved_phrases']:
        raise ValueError('Confirmed product phrases required')
    if not isinstance(listing, dict) or set(listing) != FIELDS:
        raise ValueError('Invalid listing schema')
    if not isinstance(listing['bullets'], list) or len(listing['bullets']) != 5:
        raise ValueError('Exactly five bullets required')
    fields = [('title', listing['title'], 68), *[(f'bullet_{i+1}', v, 90) for i,v in enumerate(listing['bullets'])], ('description', listing['description'], 4000), ('search_terms', listing['search_terms'], 1000)]
    errors = []
    approved = {normalize(p.strip()) for p in product['approved_phrases']}
    for name, value, limit in fields:
        if not isinstance(value, str) or not value.strip() or len(value)>limit or any(unicodedata.category(c).startswith('C') for c in value):
            errors.append(name + ': invalid text or length')
            continue
        for term in product['blocked_terms']:
            if contains(value, term):
                errors.append(name + ': blocked term')
                break
        # Conservative initial validator: all customer-visible sentences must be approved verbatim.
        if name != 'search_terms':
            for phrase in re.split(r'(?<=[.!?])\s+|\s*;\s*', value.strip()):
                if normalize(phrase) not in approved:
                    errors.append(name + ': unconfirmed phrase')
        elif any(normalize(term.strip()) not in approved for term in value.split(';')):
            errors.append(name + ': unconfirmed search phrase')
    text = ' '.join(v for _,v,_ in fields if isinstance(v,str))
    for keyword in product['core_keywords']:
        if not contains(text, keyword):
            errors.append('missing core keyword: ' + keyword)
    return {'valid': not errors, 'errors': errors, 'fingerprint': fingerprint([product, listing]), 'requires_human_review': True, 'publish_allowed': False}


def generate_draft(product, title, bullets, description, search_terms):
    listing = dict(title=title, bullets=bullets, description=description, search_terms=search_terms)
    return {'listing': listing, 'validation': validate(product, listing)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    args = parser.parse_args()
    try:
        if args.input.stat().st_size > 128*1024:
            raise ValueError('Input too large')
        data = json.loads(args.input.read_text(encoding='utf-8'))
        result = generate_draft(data['product'], **data['listing'])
    except (ValueError, TypeError, KeyError, OSError) as exc:
        print(json.dumps({'valid': False, 'error': type(exc).__name__, 'publish_allowed': False}))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result['validation']['valid'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
