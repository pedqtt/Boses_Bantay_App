"""Session 2 driver: enrich + verify every dry-run document and build the temporary local index. No database writes."""
import argparse
import json
from pathlib import Path

import config
from ollama import Client
from . import enrich as enrich_mod, verify, index_local
from .dry_run import fetch_sources
from .parse import Unit
from .pipeline import build_document


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--host', default=config.OLLAMA_HOST)
    ap.add_argument('--out', default=str(config.ROOT / '.private' / 'kb-temp'))
    ap.add_argument('--no-enrich', action='store_true', help='pieces only (to measure what enrichment adds)')
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    models = Client(host=args.host, timeout=300)
    docs, report = [], []
    for source, pages in sorted(fetch_sources().items()):
        if source.startswith('GROUP5'):
            continue  # not barangay content; staff would deactivate it
        built = build_document(source, [Unit(p, t, scanned=len(t.split()) < 5) for p, t in pages])
        enrichments = {}
        for s in built.sections:
            if args.no_enrich or s['is_boilerplate']:
                continue
            e = enrich_mod.enrich_section(s, models, built.title)
            e['card'], e['card_errors'] = verify.clean_card(e.get('card'), s['content'])
            enrichments[s['ord']] = e
            print(f"{source[:28]:<28} {s['heading'][:40]:<40} q={len(e['questions'])} card={'yes' if e.get('card') else 'no'} errs={len(e['card_errors'])}", flush=True)
        (out / (Path(source).stem + '.enrich.json')).write_text(json.dumps(enrichments, ensure_ascii=False, indent=1), encoding='utf-8')
        docs.append((built, enrichments))
    index_local.build(docs, models, out / 'index.json')
    print('built', out / 'index.json')


if __name__ == '__main__':
    main()
