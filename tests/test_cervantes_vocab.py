"""Tests for wordanalyzer/cervantes-vocab.py.

The scraper module is loaded through importlib because its file name is
kebab-case and cannot be imported by name.
"""

from __future__ import annotations

import importlib.util
import io
import sys
from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).resolve().parents[1] / "wordanalyzer" / "cervantes-vocab.py"
SPEC = importlib.util.spec_from_file_location("cervantes_vocab", MODULE_PATH)
cervantes_vocab = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = cervantes_vocab
SPEC.loader.exec_module(cervantes_vocab)

HTML = """
<html><body>
<table>
  <caption>1.1. Partes del cuerpo <br/> [ v. Nociones específicas 13.]</caption>
  <thead><tr><th>A1</th><th>A2</th></tr></thead>
  <tbody><tr>
    <td headers="p11a1"><ul><li>pelo, ojo</li></ul></td>
    <td headers="p11a2"><ul>
      <li>cabeza, mano</li>
      <li>Ropa<ul><li>camisa</li></ul></li>
    </ul></td>
  </tr></tbody>
</table>
<table>
  <caption>2.4. [-]</caption>
  <thead><tr><th></th></tr></thead>
  <tbody><tr><td><ul><li>ignorado</li></ul></td></tr></tbody>
</table>
<table>
  <caption>Sin niveles</caption>
  <thead><tr><th>?</th></tr></thead>
  <tbody><tr><td><ul><li>ignorado</li></ul></td></tr></tbody>
</table>
</body></html>
"""


@pytest.fixture(scope="module")
def lexicon():
    return cervantes_vocab.load_lexicon(cervantes_vocab.DEFAULT_LEXICON)


def test_lexicon_kinds(lexicon):
    assert "el" in lexicon.stopwords
    assert "ordenador" in lexicon.spain
    assert "alto" in lexicon.adjectives
    assert lexicon.gender["capital"] == "mf"
    assert lexicon.gender["agua"] == "f-el"


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("solo\n", "expected WORD<TAB>KIND"),
        ("palabra\tdesconocido\n", "unknown kind"),
        ("palabra\tgender:x\n", "unknown gender"),
        ("palabra\tgender:m\npalabra\tgender:f\n", "conflicting gender"),
    ],
)
def test_load_lexicon_rejects_invalid_lines(tmp_path, content, message):
    path = tmp_path / "lexicon.tsv"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        cervantes_vocab.load_lexicon(path)


def test_parse_inventory_skips_subheadings_and_empty_tables():
    items = cervantes_vocab.parse_inventory(HTML)
    assert [(item.text, item.level, item.notion, item.notion_order) for item in items] == [
        ("pelo, ojo", "A1", "1.1. Partes del cuerpo", (1, 1)),
        ("cabeza, mano", "A2", "1.1. Partes del cuerpo", (1, 1)),
        ("camisa", "A2", "1.1. Partes del cuerpo", (1, 1)),
    ]


def test_parse_notion_order():
    assert cervantes_vocab.parse_notion_order("1.2. Características físicas") == (1, 2)
    assert cervantes_vocab.parse_notion_order("20.7. Problemas") == (20, 7)
    assert cervantes_vocab.parse_notion_order("sin número") == (999,)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("sin embargo, sino que", ["sin embargo", "sino que"]),
        ("ser ~ alto/bajo", ["ser alto", "ser bajo"]),
        (
            "caer(se) ~ bien/mal",
            ["caerse bien", "caerse mal", "caer bien", "caer mal"],
        ),
        ("(in)tranquilo", ["intranquilo", "tranquilo"]),
        ("estar roto/estropeado", ["estar roto", "estar estropeado"]),
        ("padre/hijo adoptivo", ["padre adoptivo", "hijo adoptivo"]),
        (
            "tener ~ un [número cardinal]/muchos/pocos ~ años",
            ["tener muchos años", "tener pocos años"],
        ),
        ("Documento Nacional de Identidad (", ["Documento Nacional de Identidad"]),
        (
            "Instituto Nacional de Empleo (INEM)",
            ["Instituto Nacional de Empleo", "INEM"],
        ),
        ("Unión Europea (UE)", ["Unión Europea", "UE"]),
    ],
)
def test_expand_entry(raw, expected):
    assert cervantes_vocab.expand_entry(raw) == expected


