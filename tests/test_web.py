import re
import time
from types import SimpleNamespace

import pytest
from starlette.responses import RedirectResponse
from starlette.testclient import TestClient

from app.store import Store
from app.web import create_app


def test_callback_without_login_session(tmp_path):
    store = Store(tmp_path / "app.db")
    config = SimpleNamespace(allowed_ids={2}, public_url="https://example.test",
                             session_secret="test-secret", client_id="id", client_secret="secret")
    with TestClient(create_app(config, store), base_url=config.public_url) as client:
        response = client.get("/auth/callback?code=unused&state=unknown")
        assert response.status_code == 400
        assert "том же браузере" in response.text


@pytest.mark.parametrize("telegram_id", [2, "2"])
def test_profile_and_consent(tmp_path, telegram_id):
    store = Store(tmp_path / "app.db")
    config = SimpleNamespace(allowed_ids={2}, public_url="https://example.test",
                             session_secret="test-secret", client_id="id", client_secret="secret")
    app = create_app(config, store)

    class Telegram:
        user = {}

        async def authorize_access_token(self, request):
            return {"userinfo": self.user}

    telegram = Telegram()
    app.state.telegram = telegram
    with TestClient(app, base_url=config.public_url) as client:
        assert "Войти через Telegram" in client.get("/").text
        assert client.post("/consent").status_code == 403
        assert client.get("/auth/callback").status_code == 403
        telegram.user = {"id": 9}
        assert client.get("/auth/callback").status_code == 403
        telegram.user = {"id": "9"}
        assert client.get("/auth/callback").status_code == 403
        telegram.user = {"id": telegram_id}
        page = client.get("/auth/callback")
        assert "История" in page.text
        assert 'href="/data-policy"' in page.text
        assert client.post("/consent", data={"enabled": "1"}).status_code == 403
        csrf = re.search(r'name="csrf" value="([^"]+)"', page.text)[1]
        assert 'class="status status-off"' in page.text
        enabled = client.post("/consent", data={"enabled": "1", "csrf": csrf})
        assert enabled.status_code == 200
        assert 'class="status status-on"' in enabled.text
        assert store.profile(2)[0]
        assert not store.profile(9)[0]
        for message_id in range(10):
            assert store.record_message(1, message_id, 2, int(time.time()) + 1)
        assert store.award_daily("2026-11-25", checked_at=time.time()) == 1
        page = client.get("/")
        assert "Десяточка" in page.text
        assert page.text.count('href="/achievements/joined-the-conversation"') == 2
        assert '<time datetime="2026-11-25">' in page.text


def test_achievement_deep_link_after_first_award(tmp_path):
    store = Store(tmp_path / "app.db")
    config = SimpleNamespace(allowed_ids={2, 3}, public_url="https://example.test",
                             session_secret="test-secret", client_id="id", client_secret="secret")
    app = create_app(config, store)

    class Telegram:
        async def authorize_redirect(self, request, redirect_uri):
            return RedirectResponse("/auth/callback")

        async def authorize_access_token(self, request):
            return {"userinfo": {"id": "3"}}

    app.state.telegram = Telegram()
    path = "/achievements/joined-the-conversation"
    with TestClient(app, base_url=config.public_url) as client:
        assert client.get("/auth/callback").status_code == 200
        assert client.get(path).status_code == 404
        store.set_consent(2, True, 1)
        for message_id in range(10):
            assert store.record_message(1, message_id, 2, 2)
        assert store.award_daily("2026-11-25", checked_at=2) == 1
        client.cookies.clear()
        assert client.get(path, follow_redirects=False).status_code == 303
        page = client.get(path)
        assert page.status_code == 200
        assert page.url.path == path
        assert "<h1>Десяточка</h1>" in page.text
        assert "Продуктивность под угрозой" in page.text
        assert "За 10 учтённых сообщений" in page.text
        assert 'src="https://storage.yandexcloud.net/achievements.prafdin.space/joined-the-conversation-cdn.webp"' in page.text
        assert 'referrerpolicy="no-referrer"' in page.text
        assert client.get("/login?achievement=//example.org").url.path == "/"


