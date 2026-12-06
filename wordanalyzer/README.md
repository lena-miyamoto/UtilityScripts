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

After that, the remaining multiword terms are split into their component
headwords. Verb phrases are split at the verb/object boundary, dropping any
preposition before the object (`abrir el buzón` -> `abrir`, `el buzón`);
noun phrases are split at `de`/`del` boundaries and
after their head noun (`el abogado criminalista` -> `el abogado`,
`el/la criminalista`; `la agencia de viajes` -> `la agencia`, `los viajes`).
This also covers phrases with a secondary preposition (`el alimento rico en
calcio` -> `el alimento`, `rico`, `el calcio`; `la habitación con baño` ->
`la habitación`, `el baño`). Fixed expressions (`FIXED_PHRASE_SKIP`), proper
names, and `NOUN_COMPOUND_SKIP` entries stay whole. Malformed source artifacts
listed in `DROP_TERMS` are removed. `--keep-compounds` also disables this
stage.

`--split-noun-compounds` also runs a `de`-phrase splitter that breaks
proper-name phrases the default collocation split leaves whole
(`la comida de Navidad` -> `la comida`, `Navidad`; `el ministro de Asuntos
Exteriores` -> `el ministro`, `los asuntos exteriores`). Phrases listed in
`NOUN_COMPOUND_SKIP` stay whole.

An `EXCLUDED_TERMS` blocklist removes proper names, Spain-specific
institutions and acronyms, technology acronyms, and the remaining malformed
rows before the final plural fold. Matching is case-sensitive after dropping
the leading article, so
`el Gordo` is excluded while the adjective `gordo` stays.

The thematic source omits many high-frequency verbs (`querer`, verb `poder`,
`venir`, `parecer`, ...). `SUPPLEMENTARY_TERMS` adds them with a curated
level and the `0. Verbos básicos` notion; extend that table when another
basic word is missing.

The source also omits multiword discourse markers and adverbials such as
`por supuesto`, `sin embargo`, and `a veces`. `FIXED_EXPRESSIONS` adds them
with a curated level and the `0. Expresiones fijas` notion. They are
listed in `FIXED_PHRASE_SKIP`, so the collocation splitter keeps them whole
instead of reducing them to fragments.

A leading `no` before a verb phrase is dropped (`no tener carácter` ->
`tener carácter`) so the positive phrase is split and deduplicated like
any other collocation. Plural nouns listed under both genders are merged
(`los pendientes` + `las pendientes` -> `los/las pendientes`). Fixed
audience qualifiers such as `la programación apta para todos los públicos`
are folded into their headword (`la programación`).

A plural term is folded into its singular when both forms are present
(`abiertos` -> `abierto`, `los amigos` -> `el amigo`), combining their levels
and notion labels. Matching ignores accent placement and the `-z`/`-c`
alternation, so `los autobuses` finds `el autobús` and `las luces` finds
`la luz`. Plural-only entries such as `los pantalones` and `las tijeras`
stay as they are.

Gendered adjective variants are merged: when both forms exist as bare
terms, the feminine one is folded into the masculine (`adoptiva` -> `adoptivo`,
`blancas` -> `blancos`), combining their levels and notion labels. Feminine-only
adjectives stay as they are. The stage is skipped with `--no-articles`, where
nouns and adjectives cannot be told apart safely.

Masculine and feminine person nouns are merged too: `el veterinario` +
`la veterinaria` -> `el/la veterinario, -a`, and `el actor` + `la actriz` ->
`el/la actor, -triz`, again combining levels and notions. Only pairs whose bare
forms are marked `person` in the lexicon are merged, because stem-alike
inanimates (`la oliva` / `el olivo`, `la cereza` / `el cerezo`) must stay apart.
This stage is also skipped with `--no-articles`.

CSV columns: `term,levels,notions`. A term that appears at several levels
shows only its lowest level. Notions are ordered A1 → A2 → B1 → B2, then by
notion number as a proxy for meaning frequency.

`cervantes-lexicon.tsv` is the editable configuration: stopwords,
Spain-only terms, proper nouns, adjectives, person nouns for the gendered
merge, and gender exceptions. The
semi-duplicate families are curated in `COMPOUND_FAMILIES` at the top of
the script. Pass `--no-articles`, `--no-spain-filter`, `--keep-stopwords`,
or `--keep-compounds` to disable individual steps, or
`--split-noun-compounds` to enable the generic noun-phrase split.

The source has no frequency, gender, or regional labels, so gender and
regional filtering are heuristic. Extend the lexicon as needed.

The directory also contains the older modular analyzer (`wordanalyzer.py`,
`arguments.py`, `translators.py`, `utils.py`) and the `wordlist_*.py`
collections.