@pytest.mark.parametrize(
    ("term", "notion", "expected"),
    [
        ("cabeza", "1.1. Partes del cuerpo", ["la cabeza"]),
        ("problema", "2.1. Carácter y personalidad", ["el problema"]),
        ("mano", "1.1. Partes del cuerpo", ["la mano"]),
        ("agua", "5.2. Bebida", ["el agua"]),
        ("gafas", "12.2. Ropa, calzado y complementos", ["las gafas"]),
        ("manos", "1.1. Partes del cuerpo", ["las manos"]),
        ("modales", "2.5. Modales y comportamiento", ["los modales"]),
        ("abrebotellas", "5.2. Bebida", ["el abrebotellas"]),
        ("estudiante", "6.2. Profesorado y alumnado", ["el/la estudiante"]),
        ("trabajar", "7.3. Actividad laboral", ["trabajar"]),
        ("sin embargo", "16.1. Cuestiones generales", ["sin embargo"]),
        ("revista literario", "18.4. Literatura", ["la revista literaria"]),
    ],
)
def test_add_articles(term, notion, expected, lexicon):
    assert cervantes_vocab.add_articles(term, notion, lexicon) == expected


@pytest.mark.parametrize(
    ("term", "notion", "expected"),
    [
        ("capital", "15.1. Finanzas y bolsa", ["el capital"]),
        ("capital", "20.2. Geografía", ["la capital"]),
        ("radio", "10.4. Objetos domésticos", ["la radio"]),
        ("cometa", "20.1. Universo y espacio", ["el cometa"]),
        ("cura", "19.1. Religión", ["el cura"]),
        ("corte de pelo", "13.7. Estética", ["el corte de pelo"]),
        ("frente", "1.1. Partes del cuerpo", ["la frente"]),
        ("parte meteorológico", "9.5. Televisión y radio", ["el parte meteorológico"]),
        ("policía de tráfico", "14.3. Sistema de transporte", ["la policía de tráfico"]),
        ("guía turístico", "14.1. Viajes", ["el guía turístico"]),
    ],
)
def test_heteronym_articles(term, notion, expected, lexicon):
    assert cervantes_vocab.add_articles(term, notion, lexicon) == expected


def test_spain_filter_handles_plurals(lexicon):
    assert cervantes_vocab.is_spain_only("el coche", lexicon)
    assert cervantes_vocab.is_spain_only("los coches", lexicon)
    assert cervantes_vocab.is_spain_only("los ordenadores", lexicon)
    assert not cervantes_vocab.is_spain_only("el carro", lexicon)


def test_merge_deduplicates_filters_and_orders(lexicon):
    items = [
        cervantes_vocab.RawItem("cabeza", "A1", "1.1. Partes del cuerpo", (1, 1)),
        cervantes_vocab.RawItem("cabeza", "B1", "1.2. Características físicas", (1, 2)),
        cervantes_vocab.RawItem("no", "A1", "1.1. Partes del cuerpo", (1, 1)),
        cervantes_vocab.RawItem("ordenador", "A1", "3.3. Objetos personales", (3, 3)),
        cervantes_vocab.RawItem("sin embargo", "B1", "16.1. Cuestiones generales", (16, 1)),
    ]
    records = cervantes_vocab.merge_items(
        items,
        lexicon,
        articles=True,
        spain_filter=True,
        keep_stopwords=False,
    )
    by_term = {record.term: record for record in records}
    assert set(by_term) == {"la cabeza", "sin embargo"}

    cabeza = by_term["la cabeza"]
    assert cabeza.levels == {"A1", "B1"}
    assert cervantes_vocab.ordered_notions(cabeza) == [
        "1.1. Partes del cuerpo",
        "1.2. Características físicas",
    ]


def test_merge_keeps_single_letter_stopwords_when_requested(lexicon):
    items = [
        cervantes_vocab.RawItem("y", "A1", "1.1. Partes del cuerpo", (1, 1)),
    ]
    records = cervantes_vocab.merge_items(
        items,
        lexicon,
        articles=True,
        spain_filter=True,
        keep_stopwords=True,
    )
    assert {record.term for record in records} == {"y"}


def test_split_compounds_replaces_family_and_merges(lexicon):
    items = [
        cervantes_vocab.RawItem(
            "ropa de cama", "B2", "12.2. Ropa, calzado y complementos", (12, 2)
        ),
        cervantes_vocab.RawItem("cama", "A1", "10.4. Objetos domésticos", (10, 4)),
        cervantes_vocab.RawItem("sin embargo", "B1", "16.1. Cuestiones generales", (16, 1)),
    ]
    records = cervantes_vocab.merge_items(
        items,
        lexicon,
        articles=True,
        spain_filter=True,
        keep_stopwords=False,
    )
    result = cervantes_vocab.split_compounds(records, articles=True)
    by_term = {record.term: record for record in result}

    assert set(by_term) == {"la ropa", "la cama", "sin embargo"}
    assert by_term["la ropa"].levels == {"B2"}
    assert cervantes_vocab.ordered_notions(by_term["la ropa"]) == [
        "12.2. Ropa, calzado y complementos"
    ]
    assert by_term["la cama"].levels == {"A1", "B2"}
    assert cervantes_vocab.ordered_notions(by_term["la cama"]) == [
        "10.4. Objetos domésticos",
        "12.2. Ropa, calzado y complementos",
    ]


