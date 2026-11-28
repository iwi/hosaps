"""A small but complete database for question-engine tests: 8 matched films with
directors, casts with characters, and a few Wikidata-style facts."""

from app.matching.service import apply_match
from app.metadata.models import Credit, Fact, FilmDetails, Image, PersonRef
from app.metadata.service import persist_tmdb_details, persist_wikidata_facts
from tests.conftest import cand
from tests.test_matching import film_id, import_watched

FILMS = [
    # title, year, tmdb id, director, (actor, character) x4, colour
    ("Stalker", 1979, 1398, ("Andrei Tarkovsky", 1), [("Aleksandr Kaydanovskiy", "Stalker"), ("Anatoliy Solonitsyn", "Writer"), ("Nikolay Grinko", "Professor"), ("Alisa Freyndlikh", "Stalker's Wife")], "color"),
    ("Solaris", 1972, 593, ("Andrei Tarkovsky", 1), [("Donatas Banionis", "Kris Kelvin"), ("Natalya Bondarchuk", "Hari"), ("Jüri Järvet", "Dr. Snaut"), ("Anatoliy Solonitsyn", "Dr. Sartorius")], "color"),
    ("Mirror", 1975, 1396, ("Andrei Tarkovsky", 1), [("Margarita Terekhova", "Maria"), ("Ignat Daniltsev", "Ignat"), ("Larisa Tarkovskaya", "Nadezhda"), ("Alla Demidova", "Lisa")], "color"),
    ("Persona", 1966, 797, ("Ingmar Bergman", 2), [("Bibi Andersson", "Alma"), ("Liv Ullmann", "Elisabet Vogler"), ("Margaretha Krook", "Doctor Lakaren"), ("Gunnar Björnstrand", "Mr. Vogler")], "black-and-white"),
    ("Vertigo", 1958, 426, ("Alfred Hitchcock", 3), [("James Stewart", "Scottie Ferguson"), ("Kim Novak", "Madeleine Elster"), ("Barbara Bel Geddes", "Midge Wood"), ("Tom Helmore", "Gavin Elster")], "color"),
    ("Chinatown", 1974, 829, ("Roman Polanski", 4), [("Jack Nicholson", "J.J. Gittes"), ("Faye Dunaway", "Evelyn Mulwray"), ("John Huston", "Noah Cross"), ("Perry Lopez", "Escobar")], "color"),
    ("Ran", 1985, 11645, ("Akira Kurosawa", 5), [("Tatsuya Nakadai", "Lord Hidetora Ichimonji"), ("Akira Terao", "Taro Takatora Ichimonji"), ("Jinpachi Nezu", "Jiro Masatora Ichimonji"), ("Daisuke Ryu", "Saburo Naotora Ichimonji")], "color"),
    ("Paris, Texas", 1984, 655, ("Wim Wenders", 6), [("Harry Dean Stanton", "Travis Henderson"), ("Nastassja Kinski", "Jane Henderson"), ("Dean Stockwell", "Walt Henderson"), ("Aurore Clément", "Anne Henderson")], "color"),
]


def build(db, user_id) -> dict[str, int]:
    rows = "".join(f'2020-01-01,"{t}",{y},https://boxd.it/{i}\n' for i, (t, y, *_rest) in enumerate(FILMS))
    import_watched(db, user_id, rows)
    ids = {}
    person = 100
    for title, year, tmdb, (director, did), cast, colour in FILMS:
        fid = film_id(db, title)
        ids[title] = fid
        apply_match(db, fid, cand(tmdb, title, year), status="matched", confidence=1.0)
        credits = [Credit(PersonRef("tmdb", f"d{did}", director, profile_path=f"/d{did}.jpg"), "crew", "Directing", "Director")]
        for order, (actor, character) in enumerate(cast):
            person += 1
            pid = "solonitsyn" if actor == "Anatoliy Solonitsyn" else str(person)
            credits.append(Credit(PersonRef("tmdb", pid, actor, profile_path=f"/p{pid}.jpg"), "cast",
                                  character=character, billing_order=order))
        persist_tmdb_details(db, fid, FilmDetails(
            source="tmdb", external_id=str(tmdb), credits=credits,
            facts=[Fact("runtime", value_text=f"{100 + tmdb % 60} min", value_num=100 + tmdb % 60)],
            images=[Image("backdrop", f"/still-{tmdb}.jpg"), Image("poster", f"/poster-{tmdb}.jpg")],
        ))
        persist_wikidata_facts(db, fid, [Fact("color", value_text=colour, confidence=0.85)])
    return ids
