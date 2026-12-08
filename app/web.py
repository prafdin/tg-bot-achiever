import logging
import secrets
import time
from pathlib import Path

import httpx2 as httpx
from authlib.integrations.base_client import OAuthError
from authlib.integrations.base_client.errors import MismatchingStateError
from authlib.integrations.starlette_client import OAuth
from joserfc.errors import JoseError
from starlette.applications import Starlette
from starlette.middleware.sessions import SessionMiddleware
from starlette.responses import FileResponse, PlainTextResponse, RedirectResponse
from starlette.routing import Route
from starlette.templating import Jinja2Templates

from app.store import (
    AWARD_MESSAGE_COUNT, AWARD_NAME, AWARD_PATH, AWARD_SLUG,
    ELEPHANT_AWARD_LETTER_COUNT, ELEPHANT_AWARD_NAME, ELEPHANT_AWARD_PATH, ELEPHANT_AWARD_SLUG,
    ERROR_AWARD_MESSAGE_COUNT, ERROR_AWARD_NAME, ERROR_AWARD_PATH, ERROR_AWARD_SLUG,
    REACTION_AWARD_COUNT, REACTION_AWARD_NAME, REACTION_AWARD_PATH, REACTION_AWARD_SLUG,
    SERIES_BY_SLUG, SILENCE_BY_SLUG, SILENCE_TIERS,
    TIKTOKER_AWARD_MESSAGE_COUNT, TIKTOKER_AWARD_NAME, TIKTOKER_AWARD_PATH, TIKTOKER_AWARD_SLUG,
)


LOGGER = logging.getLogger(__name__)
OAUTH_ERRORS = {"access_denied", "invalid_client", "invalid_grant", "invalid_request", "unauthorized_client"}
LEGACY_SILENCE_SLUG = "listed-as-alive"
ACHIEVEMENT_PATHS = {
    AWARD_SLUG: AWARD_PATH,
    REACTION_AWARD_SLUG: REACTION_AWARD_PATH,
    ELEPHANT_AWARD_SLUG: ELEPHANT_AWARD_PATH,
    ERROR_AWARD_SLUG: ERROR_AWARD_PATH,
    TIKTOKER_AWARD_SLUG: TIKTOKER_AWARD_PATH,
    LEGACY_SILENCE_SLUG: SILENCE_TIERS[0].path,
    **{tier.slug: tier.path for tier in SILENCE_TIERS},
}
ACHIEVEMENT_NAMES = {
    AWARD_SLUG: AWARD_NAME, REACTION_AWARD_SLUG: REACTION_AWARD_NAME,
    ELEPHANT_AWARD_SLUG: ELEPHANT_AWARD_NAME,
    ERROR_AWARD_SLUG: ERROR_AWARD_NAME,
    TIKTOKER_AWARD_SLUG: TIKTOKER_AWARD_NAME,
    **{tier.slug: tier.name for tier in SILENCE_TIERS},
}
ACHIEVEMENT_IMAGES = {
    SILENCE_TIERS[0].slug: {
        "image_url": "https://storage.yandexcloud.net/achievements.prafdin.space/chimpanzee.webp",
        "image_alt": "Шимпанзе задумался над печатной машинкой",
        "image_width": 1254,
        "image_height": 1254,
    },
    AWARD_SLUG: {
        "image_url": "https://storage.yandexcloud.net/achievements.prafdin.space/joined-the-conversation-cdn.webp",
        "image_alt": "Улыбающийся человек протягивает обёртку с числом 10",
        "image_width": 1280,
        "image_height": 720,
    },
    REACTION_AWARD_SLUG: {
        "image_url": "https://storage.yandexcloud.net/achievements.prafdin.space/sidni_suini.webp",
        "image_alt": "Портрет Сидни Суини",
        "image_width": 602,
        "image_height": 484,
    },
    ELEPHANT_AWARD_SLUG: {
        "image_url": "https://storage.yandexcloud.net/achievements.prafdin.space/zv_elephant.webp",
        "image_alt": "Слон с нашивками Z и V",
        "image_width": 1254,
        "image_height": 1254,
    },
    ERROR_AWARD_SLUG: {
        "image_url": "https://storage.yandexcloud.net/achievements.prafdin.space/500-err.webp",
        "image_alt": "500 Internal Server Error",
        "image_width": 480,
        "image_height": 109,
    },
    TIKTOKER_AWARD_SLUG: {
        "image_url": "https://storage.yandexcloud.net/achievements.prafdin.space/tiktok.webp",
        "image_alt": "Парень смотрит в телефон с логотипом TikTok",
        "image_width": 1254,
        "image_height": 1254,
    },
    "sbory-noyabr-2026": {
        "image_url": "https://storage.yandexcloud.net/achievements.prafdin.space/waitress.webp",
        "image_alt": "Официантка с подносом",
        "image_width": 1254,
        "image_height": 1254,
    },
}


