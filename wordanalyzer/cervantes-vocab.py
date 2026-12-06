#!/usr/bin/env python3
"""Scrape the Instituto Cervantes Plan Curricular vocabulary inventories.

Exports the "Nociones específicas" inventories for A1-A2 and B1-B2 to a
single CSV file.  The lists are thematic, not frequency lists: a term can
appear under several notions and at several levels.  Duplicate rows are
merged and their notion labels are joined with commas; the levels column
keeps only the lowest level.

The source pages do not tag gender, part of speech, regional usage, or
frequency.  This script reconstructs those where possible:

* Gender/article: suffix rules plus an editable exception lexicon.  A noun
  with genuinely ambiguous gender (``el capital`` / ``la capital``) is
  emitted as two separate terms.  See ``cervantes-lexicon.tsv``.
* Meanings: the notion labels are the only sense information in the source.
  They are ordered by level (A1, A2, B1, B2) and then by notion number as a
  stand-in for "most common meaning first".
* Spain-only vocabulary: removed through an explicit blocklist in the
  lexicon, because the source has no regional labels.
* Dummy words: function words such as ``y``, ``o``, ``el``, ``la``, ``no``
  and ``sí`` are removed through the same lexicon.
* Semi-duplicates: curated families such as ``la ropa de cama`` are replaced
  by their headwords (``la ropa``, ``la cama``), and the compound's levels and
  notions are folded into each component.  Pass ``--keep-compounds`` to keep
  the phrases intact.
* Collocations: remaining multiword terms are split into their component
  headwords (``abrir el buzón`` -> ``abrir``, ``el buzón``;
  ``el abogado criminalista`` -> ``el abogado``, ``el/la criminalista``;
  ``la agencia de viajes`` -> ``la agencia``, ``los viajes``; ``el alimento
  rico en calcio`` -> ``el alimento``, ``rico``, ``el calcio``).  Fixed
  expressions and proper names stay whole, as do the cases in
  ``NOUN_COMPOUND_SKIP``.  Malformed source artifacts in ``DROP_TERMS`` are
  removed.
* Noun compounds: ``--split-noun-compounds`` also runs a ``de``-phrase
  splitter that breaks proper-name phrases the default collocation split
  leaves whole (``la comida de Navidad`` -> ``la comida``, ``Navidad``).
* Exclusions: a curated ``EXCLUDED_TERMS`` blocklist drops proper names,
  Spain-specific institutions and acronyms, technology acronyms, and
  remaining malformed rows before the final plural fold.
* Missing core vocabulary: the thematic source omits many high-frequency
  verbs, so ``SUPPLEMENTARY_TERMS`` adds them with a curated level and the
  ``0. Verbos básicos`` notion.
* Fixed expressions: the inventory also omits multiword discourse markers
  and adverbials (``por supuesto``, ``sin embargo``, ``a veces``), so
  ``FIXED_EXPRESSIONS`` adds them with a curated level and the
  ``0. Expresiones fijas`` notion.  They stay whole during the collocation
  split.
* Negation and article variants: a leading ``no`` before a verb phrase is
  dropped (``no tener carácter`` -> ``tener carácter``), and plural pairs
  ``los X``/``las X`` merge into ``los/las X``.
* Singular/plural pairs: a plural term whose singular form is also present
  is folded into the singular (``abiertos`` -> ``abierto``, ``los amigos``
  -> ``el amigo``), combining levels and notions.  Plural-only entries such
  as ``los pantalones`` stay as they are.
* Gendered adjectives: a feminine form that also exists in the masculine
  (``adoptiva``/``adoptivo``, ``trabajadora``/``trabajador``) is folded into
  the masculine term.  Feminine-only adjectives stay as they are.  The stage
  is skipped with ``--no-articles``, where nouns and adjectives cannot be
  told apart safely.

Usage:
    ./cervantes-vocab.py --out cervantes-vocab.csv
    ./cervantes-vocab.py --offline --out -

Requires beautifulsoup4.
"""

from __future__ import annotations

import argparse
import csv
import itertools
import re
import sys
import unicodedata
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from bs4 import BeautifulSoup

SOURCES = {
    "a1-a2": (
        "https://cvc.cervantes.es/ensenanza/biblioteca_ele/plan_curricular/"
        "niveles/09_nociones_especificas_inventario_a1-a2.htm"
    ),
    "b1-b2": (
        "https://cvc.cervantes.es/ensenanza/biblioteca_ele/plan_curricular/"
        "niveles/09_nociones_especificas_inventario_b1-b2.htm"
    ),
}

LEVEL_ORDER = {"A1": 0, "A2": 1, "B1": 2, "B2": 3}
DEFAULT_LEXICON = Path(__file__).with_name("cervantes-lexicon.tsv")
USER_AGENT = "cervantes-vocab/1.0 (personal Spanish vocabulary study list)"
MAX_VARIANTS = 400

ARTICLE_PREFIXES = (
    "el ",
    "la ",
    "los ",
    "las ",
    "un ",
    "una ",
    "unos ",
    "unas ",
    "lo ",
    "al ",
    "del ",
    "el/la ",
    "los/las ",
)

# Notions whose bare single-word entries are mostly adjectives.  In these
# notions an unknown word is left without an article unless the lexicon marks
# it as a noun or it has a strong nominal suffix.
ADJECTIVAL_NOTION_MARKERS = ("característica", "características", "carácter")

STRONG_NOUN_SUFFIXES = (
    "ción",
    "sión",
    "gión",
    "xión",
    "dad",
    "tad",
    "tud",
    "umbre",
    "encia",
    "ancia",
    "anza",
    "ismo",
    "miento",
    "ura",
    "eza",
    "ía",
    "idad",
    "itis",
    "sis",
    "grafía",
    "logía",
    "ería",
)

# Nouns and adjectives that look like infinitives.  Without this list a term
# such as "lugar" would be treated as a verb and lose its article.
NON_VERB_WORDS = frozenset(
    {
        "lugar",
        "mar",
        "bar",
        "poder",
        "primer",
        "tercer",
        "par",
        "azar",
        "azúcar",
        "alfiler",
        "alquiler",
        "cadáver",
        "cáncer",
        "dólar",
        "máster",
        "póster",
        "hámster",
        "revólver",
        "elixir",
        "hogar",
        "taller",
        "mujer",
        "carácter",
        "láser",
        "líder",
        "mártir",
        "altar",
        "collar",
        "pilar",
        "pulgar",
        "particular",
        "familiar",
        "escolar",
        "popular",
        "militar",
        "nuclear",
        "solar",
        "lunar",
        "polar",
        "rectangular",
        "similar",
        "ejemplar",
        "celular",
        "molecular",
        "muscular",
        "vascular",
        "circular",
        "angular",
        "triangular",
        "espectacular",
        "peculiar",
        "singular",
        "regular",
        "irregular",
        "secular",
        "insular",
        "peninsular",
        "orbital",
        "digital",
        "virtual",
        "espacial",
        "comercial",
        "oficial",
        "artificial",
        "financiero",
    }
)

# Words ending in -s that are singular.  Used to avoid treating "mes" as a
# plural and to keep forms such as "país" singular.
SINGULAR_S_WORDS = frozenset(
    {
        "mes",
        "gas",
        "bus",
        "caos",
        "paraguas",
        "cumpleaños",
        "sacacorchos",
        "abrebotellas",
        "abrelatas",
        "lavavajillas",
        "microondas",
        "rompecabezas",
        "lunes",
        "martes",
        "miércoles",
        "jueves",
        "viernes",
        "virus",
        "cactus",
        "atlas",
        "tenis",
        "tos",
        "res",
        "diabetes",
        "dosis",
        "crisis",
        "tesis",
        "síntesis",
        "análisis",
        "hipótesis",
        "énfasis",
        "paréntesis",
        "génesis",
        "autobús",
        "país",
        "inglés",
        "francés",
        "interés",
        "estrés",
        "compás",
        "revés",
        "través",
    }
)

# Heteronyms whose article changes the meaning.  The notion keywords decide
# which sense a row belongs to; if nothing matches, both articles are emitted.
SENSE_GENDER_RULES: dict[str, tuple[tuple[str, tuple[str, ...]], ...]] = {
    "capital": (
        ("f", ("geografía", "ciudad", "país", "espacio", "política", "gobierno")),
        ("m", ("economía", "finanzas", "bolsa", "dinero", "comercio", "empresa", "renta")),
    ),
    "radio": (
        ("f", ("televisión", "prensa", "comunicación", "medio", "objeto", "doméstico", "aparato")),
        ("m", ("matemática", "física", "geometría")),
    ),
    "cometa": (
        ("m", ("universo", "espacio", "astronomía", "cielo")),
        ("f", ("juego", "juguete", "niño", "infancia")),
    ),
    "cura": (
        ("m", ("religión", "iglesia", "sacerdote")),
        ("f", ("medicina", "salud", "enfermedad", "remedio")),
    ),
    "corte": (
        ("m", ("herida", "traumatismo", "estética", "pelo")),
        ("f", ("justicia", "ley", "tribunal", "realeza", "religión")),
    ),
    "frente": (
        ("f", ("cuerpo", "parte", "cara", "cabeza")),
        ("m", ("militar", "guerra", "ejército", "política", "meteorología")),
    ),
    "parte": (
        (
            "m",
            (
                "clima",
                "tiempo",
                "meteorolog",
                "informe",
                "noticia",
                "televisión",
                "radio",
                "prensa",
            ),
        ),
        ("f", ("cuerpo", "componente", "lugar", "parte")),
    ),
    "policía": (
        ("f", ("servicio", "protección", "seguridad", "tráfico", "municipal", "institución")),
        ("c", ("profesión", "cargo", "persona", "oficio")),
    ),
    "guía": (
        ("m", ("turíst",)),
        ("c", ("persona", "profesión", "cargo")),
        ("f", ("libro", "manual", "información", "teléfono", "turística")),
    ),
    "pendiente": (
        ("m", ("joya", "adorno", "accesorio")),
        ("f", ("terreno", "montaña", "inclinación", "cuesta")),
    ),
    "cólera": (
        ("m", ("enfado", "ira", "emoción")),
        ("f", ("enfermedad", "medicina", "salud")),
    ),
}