def test_opened_achievements_page_is_private_and_empty_before_any_award(tmp_path):
    store = Store(tmp_path / "app.db")
    config = SimpleNamespace(allowed_ids={2}, public_url="https://example.test",
                             session_secret="test-secret", client_id="id", client_secret="secret")
    app = create_app(config, store)

    class Telegram:
        async def authorize_access_token(self, request):
            return {"userinfo": {"id": 2}}

    app.state.telegram = Telegram()
    with TestClient(app, base_url=config.public_url) as client:
        response = client.get("/achievements", follow_redirects=False)
        assert response.status_code == 303
        assert response.headers["location"] == "/login"
        assert client.get("/auth/callback").status_code == 200
        page = client.get("/achievements")
        assert page.status_code == 200
        assert "Пока нет открытых ачивок" in page.text
        assert "Internal Server Error" not in page.text
        assert 'href="/achievements"' in client.get("/").text


def test_tiktoker_is_hidden_until_awarded_then_shown_with_image(tmp_path):
    store = Store(tmp_path / "app.db")
    config = SimpleNamespace(allowed_ids={2}, public_url="https://example.test",
                             session_secret="test-secret", client_id="id", client_secret="secret")
    app = create_app(config, store)

    class Telegram:
        async def authorize_access_token(self, request):
            return {"userinfo": {"id": 2}}

    app.state.telegram = Telegram()
    with TestClient(app, base_url=config.public_url) as client:
        assert client.get("/auth/callback").status_code == 200
        path = "/achievements/tiktoker"
        assert client.get(path).status_code == 404
        assert "Тиктокерский" not in client.get("/achievements").text
        with store.transaction() as db:
            db.execute("INSERT INTO tiktoker_awards VALUES (2, '2026-12-08')")
        assert 'href="/achievements/tiktoker"' in client.get("/").text
        gallery = client.get("/achievements").text
        assert 'href="/achievements/tiktoker"' in gallery
        image = "https://storage.yandexcloud.net/achievements.prafdin.space/tiktok.webp"
        assert f'src="{image}"' in gallery
        detail = client.get(path).text
        assert "<h1>Тиктокерский</h1>" in detail
        assert "Коллективная деградация налажена" in detail
        assert "За 50 скинутых рилсиков" in detail
        assert f'src="{image}"' in detail


def test_opened_achievements_include_group_awards_and_thumbnail_placeholders(tmp_path):
    store = Store(tmp_path / "app.db")
    with store.transaction() as db:
        db.execute("INSERT INTO awards VALUES (3, '2026-12-01')")
        db.execute("INSERT INTO error_awards VALUES (3, '2026-12-02')")
        db.execute("INSERT INTO silence_awards VALUES (3, 1, '2026-12-03')")
    store.apply_group_award("shared-trip", "Наш поход", "Все дошли", [3], "2026-12-04")
    config = SimpleNamespace(allowed_ids={2, 3}, public_url="https://example.test",
                             session_secret="test-secret", client_id="id", client_secret="secret")
    app = create_app(config, store)

    class Telegram:
        async def authorize_access_token(self, request):
            return {"userinfo": {"id": 2}}

    app.state.telegram = Telegram()
    with TestClient(app, base_url=config.public_url) as client:
        assert client.get("/auth/callback").status_code == 200
        page = client.get("/achievements")
        assert page.status_code == 200
        for slug, name in (
            ("joined-the-conversation", "Десяточка"),
            ("internal-server-error", "Internal Server Error"),
            ("not-in-touch", "Ща придумаю"),
            ("shared-trip", "Наш поход"),
        ):
            assert f'href="/achievements/{slug}"' in page.text
            assert name in page.text
        assert "Любимец публики" not in page.text
        assert "Наш слон" not in page.text
        assert "wanted" not in page.text
        assert 'src="https://storage.yandexcloud.net/achievements.prafdin.space/joined-the-conversation-cdn.webp"' in page.text
        assert 'src="https://storage.yandexcloud.net/achievements.prafdin.space/500-err.webp"' in page.text
        assert 'class="thumbnail-placeholder"' in page.text
        assert page.text.count('class="thumbnail-placeholder"') == 1
        assert 'href="/achievements"' in client.get("/achievements/shared-trip").text


