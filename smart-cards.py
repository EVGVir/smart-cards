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

    parser_add_words = subparsers.add_parser('add-words')
    parser_add_words.set_defaults(command=add_words)

    parser_correct_word = subparsers.add_parser('correct-word')
    parser_correct_word.add_argument('word')
    parser_correct_word.set_defaults(command=correct_word)

    # TODO: Remove word, list words, list wrords by prefix/template

    parser_learn = subparsers.add_parser('learn')
    parser_learn.add_argument('--stats-limit')
    parser_learn.add_argument(
        '--latest-learned-words-to-suppress',
        help='Set the least priority for this number of latest learned words (default: %(default)s)',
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
        'CREATE TABLE words ('
        '  word_id INTEGER PRIMARY KEY AUTOINCREMENT,'
        '  word,'
        '  translation'
        ')'
    )
    cursor.execute(
        'CREATE TABLE stats (word_id, is_correct, datetime)'
    )
    connection.commit()


def add_word(connection, word, translation):
    cursor = connection.cursor()

    cursor.execute(
        'SELECT word, translation FROM words WHERE word = :word',
        { 'word': word }
    )
    fetched = cursor.fetchone()
    if (fetched):
        print(f'Word "{fetched[0]}": "{fetched[1]}" is already present in the DB.')
        return

    cursor.execute(
        'INSERT INTO words (word, translation) VALUES (:word, :translation)',
        { 'word': word, 'translation': translation }
    )

    connection.commit()


def correct_word(args):
    print('Press ctrl+c to exit.')

    connection = sqlite3.connect(args.db)
    cursor = connection.cursor()
    cursor.execute(
        'SELECT word_id, word, translation FROM words WHERE word = :word',
        { 'word': args.word }
    )
    fetched = cursor.fetchone()
    if (not fetched):
        print(f'Word "{args.word}" is not present in the DB.')
        return

    print(f'Was: {fetched[1]} - {fetched[2]}')
    word = ask("Word: ", handle_ctrl_d=False)
    translation = ask("Translation: ", handle_ctrl_d=False)

    cursor.execute(
        'UPDATE words SET word = :word, translation = :translation '
        'WHERE word_id = :word_id',
        { 'word': word, 'translation': translation, 'word_id': fetched[0] }
    )

    connection.commit()


def add_words(args):
    print('Press ctrl+c to exit.')

    connection = sqlite3.connect(args.db)

    while (True):
        word = ask("Word: ", handle_ctrl_d=False)
        translation = ask("Translation: ", handle_ctrl_d=False)
        add_word(connection, word, translation)


def get_words_stat_without_limit(cursor):
    cursor.execute(
        'SELECT'
        '  word_id,'
        '  word,'
        '  translation,'
        '  COALESCE(SUM(is_correct = TRUE), 0) AS correct,'
        '  COALESCE(SUM(is_correct = FALSE), 0) AS wrong '
        'FROM words '
        'LEFT JOIN stats USING(word_id) '
        'GROUP BY word_id, word, translation;'
    )
    return [
        {'word_id': row[0], 'word': row[1], 'translation': row[2], 'correct': row[3], 'wrong': row[4]}
        for row in cursor.fetchall()
    ]


def get_most_recent_words_stat(cursor, stats_limit):
    cursor.execute(
        'WITH stats_partitioned_by_words AS ('
        '  SELECT'
        '    word_id,'
        '    is_correct,'
        '    ROW_NUMBER() OVER (PARTITION BY word_id ORDER BY datetime DESC) AS row_number'
        '  FROM stats'
        '),'
        'recent_stats AS ('
        '  SELECT word_id, is_correct'
        '  FROM stats_partitioned_by_words'
        '  WHERE row_number <= :stats_limit'
        ')'
        'SELECT'
        '  word_id,'
        '  word,'
        '  translation,'
        '  COALESCE(SUM(is_correct = TRUE), 0) AS correct,'
        '  COALESCE(SUM(is_correct = FALSE), 0) AS wrong '
        'FROM words '
        'LEFT JOIN recent_stats USING (word_id) '
        'GROUP BY word_id, word, translation;',
        { 'stats_limit': int(stats_limit) }
    )
    return [
        {'word_id': row[0], 'word': row[1], 'translation': row[2], 'correct': row[3], 'wrong': row[4]}
        for row in cursor.fetchall()
    ]


def get_words_stat(cursor, stats_limit):
    if stats_limit is None:
        return get_words_stat_without_limit(cursor)
    return get_most_recent_words_stat(cursor, stats_limit)


def choose_word(words_stat, latest_learned_words_ids):
    max_desirability = 0
    result = None
    for stat_ix, stat in enumerate(words_stat):
        desirability = (
            random.betavariate(stat['wrong'] + 1, stat['correct'] + 1)
            if stat['word_id'] not in latest_learned_words_ids
            else 0
        )
        if desirability > max_desirability:
            max_desirability = desirability
            result = words_stat[stat_ix]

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


def update_stat(cursor, word_id, is_correct):
    cursor.execute(
        'INSERT INTO stats VALUES (:word_id, :is_correct, DATETIME("now"))',
        {'word_id': word_id, 'is_correct': is_correct}
    )


def get_latest_learned_words_ids(cursor, number):
    cursor.execute(
        'SELECT word_id FROM stats ORDER BY datetime DESC LIMIT :number',
        {'number': number}
    )
    return [row[0] for row in cursor.fetchall()]


def learn(args):
    print('Press ctrl+d if yo don\'t remember the answer and ctrl+c to exit.')
    while (True):
        connection = sqlite3.connect(args.db)
        cursor = connection.cursor()
        words_stat = get_words_stat(cursor, args.stats_limit)
        latest_learned_words_ids = get_latest_learned_words_ids(cursor, args.latest_learned_words_to_suppress)
        word_info = choose_word(words_stat, latest_learned_words_ids)
        answer = ask(f'{word_info["word"]}: ', handle_ctrl_d=True)
        if answer != word_info['translation']:
            print(f'Correct answer: {word_info["translation"]}')
        update_stat(cursor, word_info['word_id'], answer == word_info['translation'])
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
    cursor.execute('SELECT COUNT(1) FROM words UNION SELECT COUNT(1) FROM stats')
    rows = cursor.fetchall()
    print(f'Total words: {rows[0][0]}, total repetitions: {rows[1][0]}')
    print()
    print('Top hardest')
    cursor.execute(
        'SELECT '
        '  word, '
        '  translation, '
        '  COALESCE(SUM(is_correct = FALSE), 0) AS wrong, '
        '  COUNT(1) as repetitions, '
        '  CAST(COALESCE(SUM(is_correct = FALSE), 0) AS REAL) / COUNT(1) AS errors_rate '
        'FROM words '
        'LEFT JOIN stats USING(word_id) '
        'GROUP BY word_id '
        'ORDER BY errors_rate DESC '
        'LIMIT 20'
    )
    rows = cursor.fetchall()
    print_table(['Word', 'Translation', 'Errors', 'Repetitions'], rows)


def main():
    args = parse_args()
    args.command(args)


main()