def test_split_compounds_adds_missing_components(lexicon):
    items = [
        cervantes_vocab.RawItem("reservar un billete de autobús", "A2", "14.1. Viajes", (14, 1))
    ]
    records = cervantes_vocab.merge_items(
        items,
        lexicon,
        articles=True,
        spain_filter=True,
        keep_stopwords=False,
    )
    result = cervantes_vocab.split_compounds(records, articles=True)

    assert {record.term for record in result} == {"reservar", "el billete", "el autobús"}
    assert all(record.levels == {"A2"} for record in result)
    assert all(cervantes_vocab.ordered_notions(record) == ["14.1. Viajes"] for record in result)


def test_split_compounds_without_articles(lexicon):
    items = [
        cervantes_vocab.RawItem("ropa de cama", "B2", "12.2. Ropa, calzado y complementos", (12, 2))
    ]
    records = cervantes_vocab.merge_items(
        items,
        lexicon,
        articles=False,
        spain_filter=True,
        keep_stopwords=False,
    )
    result = cervantes_vocab.split_compounds(records, articles=False)

    assert {record.term for record in result} == {"ropa", "cama"}


def test_split_noun_compounds_splits_and_folds(lexicon):
    items = [
        cervantes_vocab.RawItem("tienda de campaña", "B1", "14.2. Alojamiento", (14, 2)),
        cervantes_vocab.RawItem("tienda", "A2", "15.3. Comercio", (15, 3)),
    ]
    records = cervantes_vocab.merge_items(
        items,
        lexicon,
        articles=True,
        spain_filter=True,
        keep_stopwords=False,
    )
    result = cervantes_vocab.split_noun_compounds(records, lexicon, articles=True)
    by_term = {record.term: record for record in result}

    assert set(by_term) == {"la tienda", "la campaña"}
    assert by_term["la tienda"].levels == {"A2", "B1"}
    assert cervantes_vocab.ordered_notions(by_term["la tienda"]) == [
        "15.3. Comercio",
        "14.2. Alojamiento",
    ]
    assert by_term["la campaña"].levels == {"B1"}
    assert cervantes_vocab.ordered_notions(by_term["la campaña"]) == ["14.2. Alojamiento"]


def test_split_noun_compounds_keeps_proper_and_fixed_phrases(lexicon):
    items = [
        cervantes_vocab.RawItem("trópico de Cáncer", "B1", "20.2. Geografía", (20, 2)),
        cervantes_vocab.RawItem("especie en peligro de extinción", "B2", "20.5. Fauna", (20, 5)),
        cervantes_vocab.RawItem("tienda de campaña", "B1", "14.2. Alojamiento", (14, 2)),
    ]
    records = cervantes_vocab.merge_items(
        items,
        lexicon,
        articles=True,
        spain_filter=True,
        keep_stopwords=False,
    )
    result = cervantes_vocab.split_noun_compounds(records, lexicon, articles=True)
    terms = {record.term for record in result}

    assert "el trópico de Cáncer" in terms
    assert "la especie en peligro de extinción" in terms
    assert {"la tienda", "la campaña"} <= terms


def test_split_noun_compounds_handles_del_and_indefinite_articles(lexicon):
    items = [
        cervantes_vocab.RawItem("agua del grifo", "B2", "5.2. Bebida", (5, 2)),
        cervantes_vocab.RawItem(
            "un análisis de orina", "B1", "13.4. Centros de asistencia sanitaria", (13, 4)
        ),
    ]
    records = cervantes_vocab.merge_items(
        items,
        lexicon,
        articles=True,
        spain_filter=True,
        keep_stopwords=False,
    )
    result = cervantes_vocab.split_noun_compounds(records, lexicon, articles=True)

    assert {record.term for record in result} == {
        "el agua",
        "el grifo",
        "el análisis",
        "la orina",
    }


def test_split_noun_compounds_collapses_repeated_de(lexicon):
    items = [
        cervantes_vocab.RawItem("tienda de de deportes", "A2", "15.3. Comercio", (15, 3)),
    ]
    records = cervantes_vocab.merge_items(
        items,
        lexicon,
        articles=True,
        spain_filter=True,
        keep_stopwords=False,
    )
    result = cervantes_vocab.split_noun_compounds(records, lexicon, articles=True)

    assert {record.term for record in result} == {"la tienda", "los deportes"}