def test_internal_server_error_page_shows_500_image_and_both_profile_awards(tmp_path):
    store = Store(tmp_path / "app.db")
    store.set_consent(2, True, 1)
    with store.transaction() as db:
        db.executemany("INSERT INTO messages VALUES (1, ?, 2, 2)",
                       ((message_id,) for message_id in range(1, 501)))
    assert store.award_daily("2026-12-08", checked_at=2) == 2
    config = SimpleNamespace(allowed_ids={2}, public_url="https://example.test",
                             session_secret="test-secret", client_id="id", client_secret="secret")
    app = create_app(config, store)

    class Telegram:
        async def authorize_access_token(self, request):
            return {"userinfo": {"id": 2}}

    app.state.telegram = Telegram()
    path = "/achievements/internal-server-error"
    with TestClient(app, base_url=config.public_url) as client:
        assert client.get(path, follow_redirects=False).headers["location"] == "/login?achievement=internal-server-error"
        assert client.get("/auth/callback").status_code == 200
        profile = client.get("/").text
        assert profile.count('href="/achievements/joined-the-conversation"') == 2
        assert profile.count(f'href="{path}"') == 2
        page = client.get(path)
        assert page.status_code == 200
        assert "<h1>Internal Server Error</h1>" in page.text
        assert "Допизделся до 500 сообщений" in page.text
        assert "За 500 учтённых сообщений" in page.text
        assert 'src="https://storage.yandexcloud.net/achievements.prafdin.space/500-err.webp"' in page.text
        assert 'alt="500 Internal Server Error"' in page.text


def test_public_favorite_image_appears_on_detail_and_in_gallery(tmp_path):
    store = Store(tmp_path / "app.db")
    with store.transaction() as db:
        db.execute("INSERT INTO reaction_awards VALUES (2, '2026-12-08')")
    config = SimpleNamespace(allowed_ids={2}, public_url="https://example.test",
                             session_secret="test-secret", client_id="id", client_secret="secret")
    app = create_app(config, store)

    class Telegram:
        async def authorize_access_token(self, request):
            return {"userinfo": {"id": 2}}

    app.state.telegram = Telegram()
    with TestClient(app, base_url=config.public_url) as client:
        assert client.get("/auth/callback").status_code == 200
        detail = client.get("/achievements/public-favorite").text
        gallery = client.get("/achievements").text
        image = "https://storage.yandexcloud.net/achievements.prafdin.space/sidni_suini.webp"
        assert f'src="{image}"' in detail
        assert 'alt="Портрет Сидни Суини"' in detail
        assert 'width="602" height="484"' in detail
        assert 'href="/achievements/public-favorite"' in gallery
        assert f'src="{image}"' in gallery
        assert 'class="thumbnail-placeholder"' not in gallery


def test_our_elephant_image_appears_on_detail_and_in_gallery(tmp_path):
    store = Store(tmp_path / "app.db")
    with store.transaction() as db:
        db.execute("INSERT INTO elephant_awards VALUES (2, '2026-12-08')")
    config = SimpleNamespace(allowed_ids={2}, public_url="https://example.test",
                             session_secret="test-secret", client_id="id", client_secret="secret")
    app = create_app(config, store)

    class Telegram:
        async def authorize_access_token(self, request):
            return {"userinfo": {"id": 2}}

    app.state.telegram = Telegram()
    with TestClient(app, base_url=config.public_url) as client:
        assert client.get("/auth/callback").status_code == 200
        detail = client.get("/achievements/our-elephant").text
        gallery = client.get("/achievements").text
        image = "https://storage.yandexcloud.net/achievements.prafdin.space/zv_elephant.webp"
        assert f'src="{image}"' in detail
        assert 'alt="Слон с нашивками Z и V"' in detail
        assert 'width="1254" height="1254"' in detail
        assert 'href="/achievements/our-elephant"' in gallery
        assert f'src="{image}"' in gallery
        assert 'class="thumbnail-placeholder"' not in gallery


