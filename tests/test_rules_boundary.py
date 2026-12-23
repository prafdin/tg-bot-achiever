from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient
from app.store import Store
from app.web import create_app


class TestRules:
    __test__ = False
    def __init__(self, store):
        self.events = []
        self.details = []
    def award_grants(self, db):
        return []
    def initialize(self, db):
        pass
    def observe_message(self, db, event):
        self.events.append(event)
        return True
    def observe_reaction(self, db, event):
        self.events.append(event)
        return True
    def canonical_slug(self, slug):
        return slug
    def achievement_discovered(self, slug):
        return False
    def profile_awards(self, user_id):
        return [], []
    def discovered(self):
        return []
    def detail(self, slug):
        self.details.append(slug)
        raise AssertionError('Undiscovered details requested')


def test_author_consent_precedes_private_module(tmp_path):
    store = Store(tmp_path / 'db', rules_factory=TestRules)
    assert not store.record_message(1, 1, 2, 10)
    assert not store.record_reaction(1, 1, 2, 10)
    assert store.rules.events == []
    store.set_consent(2, True, 11)
    assert not store.record_message(1, 1, 2, 10)
    assert store.record_message(1, 1, 2, 12)
    assert not store.record_message(1, 1, 2, 12)
    assert len(store.rules.events) == 1


def test_reply_passes_context_without_discarding_author_signal(tmp_path):
    store = Store(tmp_path / 'db', rules_factory=TestRules)
    store.set_consent(2, True, 1)
    message = {'reply_to_message': {'message_id': 9, 'from': {'id': 3}}, 'text': 'example'}
    assert store.record_message(1, 10, 2, 12, is_reply=True, telegram_message=message)
    event = store.rules.events[-1]
    assert event.is_reply
    assert not event.original_observed
    assert not event.other_consented
    assert not event.external_processing_allowed
    assert not store.record_message(1, 10, 2, 12, is_reply=True, telegram_message=message)
    assert len(store.rules.events) == 1
    store.set_consent(3, True, 1)
    store.record_message(1, 9, 3, 10)
    assert store.record_message(1, 11, 2, 13, is_reply=True, telegram_message=message)
    assert store.rules.events[-1].original_observed
    assert store.rules.events[-1].other_consented


def test_closed_details_not_requested_before_authorization_or_discovery(tmp_path):
    store = Store(tmp_path / 'db', rules_factory=TestRules)
    settings = SimpleNamespace(allowed_ids={2}, public_url='https://example.test',
                               session_secret='test', client_id='id', client_secret='secret')
    app = create_app(settings, store)
    class Telegram:
        async def authorize_access_token(self, request):
            return {'userinfo': {'id': 2}}
    app.state.telegram = Telegram()
    with TestClient(app, base_url=settings.public_url) as client:
        assert client.get('/achievements/secret', follow_redirects=False).status_code == 303
        assert not store.rules.details
        client.get('/auth/callback')
        assert client.get('/achievements/secret').status_code == 404
        assert not store.rules.details


def test_rule_failure_rolls_back_observation(tmp_path):
    class FailingRules(TestRules):
        def observe_message(self, db, event):
            raise ValueError('rule failure')
    import pytest
    store = Store(tmp_path / 'db', rules_factory=FailingRules)
    store.set_consent(2, True, 1)
    with pytest.raises(ValueError):
        store.record_message(1, 1, 2, 2)
    with store.transaction() as db:
        assert db.execute('SELECT count(*) FROM observed_messages').fetchone() == (0,)


def test_public_message_filters_precede_private_rules(tmp_path):
    from app.bot import handle_update
    store = Store(tmp_path / 'db', rules_factory=TestRules)
    store.set_consent(2, True, 1)
    config = SimpleNamespace(chat_id=1, paused=False)
    message = {'chat': {'id': 1}, 'date': 12, 'from': {'id': 2}, 'message_id': 3, 'text': 'example'}
    for change in ({'date': 10}, {'chat': {'id': 9}}, {'from': {'id': 2, 'is_bot': True}}, {'sender_chat': {}}):
        assert not handle_update({'message': message | change}, config, store, 10)
    config.paused = True
    assert not handle_update({'message': message}, config, store, 10)
    assert store.rules.events == []


def test_reaction_context_tracks_other_consent_at_event_time(tmp_path):
    store = Store(tmp_path / 'db', rules_factory=TestRules)
    store.set_consent(2, True, 1)
    store.set_consent(3, True, 1)
    store.record_message(1, 1, 3, 2)
    store.set_consent(3, False, 4)
    store.record_reaction(1, 1, 2, 3)
    assert store.rules.events[-1].other_consented
    assert store.rules.events[-1].original_observed
    store.record_reaction(1, 1, 2, 5)
    assert not store.rules.events[-1].other_consented
    assert store.rules.events[-1].original_user_id == 3


def test_reaction_update_passes_only_added_count_and_source_id(tmp_path):
    from app.bot import handle_update
    store = Store(tmp_path / 'db', rules_factory=TestRules)
    store.set_consent(2, True, 1)
    config = SimpleNamespace(chat_id=1, paused=False)
    first = {'type': 'emoji', 'emoji': '👍'}
    second = {'type': 'custom_emoji', 'custom_emoji_id': 'example'}
    third = {'type': 'emoji', 'emoji': '👎'}
    reaction = {'chat': {'id': 1}, 'message_id': 9, 'user': {'id': 2},
                'date': 12, 'old_reaction': [first], 'new_reaction': [first, second, third]}
    assert handle_update({'update_id': 70, 'message_reaction': reaction}, config, store, 10)
    event = store.rules.events[-1]
    assert event.reaction_count == 2
    assert event.source_update_id == 70
    assert event.message == {}
    before = len(store.rules.events)
    for new in ([first], []):
        assert not handle_update({'update_id': 71, 'message_reaction': reaction | {'new_reaction': new}},
                                 config, store, 10)
    assert len(store.rules.events) == before


@pytest.mark.parametrize('description', ['Sample condition', ' \nSample condition\t ',
                                         'Different description', ''])
def test_achievement_page_omits_duplicate_description_and_preserves_distinct_copy(tmp_path, description):
    class VisibleRules(TestRules):
        def achievement_discovered(self, slug):
            return slug == 'example'
        def achievement_holders(self, slug):
            return []
        def reward_amount(self, slug):
            return 1
        def detail(self, slug):
            return {'award_name': 'Example', 'description': description, 'criterion': 'Sample condition'}

    store = Store(tmp_path / 'db', rules_factory=VisibleRules)
    settings = SimpleNamespace(allowed_ids={2}, public_url='https://example.test',
                               session_secret='test', client_id='id', client_secret='secret')
    app = create_app(settings, store)

    class Telegram:
        async def authorize_access_token(self, request):
            return {'userinfo': {'id': 2}}

    app.state.telegram = Telegram()
    with TestClient(app, base_url=settings.public_url) as client:
        client.get('/auth/callback')
        page = client.get('/achievements/example')
    assert page.status_code == 200
    assert page.text.count('Sample condition') == 1
    assert '<strong>Sample condition</strong>' in page.text
    assert ('<p>Different description</p>' in page.text) == (description == 'Different description')
    assert '<p></p>' not in page.text