def test_split_noun_compounds_reuses_existing_terms(lexicon):
    items = [
        cervantes_vocab.RawItem(
            "vivienda", "B2", "10.1. Acciones relacionadas con la vivienda", (10, 1)
        ),
        cervantes_vocab.RawItem(
            "vivienda de alquiler", "B2", "10.2. Características de la vivienda", (10, 2)
        ),
    ]
    records = cervantes_vocab.merge_items(
        items,
        lexicon,
        articles=True,
        spain_filter=True,
        keep_stopwords=False,
    )
    result = cervantes_vocab.split_noun_compounds(records, lexicon, articles=True)
    by_term = {record.term: record for record in result}

    assert set(by_term) == {"la vivienda", "el alquiler"}
    assert by_term["la vivienda"].levels == {"B2"}
    assert cervantes_vocab.ordered_notions(by_term["la vivienda"]) == [
        "10.1. Acciones relacionadas con la vivienda",
        "10.2. Características de la vivienda",
    ]


def test_split_noun_compounds_without_articles(lexicon):
    items = [
        cervantes_vocab.RawItem("tienda de campaña", "B1", "14.2. Alojamiento", (14, 2)),
    ]
    records = cervantes_vocab.merge_items(
        items,
        lexicon,
        articles=False,
        spain_filter=True,
        keep_stopwords=False,
    )
    result = cervantes_vocab.split_noun_compounds(records, lexicon, articles=False)

    assert {record.term for record in result} == {"tienda", "campaña"}


def test_split_noun_compounds_keeps_curated_families(lexicon):
    """--keep-compounds and --split-noun-compounds together keep families whole."""
    items = [
        cervantes_vocab.RawItem(
            "ropa de cama", "B2", "12.2. Ropa, calzado y complementos", (12, 2)
        ),
        cervantes_vocab.RawItem("tienda de campaña", "B1", "14.2. Alojamiento", (14, 2)),
    ]
    records = cervantes_vocab.merge_items(
        items,
        lexicon,
        articles=True,
        spain_filter=True,
        keep_stopwords=False,
    )
    # --keep-compounds skips split_compounds; --split-noun-compounds still runs.
    result = cervantes_vocab.split_noun_compounds(records, lexicon, articles=True)
    terms = {record.term for record in result}

    assert "la ropa de cama" in terms
    assert {"la tienda", "la campaña"} <= terms
    assert "la ropa" not in terms
    assert "la cama" not in terms


def _collocation_terms(items, lexicon, *, articles=True):
    records = cervantes_vocab.merge_items(
        items,
        lexicon,
        articles=articles,
        spain_filter=True,
        keep_stopwords=False,
    )
    return cervantes_vocab.split_collocations(records, lexicon, articles=articles)


def test_split_collocations_splits_verb_and_object(lexicon):
    result = _collocation_terms(
        [
            cervantes_vocab.RawItem("abrir el buzón", "B1", "9.2. Correspondencia escrita", (9, 2)),
            cervantes_vocab.RawItem(
                "abrir una cuenta", "B1", "11.3. Servicios financieros", (11, 3)
            ),
        ],
        lexicon,
    )
    by_term = {record.term: record for record in result}

    assert set(by_term) == {"abrir", "el buzón", "la cuenta"}
    assert by_term["abrir"].levels == {"B1"}
    assert set(cervantes_vocab.ordered_notions(by_term["abrir"])) == {
        "9.2. Correspondencia escrita",
        "11.3. Servicios financieros",
    }


def test_split_collocations_splits_head_and_modifier(lexicon):
    result = _collocation_terms(
        [
            cervantes_vocab.RawItem("abogado criminalista", "B2", "17.3. Ley y justicia", (17, 3)),
            cervantes_vocab.RawItem(
                "actitud agradable", "A2", "2.1. Carácter y personalidad", (2, 1)
            ),
        ],
        lexicon,
    )
    terms = {record.term for record in result}

    assert {"el abogado", "el/la criminalista", "la actitud", "agradable"} <= terms
    assert "el abogado criminalista" not in terms


def test_split_collocations_splits_de_phrase(lexicon):
    result = _collocation_terms(
        [cervantes_vocab.RawItem("agencia de viajes", "B1", "14.1. Viajes", (14, 1))],
        lexicon,
    )

    assert {record.term for record in result} == {"la agencia", "los viajes"}


