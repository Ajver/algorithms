"""Przygotowanie danych do laboratorium z RDF, OWL i SPARQL (rdflib, owlrl).

Pliki w katalogu data/ są dostarczane razem z instrukcją, więc uruchamianie tego skryptu
NIE jest potrzebne do wykonania instrukcji ani zadań. Skrypt dokumentuje sposób
przygotowania danych i pozwala je odtworzyć; jego uruchomienie NADPISUJE dostarczone pliki,
a ponieważ Wikidata zmienia się z dnia na dzień, wyniki mogą się wtedy nieco różnić
od podanych w instrukcji (opcja --keep-existing pobiera tylko brakujące pliki).

Wszystkie dane pochodzą z Wikidata (https://www.wikidata.org, licencja CC0) i są pobierane
z publicznego punktu dostępowego SPARQL (Wikidata Query Service):

  * data/wikidata_subset.nt (pobrany 28.10.2026, ten sam plik co w przykładach z wykładu)
    -- wycinek grafu: państwa suwerenne, miasta powyżej 100 tys. mieszkańców, laureaci
    Nagrody Nobla, jawne „brak wartości” (no value) oraz „różny od” (P1889) dla miast,
    z angielskimi etykietami i opisami,
  * data/wikidata_statements.nt (pobrany 1.12.2026) -- pełne zdania (statements) o
    otrzymaniu Nagrody Nobla, z kwalifikatorami: data (P585), wspólnie z (P1706)
    i uzasadnienie (P6208, po angielsku),
  * data/wikidata_classes.nt (1.12.2026) -- typy (P31) laureatów oraz hierarchia klas
    (P279) nad tymi typami i nad klasami miasto, państwo suwerenne i Nagroda Nobla,
  * data/wikidata_properties.nt (1.12.2026) -- opisy użytych właściwości Wikidata: powiązania
    z prefiksami wdt:/p:/ps:/pq:/wdno:, typ wartości, klasy właściwości (P31), właściwości
    odwrotne (P1696), nadwłaściwości (P1647) i rodzaje ograniczeń (P2302),
  * data/wikidata_countries.nt (1.12.2026) -- kody ISO 3166-1 alfa-2 (P297) państw
    suwerennych i stwierdzenia „stolica (czego)” (P1376) wskazujące te państwa,
  * data/wikidata_labels_pl.nt (1.12.2026) -- polskie etykiety wszystkich elementów
    i właściwości występujących w pozostałych plikach.

Skrypt pobiera łącznie kilkanaście MB, zadając kilkadziesiąt niewielkich zapytań.
Uruchomienie: python prepare_data.py [--keep-existing]
"""

import argparse
import time
from pathlib import Path

import requests
from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import RDFS

ENDPOINT = "https://query.wikidata.org/sparql"
USER_AGENT = "IW-course-demo/0.1 (educational knowledge-graph example)"
DATA = Path(__file__).parent / "data"

WD = Namespace("http://www.wikidata.org/entity/")
SCHEMA = Namespace("http://schema.org/")

PREFIXES = """
PREFIX wd:       <http://www.wikidata.org/entity/>
PREFIX wdt:      <http://www.wikidata.org/prop/direct/>
PREFIX wdno:     <http://www.wikidata.org/prop/novalue/>
PREFIX p:        <http://www.wikidata.org/prop/>
PREFIX ps:       <http://www.wikidata.org/prop/statement/>
PREFIX pq:       <http://www.wikidata.org/prop/qualifier/>
PREFIX wikibase: <http://wikiba.se/ontology#>
PREFIX bd:       <http://www.bigdata.com/rdf#>
PREFIX rdfs:     <http://www.w3.org/2000/01/rdf-schema#>
PREFIX schema:   <http://schema.org/>
"""

NOBEL_PRIZES = {
    "physics": "Q38104", "chemistry": "Q44585", "medicine": "Q80061",
    "literature": "Q37922", "peace": "Q35637", "economics": "Q47170",
}
PRIZE_VALUES = " ".join(f"wd:{q}" for q in NOBEL_PRIZES.values())


# --------------------------------------------------------------------------------------
# Komunikacja z Wikidata Query Service
# --------------------------------------------------------------------------------------