def test_participant_directory_and_other_profiles(tmp_path):
    store = Store(tmp_path / "app.db")
    config = SimpleNamespace(allowed_ids={2, 3, 4, 5}, public_url="https://example.test",
                             participant_names={2: "Аня", 3: "<Борис>", 4: "Вера", 9: "Нет доступа"},
                             session_secret="test-secret", client_id="id", client_secret="secret")
    app = create_app(config, store)

    class Telegram:
        async def authorize_access_token(self, request):
            return {"userinfo": {"id": 2}}

    async def resolve_name(identity):
        return {3: "Имя из Telegram", 5: "Другое имя из Telegram"}.get(identity)

    app.state.telegram = Telegram()
    app.state.resolve_member_name = resolve_name
    store.set_consent(3, True, 1)
    for message_id in range(10):
        assert store.record_message(1, message_id, 3, 2)
    assert store.award_daily("2026-11-25", checked_at=2) == 1

    with TestClient(app, base_url=config.public_url) as client:
        assert client.get("/participants", follow_redirects=False).headers["location"] == "/login"
        assert client.get("/participants/3", follow_redirects=False).headers["location"] == "/login"
        assert 'href="/participants"' in client.get("/auth/callback").text
        directory = client.get("/participants")
        assert directory.status_code == 200
        assert 'href="/participants/3"' in directory.text and "&lt;Борис&gt;" in directory.text
        assert 'href="/participants/4"' in directory.text and "Вера" in directory.text
        assert "Участник 5" in directory.text
        assert "Имя из Telegram" not in directory.text and "Нет доступа" not in directory.text
        profile = client.get("/participants/3")
        assert profile.status_code == 200
        assert "Десяточка" in profile.text and "История" in profile.text
        assert 'class="status status-on">Сбор включён' in profile.text
        assert 'action="/consent"' not in profile.text
        other = client.get("/participants/4")
        assert "<h1>Вера</h1>" in other.text
        assert "Пока нет ачивок" in other.text
        assert 'class="status status-off">Сбор выключен' in other.text
        assert client.get("/participants/9").status_code == 404


def test_data_collection_policy_is_readable_without_login(tmp_path):
    store = Store(tmp_path / "app.db")
    config = SimpleNamespace(allowed_ids={2}, public_url="https://example.test",
                             session_secret="test-secret", client_id="id", client_secret="secret")
    with TestClient(create_app(config, store), base_url=config.public_url) as client:
        policy = client.get("/data-policy", follow_redirects=False)
        assert policy.status_code == 200
        assert "Политика сбора данных" in policy.text
        assert "идентификаторы чата, сообщения и отправителя" in policy.text
        assert "ранее учтённые сообщения и результаты подсчётов сохраняются" in policy.text
        assert "ачивк" not in policy.text.lower()


def test_deployed_version_and_build_are_visible(tmp_path):
    store = Store(tmp_path / "app.db")
    config = SimpleNamespace(allowed_ids={2}, public_url="https://example.test",
                             session_secret="test-secret", client_id="id", client_secret="secret",
                             app_version="0.2.0", build_run_id="45804489232")
    with TestClient(create_app(config, store), base_url=config.public_url) as client:
        for path in ("/", "/data-policy"):
            page = client.get(path)
            assert "Версия 0.2.0" in page.text
            assert "Сборка 45804489232" in page.text


