"""Append-only currency ledger, independent of achievement conditions."""


def validate_reward(amount):
    if type(amount) is not int or amount < 0:
        raise ValueError('Награда должна быть целым неотрицательным числом')


def initialize(db):
    db.execute('''CREATE TABLE IF NOT EXISTS coin_operations (
        id INTEGER PRIMARY KEY,
        grant_id TEXT NOT NULL,
        user_id INTEGER NOT NULL,
        slug TEXT NOT NULL,
        day TEXT NOT NULL,
        amount INTEGER NOT NULL,
        kind TEXT NOT NULL,
        UNIQUE (grant_id, user_id)
    )''')
    db.execute('CREATE INDEX IF NOT EXISTS coin_operations_user ON coin_operations(user_id)')


def credit_award(db, grant):
    """Record one receipt in the caller's award transaction, including zero rewards.

    Receipt IDs identify *obtaining* an achievement, not its current ownership.
    Returning owners and new levels must get distinct IDs. Chat awards do not
    have a wallet. Signed amounts and an operation kind leave room for spending.
    """
    validate_reward(grant.reward_amount)
    if grant.subject == 'chat':
        return False
    if grant.subject != 'participant':
        raise ValueError('Неизвестный тип получателя валюты')
    row = (grant.slug, grant.day, grant.reward_amount, 'award')
    existing = db.execute('''SELECT slug, day, amount, kind FROM coin_operations
                             WHERE grant_id = ? AND user_id = ?''',
                          (grant.grant_id, grant.user_id)).fetchone()
    if existing is not None:
        if existing != row:
            raise ValueError('Нельзя изменить ранее записанное начисление')
        return False
    db.execute('''INSERT INTO coin_operations (grant_id, user_id, slug, day, amount, kind)
                  VALUES (?, ?, ?, ?, ?, ?)''', (grant.grant_id, grant.user_id, *row))
    return True


def format_coins(amount):
    value = abs(amount)
    if 11 <= value % 100 <= 14:
        word = 'Проебкоинов'
    elif value % 10 == 1:
        word = 'Проебкоин'
    elif value % 10 in (2, 3, 4):
        word = 'Проебкоина'
    else:
        word = 'Проебкоинов'
    return f'{amount} {word}'
