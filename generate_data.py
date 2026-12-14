"""Создание исходных данных для лабораторной работы № 1."""

import json
from itertools import combinations
from pathlib import Path
from random import Random


SEED = 20261202
GROUP_SIZE = 25
MALE_NAMES = (
    'Александр', 'Алексей', 'Андрей', 'Антон', 'Артём', 'Владимир',
    'Даниил', 'Денис', 'Дмитрий', 'Егор', 'Иван', 'Кирилл', 'Максим',
    'Михаил', 'Никита', 'Павел', 'Роман', 'Сергей',
)
FEMALE_NAMES = (
    'Александра', 'Алина', 'Анастасия', 'Анна', 'Валерия', 'Вера',
    'Виктория', 'Дарья', 'Екатерина', 'Елена', 'Елизавета', 'Ирина',
    'Ксения', 'Мария', 'Наталья', 'Ольга', 'София', 'Юлия',
)
MASCULINE_SURNAMES = (
    'Андреев', 'Баранов', 'Белов', 'Васильев', 'Волков', 'Громов',
    'Егоров', 'Зайцев', 'Иванов', 'Козлов', 'Кузнецов', 'Лебедев',
    'Макаров', 'Морозов', 'Николаев', 'Орлов', 'Павлов', 'Попов',
    'Романов', 'Семёнов', 'Смирнов', 'Соколов', 'Степанов', 'Фёдоров',
)
INTEREST_GROUPS = (
    ('настольные игры', 'шахматы', 'головоломки', 'квесты'),
    ('программирование', 'робототехника', 'электроника', 'математика'),
    ('фотография', 'видеомонтаж', 'дизайн', 'кинематограф'),
    ('бег', 'велоспорт', 'плавание', 'лёгкая атлетика'),
    ('живопись', 'история искусства', 'графика', 'музеи'),
    ('походы', 'скалолазание', 'ориентирование', 'путешествия'),
    ('джаз', 'гитара', 'вокал', 'концерты'),
    ('кулинария', 'выпечка', 'кофе', 'гастрономия'),
    ('садоводство', 'ботаника', 'экология', 'волонтёрство'),
    ('литература', 'поэзия', 'книжные клубы', 'иностранные языки'),
    ('футбол', 'баскетбол', 'волейбол', 'теннис'),
    ('астрономия', 'физика', 'научпоп', 'космонавтика'),
    ('театр', 'танцы', 'сценическая речь', 'мюзиклы'),
    ('краеведение', 'архитектура', 'история', 'экскурсии'),
    ('гончарное дело', 'вышивка', 'вязание', 'декор'),
    ('лыжи', 'коньки', 'сноуборд', 'хоккей'),
)
PERSON_COUNT = GROUP_SIZE * len(INTEREST_GROUPS)
EXAMPLE_NEIGHBORS = tuple(range(2, 13))
EXAMPLE_RECOMMENDATIONS = {13: 10, 14: 8, 15: 7, 16: 6, 17: 5}


def group_index(person_id: int) -> int:
    return (person_id - 1) // GROUP_SIZE


def generate_people(random: Random) -> list[dict]:
    names = [f'{first} {last}' for first in MALE_NAMES for last in MASCULINE_SURNAMES]
    names.extend(f'{first} {last}а' for first in FEMALE_NAMES for last in MASCULINE_SURNAMES)
    names = random.sample(names, PERSON_COUNT)
    return [
        {
            'id': person_id,
            'name': name,
            'interests': random.sample(INTEREST_GROUPS[group_index(person_id)], random.randint(2, 3)),
        }
        for person_id, name in enumerate(names, 1)
    ]


def generate_friendships(random: Random) -> list[tuple[int, int]]:
    pairs = set()
    for left, right in combinations(range(2, PERSON_COUNT + 1), 2):
        probability = 0.35 if group_index(left) == group_index(right) else 0.008
        if random.random() < probability:
            pairs.add((left, right))

    # Задаём наблюдаемый пример рекомендаций для пользователя 1.
    pairs.update((1, friend) for friend in EXAMPLE_NEIGHBORS)
    for candidate, common_count in EXAMPLE_RECOMMENDATIONS.items():
        pairs.difference_update((friend, candidate) for friend in EXAMPLE_NEIGHBORS)
        pairs.update((friend, candidate) for friend in random.sample(EXAMPLE_NEIGHBORS, common_count))

    other_candidates = set(range(EXAMPLE_NEIGHBORS[-1] + 1, PERSON_COUNT + 1)) - EXAMPLE_RECOMMENDATIONS.keys()
    for candidate in sorted(other_candidates):
        links = [(friend, candidate) for friend in EXAMPLE_NEIGHBORS if (friend, candidate) in pairs]
        if len(links) > 4:
            pairs.difference_update(random.sample(links, len(links) - 4))

    # Три обратных дубликата и петля проверяют фильтрацию при импорте.
    return sorted(pairs) + [(2, 1), (3, 1), (4, 1), (1, 1)]


def main() -> None:
    random = Random(SEED)
    people = generate_people(random)
    friendships = generate_friendships(random)
    data_dir = Path(__file__).resolve().parent / 'data'
    data_dir.mkdir(exist_ok=True)

    people_json = json.dumps(people, ensure_ascii=False, indent=2)
    (data_dir / 'people.json').write_text(f'{people_json}\n', encoding='utf-8')
    friendship_rows = ',\n'.join(f'  {json.dumps(pair)}' for pair in friendships)
    (data_dir / 'friendships.json').write_text(f'[\n{friendship_rows}\n]\n', encoding='utf-8')


if __name__ == '__main__':
    main()