# Semi-duplicate phrases: a headword plus a slot that is itself vocabulary.
# Each family maps the varying slot to the headwords that replace the phrase.
# Components are complete terms with their definite article, because the
# scraper's article guesses are not reliable for bare slot words.
COMPOUND_FAMILIES: dict[str, dict[str, tuple[str, ...]]] = {
    "la ropa de ": {
        "calle": ("la ropa", "la calle"),
        "cama": ("la ropa", "la cama"),
        "deporte": ("la ropa", "el deporte"),
        "hombre": ("la ropa", "el hombre"),
        "invierno": ("la ropa", "el invierno"),
        "montaña": ("la ropa", "la montaña"),
        "mujer": ("la ropa", "la mujer"),
        "niño": ("la ropa", "el niño"),
        "temporada": ("la ropa", "la temporada"),
        "verano": ("la ropa", "el verano"),
    },
    "el traje de ": {
        "fiesta": ("el traje", "la fiesta"),
        "noche": ("el traje", "la noche"),
        "novia": ("el traje", "la novia"),
    },
    "el vestido de ": {
        "fiesta": ("el vestido", "la fiesta"),
        "noche": ("el vestido", "la noche"),
        "novia": ("el vestido", "la novia"),
    },
    "reservar un billete de ": {
        "autobús": ("reservar", "el billete", "el autobús"),
        "avión": ("reservar", "el billete", "el avión"),
        "tren": ("reservar", "el billete", "el tren"),
    },
    "comprar un billete de ": {
        "ida": ("comprar", "el billete", "la ida"),
        "ida y vuelta": ("comprar", "el billete", "la ida y vuelta"),
    },
    "bajar de un ": {
        "autobús": ("bajar", "el autobús"),
        "avión": ("bajar", "el avión"),
        "barco": ("bajar", "el barco"),
        "tren": ("bajar", "el tren"),
    },
    "bajar de una ": {
        "bicicleta": ("bajar", "la bicicleta"),
        "moto": ("bajar", "la moto"),
    },
    "bajarse de un ": {
        "autobús": ("bajarse", "el autobús"),
        "avión": ("bajarse", "el avión"),
        "barco": ("bajarse", "el barco"),
        "tren": ("bajarse", "el tren"),
    },
    "bajarse de una ": {
        "bicicleta": ("bajarse", "la bicicleta"),
        "moto": ("bajarse", "la moto"),
    },
    "subir a un ": {
        "autobús": ("subir", "el autobús"),
        "avión": ("subir", "el avión"),
        "barco": ("subir", "el barco"),
        "tren": ("subir", "el tren"),
    },
    "subir a una ": {
        "bicicleta": ("subir", "la bicicleta"),
        "moto": ("subir", "la moto"),
    },
    "subirse a un ": {
        "autobús": ("subirse", "el autobús"),
        "avión": ("subirse", "el avión"),
        "barco": ("subirse", "el barco"),
        "tren": ("subirse", "el tren"),
    },
    "subirse a una ": {
        "bicicleta": ("subirse", "la bicicleta"),
        "moto": ("subirse", "la moto"),
    },
    "el viaje de ": {
        "estudios": ("el viaje", "los estudios"),
        "negocios": ("el viaje", "los negocios"),
        "novios": ("el viaje", "los novios"),
        "placer": ("el viaje", "el placer"),
        "recreo": ("el viaje", "el recreo"),
        "trabajo": ("el viaje", "el trabajo"),
        # "larga duración" stays: it is a fixed descriptive phrase.
    },
    # The source keeps the optional phrase un-agreed ("el recibo de el
    # agua"), so both the contracted and the source spelling are handled.
    "pagar el recibo de el ": {
        "agua": ("pagar", "el recibo", "el agua"),
        "gas": ("pagar", "el recibo", "el gas"),
        "teléfono": ("pagar", "el recibo", "el teléfono"),
    },
    "pagar el recibo del ": {
        "agua": ("pagar", "el recibo", "el agua"),
        "gas": ("pagar", "el recibo", "el gas"),
        "teléfono": ("pagar", "el recibo", "el teléfono"),
    },
    "pagar el recibo de la ": {
        "comunidad": ("pagar", "el recibo", "la comunidad"),
        "luz": ("pagar", "el recibo", "la luz"),
    },
    "tener dolor de ": {
        "cabeza": ("tener", "el dolor", "la cabeza"),
        "espalda": ("tener", "el dolor", "la espalda"),
        "estómago": ("tener", "el dolor", "el estómago"),
    },
    "cambiarse de ": {
        "casa": ("cambiarse", "la casa"),
        "sitio": ("cambiarse", "el sitio"),
    },
    "cambiar de ": {
        "apellido": ("cambiar", "el apellido"),
        "aspecto": ("cambiar", "el aspecto"),
        "cadena": ("cambiar", "la cadena"),
        "canal": ("cambiar", "el canal"),
        "compañero": ("cambiar", "el compañero"),
        "dirección": ("cambiar", "la dirección"),
        "emisora": ("cambiar", "la emisora"),
        "libro": ("cambiar", "el libro"),
        "nombre": ("cambiar", "el nombre"),
        "peinado": ("cambiar", "el peinado"),
        "sitio": ("cambiar", "el sitio"),
        "tema": ("cambiar", "el tema"),
    },
    "tener una relación de ": {
        "amistad": ("tener", "la relación", "la amistad"),
        "amor": ("tener", "la relación", "el amor"),
        "trabajo": ("tener", "la relación", "el trabajo"),
    },
    "la película de ": {
        "acción": ("la película", "la acción"),
        "amor": ("la película", "el amor"),
        "aventuras": ("la película", "la aventura"),
        "ciencia ficción": ("la película", "la ciencia ficción"),
        "dibujos animados": ("la película", "los dibujos animados"),
        "guerra": ("la película", "la guerra"),
        "risa": ("la película", "la risa"),
        "terror": ("la película", "el terror"),
    },
    "la novela de ": {
        "amor": ("la novela", "el amor"),
        "aventuras": ("la novela", "la aventura"),
        "ciencia ficción": ("la novela", "la ciencia ficción"),
    },
    "el concierto de ": {
        "música clásica": ("el concierto", "la música clásica"),
        "rock": ("el concierto", "el rock"),
    },
    # Fixed audience qualifiers add no vocabulary; fold them into the head.
    "la programación ": {
        "apta para todos los públicos": ("la programación",),
        "para todos los públicos": ("la programación",),
    },
}

# Remaining noun phrases that split_noun_compounds leaves intact: proper names,
# source artifacts, and fixed expressions whose split would be wrong.
NOUN_COMPOUND_SKIP = frozenset(
    {
        "el director de rr. hh",
        "el dni documento nacional de identidad",
        "el documento nacional de identidad",
        "el enchufe ropa de trabajo",
        "el programa informático ropa de trabajo",
        "la impresora ropa de trabajo",
        "el renfe red nacional de ferrocarriles españoles",
        "el trópico de cáncer",
        "el trópico de capricornio",
        "la organización de las naciones unidas",
        "la empresa de trabajo temporal",
        "el espectáculo apto para mayores de 18 años",
        "el espectáculo apto para todos los públicos",
        "la programación apta para todos los públicos",
        "la programación para todos los públicos",
        "la especie en peligro de extinción",
        "los países en vías de desarrollo",
        "la formación a cargo de la empresa",
        "el viaje de larga duración",
        "la parada de taxis",
        "las gafas de cerca",
        "las gafas de lejos",
    }
)

# Malformed source artifacts: adjective phrases that the source's tilde
# expansion turned into standalone terms with a wrong article, plus broken
# fragments and non-decomposable idioms.  Stored without the leading article,
# case-folded.  The real components are emitted by the supported phrases
# anyway.
DROP_TERMS = frozenset(
    {
        "bajo en azúcar",
        "bajo en calorías",
        "bajo en sal",
        "doscientos. gramos",
        "pasarlo bien",
        "pasarlo en grande",
        "pasarlo fenomenal",
        "pasarlo mal",
        "pasarselo bien",
        "pasarselo en grande",
        "pasarselo fenomenal",
        "pasarselo mal",
        "rico en calcio",
        "rico en calorías",
        "rico en fibra",
        "rico en proteínas",
        "rico en vitaminas",
        # The negation stage turns "no tener dos dedos de frente" into this
        # form; splitting it would emit unrelated fragments ("los dedos",
        # "el frente").
        "tener dos dedos de frente",
        "válido de. a",
        "w. c",
    }
)

# Curated terms that stay out of the study list: proper names, religious
# names and texts, place names, Spain-specific institutions and acronyms,
# technology acronyms, and malformed rows.  Stored without the leading
# article, with the original capitalization.  Matching is case-sensitive so
# that ``el Gordo`` is excluded while the adjective ``gordo`` survives.
EXCLUDED_TERMS = frozenset(
    {
        # Astronomy and the zodiac.
        "Capricornio",
        "Leo",
        "Osa Mayor",
        "Osa Menor",
        "Saturno",
        "Venus",
        "trópico de Cáncer",
        "trópico de Capricornio",
        # Religion.
        "Alá",
        "Antiguo Testamento",
        "Biblia",
        "Corán",
        "Dios",
        "Evangelio",
        "María",
        "Navidad",
        "Nuevo Testamento",
        "Papa",
        "Ramadán",
        "Sabbat",
        "Sagradas Escrituras",
        "Torá",
        "comida de Navidad",
        # Geography.
        "América",
        "Asia",
        "Bali",
        "Europa",
        "Laos",
        "Madrid",
        "Mozambique",
        "Oceanía",
        "Oriente Medio",
        "Oriente Próximo",
        "extremo Oriente",
        "mar Báltico",
        "mar Mediterráneo",
        "mar Rojo",
        "océano Ártico",
        "océano Atlántico",
        "océano Pacífico",
        "tercer Mundo",
        "África",
        # Spain-specific institutions, acronyms, and public life.
        "Cámara de Comercio",
        "Cruz Roja",
        "Documento Nacional de Identidad",
        "INEM",
        "Instituto Nacional de Empleo",
        "Ministerio de Hacienda",
        "Seguridad Social",
        "Tribunal Constitucional",
        "Tribunal Supremo",
        "UE",
        "Unión Europea",
        "cOI",
        "comité Olímpico Internacional",
        "con IVA",
        "cotización a la Seguridad Social",
        "dNI",
        "dNI Documento Nacional de Identidad",
        "director de RR. HH",
        "eTT",
        "empresa de Trabajo Temporal",
        "Gordo",
        "iBERIA",
        "jamón York",
        "jefe de Estado",
        "juegos olímpicos JJ. OO",
        "ministro de Asuntos Exteriores",
        "ministro de Defensa",
        "ministro de Educación",
        "ministro de Interior",
        "oNU",
        "oficina del INEM",
        "organización de las Naciones Unidas",
        "rENFE",
        "rENFE Red Nacional de Ferrocarriles Españoles",
        "sin IVA",
        "voluntario de ONG",
        # Technology acronyms.
        "ADSL",
        "Internet",
        "cD-ROM",
        "dVD",
        "dirección de Internet",
        "línea ADSL",
        "pC",
        "tAC",
        "tV",
        # Remaining malformed rows.
        "Empresariales",
        "Social",
        "enchufe Ropa de trabajo",
        "impresora Ropa de trabajo",
        "programa informático Ropa de trabajo",
    }
)

