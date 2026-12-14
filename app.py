"""Загрузка графа дружбы и поиск знакомых в Neo4j."""

import argparse
import json
import os
import sys
from pathlib import Path

from neo4j import GraphDatabase
from neo4j.exceptions import DriverError, Neo4jError


DATA_DIR = Path(__file__).resolve().parent / "data"
MAX_INTEGER = (1 << 63) - 1

PEOPLE_CONSTRAINT = """
CREATE CONSTRAINT person_id_unique IF NOT EXISTS
FOR (person:Person) REQUIRE person.id IS UNIQUE
"""

FRIENDSHIP_CONSTRAINT = """
CREATE CONSTRAINT friend_pair_unique IF NOT EXISTS
FOR ()-[friendship:Friend]-() REQUIRE friendship.pair_key IS UNIQUE
"""

SAVE_PEOPLE = """
UNWIND $people AS row
WITH row ORDER BY row.id
MERGE (person:Person {id: row.id})
SET person.name = row.name, person.interests = row.interests
"""

SAVE_FRIENDSHIPS = """
UNWIND $friendships AS pair
WITH pair ORDER BY pair.left, pair.right
MATCH (left:Person {id: pair.left}), (right:Person {id: pair.right})
MERGE (left)-[:Friend {pair_key: toString(pair.left) + ':' + toString(pair.right)}]->(right)
"""

COUNTS = """
MATCH (person:Person)
WITH count(person) AS people
OPTIONAL MATCH (:Person)-[friendship:Friend]->(:Person)
RETURN people, count(friendship) AS friendships
"""

FRIENDS = """
MATCH (:Person {id: $person_id})-[:Friend]-(friend:Person)
RETURN DISTINCT friend.id AS id, friend.name AS name
ORDER BY name, id
"""

COMMON_FRIENDS = """
MATCH (:Person {id: $first_id})-[:Friend]-(mutual:Person)
MATCH (mutual)-[:Friend]-(:Person {id: $second_id})
RETURN DISTINCT mutual.id AS id, mutual.name AS name
ORDER BY name, id
"""

# Кандидаты: одна промежуточная вершина, без прямого ребра и саморекомендации.
TWO_HOP_CANDIDATES = """
MATCH (source:Person {id: $person_id})-[:Friend]-(mutual:Person)-[:Friend]-(candidate:Person)
WHERE candidate <> source
  AND NOT EXISTS { MATCH (source)-[:Friend]-(candidate) }
"""

TWO_HOPS = TWO_HOP_CANDIDATES + """
RETURN DISTINCT candidate.id AS id, candidate.name AS name
ORDER BY name, id
"""

RECOMMENDATIONS = TWO_HOP_CANDIDATES + """
WITH DISTINCT candidate, mutual
ORDER BY mutual.name, mutual.id
WITH candidate, collect(mutual.name) AS mutual_friends
RETURN candidate.id AS id, candidate.name AS name,
       size(mutual_friends) AS mutual_count, mutual_friends
ORDER BY mutual_count DESC, name, id
LIMIT $limit
"""


def _valid_id(value):
    return type(value) is int and 1 <= value <= MAX_INTEGER


def read_dataset(data_dir):
    """Проверяет JSON и возвращает пары в каноническом порядке."""
    people = json.loads((data_dir / "people.json").read_text(encoding="utf-8"))
    raw_pairs = json.loads((data_dir / "friendships.json").read_text(encoding="utf-8"))
    if not isinstance(people, list) or not isinstance(raw_pairs, list):
        raise ValueError("Оба файла должны содержать массив JSON.")

    known_ids = set()
    for index, person in enumerate(people, start=1):
        if not isinstance(person, dict) or not _valid_id(person.get("id")):
            raise ValueError(f"Запись пользователя №{index}: требуется положительный целочисленный id.")
        person_id = person["id"]
        if person_id in known_ids:
            raise ValueError(f"Повторяющийся id пользователя: {person_id}.")
        name, interests = person.get("name"), person.get("interests")
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"Пользователь {person_id}: требуется непустое имя.")
        if not isinstance(interests, list) or not all(
            isinstance(interest, str) and interest.strip() for interest in interests
        ):
            raise ValueError(f"Пользователь {person_id}: interests должен быть списком строк.")
        known_ids.add(person_id)

    pairs = set()
    for index, pair in enumerate(raw_pairs, start=1):
        if not isinstance(pair, list) or len(pair) != 2 or not all(map(_valid_id, pair)):
            raise ValueError(f"Пара №{index}: требуется два целочисленных id.")
        first, second = pair
        if first not in known_ids or second not in known_ids:
            raise ValueError(f"Пара №{index} содержит неизвестный id: {first}, {second}.")
        if first != second:
            left, right = sorted((first, second))
            pairs.add((left, right))

    friendships = [{"left": left, "right": right} for left, right in sorted(pairs)]
    return people, friendships