def sparql(query: str, accept: str, retries: int = 6) -> requests.Response:
    """Wysyła zapytanie; nagłówek Accept wybiera format wyniku (N-Triples lub JSON)."""
    for attempt in range(retries):
        r = requests.post(ENDPOINT, data={"query": PREFIXES + query},
                          headers={"User-Agent": USER_AGENT, "Accept": accept}, timeout=300)
        transient = r.status_code == 429 or r.status_code >= 500
        if not transient or attempt == retries - 1:
            r.raise_for_status()
            return r
        time.sleep(10 * (attempt + 1))  # serwer bywa przeciążony (429/502/503/504)


def construct(query: str) -> Graph:
    g = Graph()
    g.parse(data=sparql(query, "application/n-triples").text, format="nt")
    return g


def select(query: str) -> list[dict]:
    rows = sparql(query, "application/sparql-results+json").json()["results"]["bindings"]
    return [{k: v["value"] for k, v in row.items()} for row in rows]


def entities_of(g: Graph) -> set[str]:
    """Identyfikatory elementów (Q...) i właściwości (P...) Wikidata występujące w grafie."""
    return {str(t).removeprefix(str(WD)) for t in g.all_nodes()
            if isinstance(t, URIRef) and t.startswith(str(WD))
            and str(t).removeprefix(str(WD))[:1] in "QP"
            and "/" not in str(t).removeprefix(str(WD))}


def batches(items, size=400):
    items = sorted(items)
    for i in range(0, len(items), size):
        yield items[i:i + size]


# Etykiety wielu osób są zapisane tylko w kodzie języka "mul" (nazwa niezależna od języka),
# więc zwykły filtr lang(?l) = "en" pominąłby np. Marię Skłodowską-Curie. Usługa etykiet
# (rozszerzenie SPARQL specyficzne dla Wikidata) sama wybiera etykietę zastępczą.
LABEL_QUERY = """
    SELECT ?item ?itemLabel ?itemDescription WHERE {{
      VALUES ?item {{ {items} }}
      SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en,mul". }}
    }}
"""


def english_labels(entities: set[str]) -> Graph:
    """Etykiety (en, w razie braku mul) i opisy (en) jak w pliku wikidata_subset.nt."""
    g = Graph()
    for chunk in batches(entities):
        for row in select(LABEL_QUERY.format(items=" ".join(f"wd:{e}" for e in chunk))):
            item = URIRef(row["item"])
            if row["itemLabel"] != item.removeprefix(str(WD)):  # bez etykiety usługa zwraca identyfikator
                g.add((item, RDFS.label, Literal(row["itemLabel"], lang="en")))
            if "itemDescription" in row:
                g.add((item, SCHEMA.description, Literal(row["itemDescription"], lang="en")))
    return g


def polish_labels(entities: set[str]) -> Graph:
    """Polskie etykiety zapisane w Wikidata (bez etykiet zastępczych)."""
    g = Graph()
    for chunk in batches(entities):
        query = f"""SELECT ?item ?label WHERE {{
            VALUES ?item {{ {" ".join(f"wd:{e}" for e in chunk)} }}
            ?item rdfs:label ?label FILTER(lang(?label) = "pl") }}"""
        for row in select(query):
            g.add((URIRef(row["item"]), RDFS.label, Literal(row["label"], lang="pl")))
    return g


# --------------------------------------------------------------------------------------
# 1. Wycinek podstawowy: państwa, miasta, laureaci (wikidata_subset.nt)
# --------------------------------------------------------------------------------------

