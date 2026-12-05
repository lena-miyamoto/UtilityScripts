# wordanalyzer

Vocabulary tooling for Spanish, English, and German study lists.

## Cervantes vocabulary exporter

`cervantes-vocab.py` scrapes the Instituto Cervantes Plan Curricular
"Nociones específicas" inventories for A1–A2 and B1–B2 and exports one
merged CSV. It needs `beautifulsoup4`, declared in the repository
`pyproject.toml`.

```bash
uv run wordanalyzer/cervantes-vocab.py --out cervantes-vocab.csv
uv run wordanalyzer/cervantes-vocab.py --offline --out -
```

The scraper caches the source pages under `~/.cache/cervantes-vocab`,
expands `~` slots, slash alternatives and parenthetical variants, keeps
multiword compounds such as `sin embargo` intact, merges duplicate terms,
and joins their notion labels. It attaches `el/la/los/las` using suffix
rules plus `cervantes-lexicon.tsv`, then removes function words and a
curated Spain-only blocklist. A final stage replaces curated semi-duplicate
phrases (`la ropa de cama`, `reservar un billete de autobús`) with their
component headwords and folds the compound's levels and notions into each
component. Pass `--keep-compounds` to keep those phrases intact.

`--split-noun-compounds` also splits the remaining noun phrases of the form
`la tienda de campaña` at every `de`/`del` boundary, folding levels and
notions into each component. Phrases containing `en`, `con`, `para`, `por`,
or `sin` are kept whole, as are proper names, source artifacts, and fixed
expressions listed in `NOUN_COMPOUND_SKIP`.

CSV columns: `term,levels,notions`. Notions are ordered A1 → A2 → B1 → B2,
then by notion number as a proxy for meaning frequency.

`cervantes-lexicon.tsv` is the editable configuration: stopwords,
Spain-only terms, proper nouns, adjectives, and gender exceptions. The
semi-duplicate families are curated in `COMPOUND_FAMILIES` at the top of
the script. Pass `--no-articles`, `--no-spain-filter`, `--keep-stopwords`,
or `--keep-compounds` to disable individual steps, or
`--split-noun-compounds` to enable the generic noun-phrase split.

The source has no frequency, gender, or regional labels, so gender and
regional filtering are heuristic. Extend the lexicon as needed.

The directory also contains the older modular analyzer (`wordanalyzer.py`,
`arguments.py`, `translators.py`, `utils.py`) and the `wordlist_*.py`
collections.
