import asyncio
from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient

from app.rules import AwardGrant
from app.coins import credit_award
from app.store import Store
from app.web import create_app
from app.bot import digest_text


class CurrencyRules:
    def __init__(self, store):
        pass
    def initialize(self, db):
        pass
    def canonical_slug(self, slug):
        return slug
    grants = ()
    def award_grants(self, db):
        return self.grants
    def reward_amount(self, slug):
        return {'sample': 3}[slug]
    def award_daily(self, db, day, checked_at):
        credit_award(db, AwardGrant('sample:1', 2, 'sample', day, 3))
        return 1
    def digest(self, db, day):
        return []
    def profile_awards(self, user_id):
        if user_id != 2:
            return [], []
        award = dict(name='Пример', path='/achievements/sample', day='2026-12-16', grant_id='sample:1')
        return [award], [award]
    def achievement_discovered(self, slug):
        return slug == 'sample'
    def achievement_holders(self, slug):
        return [(2, '2026-12-16')]
    def detail(self, slug):
        return dict(award_name='Пример', description='Описание', criterion='Критерий')
    def group_image(self, slug):
        return {}


def test_backfill_is_idempotent_and_balance_survives_loss(tmp_path):
    class Legacy(CurrencyRules):
        grants = (AwardGrant('sample:1', 2, 'sample', '2026-12-15', 3),)
    path = tmp_path / 'db'
    store = Store(path, rules_factory=Legacy)
    assert store.coin_balance(2) == 3
    assert Store(path, rules_factory=Legacy).coin_balance(2) == 3
    assert Store(path, rules_factory=CurrencyRules).coin_balance(2) == 3
    assert store.coin_balance(99) == 0


def test_distinct_receipts_levels_zero_and_chat(tmp_path):
    store = Store(tmp_path / 'db', rules_factory=CurrencyRules)
    with store.transaction() as db:
        for receipt, amount in [('first', 3), ('returned', 3), ('level-2', 5), ('zero', 0)]:
            grant = AwardGrant(receipt, 2, 'sample', '2026-12-16', amount)
            assert credit_award(db, grant)
            assert not credit_award(db, grant)
        assert not credit_award(db, AwardGrant('chat', -1, 'sample', '2026-12-16', 3, subject='chat'))
    assert store.coin_balance(2) == 11
    assert store.coin_balance(-1) == 0
    with store.transaction() as db:
        assert db.execute('SELECT count(*) FROM coin_operations').fetchone() == (4,)
        with pytest.raises(ValueError):
            credit_award(db, AwardGrant('first', 2, 'sample', '2026-12-16', 4))


@pytest.mark.parametrize('amount', [-1, True, 1.5, '3', None])
def test_invalid_rewards_rejected(tmp_path, amount):
    store = Store(tmp_path / 'db', rules_factory=CurrencyRules)
    with store.transaction() as db, pytest.raises(ValueError):
        credit_award(db, AwardGrant('invalid', 2, 'sample', '2026-12-16', amount))
    assert store.coin_balance(2) == 0


def test_daily_retry_and_failed_award_are_atomic(tmp_path):
    class Failing(CurrencyRules):
        def award_daily(self, db, day, checked_at):
            super().award_daily(db, day, checked_at)
            raise ValueError('failure')
    path = tmp_path / 'db'
    store = Store(path, rules_factory=Failing)
    with pytest.raises(ValueError):
        store.award_daily('2026-12-16')
    assert store.coin_balance(2) == 0
    store = Store(path, rules_factory=CurrencyRules)
    assert store.award_daily('2026-12-16') == 1
    assert store.award_daily('2026-12-16') == 0
    assert store.coin_balance(2) == 3


def test_group_full_reward_and_zero(tmp_path):
    store = Store(tmp_path / 'db', rules_factory=CurrencyRules)
    assert store.apply_group_award('trip', 'Поход', 'Дошли', [2, 3], '2026-12-16', reward_amount=5)
    assert not store.apply_group_award('trip', 'Поход', 'Дошли', [3, 2], '2026-12-16', reward_amount=5)
    assert [store.coin_balance(uid) for uid in (2, 3)] == [5, 5]
    assert store.profile_awards(3)[1][0]['reward_amount'] == 5
    assert store.detail('trip')['reward_amount'] == 5
    with pytest.raises(ValueError):
        store.apply_group_award('trip', 'Поход', 'Дошли', [2, 3], '2026-12-16', reward_amount=6)
    store.apply_group_award('zero', 'Ноль', 'Нет', [3], '2026-12-16', reward_amount=0)
    assert store.coin_balance(3) == 5


