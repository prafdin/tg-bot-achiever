"""Apply one immutable group achievement from a private deployment JSON file."""

import argparse
import asyncio
import json
import os
import re
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from app.store import Store, AwardBatch
from app.bot import Telegram, digest_text
import httpx2 as httpx


def apply_file(store, path, allowed_ids, day):
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    return apply_data(store, data, allowed_ids, day)


def apply_data(store, data, allowed_ids, day):
    if not isinstance(data, dict) or set(data) not in ({'slug', 'name', 'description', 'user_ids'},
                                                      {'slug', 'name', 'description', 'user_ids', 'reward_amount'}):
        raise ValueError('Нужны поля slug, name, description и user_ids')
    slug, name, description, user_ids = (data[key] for key in ('slug', 'name', 'description', 'user_ids'))
    if not isinstance(slug, str) or not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', slug) or store.rules.reserved(slug):
        raise ValueError('Недопустимый или занятый slug')
    if any(not isinstance(value, str) or not value.strip() for value in (name, description)):
        raise ValueError('Название и описание должны быть непустыми строками')
    if (not isinstance(user_ids, list) or len(user_ids) < 1 or
            any(type(value) is not int or value not in allowed_ids for value in user_ids) or
            len(set(user_ids)) != len(user_ids)):
        raise ValueError('Укажите хотя бы одного участника из списка доступа без повторов')
    if 'reward_amount' in data:
        amount = data['reward_amount']
    else:
        existing = store.group_award(slug)
        if existing is None:
            raise ValueError('Для новой ачивки укажите reward_amount')
        amount = existing.reward_amount
    return store.apply_group_award(slug, name.strip(), description.strip(), user_ids, day, reward_amount=amount)


async def publish_now(store, slug, day):
    if store.group_digest_sent(slug):
        return False
    award = store.group_award(slug)
    if award is None:
        raise ValueError('Групповая ачивка не найдена')
    settings = SimpleNamespace(
        public_url=os.environ['PUBLIC_URL'].rstrip('/'),
        chat_id=int(os.environ['TELEGRAM_CHAT_ID']),
        participant_names={int(key): value for key, value in
                           json.loads(os.environ.get('PARTICIPANT_NAMES', '{}')).items()},
    )
    async with httpx.AsyncClient(timeout=40) as client:
        telegram = Telegram(client, os.environ['BOT_TOKEN'])
        message = await digest_text(settings, telegram, day,
                                    [AwardBatch(award.name, award.path, list(award.user_ids), reward_amount=award.reward_amount)])
        await telegram('sendMessage', chat_id=settings.chat_id, text=message,
                       parse_mode='HTML', link_preview_options={'is_disabled': True})
    store.mark_group_digest_sent(slug)
    return True


def main():
    parser = argparse.ArgumentParser(description='Выдать групповую ачивку из JSON-файла')
    parser.add_argument('file', type=Path)
    parser.add_argument('--publish-now', action='store_true', help='Сразу отправить сводку в чат')
    args = parser.parse_args()
    try:
        allowed_ids = {int(value) for value in os.environ['ALLOWED_TELEGRAM_IDS'].split(',')}
        day = datetime.now(ZoneInfo(os.environ.get('AWARD_TIMEZONE', 'Europe/Samara'))).date().isoformat()
        store = Store(os.environ.get('DATABASE_PATH', 'achiever.db'))
        data = json.loads(args.file.read_text(encoding='utf-8'))
        created = apply_data(store, data, allowed_ids, day)
        published = asyncio.run(publish_now(store, data['slug'], day)) if args.publish_now else False
    except (KeyError, ValueError, OSError, json.JSONDecodeError) as exc:
        parser.exit(1, f'Ошибка: {exc}\n')
    print('Групповая ачивка выдана.' if created else 'Групповая ачивка уже выдана.')
    if args.publish_now:
        print('Сводка отправлена.' if published else 'Сводка уже отправлена.')


if __name__ == '__main__':
    main()