# CONSTRUCT zwraca trójki zamiast tabeli, więc wynik można od razu zapisać jako plik RDF.
# Szablon nie musi kopiować danych dosłownie: każde miasto (duże miasto, miasto portowe, ...)
# jest zapisywane lokalnie po prostu jako „wdt:P31 wd:Q515”, co upraszcza zapytania.
# Q3624078 = państwo suwerenne, Q515 = miasto, Q7191 = Nagroda Nobla.
BASE_QUERIES = {
    "countries": """
        CONSTRUCT {
          ?c wdt:P31 wd:Q3624078 ; wdt:P36 ?cap ; wdt:P30 ?cont ; wdt:P47 ?nb ;
             wdt:P1082 ?pop ; wdt:P37 ?lang .
        } WHERE {
          ?c wdt:P31 wd:Q3624078 .
          FILTER NOT EXISTS { ?c wdt:P576 [] }          # nadal istnieje
          OPTIONAL { ?c wdt:P36 ?cap }
          OPTIONAL { ?c wdt:P30 ?cont }
          OPTIONAL { ?c wdt:P47 ?nb . ?nb wdt:P31 wd:Q3624078 }
          OPTIONAL { ?c wdt:P1082 ?pop }
          OPTIONAL { ?c wdt:P37 ?lang }
        }
    """,
    "cities": """
        CONSTRUCT {
          ?city wdt:P31 wd:Q515 ; wdt:P17 ?country ; wdt:P1082 ?pop ; wdt:P625 ?coord ;
                wdt:P30 ?cont .
        } WHERE {
          ?city wdt:P31/wdt:P279? wd:Q515 ; wdt:P1082 ?pop ; wdt:P17 ?country .
          FILTER(?pop > 100000)
          OPTIONAL { ?city wdt:P625 ?coord }
          OPTIONAL { ?city wdt:P30 ?cont }
        }
    """,
    # „Brak wartości” (np. Islandia nie ma granicy lądowej) Wikidata eksportuje jako trójkę
    # wd:Q189 a wdno:P47 . Klasa wdno:P47 dostaje etykietę właściwości. Pomijamy zdania
    # o identyfikatorach zewnętrznych („nie ma identyfikatora GND” itp.).
    "countries-novalue": """
        CONSTRUCT {
          ?c a ?nv . ?nv rdfs:label ?pl .
        } WHERE {
          ?c wdt:P31 wd:Q3624078 .
          FILTER NOT EXISTS { ?c wdt:P576 [] }
          ?c a ?nv .
          ?prop wikibase:novalue ?nv ; rdfs:label ?pl FILTER(lang(?pl) = "en")
          ?prop wikibase:propertyType ?t FILTER(?t != wikibase:ExternalId)
        }
    """,
    # „różny od” (P1889) rozróżnia łatwe do pomylenia elementy, np. London (Anglia)
    # i London (Ontario).
    "cities-different-from": """
        CONSTRUCT { ?city wdt:P1889 ?other . } WHERE {
          ?city wdt:P31/wdt:P279? wd:Q515 ; wdt:P1082 ?pop .
          FILTER(?pop > 100000)
          ?city wdt:P1889 ?other .
        }
    """,
}

# Jedno zapytanie na nagrodę: zapytanie o wszystkie nagrody naraz trwało ok. 35 s, blisko
# limitu 60 s. Nagroda z ekonomii (Q47170) nie jest w Wikidata podklasą Q7191; lokalnie
# dopisujemy tę trójkę, żeby „?prize wdt:P279 wd:Q7191” obejmowało wszystkie sześć nagród.
NOBEL_QUERY = """
        CONSTRUCT {{
          wd:{prize} wdt:P279 wd:Q7191 .
          ?p wdt:P166 ?award ; wdt:P19 ?birth ; wdt:P569 ?dob ; wdt:P27 ?cit ;
             wdt:P69 ?uni ; wdt:P106 ?occ ; wdt:P21 ?sex .
          ?birth wdt:P17 ?bc .
        }} WHERE {{
          ?p wdt:P166 wd:{prize} .
          OPTIONAL {{ ?p wdt:P166 ?award }}
          OPTIONAL {{ ?p wdt:P19 ?birth . OPTIONAL {{ ?birth wdt:P17 ?bc }} }}
          OPTIONAL {{ ?p wdt:P569 ?dob }}
          OPTIONAL {{ ?p wdt:P27 ?cit }}
          OPTIONAL {{ ?p wdt:P69 ?uni }}
          OPTIONAL {{ ?p wdt:P106 ?occ }}
          OPTIONAL {{ ?p wdt:P21 ?sex }}
        }}
"""
for _name, _q in NOBEL_PRIZES.items():
    BASE_QUERIES[f"nobel-{_name}"] = NOBEL_QUERY.format(prize=_q)

# Małżonkowie: znani oraz jawne „brak małżonka” (wdno:P26).
BASE_QUERIES["nobel-spouses"] = f"""
        CONSTRUCT {{ ?p wdt:P26 ?s . ?p a ?nv . }} WHERE {{
          VALUES ?prize {{ {PRIZE_VALUES} }}
          ?p wdt:P166 ?prize .
          {{ ?p wdt:P26 ?s }} UNION {{ ?p a wdno:P26 BIND(wdno:P26 AS ?nv) }}
        }}
"""


