#!/usr/bin/env python3

import argparse
import os.path
import random
import sqlite3


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument('--db', required=True)
    subparsers = parser.add_subparsers()

    parser_init = subparsers.add_parser('init')
    parser_init.set_defaults(command=init)

    parser_add_cards = subparsers.add_parser('add-cards')
    parser_add_cards.set_defaults(command=add_cards)

    parser_correct_card = subparsers.add_parser('correct-card')
    parser_correct_card.add_argument('from_value')
    parser_correct_card.set_defaults(command=correct_card)

    # TODO: Remove word, list words, list wrords by prefix/template

    parser_learn = subparsers.add_parser('learn')
    parser_learn.add_argument('--stats-limit')
    parser_learn.add_argument(
        '--latest-learned-cards-to-suppress',
        help='Set the least priority for this number of latest learned cards (default: %(default)s)',
        type=int,
        default=5
    )
    parser_learn.set_defaults(command=learn)

    parser_show_stat = subparsers.add_parser('show-stat')
    parser_show_stat.set_defaults(command=show_stat)

    result = parser.parse_args()
    if result.command != init and not os.path.isfile(result.db):
        print(f'Database file "{result.db}" does not exists.')
        exit(1)

    return result


def init(args):
    connection = sqlite3.connect(args.db)
    cursor = connection.cursor()
    cursor.execute(
        'CREATE TABLE cards ('
        '  card_id INTEGER PRIMARY KEY AUTOINCREMENT,'
        '  from_value,'
        '  to_value'
        ')'
    )
    cursor.execute(
        'CREATE TABLE stats (card_id, is_correct, datetime)'
    )
    connection.commit()


def add_card(connection, from_value, to_value):
    cursor = connection.cursor()

    cursor.execute(
        'SELECT from_value, to_value FROM cards WHERE from_value = :from_value',
        { 'from_value': from_value }
    )
    fetched = cursor.fetchone()
    if (fetched):
        print(f'Card "{fetched[0]}" -> "{fetched[1]}" is already present in the DB.')
        return

    cursor.execute(
        'INSERT INTO cards (from_value, to_value) VALUES (:from_value, :to_value)',
        { 'from_value': from_value, 'to_value': to_value }
    )

    connection.commit()


def correct_card(args):
    print('Press ctrl+c to exit.')

    connection = sqlite3.connect(args.db)
    cursor = connection.cursor()
    cursor.execute(
        'SELECT card_id, from_value, to_value FROM cards WHERE from_value = :from_value',
        { 'from_value': args.from_value }
    )
    fetched = cursor.fetchone()
    if (not fetched):
        print(f'From value "{args.from_value}" is not present in the DB.')
        return

    print(f'Was: {fetched[1]} -> {fetched[2]}')
    from_value = ask("From: ", handle_ctrl_d=False)
    to_value = ask("To: ", handle_ctrl_d=False)

    cursor.execute(
        'UPDATE cards SET from_value = :from_value, to_value = :to_value '
        'WHERE card_id = :card_id',
        { 'from_value': from_value, 'to_value': to_value, 'card_id': fetched[0] }
    )

    connection.commit()


def add_cards(args):
    print('Press ctrl+c to exit.')

    connection = sqlite3.connect(args.db)

    while (True):
        from_value = ask("From: ", handle_ctrl_d=False)
        to_value = ask("To: ", handle_ctrl_d=False)
        add_card(connection, from_value, to_value)


def get_cards_stat_without_limit(cursor):
    cursor.execute(
        'SELECT'
        '  card_id,'
        '  from_value,'
        '  to_value,'
        '  COALESCE(SUM(is_correct = TRUE), 0) AS correct,'
        '  COALESCE(SUM(is_correct = FALSE), 0) AS wrong '
        'FROM cards '
        'LEFT JOIN stats USING(card_id) '
        'GROUP BY card_id, from_value, to_value;'
    )
    return [
        {'card_id': row[0], 'from_value': row[1], 'to_value': row[2], 'correct': row[3], 'wrong': row[4]}
        for row in cursor.fetchall()
    ]