# Fixed multiword expressions that the thematic inventory omits: discourse
# markers, adverbials, and conjunctive locutions.  They are lexical units in
# their own right, so they are kept whole by ``FIXED_PHRASE_SKIP`` and merged
# with a curated level under their own notion label.
FIXED_EXPRESSIONS_NOTION = "0. Expresiones fijas"
FIXED_EXPRESSIONS: tuple[tuple[str, str], ...] = (
    ("a lo mejor", "B1"),
    ("a menudo", "A2"),
    ("a pesar de", "B1"),
    ("a pesar de que", "B2"),
    ("a veces", "A1"),
    ("al menos", "A2"),
    ("al mismo tiempo", "B1"),
    ("aun así", "B2"),
    ("cada vez más", "B1"),
    ("dado que", "B2"),
    ("de hecho", "B1"),
    ("de modo que", "B2"),
    ("de momento", "B1"),
    ("de nuevo", "A2"),
    ("de repente", "A2"),
    ("de todas formas", "B1"),
    ("de todos modos", "B1"),
    ("de vez en cuando", "A2"),
    ("en absoluto", "B1"),
    ("en cambio", "B1"),
    ("en cualquier caso", "B2"),
    ("en definitiva", "B2"),
    ("en efecto", "B2"),
    ("en fin", "B1"),
    ("en general", "A2"),
    ("en primer lugar", "B1"),
    ("en realidad", "A2"),
    ("en resumen", "B1"),
    ("en seguida", "A2"),
    ("en todo caso", "B2"),
    ("es decir", "A2"),
    ("más o menos", "A2"),
    ("ni siquiera", "B1"),
    ("no obstante", "B2"),
    ("o sea", "B1"),
    ("otra vez", "A1"),
    ("poco a poco", "A2"),
    ("por ahora", "B1"),
    ("por cierto", "A2"),
    ("por consiguiente", "B2"),
    ("por desgracia", "B2"),
    ("por ejemplo", "A1"),
    ("por eso", "A2"),
    ("por fin", "A2"),
    ("por lo general", "B1"),
    ("por lo menos", "A2"),
    ("por lo tanto", "B1"),
    ("por lo visto", "B1"),
    ("por otra parte", "B1"),
    ("por otro lado", "B1"),
    ("por si acaso", "B1"),
    ("por suerte", "A2"),
    ("por supuesto", "A2"),
    ("por último", "A2"),
    ("siempre que", "B2"),
    ("sin duda", "B1"),
    ("sin embargo", "B1"),
    ("sobre todo", "A2"),
    ("tal vez", "A2"),
    ("ya que", "B1"),
)

# Core vocabulary that the thematic "Nociones específicas" inventory omits.
# The source is organized by topic, not by frequency, so many high-frequency
# verbs (querer, poder, venir, ...) never appear in any notion.  These entries
# are merged into the scraped records with a curated level and a distinct
# notion label.  Extend this table when a basic word is missing.
SUPPLEMENTARY_TERMS: tuple[tuple[str, str, str], ...] = (
    ("apetecer", "B1", "0. Verbos básicos"),
    ("aparecer", "B1", "0. Verbos básicos"),
    ("bastar", "B1", "0. Verbos básicos"),
    ("costar", "A2", "0. Verbos básicos"),
    ("descansar", "A1", "0. Verbos básicos"),
    ("durar", "A2", "0. Verbos básicos"),
    ("faltar", "A2", "0. Verbos básicos"),
    ("intentar", "A2", "0. Verbos básicos"),
    ("interesar", "A2", "0. Verbos básicos"),
    ("molestar", "B1", "0. Verbos básicos"),
    ("necesitar", "A1", "0. Verbos básicos"),
    ("ocurrir", "B1", "0. Verbos básicos"),
    ("parecer", "A2", "0. Verbos básicos"),
    ("permitir", "B1", "0. Verbos básicos"),
    ("poder", "A1", "0. Verbos básicos"),
    ("preferir", "A1", "0. Verbos básicos"),
    ("preocuparse", "B1", "0. Verbos básicos"),
    ("querer", "A1", "0. Verbos básicos"),
    ("reír", "A2", "0. Verbos básicos"),
    ("sobrar", "B1", "0. Verbos básicos"),
    ("soler", "A2", "0. Verbos básicos"),
    ("suponer", "B1", "0. Verbos básicos"),
    ("utilizar", "B1", "0. Verbos básicos"),
    ("valer", "A2", "0. Verbos básicos"),
    ("venir", "A1", "0. Verbos básicos"),
    *tuple((term, level, FIXED_EXPRESSIONS_NOTION) for term, level in FIXED_EXPRESSIONS),
)

NOUN_PHRASE_PREFIXES = (
    "el ",
    "la ",
    "los ",
    "las ",
    "un ",
    "una ",
    "unos ",
    "unas ",
    "el/la ",
    "los/las ",
)

# Phrases that are lexical units in their own right: splitting them would
# either lose the meaning or produce fragments (an adverb, a bare pronoun).
# Stored case-folded and matched both as written and without a leading
# article.  The curated ``FIXED_EXPRESSIONS`` table is unioned in.
FIXED_PHRASE_SKIP = frozenset(
    {
        "bien comunicado",
        "bien orientado",
        "caer bien",
        "caer mal",
        "conocer bien",
        "dar a luz",
        "echar de menos",
        "estar bien",
        "estar bien educado",
        "estar bien informado",
        "estar mal",
        "estar mal educado",
        "estar mal informado",
        "mal comunicado",
        "mal orientado",
        "muy hecho",
        "quedar bien",
        "quedar mal",
        "sentar bien",
        "sentar mal",
        "tener que ver",
        "tratar bien a alguien",
        "tratar de tú",
        "tratar de usted",
        "tratar mal a alguien",
    }
) | frozenset(term for term, _ in FIXED_EXPRESSIONS)

ARTICLE_TOKENS = frozenset(
    {"el", "la", "los", "las", "un", "una", "unos", "unas", "lo", "al", "del", "el/la", "los/las"}
)

# Tokens that can precede a noun phrase without being part of the headword.
NUMERAL_TOKENS = frozenset(
    {
        "dos",
        "tres",
        "cuatro",
        "cinco",
        "seis",
        "siete",
        "ocho",
        "nueve",
        "diez",
        "once",
        "doce",
        "veinte",
        "cien",
        "ciento",
        "mil",
    }
)

QUANTIFIER_TOKENS = frozenset(
    {
        "todo",
        "toda",
        "todos",
        "todas",
        "mucho",
        "mucha",
        "muchos",
        "muchas",
        "poco",
        "poca",
        "pocos",
        "pocas",
        "otro",
        "otra",
        "otros",
        "otras",
        "bastante",
        "demasiado",
        "demasiada",
    }
)

ORDINAL_TOKENS = frozenset(
    {"primer", "primero", "primera", "segundo", "segunda", "tercer", "tercero", "tercera"}
)

POSSESSIVE_TOKENS = frozenset(
    {
        "mi",
        "mis",
        "tu",
        "tus",
        "su",
        "sus",
        "nuestro",
        "nuestra",
        "nuestros",
        "nuestras",
        "vuestro",
        "vuestra",
        "vuestros",
        "vuestras",
    }
)

# Adjectives with an apocopated form that does not match the lexicon entry.
IRREGULAR_ADJECTIVES = frozenset({"buen", "gran", "mal", "san"})

# Apocopated forms are folded back to the dictionary form of the term.
APOCOPE_FORMS = {"buen": "bueno", "gran": "grande", "mal": "malo", "san": "santo"}

# Adverbs that are intensifiers inside a phrase, never vocabulary terms.
DROPPED_COMPONENTS = frozenset({"bien", "muy"})

# "mal" before a noun is the apocopated adjective ("mal estado" -> "malo"),
# but after a verb it is an adverb and is not a term of its own.
ADVERB_COMPONENTS = frozenset({"bien", "mal", "muy"})

# Complements that are pronouns, never standalone vocabulary terms.
PRONOUN_COMPONENTS = frozenset(
    {"alguien", "algo", "nadie", "nada", "usted", "ustedes", "yo", "tú", "él", "ella"}
)

# Verbs whose single-word complement is an adjective ("estar cansado",
# "ser alto") rather than a bare noun object ("buscar piso").
ADJECTIVE_COMPLEMENT_VERBS = frozenset(
    {
        "ser",
        "estar",
        "parecer",
        "quedar",
        "sentirse",
        "quedarse",
        "ponerse",
        "volverse",
        "resultar",
        "crecer",
        "andar",
        "lucir",
        "encontrarse",
    }
)

PHRASE_PREPOSITIONS = frozenset(
    {
        "a",
        "al",
        "de",
        "del",
        "en",
        "con",
        "por",
        "para",
        "sobre",
        "contra",
        "como",
        "hasta",
        "desde",
        "hacia",
        "entre",
        "sin",
        "ante",
        "tras",
        "vía",
    }
)

DEFINITE_ARTICLE_FOR = {
    "un ": "el ",
    "una ": "la ",
    "unos ": "los ",
    "unas ": "las ",
}

SINGULAR_ARTICLE_FOR = {
    "los": "el",
    "las": "la",
    "los/las": "el/la",
}

COMPOUND_DE_RE = re.compile(r"\s+(de|del)\s+")
SECONDARY_PREPOSITION_RE = re.compile(r"\s(?:en|con|para|por|sin)\s")
LIST_SEPARATOR_RE = re.compile(r"\s+y\s+")


@dataclass(frozen=True)
class RawItem:
    text: str
    level: str
    notion: str
    notion_order: tuple[int, ...]


@dataclass
class TermRecord:
    term: str
    levels: set[str] = field(default_factory=set)
    notions: dict[str, int] = field(default_factory=dict)

    def add(self, item: RawItem) -> None:
        self.levels.add(item.level)
        level_rank = LEVEL_ORDER[item.level]
        self.notions[item.notion] = min(self.notions.get(item.notion, level_rank), level_rank)


@dataclass(frozen=True)
class Lexicon:
    stopwords: frozenset[str]
    spain: frozenset[str]
    nouns: frozenset[str]
    person: frozenset[str]
    adjectives: frozenset[str]
    proper: frozenset[str]
    gender: dict[str, str]