def _write_graph(tx, people, friendships):
    created_people = tx.run(SAVE_PEOPLE, people=people).consume().counters.nodes_created
    created_friendships = tx.run(
        SAVE_FRIENDSHIPS, friendships=friendships
    ).consume().counters.relationships_created
    counts = tx.run(COUNTS).single(strict=True).data()
    return {**counts, "created_people": created_people, "created_friendships": created_friendships}


def import_graph(session, people, friendships):
    for constraint in (PEOPLE_CONSTRAINT, FRIENDSHIP_CONSTRAINT):
        session.run(constraint).consume()
    return session.execute_write(_write_graph, people, friendships)


def _read_records(tx, query, parameters):
    return [record.data() for record in tx.run(query, parameters)]


def get_friends(session, person_id):
    return session.execute_read(_read_records, FRIENDS, {"person_id": person_id})


def get_common_friends(session, first_id, second_id):
    return session.execute_read(_read_records, COMMON_FRIENDS, {
        "first_id": first_id, "second_id": second_id,
    })


def get_two_hops(session, person_id):
    return session.execute_read(_read_records, TWO_HOPS, {"person_id": person_id})


def get_recommendations(session, person_id, limit=10):
    if type(limit) is not int or not 0 <= limit <= MAX_INTEGER:
        raise ValueError("Лимит рекомендаций должен быть неотрицательным целым числом.")
    return session.execute_read(_read_records, RECOMMENDATIONS, {
        "person_id": person_id, "limit": limit,
    })


def database_name():
    return os.environ.get("NEO4J_DATABASE", "neo4j")


def open_driver():
    password = os.environ.get("NEO4J_PASSWORD")
    if not password:
        raise ValueError("Задайте переменную окружения NEO4J_PASSWORD.")
    uri = os.environ.get("NEO4J_URI", "bolt://localhost:7687")
    user = os.environ.get("NEO4J_USER", "neo4j")
    return GraphDatabase.driver(uri, auth=(user, password))


def _user_id(text):
    try:
        person_id = int(text)
    except ValueError as error:
        raise argparse.ArgumentTypeError("Требуется целочисленный id.") from error
    if not _valid_id(person_id):
        raise argparse.ArgumentTypeError("Требуется положительный id в диапазоне Neo4j Integer.")
    return person_id


def _parser():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    load = commands.add_parser("load", help="Загрузить данные и вывести количество узлов и связей.")
    load.add_argument("--data-dir", type=Path, default=DATA_DIR, help="Каталог с файлами JSON.")
    friends = commands.add_parser("friends", help="Показать прямых друзей.")
    friends.add_argument("person_id", type=_user_id)
    common = commands.add_parser("common", help="Показать общих друзей двух пользователей.")
    common.add_argument("first_id", type=_user_id)
    common.add_argument("second_id", type=_user_id)
    two_hops = commands.add_parser("two-hop", help="Показать пользователей на расстоянии двух связей.")
    two_hops.add_argument("person_id", type=_user_id)
    recommend = commands.add_parser("recommend", help="Предложить друзей и объяснить выбор.")
    recommend.add_argument("person_id", type=_user_id)
    recommend.add_argument("--limit", type=int, default=10, help="Максимум рекомендаций (по умолчанию 10).")
    return parser


def _run(session, args):
    if args.command == "load":
        counts = import_graph(session, *read_dataset(args.data_dir))
        print(f"Пользователей: {counts['people']}; связей дружбы: {counts['friendships']}.")
        print(f"Создано за запуск: {counts['created_people']} пользователей, "
              f"{counts['created_friendships']} связей.")
        return

    if args.command == "friends":
        rows = get_friends(session, args.person_id)
    elif args.command == "common":
        rows = get_common_friends(session, args.first_id, args.second_id)
    elif args.command == "two-hop":
        rows = get_two_hops(session, args.person_id)
    else:
        rows = get_recommendations(session, args.person_id, args.limit)

    print(f"Найдено пользователей: {len(rows)}.")
    for row in rows:
        line = f"{row['id']:>3}  {row['name']}"
        if "mutual_friends" in row:
            mutual_names = ", ".join(row["mutual_friends"])
            line += f" | общих друзей: {row['mutual_count']} | {mutual_names}"
        print(line)


def main():
    args = _parser().parse_args()
    try:
        with open_driver() as driver:
            driver.verify_connectivity()
            with driver.session(database=database_name()) as session:
                _run(session, args)
    except (OSError, ValueError, Neo4jError, DriverError) as error:
        print(f"Ошибка: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