def get_most_recent_cards_stat(cursor, stats_limit):
    cursor.execute(
        'WITH stats_partitioned_by_cards AS ('
        '  SELECT'
        '    card_id,'
        '    is_correct,'
        '    ROW_NUMBER() OVER (PARTITION BY card_id ORDER BY datetime DESC) AS row_number'
        '  FROM stats'
        '),'
        'recent_stats AS ('
        '  SELECT card_id, is_correct'
        '  FROM stats_partitioned_by_cards'
        '  WHERE row_number <= :stats_limit'
        ')'
        'SELECT'
        '  card_id,'
        '  from_value,'
        '  to_value,'
        '  COALESCE(SUM(is_correct = TRUE), 0) AS correct,'
        '  COALESCE(SUM(is_correct = FALSE), 0) AS wrong '
        'FROM cards '
        'LEFT JOIN recent_stats USING (card_id) '
        'GROUP BY card_id, from_value, to_value;',
        { 'stats_limit': int(stats_limit) }
    )
    return [
        {'card_id': row[0], 'from_value': row[1], 'to_value': row[2], 'correct': row[3], 'wrong': row[4]}
        for row in cursor.fetchall()
    ]


def get_cards_stat(cursor, stats_limit):
    if stats_limit is None:
        return get_cards_stat_without_limit(cursor)
    return get_most_recent_cards_stat(cursor, stats_limit)


def choose_card(cards_stat, latest_learned_cards_ids):
    max_desirability = 0
    result = None
    for stat_ix, stat in enumerate(cards_stat):
        desirability = (
            random.betavariate(stat['wrong'] + 1, stat['correct'] + 1)
            if stat['card_id'] not in latest_learned_cards_ids
            else 0
        )
        if desirability > max_desirability:
            max_desirability = desirability
            result = cards_stat[stat_ix]

    result = result.copy()
    del result['correct']
    del result['wrong']
    return result


def ask(prompt, handle_ctrl_d):
    result = None
    while not result:
        try:
            result = input(prompt)
        except KeyboardInterrupt:
            exit(0)
        except EOFError:
            if handle_ctrl_d: return None

    return result


def update_stat(cursor, card_id, is_correct):
    cursor.execute(
        'INSERT INTO stats VALUES (:card_id, :is_correct, DATETIME("now"))',
        {'card_id': card_id, 'is_correct': is_correct}
    )


def get_latest_learned_cards_ids(cursor, number):
    cursor.execute(
        'SELECT card_id FROM stats ORDER BY datetime DESC LIMIT :number',
        {'number': number}
    )
    return [row[0] for row in cursor.fetchall()]


def learn(args):
    print('Press ctrl+d if yo don\'t remember the answer and ctrl+c to exit.')
    while (True):
        connection = sqlite3.connect(args.db)
        cursor = connection.cursor()
        cards_stat = get_cards_stat(cursor, args.stats_limit)
        latest_learned_cards_ids = get_latest_learned_cards_ids(cursor, args.latest_learned_cards_to_suppress)
        card_info = choose_card(cards_stat, latest_learned_cards_ids)
        answer = ask(f'{card_info["from_value"]}: ', handle_ctrl_d=True)
        if answer != card_info['to_value']:
            print(f'Correct answer: {card_info["to_value"]}')
        update_stat(cursor, card_info['card_id'], answer == card_info['to_value'])
        connection.commit()


def print_table(header, rows):
    columns_num = len(header)
    columns_width = list()
    for column_ix in range(columns_num):
        columns_width.append(
            max(map(lambda row: len(str(row[column_ix])), rows))
        )
        columns_width[-1] = max(columns_width[-1], len(header[column_ix]))

    def print_row(row):
        line = '|'
        for column_ix in range(columns_num):
            line += f' {row[column_ix]:{columns_width[column_ix]}} |'
        print(line)

    print_row(header)
    for row in rows:
        print_row(row)


def show_stat(args):
    connection = sqlite3.connect(args.db)
    cursor = connection.cursor()
    cursor.execute('SELECT COUNT(1) FROM cards UNION SELECT COUNT(1) FROM stats')
    rows = cursor.fetchall()
    print(f'Total cards: {rows[0][0]}, total repetitions: {rows[1][0]}')
    print()
    print('Top hardest')
    cursor.execute(
        'SELECT '
        '  from_value, '
        '  to_value, '
        '  COALESCE(SUM(is_correct = FALSE), 0) AS wrong, '
        '  COUNT(1) as repetitions, '
        '  CAST(COALESCE(SUM(is_correct = FALSE), 0) AS REAL) / COUNT(1) AS errors_rate '
        'FROM cards '
        'LEFT JOIN stats USING(card_id) '
        'GROUP BY card_id '
        'ORDER BY errors_rate DESC '
        'LIMIT 20'
    )
    rows = cursor.fetchall()
    print_table(['From', 'To', 'Errors', 'Repetitions'], rows)


def main():
    args = parse_args()
    args.command(args)


main()