def test_profile_detail_and_digest_show_currency_privately(tmp_path):
    store = Store(tmp_path / 'db', rules_factory=CurrencyRules)
    store.award_daily('2026-12-16')
    config = SimpleNamespace(allowed_ids={2, 3}, public_url='https://example.test', chat_id=1,
                             session_secret='test', client_id='id', client_secret='secret')
    app = create_app(config, store)
    class Telegram:
        async def authorize_access_token(self, request):
            return {'userinfo': {'id': 3}}
    app.state.telegram = Telegram()
    with TestClient(app, base_url=config.public_url) as client:
        assert 'Проебкоины' not in client.get('/').text
        assert client.get('/achievements/sample', follow_redirects=False).status_code == 303
        assert 'Проебкоины: 0' in client.get('/auth/callback').text
        profile = client.get('/participants/2').text
        assert 'Проебкоины: 3' in profile
        assert '+3 Проебкоина' in profile
        assert 'Награда: 3 Проебкоина' in client.get('/achievements/sample').text
        assert client.get('/achievements/secret').status_code == 404
    from app.rules import AwardBatch
    async def telegram(*args, **kwargs):
        return {'user': {'first_name': 'Участник'}}
    text = asyncio.run(digest_text(config, telegram, '2026-12-16',
                                   [AwardBatch('Пример', '/achievements/sample', [2], reward_amount=3)]))
    assert '+3 Проебкоина' in text


def test_group_json_requires_explicit_new_reward_but_replays_old_file(tmp_path):
    from app.group_awards import apply_data
    store = Store(tmp_path / 'db', rules_factory=CurrencyRules)
    store.rules.reserved = lambda slug: False
    data = dict(slug='trip', name='Поход', description='Дошли', user_ids=[2, 3])
    with pytest.raises(ValueError, match='reward_amount'):
        apply_data(store, data, {2, 3}, '2026-12-16')
    for value in (True, -1, 0.5, '2', None):
        with pytest.raises(ValueError):
            apply_data(store, data | {'reward_amount': value}, {2, 3}, '2026-12-16')
    assert apply_data(store, data | {'reward_amount': 2}, {2, 3}, '2026-12-16')
    assert not apply_data(store, data, {2, 3}, '2026-12-17')
    assert store.coin_balance(3) == 2


@pytest.mark.parametrize('amount, expected', [
    (0, '0 Проебкоинов'), (1, '1 Проебкоин'), (2, '2 Проебкоина'),
    (3, '3 Проебкоина'), (5, '5 Проебкоинов'), (11, '11 Проебкоинов'),
    (21, '21 Проебкоин'), (22, '22 Проебкоина'), (112, '112 Проебкоинов'),
])
def test_currency_inflection(amount, expected):
    from app.coins import format_coins
    assert format_coins(amount) == expected


def test_group_credit_failure_rolls_back_every_member(tmp_path, monkeypatch):
    import app.store as storage
    store = Store(tmp_path / 'db', rules_factory=CurrencyRules)
    original = storage.credit_award
    def fail_second(db, grant):
        if grant.user_id == 3:
            raise ValueError('credit failed')
        return original(db, grant)
    monkeypatch.setattr(storage, 'credit_award', fail_second)
    with pytest.raises(ValueError):
        store.apply_group_award('trip', 'Поход', 'Дошли', [2, 3], '2026-12-16', reward_amount=2)
    assert store.group_award('trip') is None
    assert store.coin_balance(2) == store.coin_balance(3) == 0


def test_balance_includes_future_signed_operations(tmp_path):
    store = Store(tmp_path / 'db', rules_factory=CurrencyRules)
    with store.transaction() as db:
        credit_award(db, AwardGrant('first', 2, 'sample', '2026-12-16', 3))
        db.execute('''INSERT INTO coin_operations(grant_id, user_id, slug, day, amount, kind)
                      VALUES ('future-order', 2, '', '2026-12-16', -2, 'purchase')''')
    assert store.coin_balance(2) == 1