def download_base() -> Graph:
    g = Graph()
    for name, query in BASE_QUERIES.items():
        print(f"    {name} ...", flush=True)
        g += construct(query)
    g += english_labels(entities_of(g))
    return g


# --------------------------------------------------------------------------------------
# 2. Zdania z kwalifikatorami (wikidata_statements.nt)
# --------------------------------------------------------------------------------------

# Prefiks wdt: daje tylko wartości o najlepszej randze, bez kwalifikatorów. Pełne zdanie
# jest osobnym węzłem (zreifikowaną relacją): osoba -p:P166-> zdanie -ps:P166-> nagroda,
# a kwalifikatory pq:... są właściwościami zdania.
STATEMENTS_QUERY = f"""
    CONSTRUCT {{
      ?p p:P166 ?st .
      ?st ps:P166 ?prize ; wikibase:rank ?rank ; pq:P585 ?time ; pq:P1706 ?with ; pq:P6208 ?why .
    }} WHERE {{
      VALUES ?prize {{ {PRIZE_VALUES} }}
      ?p p:P166 ?st . ?st ps:P166 ?prize ; wikibase:rank ?rank .
      OPTIONAL {{ ?st pq:P585 ?time }}
      OPTIONAL {{ ?st pq:P1706 ?with }}
      OPTIONAL {{ ?st pq:P6208 ?why FILTER(lang(?why) = "en") }}
    }}
"""


def download_statements() -> Graph:
    return construct(STATEMENTS_QUERY)


# --------------------------------------------------------------------------------------
# 3. Typy laureatów i hierarchia klas (wikidata_classes.nt)
# --------------------------------------------------------------------------------------

LAUREATE_TYPES_QUERY = f"""
    CONSTRUCT {{ ?p wdt:P31 ?t }} WHERE {{
      VALUES ?prize {{ {PRIZE_VALUES} }}
      ?p wdt:P166 ?prize ; wdt:P31 ?t .
    }}
"""


def download_classes() -> Graph:
    g = construct(LAUREATE_TYPES_QUERY)
    # Hierarchię nad tymi klasami pobieramy poziomami (przeszukiwanie wszerz). Jedno zapytanie
    # ze ścieżką „?t wdt:P279* ?a . ?a wdt:P279 ?b” przekraczało limit czasu serwera,
    # a kilka zapytań o bezpośrednie nadklasy trwa ułamek sekundy.
    start = {str(t).removeprefix(str(WD)) for t in g.objects()}
    start |= {"Q515", "Q3624078", "Q7191", *NOBEL_PRIZES.values()}
    seen, frontier, level = set(start), set(start), 0
    while frontier:
        level += 1
        new = set()
        for chunk in batches(frontier):
            rows = select(f"""SELECT ?a ?b WHERE {{
                VALUES ?a {{ {" ".join(f"wd:{c}" for c in chunk)} }} ?a wdt:P279 ?b }}""")
            for row in rows:
                a, b = URIRef(row["a"]), URIRef(row["b"])
                g.add((a, URIRef("http://www.wikidata.org/prop/direct/P279"), b))
                bid = b.removeprefix(str(WD))
                if bid not in seen:
                    new.add(bid)
        seen |= new
        frontier = new
        print(f"    poziom {level}: {len(new)} nowych klas", flush=True)
    g += english_labels(entities_of(g) - entities_of(base_graph()))
    return g


# --------------------------------------------------------------------------------------
# 4. Opisy właściwości (wikidata_properties.nt)
# --------------------------------------------------------------------------------------

PROPERTIES = ["P17", "P19", "P21", "P26", "P27", "P30", "P31", "P36", "P37", "P47", "P69",
              "P106", "P166", "P279", "P297", "P569", "P585", "P625", "P1082", "P1376",
              "P1706", "P1889", "P6208"]

