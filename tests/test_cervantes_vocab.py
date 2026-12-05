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
        'la cabeza,"A1, B1","1.1. Partes del cuerpo, 1.2. Características físicas"',
    ]