def create_app(settings, store, lifespan=None):
    templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
    templates.env.globals.update(
        app_version=getattr(settings, "app_version", None),
        build_run_id=getattr(settings, "build_run_id", ""),
    )
    allowed_ids_by_text = {str(identity): identity for identity in settings.allowed_ids}
    participant_names = getattr(settings, "participant_names", {})
    oauth = OAuth()
    telegram = oauth.register(
        "telegram", client_id=settings.client_id, client_secret=settings.client_secret,
        server_metadata_url="https://oauth.telegram.org/.well-known/openid-configuration",
        client_kwargs={"scope": "openid profile", "code_challenge_method": "S256"},
    )

    def user_id(request):
        value = request.session.get("user_id")
        return value if value in settings.allowed_ids else None

    def participant_name(identity):
        return participant_names.get(identity, f"Участник {identity}")

    def render_profile(request, identity, viewer, name=None):
        own_profile = identity is not None and identity == viewer
        context = {"identity": identity, "own_profile": own_profile, "participant_name": name}
        if identity is not None:
            enabled, day = store.profile(identity)
            current = []
            history = []
            if day:
                award = {"name": AWARD_NAME, "path": AWARD_PATH, "day": day,
                         "series_position": SERIES_BY_SLUG.get(AWARD_SLUG)}
                current.append(award)
                history.append(award)
            error_day = store.error_award_day(identity)
            if error_day:
                award = {"name": ERROR_AWARD_NAME, "path": ERROR_AWARD_PATH, "day": error_day}
                current.append(award)
                history.append(award)
            reaction_day = store.reaction_award_day(identity)
            if reaction_day:
                award = {"name": REACTION_AWARD_NAME, "path": REACTION_AWARD_PATH, "day": reaction_day}
                current.append(award)
                history.append(award)
            elephant_day = store.elephant_award_day(identity)
            if elephant_day:
                award = {"name": ELEPHANT_AWARD_NAME, "path": ELEPHANT_AWARD_PATH, "day": elephant_day}
                current.append(award)
                history.append(award)
            tiktoker_day = store.tiktoker_award_day(identity)
            if tiktoker_day:
                award = {"name": TIKTOKER_AWARD_NAME, "path": TIKTOKER_AWARD_PATH, "day": tiktoker_day}
                current.append(award)
                history.append(award)
            silence_history = []
            for tier, awarded_day in store.silence_history(identity):
                achievement = SILENCE_TIERS[tier - 1]
                silence_history.append({
                    "name": achievement.name, "path": achievement.path, "day": awarded_day,
                    "series_position": SERIES_BY_SLUG.get(achievement.slug),
                })
            if silence_history:
                current.append(silence_history[-1])
                history.extend(silence_history)
            for group_award in store.group_awards_for_user(identity):
                award = {"name": group_award.name, "path": group_award.path, "day": group_award.day}
                current.append(award)
                history.append(award)
            context.update(current=current, history=sorted(history, key=lambda item: item["day"], reverse=True),
                           enabled=enabled, paused=getattr(settings, "paused", False))
        if own_profile:
            context["csrf"] = request.session.setdefault("csrf", secrets.token_urlsafe(32))
        return templates.TemplateResponse(request, "profile.html", context,
                                          headers={"Cache-Control": "no-store"})

    async def profile(request):
        identity = user_id(request)
        return render_profile(request, identity, identity)

    async def data_policy(request):
        return templates.TemplateResponse(request, "data_policy.html")

    async def favicon(request):
        return FileResponse(Path(__file__).with_name("static") / "favicon.png", media_type="image/png")

    async def participants(request):
        viewer = user_id(request)
        headers = {"Cache-Control": "no-store"}
        if viewer is None:
            return RedirectResponse("/login", status_code=303, headers=headers)
        members = sorted(
            ((identity, participant_name(identity)) for identity in settings.allowed_ids),
            key=lambda member: (member[1].casefold(), member[0]),
        )
        return templates.TemplateResponse(request, "participants.html", {
            "members": members, "viewer": viewer,
        }, headers=headers)

    async def opened_achievements(request):
        headers = {"Cache-Control": "no-store"}
        if user_id(request) is None:
            return RedirectResponse("/login", status_code=303, headers=headers)
        awards = [
            {"name": name, "path": ACHIEVEMENT_PATHS[slug],
             "image_url": ACHIEVEMENT_IMAGES.get(slug, {}).get("image_url")}
            for slug, name in ACHIEVEMENT_NAMES.items()
            if store.achievement_discovered(slug)
        ]
        awards.extend(
            {"name": name, "path": f"/achievements/{slug}",
             "image_url": ACHIEVEMENT_IMAGES.get(slug, {}).get("image_url")}
            for slug, name in store.discovered_group_awards()
        )
        awards.sort(key=lambda award: (award["name"].casefold(), award["path"]))
        return templates.TemplateResponse(request, "opened_achievements.html", {"awards": awards}, headers=headers)

    async def participant_profile(request):
        viewer = user_id(request)
        headers = {"Cache-Control": "no-store"}
        if viewer is None:
            return RedirectResponse("/login", status_code=303, headers=headers)
        identity = request.path_params["identity"]
        if identity not in settings.allowed_ids:
            return PlainTextResponse("Участник не найден.", status_code=404, headers=headers)
        if identity == viewer:
            return RedirectResponse("/", status_code=303, headers=headers)
        return render_profile(request, identity, viewer, participant_name(identity))

    async def achievement(request):
        headers = {"Cache-Control": "no-store"}
        slug = request.path_params["slug"]
        group_award = store.group_award(slug)
        if slug not in ACHIEVEMENT_PATHS and group_award is None:
            return PlainTextResponse("Ачивка не найдена.", status_code=404, headers=headers)
        if slug == LEGACY_SILENCE_SLUG:
            return RedirectResponse(ACHIEVEMENT_PATHS[slug], status_code=303, headers=headers)
        viewer = user_id(request)
        if viewer is None:
            return RedirectResponse(f"/login?achievement={slug}", status_code=303, headers=headers)
        if not store.achievement_discovered(slug):
            return PlainTextResponse("Ачивка не найдена.", status_code=404, headers=headers)
        holders = [
            {
                "name": participant_name(identity),
                "path": "/" if identity == viewer else f"/participants/{identity}",
            }
            for identity, _ in store.achievement_holders(slug)
            if identity in settings.allowed_ids
        ]
        holders.sort(key=lambda holder: holder["name"].casefold())
        if group_award:
            detail = {"award_name": group_award.name, "description": group_award.description,
                      "criterion": "Общая ачивка участников"}
        elif slug in SILENCE_BY_SLUG:
            _, tier = SILENCE_BY_SLUG[slug]
            unit = "сутки" if tier.days == 1 else "суток"
            detail = {"award_name": tier.name, "description": tier.description,
                      "criterion": f"За {tier.days} {unit} тишины после последнего замеченного сообщения"}
        elif slug == REACTION_AWARD_SLUG:
            detail = {"award_name": REACTION_AWARD_NAME, "description": "Класс!! Браво!!!",
                      "criterion": f"За реакции {REACTION_AWARD_COUNT} разных участников на одно сообщение"}
        elif slug == ELEPHANT_AWARD_SLUG:
            detail = {
                "award_name": ELEPHANT_AWARD_NAME,
                "description": "За продвижение политической повестки",
                "criterion": f"За {ELEPHANT_AWARD_LETTER_COUNT} латинских букв z или v в обычных текстовых сообщениях",
            }
        elif slug == ERROR_AWARD_SLUG:
            detail = {
                "award_name": ERROR_AWARD_NAME,
                "description": "Допизделся до 500 сообщений",
                "criterion": f"За {ERROR_AWARD_MESSAGE_COUNT} учтённых сообщений",
            }
        elif slug == TIKTOKER_AWARD_SLUG:
            detail = {
                "award_name": TIKTOKER_AWARD_NAME,
                "description": "Коллективная деградация налажена",
                "criterion": f"За {TIKTOKER_AWARD_MESSAGE_COUNT} скинутых рилсиков",
            }
        else:
            detail = {"award_name": AWARD_NAME, "description": "Продуктивность под угрозой",
                      "criterion": f"За {AWARD_MESSAGE_COUNT} учтённых сообщений"}
        detail.update(ACHIEVEMENT_IMAGES.get(slug, {}))
        position = SERIES_BY_SLUG.get(slug)
        detail["holders"] = holders
        if position:
            detail["series_position"] = position
        if position and len(position.series.steps) > 1:
            detail["series_steps"] = [
                {"name": ACHIEVEMENT_NAMES[step], "path": ACHIEVEMENT_PATHS[step], "current": step == slug}
                if store.achievement_discovered(step) else None
                for step in position.series.steps
            ]
        return templates.TemplateResponse(request, "achievement.html", detail, headers=headers)

    async def login(request):
        request.session.clear()
        slug = request.query_params.get("achievement")
        if slug in ACHIEVEMENT_PATHS or store.group_award(slug):
            request.session["achievement"] = slug
        try:
            return await request.app.state.telegram.authorize_redirect(
                request, settings.public_url + "/auth/callback")
        except httpx.HTTPError:
            return PlainTextResponse("Вход временно недоступен.", status_code=502)

    async def callback(request):
        try:
            token = await request.app.state.telegram.authorize_access_token(request)
            claims = token.get("userinfo") or {}
            identity = claims.get("id")
        except MismatchingStateError:
            LOGGER.warning("Telegram login: OAuth state did not match; session cookie present: %s",
                           "session" in request.cookies)
            return PlainTextResponse(
                "Сессия входа не найдена. Откройте сайт и начните вход заново в том же браузере.",
                status_code=400,
            )
        except OAuthError as exc:
            error = exc.error if exc.error in OAUTH_ERRORS else "other"
            LOGGER.warning("Telegram login: OAuth error %s", error)
            return PlainTextResponse("Telegram не завершил вход. Начните вход заново.", status_code=400)
        except (JoseError, ValueError) as exc:
            LOGGER.warning("Telegram login: token validation error %s", type(exc).__name__)
            return PlainTextResponse("Не удалось проверить ответ Telegram.", status_code=400)
        except httpx.HTTPError:
            return PlainTextResponse("Вход временно недоступен.", status_code=502)
        requested_slug = request.session.get("achievement")
        destination = ACHIEVEMENT_PATHS.get(requested_slug)
        if destination is None:
            group_award = store.group_award(requested_slug) if requested_slug else None
            destination = group_award.path if group_award else "/"
        request.session.clear()
        if type(identity) is str:
            identity = allowed_ids_by_text.get(identity)
        if type(identity) is not int or identity not in settings.allowed_ids:
            LOGGER.warning("Telegram login: missing or disallowed Telegram ID")
            return PlainTextResponse("Доступ к профилю закрыт.", status_code=403)
        request.session["user_id"] = identity
        return RedirectResponse(destination, status_code=303)

    async def consent(request):
        identity = user_id(request)
        if identity is None:
            return PlainTextResponse("Требуется вход.", status_code=403)
        form = await request.form(max_fields=2, max_files=0)
        csrf = form.get("csrf")
        expected = request.session.get("csrf")
        if not isinstance(csrf, str) or not csrf.isascii() or not expected or not secrets.compare_digest(csrf, expected):
            return PlainTextResponse("Обновите страницу и повторите действие.", status_code=403)
        enabled = form.get("enabled")
        if enabled not in ("0", "1"):
            return PlainTextResponse("Неизвестная настройка сбора.", status_code=400)
        store.set_consent(identity, enabled == "1", time.time())
        return RedirectResponse("/", status_code=303)

    app = Starlette(lifespan=lifespan, routes=[
        Route("/", profile), Route("/achievements", opened_achievements),
        Route("/achievements/{slug}", achievement), Route("/login", login),
        Route("/data-policy", data_policy), Route("/favicon.png", favicon),
        Route("/participants", participants), Route("/participants/{identity:int}", participant_profile),
        Route("/auth/callback", callback),
        Route("/consent", consent, methods=["POST"]),
    ])
    app.add_middleware(SessionMiddleware, secret_key=settings.session_secret,
                       https_only=True, same_site="lax")
    app.state.telegram = telegram
    return app
