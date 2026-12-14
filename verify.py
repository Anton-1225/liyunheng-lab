"""Интеграционная проверка на отдельной базе Neo4j для лабораторной работы."""

import argparse
import json
from itertools import combinations
from pathlib import Path

import app


def require_equal(actual, expected, condition: str) -> None:
    if actual != expected:
        raise AssertionError(
            f"{condition}\nОжидалось {expected!r}\nПолучено {actual!r}"
        )


def read_expected_graph(data_dir: Path) -> tuple[list[dict], set[tuple[int, int]]]:
    people = json.loads((data_dir / "people.json").read_text(encoding="utf-8"))
    raw_friendships = json.loads(
        (data_dir / "friendships.json").read_text(encoding="utf-8")
    )
    edges = {
        (min(first, second), max(first, second))
        for first, second in raw_friendships
        if first != second
    }
    return people, edges


def snapshot(session) -> tuple[list[dict], list[dict]]:
    nodes = session.run(
        """
        MATCH (person)
        RETURN labels(person) AS labels, person.id AS id, person.name AS name,
               person.interests AS interests
        ORDER BY id
        """
    ).data()
    relationships = session.run(
        """
        MATCH (first)-[relationship]->(second)
        RETURN first.id AS first_id, second.id AS second_id,
               type(relationship) AS relationship_type, relationship.pair_key AS pair_key
        ORDER BY first_id, second_id, relationship_type, pair_key
        """
    ).data()
    return nodes, relationships


def check_import(
    session, data_dir: Path, people: list[dict], edges: set[tuple[int, int]]
) -> None:
    expected = (
        [
            {
                "labels": ["Person"],
                "id": person["id"],
                "name": person["name"],
                "interests": person["interests"],
            }
            for person in sorted(people, key=lambda person: person["id"])
        ],
        [
            {
                "first_id": first,
                "second_id": second,
                "relationship_type": "Friend",
                "pair_key": f"{first}:{second}",
            }
            for first, second in sorted(edges)
        ],
    )
    before = snapshot(session)
    empty = before == ([], [])
    if not empty and before != expected:
        raise RuntimeError(
            "Выбрана база с другими данными. Укажите отдельную пустую базу Neo4j "
            "или базу с уже загруженным набором этой лабораторной работы."
        )

    input_people, input_friendships = app.read_dataset(data_dir)
    expected_totals = {"people": len(people), "friendships": len(edges)}
    first_counts = app.import_graph(session, input_people, input_friendships)
    require_equal(
        first_counts,
        {
            **expected_totals,
            "created_people": len(people) if empty else 0,
            "created_friendships": len(edges) if empty else 0,
        },
        "Счётчики первого импорта",
    )
    require_equal(snapshot(session), expected, "Состав базы после первого импорта")

    second_counts = app.import_graph(session, input_people, input_friendships)
    require_equal(
        second_counts,
        {**expected_totals, "created_people": 0, "created_friendships": 0},
        "Счётчики повторного импорта",
    )
    require_equal(snapshot(session), expected, "Состав базы после повторного импорта")

    constraints = session.run(
        "SHOW CONSTRAINTS YIELD type, entityType, labelsOrTypes, properties"
    ).data()
    has_person_id_constraint = any(
        "UNIQUENESS" in constraint["type"]
        and constraint["entityType"] == "NODE"
        and constraint["labelsOrTypes"] == ["Person"]
        and constraint["properties"] == ["id"]
        for constraint in constraints
    )
    require_equal(has_person_id_constraint, True, "Ограничение уникальности Person.id")
    print(f"Импорт проверен дважды. Пользователей — {len(people)}, связей — {len(edges)}.")


def check_queries(session, people: list[dict], edges: set[tuple[int, int]]) -> None:
    names = {person["id"]: person["name"] for person in people}
    neighbors = {person_id: set() for person_id in names}
    for first, second in edges:
        neighbors[first].add(second)
        neighbors[second].add(first)

    def person_sort_key(person_id):
        return names[person_id], person_id

    def person_rows(ids):
        return [
            {"id": person_id, "name": names[person_id]}
            for person_id in sorted(ids, key=person_sort_key)
        ]

    ids = sorted(names)
    # Первые пользователи включают демонстрационный пример с несколькими общими
    # друзьями. Остальные идентификаторы покрывают разные части графа.
    sample_ids = sorted(set(ids[:5] + ids[::max(1, len(ids) // 12)] + ids[-2:]))
    for person_id in sample_ids:
        friends = neighbors[person_id]
        require_equal(
            app.get_friends(session, person_id), person_rows(friends), f"Друзья {person_id}"
        )

        mutual_by_candidate = {
            candidate: friends.intersection(neighbors[candidate])
            for candidate in ids
            if candidate != person_id and candidate not in friends
        }
        candidates = [
            candidate for candidate, mutual_ids in mutual_by_candidate.items() if mutual_ids
        ]
        require_equal(
            app.get_two_hops(session, person_id),
            person_rows(candidates),
            f"Пользователи на расстоянии двух связей от {person_id}",
        )

        expected_recommendations = [
            {
                "id": candidate,
                "name": names[candidate],
                "mutual_count": len(mutual_by_candidate[candidate]),
                "mutual_friends": [
                    names[friend]
                    for friend in sorted(mutual_by_candidate[candidate], key=person_sort_key)
                ],
            }
            for candidate in candidates
        ]
        expected_recommendations.sort(
            key=lambda row: (-row["mutual_count"], row["name"], row["id"])
        )
        for limit in sorted({0, 1, 5, len(ids)}):
            require_equal(
                app.get_recommendations(session, person_id, limit),
                expected_recommendations[:limit],
                f"Рекомендации для {person_id}, лимит {limit}",
            )

    pair_count = 0
    for first, second in combinations(sample_ids, 2):
        expected = person_rows(neighbors[first] & neighbors[second])
        require_equal(
            app.get_common_friends(session, first, second),
            expected,
            f"Общие друзья {first} и {second}",
        )
        require_equal(
            app.get_common_friends(session, second, first),
            expected,
            f"Общие друзья {second} и {first}",
        )
        pair_count += 1

    print(f"Друзья, два шага и рекомендации проверены для {len(sample_ids)} пользователей.")
    print(f"Общие друзья проверены для {pair_count} пар в обоих порядках.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--data-dir", type=Path, default=app.DATA_DIR, help="Каталог с файлами JSON."
    )
    args = parser.parse_args()
    people, edges = read_expected_graph(args.data_dir)

    with app.open_driver() as driver:
        driver.verify_connectivity()
        with driver.session(database=app.database_name()) as session:
            check_import(session, args.data_dir, people, edges)
            check_queries(session, people, edges)

    print("Все интеграционные проверки пройдены.")


if __name__ == "__main__":
    main()