def test_split_collocations_keeps_fixed_expressions_and_proper_names(lexicon):
    result = _collocation_terms(
        [
            cervantes_vocab.RawItem("sin embargo", "B1", "16.1. Cuestiones generales", (16, 1)),
            cervantes_vocab.RawItem("caer bien", "A2", "4.2. Relaciones sociales", (4, 2)),
            cervantes_vocab.RawItem("Antiguo Testamento", "B1", "19.1. Religión", (19, 1)),
        ],
        lexicon,
    )

    assert {record.term for record in result} == {
        "sin embargo",
        "caer bien",
        "Antiguo Testamento",
    }


def test_split_collocations_splits_secondary_preposition_phrases(lexicon):
    result = _collocation_terms(
        [
            cervantes_vocab.RawItem("habitación con baño", "B1", "14.2. Alojamiento", (14, 2)),
            cervantes_vocab.RawItem(
                "alimento rico en calcio", "B2", "5.1. Dieta y nutrición", (5, 1)
            ),
            cervantes_vocab.RawItem(
                "alimento sin conservantes", "B2", "5.1. Dieta y nutrición", (5, 1)
            ),
        ],
        lexicon,
    )

    assert {record.term for record in result} == {
        "la habitación",
        "el baño",
        "el alimento",
        "rico",
        "el calcio",
        "los conservantes",
    }


def test_split_collocations_handles_prepositional_objects(lexicon):
    result = _collocation_terms(
        [
            cervantes_vocab.RawItem("quedarse sin batería", "B1", "9.3. Teléfono", (9, 3)),
            cervantes_vocab.RawItem(
                "estar cansado", "A2", "2.3. Sensaciones y percepciones físicas", (2, 3)
            ),
        ],
        lexicon,
    )

    assert {record.term for record in result} == {
        "quedarse",
        "la batería",
        "estar",
        "cansado",
    }


def test_split_collocations_without_articles(lexicon):
    result = _collocation_terms(
        [cervantes_vocab.RawItem("abrir el buzón", "B1", "9.2. Correspondencia escrita", (9, 2))],
        lexicon,
        articles=False,
    )

    assert {record.term for record in result} == {"abrir", "buzón"}


def test_split_collocations_reuses_existing_terms(lexicon):
    result = _collocation_terms(
        [
            cervantes_vocab.RawItem("tienda", "A2", "15.3. Comercio", (15, 3)),
            cervantes_vocab.RawItem("tienda de campaña", "B1", "14.2. Alojamiento", (14, 2)),
        ],
        lexicon,
    )
    by_term = {record.term: record for record in result}

    assert set(by_term) == {"la tienda", "la campaña"}
    assert by_term["la tienda"].levels == {"A2", "B1"}
    assert cervantes_vocab.ordered_notions(by_term["la tienda"]) == [
        "15.3. Comercio",
        "14.2. Alojamiento",
    ]


def _term_record(term, level, notion):
    record = cervantes_vocab.TermRecord(term)
    record.add(cervantes_vocab.RawItem(term, level, notion, (1, 1)))
    return record


def test_merge_gendered_adjectives_folds_into_masculine():
    records = [
        _term_record("adoptiva", "B1", "4.1. Relaciones familiares"),
        _term_record("adoptivo", "A2", "4.1. Relaciones familiares"),
        _term_record("alérgica", "B2", "13.1. Salud y enfermedades"),
    ]
    result = cervantes_vocab.merge_gendered_adjectives(records, articles=True)
    by_term = {record.term: record for record in result}

    assert set(by_term) == {"adoptivo", "alérgica"}
    assert by_term["adoptivo"].levels == {"A2", "B1"}
    assert cervantes_vocab.ordered_notions(by_term["adoptivo"]) == ["4.1. Relaciones familiares"]


def test_merge_gendered_adjectives_handles_or_and_es_endings():
    records = [
        _term_record("trabajadora", "A1", "2.1. Carácter y personalidad"),
        _term_record("trabajador", "B1", "7.6. Características de un trabajador"),
        _term_record("japonesa", "A2", "3.1. Datos personales"),
        _term_record("japonés", "B1", "3.1. Datos personales"),
    ]
    result = cervantes_vocab.merge_gendered_adjectives(records, articles=True)

    assert {record.term for record in result} == {"trabajador", "japonés"}


def test_merge_gendered_adjectives_folds_plural_forms():
    records = [
        _term_record("blancas", "B1", "13.6. Higiene"),
        _term_record("blancos", "B2", "5.3. Alimentos"),
    ]
    result = cervantes_vocab.merge_gendered_adjectives(records, articles=True)

    assert {record.term for record in result} == {"blancos"}


