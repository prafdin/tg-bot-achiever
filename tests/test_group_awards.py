import json
from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient

from app.store import Store
from app.web import create_app
from app.group_awards import apply_file


def test_file_issue_is_immutable_and_consent_independent(tmp_path):
    store = Store(tmp_path / 'app.db')
    source = tmp_path / 'group.json'
    source.write_text(json.dumps({'slug': 'shared-trip', 'name': 'Наш поход',
                                  'description': 'Все дошли', 'user_ids': [2, 3]}))
    assert apply_file(store, source, {2, 3}, '2026-11-30') is True
    assert apply_file(store, source, {2, 3}, '2026-11-30') is False
    assert store.group_awards_for_user(2)[0].name == 'Наш поход'
    assert store.group_awards_for_user(3)[0].name == 'Наш поход'
    assert store.profile(2)[0] is False
    source.write_text(json.dumps({'slug': 'shared-trip', 'name': 'Подмена',
                                  'description': 'Все дошли', 'user_ids': [2, 3]}))
    with pytest.raises(ValueError):
        apply_file(store, source, {2, 3}, '2026-11-30')
    assert store.group_award('shared-trip').name == 'Наш поход'


def test_file_can_issue_to_one_participant(tmp_path):
    store = Store(tmp_path / 'app.db')
    source = tmp_path / 'group.json'
    source.write_text(json.dumps({'slug': 'stage-test', 'name': 'Тест',
                                  'description': 'Тест', 'user_ids': [2]}))
    assert apply_file(store, source, {2, 3}, '2026-11-30')
    assert store.group_award('stage-test').user_ids == (2,)


def test_group_award_enters_next_digest_once(tmp_path):
    store = Store(tmp_path / 'app.db')
    assert store.apply_group_award('shared-trip', 'Наш поход', 'Все дошли', [2, 3], '2026-11-30')
    assert store.award_daily('2026-11-30', checked_at=1) == 0
    day, batches = store.pending_digest()
    assert day == '2026-11-30'
    assert [(b.name, b.user_ids) for b in batches] == [('Наш поход', [2, 3])]
    store.mark_digest_sent(day)
    assert not store.apply_group_award('shared-trip', 'Наш поход', 'Все дошли', [2, 3], '2026-11-30')
    assert store.apply_group_award('other-trip', 'Ещё поход', 'Вернулись', [2], '2026-11-30')
    assert store.pending_digest() is None
    store.award_daily('2026-12-01', checked_at=2)
    assert store.pending_digest()[1][0].name == 'Ещё поход'


def test_group_award_profile_and_detail(tmp_path):
    store = Store(tmp_path / 'app.db')
    store.apply_group_award('shared-trip', 'Наш поход', 'Все дошли', [2, 3], '2026-11-30')
    config = SimpleNamespace(allowed_ids={2, 3}, public_url='https://example.test',
                             session_secret='test', client_id='id', client_secret='secret')
    app = create_app(config, store)
    class Telegram:
        async def authorize_access_token(self, request):
            return {'userinfo': {'id': '2'}}
    app.state.telegram = Telegram()
    with TestClient(app, base_url=config.public_url) as client:
        assert client.get('/achievements/shared-trip', follow_redirects=False).status_code == 303
        client.get('/auth/callback')
        profile = client.get('/').text
        assert profile.count('href="/achievements/shared-trip"') == 2
        page = client.get('/achievements/shared-trip').text
        assert 'Наш поход' in page and 'Все дошли' in page
        assert 'Участник 2' in page and 'Участник 3' in page
        assert client.get('/achievements/missing').status_code == 404


def test_november_group_award_image_appears_on_detail_and_in_gallery(tmp_path):
    store = Store(tmp_path / 'app.db')
    store.apply_group_award('sbory-noyabr-2026', 'Сборы ноябрь 2026', 'Общий сбор', [2], '2026-11-30')
    config = SimpleNamespace(allowed_ids={2}, public_url='https://example.test',
                             session_secret='test', client_id='id', client_secret='secret')
    app = create_app(config, store)

    class Telegram:
        async def authorize_access_token(self, request):
            return {'userinfo': {'id': 2}}

    app.state.telegram = Telegram()
    with TestClient(app, base_url=config.public_url) as client:
        assert client.get('/auth/callback').status_code == 200
        detail = client.get('/achievements/sbory-noyabr-2026').text
        gallery = client.get('/achievements').text
        image = 'https://storage.yandexcloud.net/achievements.prafdin.space/waitress.webp'
        assert f'src="{image}"' in detail
        assert 'alt="Официантка с подносом"' in detail
        assert 'width="1254" height="1254"' in detail
        assert 'href="/achievements/sbory-noyabr-2026"' in gallery
        assert f'src="{image}"' in gallery
        assert 'class="thumbnail-placeholder"' not in gallery

@pytest.mark.parametrize('change', [
    {'user_ids': [2, 4]},
    {'user_ids': [2, 2]},
    {'user_ids': []},
    {'slug': 'joined-the-conversation'},
    {'slug': 'internal-server-error'},
])
def test_invalid_file_does_not_issue(tmp_path, change):
    store = Store(tmp_path / 'app.db')
    source = tmp_path / 'group.json'
    data = {'slug': 'shared-trip', 'name': 'Наш поход', 'description': 'Все дошли', 'user_ids': [2, 3]}
    data.update(change)
    source.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        apply_file(store, source, {2, 3}, '2026-11-30')
    assert store.group_award('shared-trip') is None


def test_group_digest_contains_one_link_and_members(tmp_path):
    import asyncio
    from app.bot import digest_text
    store = Store(tmp_path / 'app.db')
    store.apply_group_award('shared-trip', 'Наш поход', 'Все дошли', [2, 3], '2026-11-30')
    store.award_daily('2026-11-30', checked_at=1)
    _, batches = store.pending_digest()
    settings = SimpleNamespace(public_url='https://example.test', chat_id=1,
                               participant_names={2: 'Аня', 3: 'Борис'})
    async def telegram(*args, **kwargs):
        raise AssertionError('Unexpected member lookup')
    text = asyncio.run(digest_text(settings, telegram, '2026-11-30', batches))
    assert text.count('href="https://example.test/achievements/shared-trip"') == 1
    assert 'Аня' in text and 'Борис' in text


def test_manually_published_group_is_not_repeated_in_daily_digest(tmp_path):
    store = Store(tmp_path / 'app.db')
    store.apply_group_award('stage-test', 'Тест', 'Тест', [2], '2026-11-30')
    assert not store.group_digest_sent('stage-test')
    store.mark_group_digest_sent('stage-test')
    assert store.group_digest_sent('stage-test')
    store.award_daily('2026-11-30', checked_at=1)
    assert store.pending_digest() is None