def load_lexicon(path: Path) -> Lexicon:
    """Load the tab-separated lexicon of words and rule kinds."""
    stopwords: set[str] = set()
    spain: set[str] = set()
    nouns: set[str] = set()
    person: set[str] = set()
    adjectives: set[str] = set()
    proper: set[str] = set()
    gender: dict[str, str] = {}

    with path.open(encoding="utf-8") as handle:
        for lineno, raw_line in enumerate(handle, 1):
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            fields = line.split("\t")
            if len(fields) < 2:
                raise ValueError(f"{path}:{lineno}: expected WORD<TAB>KIND")
            word = fields[0].strip().lower()
            kind = fields[1].strip().lower()
            if kind == "stopword":
                stopwords.add(word)
            elif kind == "spain":
                spain.add(word)
            elif kind == "noun":
                nouns.add(word)
            elif kind == "person":
                person.add(word)
            elif kind == "adjective":
                adjectives.add(word)
            elif kind == "proper":
                proper.add(word)
            elif kind.startswith("gender:"):
                value = kind.removeprefix("gender:")
                if value not in {"m", "f", "c", "mf", "f-el"}:
                    raise ValueError(f"{path}:{lineno}: unknown gender {value!r}")
                previous = gender.get(word)
                if previous is not None and previous != value:
                    raise ValueError(
                        f"{path}:{lineno}: conflicting gender for {word!r}: "
                        f"{previous!r} vs {value!r}"
                    )
                gender[word] = value
            else:
                raise ValueError(f"{path}:{lineno}: unknown kind {kind!r}")

    return Lexicon(
        stopwords=frozenset(stopwords),
        spain=frozenset(spain),
        nouns=frozenset(nouns),
        person=frozenset(person),
        adjectives=frozenset(adjectives),
        proper=frozenset(proper),
        gender=gender,
    )


def clean_caption(text: str) -> str:
    """Return the notion label without cross-references or stray brackets."""
    text = unicodedata.normalize("NFC", text)
    text = re.sub(r"\s*\[.*$", "", text, flags=re.DOTALL)
    return re.sub(r"\s+", " ", text).strip()


def parse_notion_order(notion: str) -> tuple[int, ...]:
    match = re.match(r"^(\d+(?:\.\d+)*)\.", notion)
    if not match:
        return (999,)
    return tuple(int(part) for part in match.group(1).split("."))


def parse_inventory(html: str) -> list[RawItem]:
    """Parse one Cervantes inventory page into raw vocabulary items."""
    soup = BeautifulSoup(html, "html.parser")
    items: list[RawItem] = []

    for table in soup.find_all("table"):
        caption = table.find("caption")
        if caption is None:
            continue
        caption_text = caption.get_text(" ", strip=True)
        if "[-]" in caption_text:
            continue
        notion = clean_caption(caption_text)
        if not notion or notion.endswith("."):
            continue

        header_row = table.find("thead")
        if header_row is None:
            continue
        levels = [cell.get_text(" ", strip=True) for cell in header_row.find_all("th")]
        if not levels or any(level not in LEVEL_ORDER for level in levels):
            continue

        body = table.find("tbody")
        if body is None:
            continue
        notion_order = parse_notion_order(notion)

        for row in body.find_all("tr", recursive=False):
            cells = row.find_all("td", recursive=False)
            for column, cell in enumerate(cells):
                if column >= len(levels):
                    continue
                level = levels[column]
                for entry in cell.find_all("li"):
                    # Subheadings such as "10.2.1. Tipos" contain a nested
                    # list.  The heading itself is not a vocabulary item.
                    if entry.find(["ul", "ol"]) is not None:
                        continue
                    text = entry.get_text(" ", strip=True)
                    if not text or re.match(r"^\d+(?:\.\d+)*\.?$", text):
                        continue
                    items.append(RawItem(text, level, notion, notion_order))

    return items


def split_top_level(text: str, separator: str = ",") -> list[str]:
    """Split on a separator that is not inside brackets or parentheses."""
    parts: list[str] = []
    buffer: list[str] = []
    depth = 0
    for char in text:
        if char in "([":
            depth += 1
        elif char in ")]":
            depth = max(0, depth - 1)
        if char == separator and depth == 0:
            parts.append("".join(buffer))
            buffer = []
        else:
            buffer.append(char)
    parts.append("".join(buffer))
    return [part.strip() for part in parts if part.strip()]


def expand_parentheses(text: str) -> list[str]:
    """Expand optional parenthesised fragments into variants."""
    start = text.find("(")
    if start == -1:
        return [text]

    depth = 0
    end = -1
    for index in range(start, len(text)):
        if text[index] == "(":
            depth += 1
        elif text[index] == ")":
            depth -= 1
            if depth == 0:
                end = index
                break

    if end == -1:
        # Broken markup in the source, e.g. "Documento Nacional de Identidad (".
        return expand_parentheses(text[:start] + text[start + 1 :])

    prefix = text[:start]
    inner = text[start + 1 : end].strip()
    suffix = text[end + 1 :]
    if len(inner) >= 2 and inner.isupper() and inner.isalpha() and " " not in inner:
        # "Instituto Nacional de Empleo (INEM)" is an expansion, not an
        # optional fragment: emit the full name and the acronym separately.
        variants = [prefix + suffix, inner]
    else:
        variants = [prefix + inner + suffix, prefix + suffix]
    expanded: list[str] = []
    for variant in variants:
        expanded.extend(expand_parentheses(variant))
    return expanded


def split_alternatives(text: str) -> list[str]:
    return [part.strip() for part in text.split("/") if part.strip()]


def expand_slash_without_tilde(text: str) -> list[str]:
    """Expand a slash group that is not anchored by a tilde.

    The source contains only a handful of these.  They are either word-level
    alternatives ("principal/secundario") or a single alternative that shares
    a prefix/suffix with a multiword alternative ("estar roto/estropeado",
    "padre/hijo adoptivo").
    """
    parts = split_alternatives(text)
    if len(parts) == 1:
        return parts
    if len(parts) != 2:
        return parts

    left, right = parts
    left_words = left.split()
    right_words = right.split()

    if len(left_words) == 1 and len(right_words) > 1:
        suffix = " ".join(right_words[1:])
        return [f"{left} {suffix}", right]
    if len(left_words) > 1 and len(right_words) == 1:
        prefix = " ".join(left_words[:-1])
        return [left, f"{prefix} {right}"]
    if len(left_words) == 1 and len(right_words) == 1:
        return [left, right]

    if left_words[0].lower() == right_words[0].lower():
        prefix = left_words[0]
        return [left, prefix + " " + " ".join(right_words[1:])]
    if left_words[-1].lower() == right_words[-1].lower():
        prefix = " ".join(left_words[:-1])
        return [left, prefix + " " + right_words[-1]]
    return [left, right]


def expand_slashes(text: str) -> list[str]:
    """Expand ``~``-anchored alternation groups and plain slash groups."""
    if "~" in text:
        chunks = [chunk.strip() for chunk in text.split("~")]
        chunks = [chunk for chunk in chunks if chunk]
        groups = [split_alternatives(chunk) for chunk in chunks]
        variants = [" ".join(combination) for combination in itertools.product(*groups)]
        return variants[:MAX_VARIANTS]
    if "/" in text:
        return expand_slash_without_tilde(text)
    return [text]