# Powiązanie elementu-właściwości wd:Pxx z jej wersjami w różnych prefiksach: wdt:Pxx (wartości
# „prawdziwe”), p:Pxx (zdanie), ps:Pxx (wartość zdania), pq:Pxx (kwalifikator), wdno:Pxx
# („brak wartości”) oraz typ wartości (np. wikibase:WikibaseItem, wikibase:Time).
PROPERTY_LINKS_QUERY = """
    CONSTRUCT {{
      ?prop wikibase:directClaim ?wdt ; wikibase:claim ?claim ; wikibase:statementProperty ?ps ;
            wikibase:qualifier ?pq ; wikibase:novalue ?nv ; wikibase:propertyType ?type .
    }} WHERE {{
      VALUES ?prop {{ {props} }}
      ?prop wikibase:directClaim ?wdt ; wikibase:claim ?claim ; wikibase:statementProperty ?ps ;
            wikibase:qualifier ?pq ; wikibase:novalue ?nv ; wikibase:propertyType ?type .
    }}
"""

# Metadane właściwości zapisane w samej Wikidata: klasy właściwości (P31, np. „właściwość
# symetryczna”), właściwość odwrotna (P1696), nadwłaściwość (P1647) i rodzaje ograniczeń
# (P2302, np. „ograniczenie do jednej wartości”). Ograniczenia mają też kwalifikatory
# (np. wymaganą klasę), których tu nie pobieramy.
PROPERTY_META_QUERY = """
    CONSTRUCT {{ ?prop ?rel ?value }} WHERE {{
      VALUES ?prop {{ {props} }}
      VALUES ?rel {{ wdt:P31 wdt:P1696 wdt:P1647 wdt:P2302 }}
      ?prop ?rel ?value .
    }}
"""


def download_properties() -> Graph:
    props = " ".join(f"wd:{p}" for p in PROPERTIES)
    g = construct(PROPERTY_META_QUERY.format(props=props))
    related = {str(o).removeprefix(str(WD)) for o in g.objects()
               if str(o).removeprefix(str(WD)).startswith("P")}
    all_props = " ".join(f"wd:{p}" for p in sorted(set(PROPERTIES) | related))
    g += construct(PROPERTY_LINKS_QUERY.format(props=all_props))
    g += english_labels(entities_of(g))
    return g


# --------------------------------------------------------------------------------------
# 5. Kody ISO państw i „stolica (czego)” (wikidata_countries.nt)
# --------------------------------------------------------------------------------------

COUNTRIES_QUERY = """
    CONSTRUCT { ?c wdt:P297 ?iso . ?city wdt:P1376 ?c . } WHERE {
      ?c wdt:P31 wd:Q3624078 .
      FILTER NOT EXISTS { ?c wdt:P576 [] }
      { ?c wdt:P297 ?iso } UNION { ?city wdt:P1376 ?c }
    }
"""


def download_countries() -> Graph:
    g = construct(COUNTRIES_QUERY)
    g += english_labels(entities_of(g) - entities_of(base_graph()))
    return g


# --------------------------------------------------------------------------------------

FILES = {
    "wikidata_subset.nt": download_base,
    "wikidata_statements.nt": download_statements,
    "wikidata_classes.nt": download_classes,
    "wikidata_properties.nt": download_properties,
    "wikidata_countries.nt": download_countries,
}
LABELS_PL = "wikidata_labels_pl.nt"


def base_graph() -> Graph:
    g = Graph()
    g.parse(DATA / "wikidata_subset.nt", format="nt")
    return g


def save(g: Graph, name: str) -> None:
    path = DATA / name
    g.serialize(path, format="nt", encoding="utf-8")
    print(f"  zapisano {path} ({len(g)} trójek, {path.stat().st_size / 1e6:.2f} MB)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--keep-existing", action="store_true",
                        help="nie pobieraj ponownie plików, które już istnieją")
    args = parser.parse_args()
    DATA.mkdir(exist_ok=True)

    for name, download in FILES.items():
        if args.keep_existing and (DATA / name).exists():
            print(f"{name}: istnieje, pomijam")
            continue
        print(f"{name}: pobieranie ...", flush=True)
        t0 = time.time()
        save(download(), name)
        print(f"  ({time.time() - t0:.0f} s)")

    if not (args.keep_existing and (DATA / LABELS_PL).exists()):
        print(f"{LABELS_PL}: pobieranie ...", flush=True)
        everything = Graph()
        for name in FILES:
            everything.parse(DATA / name, format="nt")
        save(polish_labels(entities_of(everything)), LABELS_PL)


if __name__ == "__main__":
    main()