def test_merge_gendered_adjectives_keeps_articled_nouns():
    records = [
        _term_record("la médica", "B1", "7.1. Profesiones y cargos"),
        _term_record("el médico", "A1", "7.1. Profesiones y cargos"),
    ]
    result = cervantes_vocab.merge_gendered_adjectives(records, articles=True)

    assert {record.term for record in result} == {"la médica", "el médico"}


def test_merge_gendered_adjectives_is_skipped_without_articles():
    records = [
        _term_record("adoptiva", "B1", "4.1. Relaciones familiares"),
        _term_record("adoptivo", "A2", "4.1. Relaciones familiares"),
    ]
    result = cervantes_vocab.merge_gendered_adjectives(records, articles=False)

    assert {record.term for record in result} == {"adoptiva", "adoptivo"}


def test_merge_gendered_nouns_folds_into_masculine(lexicon):
    records = [
        _term_record("la veterinaria", "B2", "20.5. Fauna"),
        _term_record("el veterinario", "B1", "7.1. Profesiones y cargos"),
    ]
    result = cervantes_vocab.merge_gendered_nouns(records, lexicon, articles=True)
    by_term = {record.term: record for record in result}

    assert set(by_term) == {"el/la veterinario, -a"}
    merged = by_term["el/la veterinario, -a"]
    assert merged.levels == {"B1", "B2"}
    assert cervantes_vocab.ordered_notions(merged) == [
        "7.1. Profesiones y cargos",
        "20.5. Fauna",
    ]


def test_merge_gendered_nouns_handles_triz_ending(lexicon):
    records = [
        _term_record("la actriz", "A1", "18.6. Cine y teatro"),
        _term_record("el actor", "A2", "18.6. Cine y teatro"),
    ]
    result = cervantes_vocab.merge_gendered_nouns(records, lexicon, articles=True)

    assert {record.term for record in result} == {"el/la actor, -triz"}


def test_merge_gendered_nouns_keeps_unmarked_and_inanimate_pairs(lexicon):
    records = [
        _term_record("la oliva", "B1", "5.3. Alimentos"),
        _term_record("el olivo", "A2", "20.6. Flora"),
        _term_record("la cereza", "B1", "5.3. Alimentos"),
        _term_record("el cerezo", "A2", "20.6. Flora"),
        _term_record("la profesora", "A1", "6.2. Profesorado y alumnado"),
        _term_record("el profesor", "A1", "6.2. Profesorado y alumnado"),
    ]
    result = cervantes_vocab.merge_gendered_nouns(records, lexicon, articles=True)

    assert {record.term for record in result} == {
        "la oliva",
        "el olivo",
        "la cereza",
        "el cerezo",
        "la profesora",
        "el profesor",
    }


def test_merge_gendered_nouns_is_skipped_without_articles(lexicon):
    records = [
        _term_record("la veterinaria", "B2", "20.5. Fauna"),
        _term_record("el veterinario", "B1", "7.1. Profesiones y cargos"),
    ]
    result = cervantes_vocab.merge_gendered_nouns(records, lexicon, articles=False)

    assert {record.term for record in result} == {"la veterinaria", "el veterinario"}


def test_exclude_terms_drops_curated_terms_case_sensitively():
    records = [
        _term_record("Saturno", "B2", "20.1. Universo y espacio"),
        _term_record("el rENFE", "B2", "14.3. Sistema de transporte"),
        _term_record("gordo", "A1", "1.2. Características físicas"),
        _term_record("el Gordo", "B1", "8.4. Juegos"),
        _term_record("el océano Ártico", "B1", "20.2. Geografía"),
        _term_record("África", "B1", "20.2. Geografía"),
        _term_record("la cabeza", "A1", "1.1. Partes del cuerpo"),
    ]
    result = cervantes_vocab.exclude_terms(records)

    assert {record.term for record in result} == {"gordo", "la cabeza"}


def test_add_supplementary_terms_merges_core_verbs():
    records = [_term_record("el poder", "B2", "17.2. Política y gobierno")]
    result = cervantes_vocab.add_supplementary_terms(records)
    by_term = {record.term: record for record in result}

    assert {"el poder", "poder"} <= set(by_term)
    assert by_term["poder"].levels == {"A1"}
    assert cervantes_vocab.ordered_notions(by_term["poder"]) == ["0. Verbos básicos"]


def test_supplementary_terms_are_unique_valid_and_not_excluded():
    terms = [term for term, _, _ in cervantes_vocab.SUPPLEMENTARY_TERMS]

    assert len(terms) == len(set(terms))
    assert all(
        level in cervantes_vocab.LEVEL_ORDER for _, level, _ in cervantes_vocab.SUPPLEMENTARY_TERMS
    )
    assert set(terms).isdisjoint(cervantes_vocab.EXCLUDED_TERMS)