def normalize_term(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    text = text.replace("~", " ")
    text = re.sub(r"\s+", " ", text).strip()
    text = text.strip(" ,;.:-–—")
    text = re.sub(r"\s+([,;.:])", r"\1", text)
    return text


def is_valid_term(term: str, *, allow_single: bool = False) -> bool:
    if not allow_single and len(term) < 2:
        return False
    if any(char in term for char in "[]{}<>+()"):
        return False
    return any(char.isalpha() for char in term)


def expand_entry(text: str, *, allow_single: bool = False) -> list[str]:
    """Turn one raw list item into concrete, space-preserving terms."""
    results: list[str] = []
    for part in split_top_level(text):
        for parenthesised in expand_parentheses(part):
            for term in expand_slashes(parenthesised):
                normalized = normalize_term(term)
                if is_valid_term(normalized, allow_single=allow_single):
                    results.append(normalized)
    return list(dict.fromkeys(results))


def strip_leading_article(term: str) -> str:
    lowered = term.lower()
    for prefix in ARTICLE_PREFIXES:
        if lowered.startswith(prefix):
            return term[len(prefix) :]
    return term


def is_dummy(term: str, lexicon: Lexicon) -> bool:
    bare = strip_leading_article(term).lower()
    if " " in bare:
        return False
    if bare in lexicon.adjectives or bare in lexicon.nouns:
        return False
    return bare in lexicon.stopwords


def is_spain_only(term: str, lexicon: Lexicon) -> bool:
    bare = strip_leading_article(term).lower()
    tokens = re.findall(r"[a-záéíóúüñ]+", bare)
    for token in tokens:
        if token in lexicon.spain:
            return True
        if token.endswith("es") and token[:-2] in lexicon.spain:
            return True
        if token.endswith("s") and token[:-1] in lexicon.spain:
            return True
    return False


def is_verb_word(word: str) -> bool:
    lowered = word.lower()
    if lowered.endswith("se") and is_verb_word(lowered[:-2]):
        return True
    return lowered.endswith(("ar", "er", "ir", "ír")) and lowered not in NON_VERB_WORDS


def has_strong_nominal_suffix(word: str) -> bool:
    return word.lower().endswith(STRONG_NOUN_SUFFIXES)


def is_adjectival_notion(notion: str) -> bool:
    lowered = notion.lower()
    return any(marker in lowered for marker in ADJECTIVAL_NOTION_MARKERS)


def is_noun_word(word: str, notion: str, lexicon: Lexicon) -> bool:
    lowered = word.lower()
    if lowered in lexicon.stopwords:
        return False
    if is_verb_word(lowered):
        return False
    if lowered.endswith("mente"):
        return False
    if lowered in lexicon.adjectives:
        return False
    if lowered in lexicon.nouns or lowered in lexicon.gender:
        return True
    if is_adjectival_notion(notion):
        return has_strong_nominal_suffix(lowered)
    return True


def lower_first_letter(term: str) -> str:
    if term and term[0].isupper():
        return term[0].lower() + term[1:]
    return term


def is_proper(term: str, lexicon: Lexicon) -> bool:
    """True only when the whole term is a known proper noun.

    A phrase that merely contains one ("comida de Navidad", "dirección de
    Internet") is still a common-noun phrase and needs its article.
    """
    return term.casefold() in lexicon.proper


def is_plural_form(word: str, lexicon: Lexicon) -> bool:
    lowered = word.lower()
    if lowered in SINGULAR_S_WORDS:
        return False
    if lowered.endswith(("ís", "és", "ás", "ós", "ús", "is")):
        return False
    return lowered.endswith("s") and len(lowered) > 2


def singular_candidates(word: str) -> list[str]:
    lowered = word.lower()
    candidates: list[str] = []
    if lowered.endswith("ones"):
        # naciones -> nación, exposiciones -> exposición
        candidates.append(lowered[:-4] + "ón")
    if lowered.endswith("es"):
        candidates.append(lowered[:-2])
    if lowered.endswith("s"):
        candidates.append(lowered[:-1])
    return candidates


def suffix_gender(word: str) -> str | None:
    lowered = word.lower()
    if lowered in {"día", "tranvía", "mapa", "planeta", "problema", "tema", "idioma", "sistema"}:
        return "m"
    if lowered.endswith(("ción", "sión", "gión", "xión")):
        return "f"
    if lowered.endswith(("dad", "tad", "tud", "umbre")):
        return "f"
    if lowered.endswith(("encia", "ancia")):
        return "f"
    if lowered.endswith("anza"):
        return "f"
    if lowered.endswith("ismo") or lowered.endswith("miento"):
        return "m"
    if lowered.endswith(("eza", "ura", "itis", "sis", "grafía", "logía", "ía")):
        return "f"
    if lowered.endswith("o"):
        return "m"
    if lowered.endswith("a"):
        return "f"
    if lowered.endswith("e"):
        return "m"
    return "m"


def guess_genders(word: str, context: str, lexicon: Lexicon) -> list[str]:
    """Return one or more genders, or an empty list when no article is safe.

    ``context`` combines the notion label and the full term, so a sense rule
    can key on either ("policía de tráfico" vs. the bare notion "Sistema de
    transporte").
    """
    lowered = word.lower()

    rule = SENSE_GENDER_RULES.get(lowered)
    if rule is not None:
        context_lower = context.lower()
        for gender, keywords in rule:
            if any(keyword in context_lower for keyword in keywords):
                return [gender]
        return ["m", "f"]

    explicit = lexicon.gender.get(lowered)
    if explicit is not None:
        if explicit == "mf":
            return ["m", "f"]
        return [explicit]

    if is_plural_form(lowered, lexicon):
        for candidate in singular_candidates(lowered):
            candidate_gender = lexicon.gender.get(candidate)
            if candidate_gender is not None:
                if candidate_gender == "mf":
                    return ["m", "f"]
                return [candidate_gender]
        if lowered.endswith("as"):
            return ["f"]
        if lowered.endswith("os"):
            return ["m"]
        if lowered.endswith("es"):
            return ["m"]

    return [suffix_gender(lowered)]


def article_for(gender: str, plural: bool) -> str:
    if gender == "c":
        return "los/las" if plural else "el/la"
    if gender == "mf":
        raise ValueError("mf must be expanded before article selection")
    feminine = gender.startswith("f")
    if plural:
        return "las" if feminine else "los"
    if gender == "f-el":
        return "el"
    return "la" if feminine else "el"


def find_head_noun(term: str, notion: str, lexicon: Lexicon) -> str | None:
    words = term.split()
    for word in words:
        if is_noun_word(word, notion, lexicon):
            return word
    return None


def agree_with_head(term: str, head: str, gender: str, plural: bool, lexicon: Lexicon) -> str:
    """Agree an immediately following adjective with the head noun.

    The source often writes a shared adjective after slash-separated nouns
    ("obra/texto/concurso/revista/premio ~ literario"), or writes a feminine
    adjective for a pair of nouns of different genders ("alimento/comida ~
    pesada/ligera").  Only the word directly after the head is touched, so
    phrases with an intervening preposition are left alone.
    """
    words = term.split()
    try:
        index = words.index(head)
    except ValueError:
        return term
    if index + 1 >= len(words):
        return term

    adjective = words[index + 1]
    lowered = adjective.lower()
    if gender.startswith("f"):
        if plural and lowered.endswith("os") and lowered in lexicon.adjectives:
            words[index + 1] = adjective[:-2] + "as"
        elif not plural and lowered.endswith("o") and lowered in lexicon.adjectives:
            words[index + 1] = adjective[:-1] + "a"
    elif gender == "m":
        if plural and lowered.endswith("as") and (lowered[:-2] + "os") in lexicon.adjectives:
            words[index + 1] = adjective[:-2] + "os"
        elif not plural and lowered.endswith("a") and (lowered[:-1] + "o") in lexicon.adjectives:
            words[index + 1] = adjective[:-1] + "o"
    return " ".join(words)


def add_articles(term: str, notion: str, lexicon: Lexicon) -> list[str]:
    """Attach the definite article to noun terms, or return the term as is."""
    lowered = term.lower()
    if lowered.startswith(ARTICLE_PREFIXES):
        return [term]
    if is_proper(term, lexicon):
        return [term]

    words = term.split()
    first = words[0].lower()
    if first in lexicon.stopwords:
        return [term]
    if is_verb_word(first):
        return [term]

    head = find_head_noun(term, notion, lexicon)
    if head is None:
        return [term]

    plural = is_plural_form(head, lexicon)
    genders = guess_genders(head, f"{notion} {term}", lexicon)
    if not genders:
        return [term]
    if len(genders) == 1:
        term = agree_with_head(term, head, genders[0], plural, lexicon)

    articles: list[str] = []
    if len(words) > 1 and genders == ["m", "f"]:
        # A multiword heteronym such as "guía turístico" or "parte
        # meteorológico" already carries an adjective that agrees with one
        # gender.  Use the common form instead of emitting a mismatched pair.
        articles.append(article_for("c", plural))
    else:
        for gender in genders:
            if gender == "mf":
                articles.extend([article_for("m", plural), article_for("f", plural)])
            else:
                articles.append(article_for(gender, plural))
    articles = list(dict.fromkeys(articles))
    return [f"{article} {term}" for article in articles]


def merge_items(
    items: list[RawItem],
    lexicon: Lexicon,
    *,
    articles: bool,
    spain_filter: bool,
    keep_stopwords: bool,
) -> list[TermRecord]:
    records: dict[str, TermRecord] = {}
    for item in items:
        for term in expand_entry(item.text, allow_single=keep_stopwords):
            if not keep_stopwords and is_dummy(term, lexicon):
                continue
            if spain_filter and is_spain_only(term, lexicon):
                continue
            if not is_proper(term, lexicon):
                term = lower_first_letter(term)
            variants = add_articles(term, item.notion, lexicon) if articles else [term]
            for variant in variants:
                key = variant.casefold()
                record = records.get(key)
                if record is None:
                    record = TermRecord(variant)
                    records[key] = record
                record.add(item)
    return list(records.values())


def add_supplementary_terms(records: list[TermRecord]) -> list[TermRecord]:
    """Merge curated core vocabulary that the thematic source omits."""
    by_key = {record.term.casefold(): record for record in records}
    for term, level, notion in SUPPLEMENTARY_TERMS:
        item = RawItem(term, level, notion, parse_notion_order(notion))
        record = by_key.get(term.casefold())
        if record is None:
            record = TermRecord(term)
            by_key[term.casefold()] = record
        record.add(item)
    return list(by_key.values())


def strip_negated_verbs(records: list[TermRecord]) -> list[TermRecord]:
    """Drop a leading ``no`` before a verb phrase.

    The negation is grammatical, not part of the lexical item: ``no tener
    carácter`` becomes ``tener carácter`` and is then split into its
    components like any other collocation.  A non-verb complement such as
    ``no practicante`` keeps its ``no``.
    """
    by_key = {record.term.casefold(): record for record in records}
    removed: set[str] = set()
    for record in records:
        lowered = record.term.casefold()
        if not lowered.startswith("no "):
            continue
        positive = record.term[3:]
        if not is_verb_word(positive.split(" ", 1)[0]):
            continue
        removed.add(lowered)
        target = by_key.get(positive.casefold())
        if target is None:
            record.term = positive
            by_key[positive.casefold()] = record
            continue
        target.levels.update(record.levels)
        for notion, rank in record.notions.items():
            target.notions[notion] = min(target.notions.get(notion, rank), rank)
    if not removed:
        return records
    return [record for record in records if record.term.casefold() not in removed]


def split_compounds(
    records: list[TermRecord],
    *,
    articles: bool,
    families: Mapping[str, Mapping[str, tuple[str, ...]]] | None = None,
) -> list[TermRecord]:
    """Replace curated semi-duplicate phrases with their headwords.

    Each compound's levels and notion levels are folded into every component,
    and components absent from the inventory are added.  Matching ignores the
    leading article, so the stage also works with ``--no-articles``.
    """
    table = COMPOUND_FAMILIES if families is None else families
    by_key = {record.term.casefold(): record for record in records}

    def display_term(text: str) -> str:
        return text if articles else strip_leading_article(text)

    for frame, slots in table.items():
        for slot, components in slots.items():
            key = display_term(frame + slot).casefold()
            record = by_key.pop(key, None)
            if record is None:
                continue
            for component in components:
                term = display_term(component)
                component_key = term.casefold()
                target = by_key.get(component_key)
                if target is None:
                    target = TermRecord(term)
                    by_key[component_key] = target
                target.levels.update(record.levels)
                for notion, rank in record.notions.items():
                    target.notions[notion] = min(target.notions.get(notion, rank), rank)
    return list(by_key.values())


def _collapse_repeated_de(term: str) -> str:
    """Fix source expansions such as ``la tienda de de deportes``."""
    while re.search(r"\s+de\s+de\s+", term):
        term = re.sub(r"\s+de\s+de\s+", " de ", term)
    return term


def _lower_common_words(chunk: str, lexicon: Lexicon) -> str:
    """Lower-case capitalised common words while keeping proper nouns."""
    words = chunk.split()
    lowered: list[str] = []
    for index, word in enumerate(words):
        if word.casefold() in lexicon.proper:
            lowered.append(word)
        elif index == 0 and word[:1].isupper():
            lowered.append(lower_first_letter(word))
        elif word[:1].isupper():
            lowered.append(word[0].lower() + word[1:])
        else:
            lowered.append(word)
    return " ".join(lowered)


def _noun_component_terms(
    chunk: str,
    notion: str,
    lexicon: Lexicon,
    *,
    articles: bool,
    forced_article: str | None = None,
) -> list[str]:
    """Turn one noun-phrase chunk into standalone terms."""
    chunk = chunk.strip(" ,;.:-–—")
    chunk = re.sub(r"^(?:todo|toda|todos|todas)\s+", "", chunk, flags=re.IGNORECASE)
    if not chunk:
        return []

    lowered = chunk.casefold()
    for prefix in ("el ", "la ", "los ", "las ", "el/la ", "los/las "):
        if lowered.startswith(prefix):
            return [chunk if articles else chunk[len(prefix) :]]
    for prefix, definite in DEFINITE_ARTICLE_FOR.items():
        if lowered.startswith(prefix):
            bare = chunk[len(prefix) :]
            return [definite + bare if articles else bare]

    if not articles:
        return [chunk]
    if is_proper(chunk, lexicon):
        return [chunk]
    if chunk.isupper() and len(chunk) > 1:
        return add_articles(chunk, notion, lexicon)
    word = _lower_common_words(chunk, lexicon)
    if forced_article is not None:
        return [f"{forced_article} {word}"]
    terms = add_articles(word, notion, lexicon)
    if (
        terms == [word]
        and " " not in word
        and not is_verb_word(word)
        and word.casefold() not in lexicon.adjectives
    ):
        # A bare complement in an adjective-heavy notion is still a noun.
        terms = add_articles(word, "", lexicon)
    return terms


def split_noun_compounds(
    records: list[TermRecord],
    lexicon: Lexicon,
    *,
    articles: bool,
) -> list[TermRecord]:
    """Split remaining noun phrases such as ``la tienda de campaña``.

    A term is split at every ``de``/``del`` boundary.  Each chunk becomes a
    term of its own, and the phrase's levels and notion levels are folded into
    it.  Phrases containing a secondary preposition (``en``, ``con``,
    ``para``, ``por``, ``sin``) are kept whole, as are proper names, source
    artifacts, and fixed expressions listed in ``NOUN_COMPOUND_SKIP``.
    """
    skip_stems = {strip_leading_article(term) for term in NOUN_COMPOUND_SKIP}
    # Curated semi-duplicate phrases survive ``--keep-compounds``, so the
    # generic splitter must not re-split them.
    skip_stems.update(
        strip_leading_article(frame + slot).casefold()
        for frame, slots in COMPOUND_FAMILIES.items()
        for slot in slots
    )
    parents: list[TermRecord] = []
    survivors: list[TermRecord] = []
    for record in records:
        lowered = record.term.casefold()
        if articles:
            noun_phrase = lowered.startswith(NOUN_PHRASE_PREFIXES)
        else:
            first = lowered.split()[0] if lowered.split() else ""
            noun_phrase = first not in lexicon.stopwords and is_noun_word(first, "", lexicon)
        candidate = (
            lowered not in NOUN_COMPOUND_SKIP
            and strip_leading_article(lowered) not in skip_stems
            and noun_phrase
            and COMPOUND_DE_RE.search(lowered) is not None
            and SECONDARY_PREPOSITION_RE.search(lowered) is None
        )
        (parents if candidate else survivors).append(record)

    if not parents:
        return records

    by_key = {record.term.casefold(): record for record in survivors}
    canonical: dict[str, str] = {}
    conflicts: set[str] = set()
    for record in survivors:
        bare = strip_leading_article(record.term).casefold()
        previous = canonical.get(bare)
        if previous is not None and previous.casefold() != record.term.casefold():
            conflicts.add(bare)
        else:
            canonical[bare] = record.term

    for record in parents:
        term = _collapse_repeated_de(record.term)
        parts = COMPOUND_DE_RE.split(term)
        chunks: list[tuple[str, str | None]] = []
        for index in range(0, len(parts), 2):
            separator = parts[index - 1] if index > 0 else None
            for piece in LIST_SEPARATOR_RE.split(parts[index]):
                chunks.append((piece, separator))
                separator = None

        notion = ordered_notions(record)[0] if record.notions else ""
        for chunk, separator in chunks:
            forced = "el" if separator == "del" else None
            for component in _noun_component_terms(
                chunk,
                notion,
                lexicon,
                articles=articles,
                forced_article=forced,
            ):
                if not component:
                    continue
                if articles:
                    bare = strip_leading_article(component).casefold()
                    if bare not in conflicts:
                        component = canonical.get(bare, component)
                key = component.casefold()
                target = by_key.get(key)
                if target is None:
                    target = TermRecord(component)
                    by_key[key] = target
                target.levels.update(record.levels)
                for parent_notion, rank in record.notions.items():
                    target.notions[parent_notion] = min(
                        target.notions.get(parent_notion, rank), rank
                    )

    return list(by_key.values())


def _is_adjective_word(word: str, lexicon: Lexicon) -> bool:
    """True for a known adjective, including inflected and apocopated forms."""
    lowered = word.casefold()
    if lowered in IRREGULAR_ADJECTIVES or lowered in lexicon.adjectives:
        return True
    if lowered.endswith("mente"):
        return True
    if lowered.endswith(("as", "os")) and lowered[:-2] + "o" in lexicon.adjectives:
        return True
    if lowered.endswith("a") and lowered[:-1] + "o" in lexicon.adjectives:
        return True
    for candidate in singular_candidates(lowered):
        if candidate in lexicon.adjectives:
            return True
    return False


def _split_article(chunk: str) -> tuple[str | None, str]:
    """Split a leading article off a noun-phrase chunk.

    Indefinite articles are returned as their definite equivalent, because
    components are stored with the definite article.
    """
    lowered = chunk.casefold()
    for prefix in ARTICLE_PREFIXES:
        if lowered.startswith(prefix):
            article = prefix.strip()
            if prefix in DEFINITE_ARTICLE_FOR:
                article = DEFINITE_ARTICLE_FOR[prefix].strip()
            elif article in {"al", "del"}:
                article = "el"
            return article, chunk[len(prefix) :].strip()
    return None, chunk


def _canonical_forms(records: list[TermRecord]) -> tuple[dict[str, str], set[str]]:
    """Map bare single-word forms to their stored, articled spelling."""
    canonical: dict[str, str] = {}
    conflicts: set[str] = set()
    for record in records:
        bare = strip_leading_article(record.term)
        if " " in bare:
            continue
        key = bare.casefold()
        previous = canonical.get(key)
        if previous is not None and previous.casefold() != record.term.casefold():
            conflicts.add(key)
        else:
            canonical[key] = record.term
    return canonical, conflicts


def _modifier_terms(
    word: str,
    notion: str,
    lexicon: Lexicon,
    canonical: Mapping[str, str],
    conflicts: set[str],
) -> list[str]:
    """Emit the trailing word of a noun phrase as its own term."""
    lowered = word.casefold()
    if lowered in PRONOUN_COMPONENTS or lowered in lexicon.stopwords:
        return []
    if lowered in DROPPED_COMPONENTS:
        return []
    word = APOCOPE_FORMS.get(lowered, word)
    lowered = word.casefold()
    if lowered not in conflicts and lowered in canonical:
        return [canonical[lowered]]
    if _is_adjective_word(word, lexicon):
        return [word]
    if lowered in lexicon.nouns or lowered in lexicon.gender:
        return add_articles(word, notion, lexicon)
    # A word directly after a noun is an adjective unless the lexicon says
    # otherwise; "criminalista" and similar are added to the lexicon.
    return [word]


def _head_terms(
    head: str,
    article: str | None,
    notion: str,
    lexicon: Lexicon,
    canonical: Mapping[str, str],
    conflicts: set[str],
) -> list[str]:
    key = head.casefold()
    if key in DROPPED_COMPONENTS:
        return []
    head = APOCOPE_FORMS.get(key, head)
    key = head.casefold()
    if key not in conflicts and key in canonical:
        return [canonical[key]]
    if article is not None:
        if article in {"el", "la"} and is_plural_form(head, lexicon):
            article = "los" if article == "el" else "las"
        return [f"{article} {head}"]
    return add_articles(head, notion, lexicon)


def _chunk_components(
    chunk: str,
    notion: str,
    lexicon: Lexicon,
    *,
    articles: bool,
    canonical: Mapping[str, str],
    conflicts: set[str],
    forced_article: str | None = None,
) -> list[str]:
    """Split one ``de``-separated chunk into a head term and its modifiers."""
    chunk = chunk.strip(" ,;.:-–—")
    tokens = chunk.split()
    while tokens and tokens[0].casefold() in QUANTIFIER_TOKENS | ORDINAL_TOKENS | POSSESSIVE_TOKENS:
        tokens.pop(0)
    if not tokens:
        return []
    chunk = " ".join(tokens)

    article, body = _split_article(chunk)
    if article is None:
        article = forced_article
    body_tokens = body.split()
    while body_tokens and body_tokens[0].casefold() in NUMERAL_TOKENS | ORDINAL_TOKENS:
        body_tokens.pop(0)
    if not body_tokens:
        return []

    if not articles:
        return [
            word
            for word in body_tokens
            if word.casefold() not in PRONOUN_COMPONENTS | ADVERB_COMPONENTS | lexicon.stopwords
        ]

    # An article in the middle marks a phrase with an inverted or
    # prepositional complement ("caducado el pasaporte", "el ataque al
    # corazón"): the part before it is a head noun or a participle.
    for index in range(1, len(body_tokens)):
        if body_tokens[index].casefold() in ARTICLE_TOKENS:
            leading = body_tokens[:index]
            components = []
            if len(leading) == 1 and (
                _is_adjective_word(leading[0], lexicon)
                or leading[0].casefold().endswith(("ado", "ido"))
            ):
                components.extend(
                    _modifier_terms(leading[0], notion, lexicon, canonical, conflicts)
                )
            else:
                components.extend(
                    _chunk_components(
                        " ".join(leading),
                        notion,
                        lexicon,
                        articles=articles,
                        canonical=canonical,
                        conflicts=conflicts,
                        forced_article=article,
                    )
                )
            components.extend(
                _chunk_components(
                    " ".join(body_tokens[index:]),
                    notion,
                    lexicon,
                    articles=articles,
                    canonical=canonical,
                    conflicts=conflicts,
                )
            )
            return components

    # A secondary preposition separates the head from its complement.
    for index in range(1, len(body_tokens)):
        if body_tokens[index].casefold() in PHRASE_PREPOSITIONS:
            components = _chunk_components(
                " ".join(body_tokens[:index]),
                notion,
                lexicon,
                articles=articles,
                canonical=canonical,
                conflicts=conflicts,
                forced_article=article,
            )
            if body_tokens[index + 1 :]:
                components.extend(
                    _chunk_components(
                        " ".join(body_tokens[index + 1 :]),
                        notion,
                        lexicon,
                        articles=articles,
                        canonical=canonical,
                        conflicts=conflicts,
                    )
                )
            return components

    if len(body_tokens) == 1 and body_tokens[0].casefold() in ADVERB_COMPONENTS:
        return []
    if len(body_tokens) == 1:
        if article is not None:
            return _head_terms(body_tokens[0], article, notion, lexicon, canonical, conflicts)
        return _noun_component_terms(body_tokens[0], notion, lexicon, articles=True)

    head_index = 0
    while head_index < len(body_tokens):
        word = body_tokens[head_index].casefold()
        if word in lexicon.nouns or word in lexicon.gender:
            break
        if not _is_adjective_word(body_tokens[head_index], lexicon):
            break
        head_index += 1
    if head_index >= len(body_tokens):
        components = []
        for word in body_tokens:
            components.extend(_modifier_terms(word, notion, lexicon, canonical, conflicts))
        return components

    components = []
    for word in body_tokens[:head_index]:
        components.extend(_modifier_terms(word, notion, lexicon, canonical, conflicts))
    components.extend(
        _head_terms(body_tokens[head_index], article, notion, lexicon, canonical, conflicts)
    )
    for word in body_tokens[head_index + 1 :]:
        components.extend(_modifier_terms(word, notion, lexicon, canonical, conflicts))
    return components


def _noun_phrase_components(
    phrase: str,
    notion: str,
    lexicon: Lexicon,
    *,
    articles: bool,
    canonical: Mapping[str, str],
    conflicts: set[str],
) -> list[str]:
    phrase = _collapse_repeated_de(phrase)
    parts = COMPOUND_DE_RE.split(phrase)
    components: list[str] = []
    for index in range(0, len(parts), 2):
        forced = "el" if index > 0 and parts[index - 1].casefold() == "del" else None
        for piece in LIST_SEPARATOR_RE.split(parts[index]):
            components.extend(
                _chunk_components(
                    piece,
                    notion,
                    lexicon,
                    articles=articles,
                    canonical=canonical,
                    conflicts=conflicts,
                    forced_article=forced,
                )
            )
    return components


def _verb_complement_terms(
    word: str,
    verb: str,
    notion: str,
    lexicon: Lexicon,
    *,
    articles: bool,
    canonical: Mapping[str, str],
    conflicts: set[str],
    prepositional: bool = False,
) -> list[str]:
    lowered = word.casefold()
    if lowered in PRONOUN_COMPONENTS or lowered in lexicon.stopwords:
        return []
    if lowered in ADVERB_COMPONENTS or lowered.endswith(("ando", "iendo")):
        return []
    if not articles:
        return [word]
    if lowered not in conflicts and lowered in canonical:
        return [canonical[lowered]]
    if prepositional or lowered in lexicon.nouns or lowered in lexicon.gender:
        return _noun_component_terms(word, notion, lexicon, articles=True)
    if _is_adjective_word(word, lexicon):
        return [word]
    if verb in ADJECTIVE_COMPLEMENT_VERBS:
        return [word]
    return _noun_component_terms(word, notion, lexicon, articles=True)


def _phrase_components(
    term: str,
    notion: str,
    lexicon: Lexicon,
    *,
    articles: bool,
    canonical: Mapping[str, str],
    conflicts: set[str],
) -> list[str]:
    tokens = term.split()
    verb = tokens[0].casefold()
    if verb in ARTICLE_TOKENS or not is_verb_word(tokens[0]):
        return _noun_phrase_components(
            term,
            notion,
            lexicon,
            articles=articles,
            canonical=canonical,
            conflicts=conflicts,
        )

    components = [tokens[0]]
    rest = tokens[1:]
    # "llevar a cabo una tarea": the particle is part of the verb phrase.
    while len(rest) >= 2 and rest[0].casefold() == "a" and rest[1].casefold() == "cabo":
        rest = rest[2:]
    prepositional = False
    while rest and rest[0].casefold() in PHRASE_PREPOSITIONS:
        rest = rest[1:]
        prepositional = True
    if not rest:
        return components
    if len(rest) == 1:
        components.extend(
            _verb_complement_terms(
                rest[0],
                verb,
                notion,
                lexicon,
                articles=articles,
                canonical=canonical,
                conflicts=conflicts,
                prepositional=prepositional,
            )
        )
        return components
    components.extend(
        _noun_phrase_components(
            " ".join(rest),
            notion,
            lexicon,
            articles=articles,
            canonical=canonical,
            conflicts=conflicts,
        )
    )
    return components


def _is_split_candidate(term: str, lexicon: Lexicon, skip_stems: set[str]) -> bool:
    tokens = term.split()
    if len(tokens) < 2:
        return False
    bare = strip_leading_article(term)
    if " " not in bare:
        return False
    if is_proper(term, lexicon):
        return False
    if any("." in token for token in tokens):
        return False
    bare = bare.casefold()
    # Check the full term too: ``strip_leading_article`` treats the ``al`` in
    # ``al mismo tiempo`` as an article and would otherwise miss the entry.
    if term.casefold() in FIXED_PHRASE_SKIP or bare in FIXED_PHRASE_SKIP or bare in skip_stems:
        return False

    first = tokens[0].casefold()
    if first in ARTICLE_TOKENS:
        return not any(token[:1].isupper() for token in tokens[1:])
    if is_verb_word(tokens[0]):
        return True
    if first in lexicon.stopwords or first in ADVERB_COMPONENTS | NUMERAL_TOKENS:
        return False
    if any(token[:1].isupper() for token in tokens):
        return False
    return True


def split_collocations(
    records: list[TermRecord],
    lexicon: Lexicon,
    *,
    articles: bool,
) -> list[TermRecord]:
    """Split remaining multiword collocations into their component terms.

    Verb phrases keep the verb and split it from its object as a separate
    term, dropping any preposition before the object ("abrir el buzón" ->
    "abrir", "el buzón"; "quedarse sin batería" -> "quedarse", "la batería");
    noun phrases are split at ``de``/``del``,
    after their head ("el abogado criminalista" -> "el abogado",
    "el/la criminalista"), and at a secondary preposition ("la habitación con
    baño" -> "la habitación", "el baño"; "alimento rico en calcio" ->
    "el alimento", "rico", "el calcio").  Each component receives the
    phrase's levels and notion levels.  Fixed expressions and proper names
    stay whole.
    """
    skip_stems = {strip_leading_article(term).casefold() for term in NOUN_COMPOUND_SKIP}
    skip_stems.update(
        strip_leading_article(frame + slot).casefold()
        for frame, slots in COMPOUND_FAMILIES.items()
        for slot in slots
    )

    survivors: list[TermRecord] = []
    parents: list[TermRecord] = []
    for record in records:
        (parents if _is_split_candidate(record.term, lexicon, skip_stems) else survivors).append(
            record
        )
    if not parents:
        return records

    canonical, conflicts = _canonical_forms(survivors)
    by_key = {record.term.casefold(): record for record in survivors}

    for record in parents:
        notion = ordered_notions(record)[0] if record.notions else ""
        for component in _phrase_components(
            record.term,
            notion,
            lexicon,
            articles=articles,
            canonical=canonical,
            conflicts=conflicts,
        ):
            if not component:
                continue
            key = component.casefold()
            target = by_key.get(key)
            if target is None:
                target = TermRecord(component)
                by_key[key] = target
            target.levels.update(record.levels)
            for parent_notion, rank in record.notions.items():
                target.notions[parent_notion] = min(target.notions.get(parent_notion, rank), rank)
    return list(by_key.values())


def _masculine_candidates(term: str) -> list[str]:
    """Return the masculine spellings a feminine adjective could have."""
    lowered = term.casefold()
    if lowered.endswith("esas") and len(lowered) > 4:
        return [term[:-4] + "eses", term[:-2] + "os"]
    if lowered.endswith("esa") and len(lowered) > 3:
        return [term[:-3] + "és", term[:-1] + "o"]
    if lowered.endswith("as") and len(lowered) > 3:
        return [term[:-2] + "os", term[:-2] + "es"]
    if lowered.endswith("a") and len(lowered) > 2:
        return [term[:-1] + "o", term[:-1]]
    return []


def merge_gendered_adjectives(records: list[TermRecord], *, articles: bool) -> list[TermRecord]:
    """Fold feminine adjective variants into their masculine counterpart.

    With articles on, only bare terms are considered because an articled
    term is a noun.  A feminine form is merged only when the same phrase
    also exists in the masculine (``adoptiva`` -> ``adoptivo``,
    ``trabajadora`` -> ``trabajador``); feminine-only adjectives stay as
    they are, since guessing a masculine form for them is not reliable.
    Without articles a noun and an adjective cannot be told apart safely, so
    the stage is skipped.
    """
    if not articles:
        return records
    by_key = {record.term.casefold(): record for record in records}
    merged: set[str] = set()
    for record in records:
        term = record.term
        if strip_leading_article(term) != term:
            continue
        target = None
        for masculine in _masculine_candidates(term):
            candidate = by_key.get(masculine.casefold())
            if candidate is None or candidate is record:
                continue
            if strip_leading_article(candidate.term) != candidate.term:
                continue
            target = candidate
            break
        if target is None:
            continue
        target.levels.update(record.levels)
        for notion, rank in record.notions.items():
            target.notions[notion] = min(target.notions.get(notion, rank), rank)
        merged.add(term.casefold())
    if not merged:
        return records
    return [record for record in records if record.term.casefold() not in merged]


def _feminine_noun_candidates(term: str) -> list[str]:
    """Return the masculine spellings a feminine person noun could have."""
    lowered = term.casefold()
    candidates: list[str] = []
    if lowered.endswith("triz") and len(lowered) > 4:
        candidates.append(term[:-4] + "tor")
    if lowered.endswith("esa") and len(lowered) > 3:
        candidates.append(term[:-3] + "és")
    if lowered.endswith("ina") and len(lowered) > 3:
        candidates.append(term[:-3] + "ín")
    if lowered.endswith("ona") and len(lowered) > 3:
        candidates.append(term[:-3] + "ón")
    if lowered.endswith("ana") and len(lowered) > 3:
        candidates.append(term[:-3] + "án")
    if lowered.endswith("a") and len(lowered) > 2:
        candidates.extend([term[:-1] + "o", term[:-1], term[:-1] + "e"])
    return candidates


def _common_prefix_length(left: str, right: str) -> int:
    length = 0
    for left_char, right_char in zip(left, right, strict=False):
        if left_char != right_char:
            break
        length += 1
    return length


def merge_gendered_nouns(
    records: list[TermRecord], lexicon: Lexicon, *, articles: bool
) -> list[TermRecord]:
    """Fold feminine person nouns into their masculine form.

    ``el veterinario`` + ``la veterinaria`` become
    ``el/la veterinario, -a`` with their levels and notions combined, and
    ``el actor`` + ``la actriz`` become ``el/la actor, -triz``.  Only pairs
    whose two bare forms are marked ``person`` in the lexicon are merged:
    stem-alike inanimates such as ``oliva``/``olivo`` or ``cereza``/``cerezo``
    must stay apart.  Without articles the noun gender is not attached, so the
    stage is skipped.
    """
    if not articles:
        return records
    by_key = {record.term.casefold(): record for record in records}
    merged: set[str] = set()
    for record in records:
        term = record.term
        if not term.lower().startswith("la "):
            continue
        feminine = strip_leading_article(term)
        if " " in feminine or feminine.casefold() not in lexicon.person:
            continue
        target = None
        masculine_form = ""
        for masculine in _feminine_noun_candidates(feminine):
            candidate = by_key.get(("el " + masculine).casefold())
            if candidate is None or candidate is record:
                continue
            if masculine.casefold() not in lexicon.person:
                continue
            target = candidate
            masculine_form = masculine
            break
        if target is None:
            continue
        if masculine_form.casefold().endswith("tor") and feminine.casefold().endswith("triz"):
            prefix = len(masculine_form) - 3
        else:
            prefix = _common_prefix_length(feminine.casefold(), masculine_form.casefold())
        ending = feminine[prefix:]
        if not ending:
            continue
        target.term = f"el/la {masculine_form}, -{ending}"
        target.levels.update(record.levels)
        for notion, rank in record.notions.items():
            target.notions[notion] = min(target.notions.get(notion, rank), rank)
        merged.add(term.casefold())
    if not merged:
        return records
    return [record for record in records if record.term.casefold() not in merged]


def merge_plural_article_variants(records: list[TermRecord]) -> list[TermRecord]:
    """Fold ``los X`` + ``las X`` into ``los/las X``.

    Plural nouns that the source lists under both genders are one entry in
    the study list, with the levels and notions combined (``los pendientes``
    + ``las pendientes`` -> ``los/las pendientes``).
    """
    by_key = {record.term.casefold(): record for record in records}
    merged: set[str] = set()
    for record in records:
        term = record.term
        if not term.casefold().startswith("los "):
            continue
        bare = term[len("los ") :]
        feminine_key = f"las {bare}".casefold()
        counterpart = by_key.get(feminine_key)
        if counterpart is None:
            continue
        record.term = f"los/las {bare}"
        record.levels.update(counterpart.levels)
        for notion, rank in counterpart.notions.items():
            record.notions[notion] = min(record.notions.get(notion, rank), rank)
        merged.add(feminine_key)
    if not merged:
        return records
    return [record for record in records if record.term.casefold() not in merged]


def _fold_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _plural_singular_candidates(word: str) -> list[str]:
    candidates = singular_candidates(word)
    for candidate in list(candidates):
        if candidate.endswith("c"):
            candidates.append(candidate[:-1] + "z")
    return list(dict.fromkeys(candidates))


_GENDERED_SUFFIX_RE = re.compile(r",\s*-[a-záéíóúüñ]+\s*$")


def _strip_gendered_suffix(bare: str) -> str:
    """Drop the ``, -a`` / ``, -triz`` suffix of a merged person noun."""
    return _GENDERED_SUFFIX_RE.sub("", bare)


def _singular_articles_for(plural_article: str) -> list[str]:
    """Singular articles a plural article can fold into.

    ``las`` also matches ``el`` because a feminine noun in stressed ``a`` takes
    ``el`` in the singular (``el agua`` / ``las aguas``).  ``los`` and ``las``
    both match ``el/la``, the stored article of merged gendered person nouns.
    """
    if plural_article == "las":
        return ["la", "el", "el/la"]
    if plural_article == "los":
        return ["el", "el/la"]
    if plural_article in SINGULAR_ARTICLE_FOR:
        return [SINGULAR_ARTICLE_FOR[plural_article]]
    return []


def _plural_target(matches: list[tuple[str, TermRecord]]) -> TermRecord | None:
    """Pick the one singular record a plural term folds into.

    Accent folding can point several stored spellings at a single key, so an
    exact match on the candidate wins.  More than one remaining contender is
    ambiguous and cannot be folded without guessing.
    """
    unique: list[tuple[str, TermRecord]] = []
    for candidate, candidate_record in matches:
        if not any(candidate_record is seen for _, seen in unique):
            unique.append((candidate, candidate_record))
    if len(unique) == 1:
        return unique[0][1]
    exact = []
    for candidate, candidate_record in unique:
        bare = _split_article(candidate_record.term)[1]
        if candidate in (bare, _strip_gendered_suffix(bare)):
            exact.append(candidate_record)
    if len(exact) == 1:
        return exact[0]
    return None


def merge_plural_forms(records: list[TermRecord], lexicon: Lexicon) -> list[TermRecord]:
    """Fold plural terms into their singular counterpart.

    A plural noun or adjective is removed when the singular form is also in
    the list (``abiertos`` -> ``abierto``, ``los amigos`` -> ``el amigo``);
    its levels and notions are added to the singular record.  Plural-only
    entries such as ``los pantalones`` and ``las tijeras`` stay as they are.
    Matching ignores accent placement and resolves the ``-z``/``-c``
    alternation, so ``los autobuses`` finds ``el autobús`` and ``las luces``
    finds ``la luz``.  Feminine nouns that take ``el`` in the singular and
    merged person nouns (``el/la veterinario, -a``) are matched too.
    """
    index: dict[tuple[str, str], list[TermRecord]] = {}
    for record in records:
        article, bare = _split_article(record.term)
        key_article = article or ""
        index.setdefault((_fold_accents(bare), key_article), []).append(record)
        stripped = _strip_gendered_suffix(bare)
        if stripped != bare:
            index.setdefault((_fold_accents(stripped), key_article), []).append(record)

    merged: set[str] = set()
    for record in records:
        article, bare = _split_article(record.term)
        if article is None:
            target_articles = [""]
        else:
            target_articles = _singular_articles_for(article)
            if not target_articles:
                continue
        if not is_plural_form(bare, lexicon):
            continue
        matches: list[tuple[str, TermRecord]] = []
        for candidate in _plural_singular_candidates(bare):
            key = _fold_accents(candidate)
            for target_article in target_articles:
                for candidate_record in index.get((key, target_article), []):
                    if candidate_record is record:
                        continue
                    matches.append((candidate, candidate_record))
        target = _plural_target(matches)
        if target is None:
            continue
        target.levels.update(record.levels)
        for notion, rank in record.notions.items():
            target.notions[notion] = min(target.notions.get(notion, rank), rank)
        merged.add(record.term.casefold())

    if not merged:
        return records
    return [record for record in records if record.term.casefold() not in merged]


def sort_key(record: TermRecord) -> tuple[str, str]:
    bare = strip_leading_article(record.term)
    return (_fold_accents(bare), record.term.casefold())


def ordered_notions(record: TermRecord) -> list[str]:
    return [
        notion
        for notion, _ in sorted(
            record.notions.items(),
            key=lambda pair: (pair[1], parse_notion_order(pair[0]), pair[0]),
        )
    ]


def exclude_terms(records: list[TermRecord]) -> list[TermRecord]:
    """Drop the curated proper names, institutions, and artifacts."""
    return [
        record for record in records if strip_leading_article(record.term) not in EXCLUDED_TERMS
    ]


def write_csv(records: list[TermRecord], stream) -> None:
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(["term", "levels", "notions"])
    for record in sorted(records, key=sort_key):
        level = min(record.levels, key=LEVEL_ORDER.__getitem__)
        writer.writerow([record.term, level, ", ".join(ordered_notions(record))])


def fetch_source(key: str, url: str, cache_dir: Path, *, offline: bool, refresh: bool) -> str:
    cache_path = cache_dir / f"{key}.htm"
    if cache_path.exists() and not refresh:
        cached = cache_path.read_text(encoding="utf-8")
        if len(cached) >= 50000 and "<table" in cached:
            return cached
    if offline:
        raise FileNotFoundError(f"offline mode, but {cache_path} has no usable copy")

    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        html = response.read().decode("utf-8")
    if len(html) < 50000 or "<table" not in html:
        raise ValueError(f"refusing to cache {url}: response does not look like the inventory")
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(html, encoding="utf-8")
    print(f"downloaded {key} -> {cache_path}", file=sys.stderr)
    return html


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Scrape the Instituto Cervantes Plan Curricular vocabulary inventories "
            "(Nociones específicas, A1-A2 and B1-B2) and export merged CSV to stdout."
        )
    )
    parser.add_argument(
        "--out",
        type=Path,
        metavar="PATH",
        help="write CSV to PATH instead of stdout",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=Path.home() / ".cache" / "cervantes-vocab",
        metavar="DIR",
        help="directory for downloaded HTML (default: %(default)s)",
    )
    parser.add_argument(
        "--lexicon",
        type=Path,
        default=DEFAULT_LEXICON,
        metavar="TSV",
        help="word/rule lexicon (default: %(default)s)",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="use only cached HTML; fail if a page is missing",
    )
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="ignore cached HTML and download both pages again",
    )
    parser.add_argument(
        "--no-articles",
        action="store_true",
        help="leave nouns without el/la/los/las",
    )
    parser.add_argument(
        "--no-spain-filter",
        action="store_true",
        help="keep terms listed as Spain-only in the lexicon",
    )
    parser.add_argument(
        "--keep-stopwords",
        action="store_true",
        help="keep dummy function words such as y, o, el, la, no, sí",
    )
    parser.add_argument(
        "--keep-compounds",
        action="store_true",
        help=(
            "keep compound phrases such as 'la ropa de cama' and 'abrir el "
            "buzón' instead of splitting them into their component terms"
        ),
    )
    parser.add_argument(
        "--split-noun-compounds",
        action="store_true",
        help=(
            "also split de-phrases whose proper-name head the default "
            "collocation split leaves whole (e.g. 'la comida de Navidad')"
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        lexicon = load_lexicon(args.lexicon)

        items: list[RawItem] = []
        for key, url in SOURCES.items():
            html = fetch_source(
                key,
                url,
                args.cache_dir,
                offline=args.offline,
                refresh=args.refresh,
            )
            page_items = parse_inventory(html)
            print(f"parsed {len(page_items)} raw items from {key}", file=sys.stderr)
            items.extend(page_items)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    records = merge_items(
        items,
        lexicon,
        articles=not args.no_articles,
        spain_filter=not args.no_spain_filter,
        keep_stopwords=args.keep_stopwords,
    )
    print(f"merged into {len(records)} terms", file=sys.stderr)

    before = len(records)
    records = add_supplementary_terms(records)
    print(f"added supplementary terms: {before} -> {len(records)} terms", file=sys.stderr)

    before = len(records)
    records = strip_negated_verbs(records)
    print(f"stripped negated verbs: {before} -> {len(records)} terms", file=sys.stderr)

    before = len(records)
    records = [
        record
        for record in records
        if strip_leading_article(record.term).casefold() not in DROP_TERMS
    ]
    if len(records) != before:
        print(f"dropped source artifacts: {before} -> {len(records)} terms", file=sys.stderr)

    if not args.keep_compounds:
        before = len(records)
        records = split_compounds(records, articles=not args.no_articles)
        print(f"split compounds: {before} -> {len(records)} terms", file=sys.stderr)
        before = len(records)
        records = split_collocations(records, lexicon, articles=not args.no_articles)
        print(f"split collocations: {before} -> {len(records)} terms", file=sys.stderr)

    if args.split_noun_compounds:
        before = len(records)
        records = split_noun_compounds(records, lexicon, articles=not args.no_articles)
        print(f"split noun compounds: {before} -> {len(records)} terms", file=sys.stderr)

    before = len(records)
    records = merge_gendered_adjectives(records, articles=not args.no_articles)
    print(f"merged gendered adjectives: {before} -> {len(records)} terms", file=sys.stderr)

    before = len(records)
    records = merge_gendered_nouns(records, lexicon, articles=not args.no_articles)
    print(f"merged gendered nouns: {before} -> {len(records)} terms", file=sys.stderr)

    before = len(records)
    records = merge_plural_article_variants(records)
    print(f"merged plural article variants: {before} -> {len(records)} terms", file=sys.stderr)

    before = len(records)
    records = exclude_terms(records)
    if len(records) != before:
        print(
            f"excluded proper names and artifacts: {before} -> {len(records)} terms",
            file=sys.stderr,
        )

    before = len(records)
    records = merge_plural_forms(records, lexicon)
    print(f"folded plural forms: {before} -> {len(records)} terms", file=sys.stderr)

    try:
        if args.out is None or str(args.out) == "-":
            write_csv(records, sys.stdout)
            return 0

        with args.out.open("w", encoding="utf-8", newline="") as handle:
            write_csv(records, handle)
        print(f"wrote {len(records)} terms to {args.out}", file=sys.stderr)
        return 0
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