def test_site_favicon(tmp_path):
    store = Store(tmp_path / "app.db")
    config = SimpleNamespace(allowed_ids={2}, public_url="https://example.test",
                             session_secret="test-secret", client_id="id", client_secret="secret")
    with TestClient(create_app(config, store), base_url=config.public_url) as client:
        for route in ("/", "/data-policy"):
            assert 'rel="icon" type="image/png" sizes="64x64" href="/favicon.png"' in client.get(route).text
        icon = client.get("/favicon.png")
        assert icon.status_code == 200
        assert icon.headers["content-type"] == "image/png"
        assert icon.content.startswith(b"\x89PNG\r\n\x1a\n")


def test_first_silence_achievement_replaces_the_previous_drafts(tmp_path):
    store = Store(tmp_path / "app.db")
    config = SimpleNamespace(allowed_ids={2}, public_url="https://example.test",
                             session_secret="test-secret", client_id="id", client_secret="secret")
    app = create_app(config, store)

    class Telegram:
        async def authorize_redirect(self, request, redirect_uri):
            return RedirectResponse("/auth/callback")

        async def authorize_access_token(self, request):
            return {"userinfo": {"id": 2}}

    app.state.telegram = Telegram()
    first = "/achievements/not-in-touch"
    second = "/achievements/wanted"
    with TestClient(app, base_url=config.public_url) as client:
        assert client.get("/auth/callback").status_code == 200
        assert client.get(first).status_code == 404
        store.set_consent(2, True, 1)
        assert store.record_message(1, 1, 2, 2)
        assert store.award_daily("2026-11-25", checked_at=86402) == 1
        with store.transaction() as db:
            db.execute("INSERT INTO silence_awards VALUES (2, 2, '2026-12-01')")
        client.cookies.clear()
        page = client.get(first)
        assert page.status_code == 200 and page.url.path == first
        assert "<h1>Ща придумаю</h1>" in page.text
        assert "Сутки думал, что написать в чат. Не придумал." in page.text
        assert "За 1 сутки тишины" in page.text
        image = "https://storage.yandexcloud.net/achievements.prafdin.space/chimpanzee.webp"
        assert f'src="{image}"' in page.text
        assert 'alt="Шимпанзе задумался над печатной машинкой"' in page.text
        assert 'width="1254" height="1254"' in page.text
        assert f'src="{image}"' in client.get("/achievements").text
        assert "Ступени серии" not in page.text
        assert "Числится живым" not in page.text
        assert client.get("/achievements/listed-as-alive").url.path == first
        for removed in (second, "/achievements/search-suspended", "/achievements/case-archived"):
            assert client.get(removed).status_code == 404
        profile = client.get("/").text
        assert profile.count(f'href="{first}">Ща придумаю</a>') == 2
        assert "Объявлен в розыск" not in profile
        assert "Числится живым" not in profile


def test_public_favorite_profile_and_detail(tmp_path):
    store = Store(tmp_path / "app.db")
    config = SimpleNamespace(allowed_ids={2}, public_url="https://example.test",
                             session_secret="test-secret", client_id="id", client_secret="secret")
    app = create_app(config, store)

    class Telegram:
        async def authorize_access_token(self, request):
            return {"userinfo": {"id": 2}}

    app.state.telegram = Telegram()
    path = "/achievements/public-favorite"
    with TestClient(app, base_url=config.public_url) as client:
        assert client.get("/auth/callback").status_code == 200
        assert client.get(path).status_code == 404
        for identity in range(2, 7):
            store.set_consent(identity, True, 1)
        assert store.record_message(1, 1, 2, 2)
        for reactor in range(3, 7):
            assert store.record_reaction(1, 1, reactor, 3)
        assert store.award_daily("2026-11-26", checked_at=4) == 1
        assert client.get("/").text.count(f'href="{path}">Любимец публики</a>') == 2
        details = client.get(path)
        assert details.status_code == 200 and "Класс!! Браво!!!" in details.text
        assert "За реакции 4 разных участников на одно сообщение" in details.text