def test_fixed_expressions_are_multiword_lowercase_and_skip_listed():
    terms = {term for term, _ in cervantes_vocab.FIXED_EXPRESSIONS}

    assert all(" " in term and term == term.casefold() for term in terms)
    assert terms <= set(cervantes_vocab.FIXED_PHRASE_SKIP)


def test_fixed_expressions_stay_whole_after_collocation_split(lexicon):
    records = cervantes_vocab.add_supplementary_terms([])
    result = cervantes_vocab.split_collocations(records, lexicon, articles=True)
    by_term = {record.term: record for record in result}

    for term, level in cervantes_vocab.FIXED_EXPRESSIONS:
        assert term in by_term
        assert by_term[term].levels == {level}
        assert cervantes_vocab.ordered_notions(by_term[term]) == [
            cervantes_vocab.FIXED_EXPRESSIONS_NOTION
        ]


def test_strip_negated_verbs_drops_no_and_merges_positive():
    records = [
        _term_record("no tener carácter", "B2", "2.1. Carácter y personalidad"),
        _term_record("tener carácter", "B1", "2.1. Carácter y personalidad"),
        _term_record("no practicante", "B2", "19.1. Religión"),
    ]
    result = cervantes_vocab.strip_negated_verbs(records)
    by_term = {record.term: record for record in result}

    assert set(by_term) == {"tener carácter", "no practicante"}
    assert by_term["tener carácter"].levels == {"B1", "B2"}


def test_strip_negated_verbs_leaves_idiom_for_drop_list():
    records = [
        _term_record("no tener dos dedos de frente", "B2", "2.1. Carácter y personalidad"),
    ]
    result = cervantes_vocab.strip_negated_verbs(records)

    assert [record.term for record in result] == ["tener dos dedos de frente"]
    assert "tener dos dedos de frente" in cervantes_vocab.DROP_TERMS


def test_merge_plural_article_variants_combines_genders():
    records = [
        _term_record("los pendientes", "B1", "3.3. Objetos personales"),
        _term_record("las pendientes", "B2", "20.2. Geografía"),
        _term_record("los columpios", "B2", "8.4. Juegos"),
    ]
    result = cervantes_vocab.merge_plural_article_variants(records)
    by_term = {record.term: record for record in result}

    assert set(by_term) == {"los/las pendientes", "los columpios"}
    assert by_term["los/las pendientes"].levels == {"B1", "B2"}
    assert cervantes_vocab.ordered_notions(by_term["los/las pendientes"]) == [
        "3.3. Objetos personales",
        "20.2. Geografía",
    ]


def test_merge_plural_forms_folds_adjectives_into_singular(lexicon):
    records = [
        _term_record("abierto", "A2", "2.1. Carácter y personalidad"),
        _term_record("abiertos", "B2", "12.2. Ropa, calzado y complementos"),
        _term_record("feliz", "B1", "4.1. Relaciones familiares"),
        _term_record("felices", "B2", "2.1. Carácter y personalidad"),
    ]
    result = cervantes_vocab.merge_plural_forms(records, lexicon)
    by_term = {record.term: record for record in result}

    assert set(by_term) == {"abierto", "feliz"}
    assert by_term["abierto"].levels == {"A2", "B2"}
    assert cervantes_vocab.ordered_notions(by_term["abierto"]) == [
        "2.1. Carácter y personalidad",
        "12.2. Ropa, calzado y complementos",
    ]


def test_merge_plural_forms_folds_articled_nouns(lexicon):
    records = [
        _term_record("el amigo", "A1", "4.2. Relaciones sociales"),
        _term_record("los amigos", "A2", "4.1. Relaciones familiares"),
        _term_record("el/la cliente", "A2", "15.3. Comercio"),
        _term_record("los/las clientes", "B1", "15.3. Comercio"),
    ]
    result = cervantes_vocab.merge_plural_forms(records, lexicon)
    by_term = {record.term: record for record in result}

    assert set(by_term) == {"el amigo", "el/la cliente"}
    assert by_term["el amigo"].levels == {"A1", "A2"}
    assert by_term["el/la cliente"].levels == {"A2", "B1"}


def test_merge_plural_forms_matches_accented_and_z_singulars(lexicon):
    records = [
        _term_record("el autobús", "A1", "14.3. Sistema de transporte"),
        _term_record("los autobuses", "A2", "14.3. Sistema de transporte"),
        _term_record("la luz", "A2", "15.5. Industria y energía"),
        _term_record("las luces", "B1", "14.3. Sistema de transporte"),
        _term_record("la exposición", "A1", "8.2. Espectáculos y exposiciones"),
        _term_record("las exposiciones", "B2", "8.2. Espectáculos y exposiciones"),
    ]
    result = cervantes_vocab.merge_plural_forms(records, lexicon)

    assert {record.term for record in result} == {"el autobús", "la luz", "la exposición"}


def test_merge_plural_forms_resolves_accented_pais(lexicon):
    records = [
        _term_record("el país", "A1", "20.2. Geografía"),
        _term_record("los países", "B1", "17.2. Política y gobierno"),
    ]
    result = cervantes_vocab.merge_plural_forms(records, lexicon)

    assert {record.term for record in result} == {"el país"}


def test_merge_plural_forms_keeps_plural_only_terms(lexicon):
    records = [
        _term_record("los pantalones", "A1", "12.2. Ropa, calzado y complementos"),
        _term_record("las tijeras", "B2", "13.6. Higiene"),
    ]
    result = cervantes_vocab.merge_plural_forms(records, lexicon)

    assert {record.term for record in result} == {"los pantalones", "las tijeras"}


def test_merge_plural_forms_works_without_articles(lexicon):
    records = [
        _term_record("amigo", "A1", "4.2. Relaciones sociales"),
        _term_record("amigos", "A2", "4.1. Relaciones familiares"),
    ]
    result = cervantes_vocab.merge_plural_forms(records, lexicon)

    assert {record.term for record in result} == {"amigo"}


def test_merge_plural_forms_folds_f_el_nouns(lexicon):
    records = [
        _term_record("el agua", "A1", "5.2. Bebida"),
        _term_record("las aguas", "B2", "5.2. Bebida"),
    ]
    result = cervantes_vocab.merge_plural_forms(records, lexicon)

    assert {record.term for record in result} == {"el agua"}
    assert result[0].levels == {"A1", "B2"}


def test_merge_plural_forms_folds_suffixed_gendered_nouns(lexicon):
    records = [
        _term_record("el/la veterinario, -a", "A2", "7.1. Profesiones y cargos"),
        _term_record("los veterinarios", "B1", "7.1. Profesiones y cargos"),
    ]
    result = cervantes_vocab.merge_plural_forms(records, lexicon)

    assert {record.term for record in result} == {"el/la veterinario, -a"}
    assert result[0].levels == {"A2", "B1"}


def test_merge_plural_forms_prefers_exact_spelling_on_collision(lexicon):
    records = [
        _term_record("la sabana", "B1", "20.2. Geografía"),
        _term_record("la sábana", "A2", "12.2. Ropa, calzado y complementos"),
        _term_record("las sábanas", "B2", "12.2. Ropa, calzado y complementos"),
    ]
    result = cervantes_vocab.merge_plural_forms(records, lexicon)
    by_term = {record.term: record for record in result}

    assert set(by_term) == {"la sabana", "la sábana"}
    assert by_term["la sábana"].levels == {"A2", "B2"}
    assert by_term["la sabana"].levels == {"B1"}


def test_split_compounds_folds_programacion_qualifiers(lexicon):
    items = [
        cervantes_vocab.RawItem("programación", "B1", "9.5. Televisión y radio", (9, 5)),
        cervantes_vocab.RawItem(
            "programación apta para todos los públicos", "B2", "9.5. Televisión y radio", (9, 5)
        ),
        cervantes_vocab.RawItem(
            "programación para todos los públicos", "B2", "9.5. Televisión y radio", (9, 5)
        ),
    ]
    records = cervantes_vocab.merge_items(
        items,
        lexicon,
        articles=True,
        spain_filter=True,
        keep_stopwords=False,
    )
    result = cervantes_vocab.split_compounds(records, articles=True)

    by_term = {record.term: record for record in result}
    assert set(by_term) == {"la programación"}
    assert by_term["la programación"].levels == {"B1", "B2"}


def test_write_csv(lexicon):
    records = cervantes_vocab.merge_items(
        [
            cervantes_vocab.RawItem("cabeza", "A1", "1.1. Partes del cuerpo", (1, 1)),
            cervantes_vocab.RawItem("cabeza", "B1", "1.2. Características físicas", (1, 2)),
        ],
        lexicon,
        articles=True,
        spain_filter=True,
        keep_stopwords=False,
    )
    stream = io.StringIO()
    cervantes_vocab.write_csv(records, stream)
    assert stream.getvalue().splitlines() == [
        "term,levels,notions",
        'la cabeza,A1,"1.1. Partes del cuerpo, 1.2. Características físicas"',
    ]
