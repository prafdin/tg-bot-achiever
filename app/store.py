import sqlite3
import time
from datetime import date, timedelta
from contextlib import closing, contextmanager
from dataclasses import dataclass
from itertools import groupby

from app.short_videos import has_short_video_link


AWARD_NAME = "Десяточка"
AWARD_SLUG = "joined-the-conversation"
AWARD_PATH = f"/achievements/{AWARD_SLUG}"
AWARD_MESSAGE_COUNT = 10
ERROR_AWARD_NAME = "Internal Server Error"
ERROR_AWARD_SLUG = "internal-server-error"
ERROR_AWARD_PATH = f"/achievements/{ERROR_AWARD_SLUG}"
ERROR_AWARD_MESSAGE_COUNT = 500
REACTION_AWARD_NAME = "Любимец публики"
REACTION_AWARD_SLUG = "public-favorite"
REACTION_AWARD_PATH = f"/achievements/{REACTION_AWARD_SLUG}"
REACTION_AWARD_COUNT = 4
ELEPHANT_AWARD_NAME = "Наш слон"
ELEPHANT_AWARD_SLUG = "our-elephant"
ELEPHANT_AWARD_PATH = f"/achievements/{ELEPHANT_AWARD_SLUG}"
ELEPHANT_AWARD_LETTER_COUNT = 10
TIKTOKER_AWARD_NAME = "Тиктокерский"
TIKTOKER_AWARD_SLUG = "tiktoker"
TIKTOKER_AWARD_PATH = f"/achievements/{TIKTOKER_AWARD_SLUG}"
TIKTOKER_AWARD_MESSAGE_COUNT = 50
SECONDS_PER_DAY = 86_400


@dataclass(frozen=True)
class SilenceTier:
    days: int
    name: str
    slug: str
    description: str

    @property
    def path(self):
        return f"/achievements/{self.slug}"


SILENCE_TIERS = (
    SilenceTier(1, "Ща придумаю", "not-in-touch",
                "Сутки думал, что написать в чат. Не придумал."),
)
SILENCE_BY_SLUG = {tier.slug: (number, tier) for number, tier in enumerate(SILENCE_TIERS, start=1)}


@dataclass(frozen=True)
class AchievementSeries:
    name: str
    steps: tuple[str, ...]


@dataclass(frozen=True)
class SeriesPosition:
    series: AchievementSeries
    number: int

    @property
    def label(self):
        if len(self.series.steps) == 1:
            return self.series.name
        return f"{self.series.name} · {self.number} из {len(self.series.steps)}"


ACHIEVEMENT_SERIES: tuple[AchievementSeries, ...] = ()
SERIES_BY_SLUG = {
    slug: SeriesPosition(series, number)
    for series in ACHIEVEMENT_SERIES
    for number, slug in enumerate(series.steps, start=1)
}


@dataclass(frozen=True)
class AwardBatch:
    name: str
    path: str
    user_ids: list[int]
    series_position: SeriesPosition | None = None


@dataclass(frozen=True)
class GroupAward:
    slug: str
    name: str
    description: str
    day: str
    user_ids: tuple[int, ...]

    @property
    def path(self):
        return f"/achievements/{self.slug}"


class Store:
    def __init__(self, path):
        self.path = path
        with self.transaction() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS consent (
                    user_id INTEGER, changed_at REAL, enabled INTEGER,
                    PRIMARY KEY (user_id, changed_at)
                );
                CREATE TABLE IF NOT EXISTS messages (
                    chat_id INTEGER, message_id INTEGER, user_id INTEGER, sent_at INTEGER,
                    PRIMARY KEY (chat_id, message_id)
                );
                CREATE TABLE IF NOT EXISTS awards (
                    user_id INTEGER PRIMARY KEY, day TEXT
                );
                CREATE TABLE IF NOT EXISTS error_awards (
                    user_id INTEGER PRIMARY KEY, day TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS daily (
                    day TEXT PRIMARY KEY, sent INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS last_activity (
                    user_id INTEGER PRIMARY KEY, sent_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS silence_awards (
                    user_id INTEGER NOT NULL, tier INTEGER NOT NULL, day TEXT NOT NULL,
                    PRIMARY KEY (user_id, tier)
                );
                CREATE TABLE IF NOT EXISTS message_reactions (
                    chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL, reactor_id INTEGER NOT NULL,
                    PRIMARY KEY (chat_id, message_id, reactor_id)
                );
                CREATE TABLE IF NOT EXISTS reaction_awards (
                    user_id INTEGER PRIMARY KEY, day TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS elephant_letter_counts (
                    user_id INTEGER PRIMARY KEY, count INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS elephant_awards (
                    user_id INTEGER PRIMARY KEY, day TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS short_video_messages (
                    chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
                    PRIMARY KEY (chat_id, message_id)
                );
                CREATE TABLE IF NOT EXISTS tiktoker_awards (
                    user_id INTEGER PRIMARY KEY, day TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS group_awards (
                    slug TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL,
                    day TEXT NOT NULL, digest_day TEXT NOT NULL, digest_sent INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS group_award_members (
                    slug TEXT NOT NULL REFERENCES group_awards(slug), user_id INTEGER NOT NULL,
                    PRIMARY KEY (slug, user_id)
                );
            """)
            # Include regular messages recorded by older versions, even after a rollback.
            db.execute("""
                INSERT INTO last_activity
                SELECT user_id, max(sent_at) FROM messages
                WHERE message_id > 0 GROUP BY user_id
                ON CONFLICT(user_id) DO UPDATE SET sent_at = excluded.sent_at
                WHERE excluded.sent_at > last_activity.sent_at
            """)

    @contextmanager
    def transaction(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            yield db

    def set_consent(self, user_id, enabled, changed_at):
        with self.transaction() as db:
            db.execute("INSERT OR REPLACE INTO consent VALUES (?, ?, ?)",
                       (user_id, changed_at, enabled))

    def record_message(self, chat_id, message_id, user_id, sent_at, *, count_for_message_award=True,
                       telegram_message=None):
        with self.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            consent = db.execute("""
                SELECT enabled FROM consent WHERE user_id = ? AND changed_at <= ?
                ORDER BY changed_at DESC LIMIT 1
            """, (user_id, sent_at)).fetchone()
            if consent != (1,):
                return False
            if count_for_message_award and not db.execute(
                "INSERT OR IGNORE INTO messages VALUES (?, ?, ?, ?)",
                (chat_id, message_id, user_id, sent_at),
            ).rowcount:
                return False
            text = telegram_message.get("text") if telegram_message else None
            entities = telegram_message.get("entities", ()) if telegram_message else ()
            has_link = any(entity.get("type") in {"url", "text_link"} for entity in entities)
            text_letter_count = (
                sum(text.count(letter) for letter in "zZvV")
                if isinstance(text, str) and not has_link else 0
            )
            if text_letter_count:
                db.execute("""
                    INSERT INTO elephant_letter_counts VALUES (?, ?)
                    ON CONFLICT(user_id) DO UPDATE
                    SET count = elephant_letter_counts.count + excluded.count
                """, (user_id, text_letter_count))
            if telegram_message and has_short_video_link(telegram_message):
                db.execute("INSERT OR IGNORE INTO short_video_messages VALUES (?, ?, ?)",
                           (chat_id, message_id, user_id))
            db.execute("""
                INSERT INTO last_activity VALUES (?, ?)
                ON CONFLICT(user_id) DO UPDATE SET sent_at = excluded.sent_at
                WHERE excluded.sent_at > last_activity.sent_at
            """, (user_id, sent_at))
            return True

    def record_reaction(self, chat_id, message_id, reactor_id, reacted_at):
        with self.transaction() as db:
            result = db.execute("""
                INSERT OR IGNORE INTO message_reactions
                SELECT message.chat_id, message.message_id, :reactor
                FROM messages AS message
                WHERE message.chat_id = :chat AND message.message_id = :message
                  AND message.user_id != :reactor AND message.sent_at <= :time
                  AND (SELECT enabled FROM consent
                       WHERE user_id = :reactor AND changed_at <= :time
                       ORDER BY changed_at DESC LIMIT 1) = 1
                  AND (SELECT enabled FROM consent
                       WHERE user_id = message.user_id AND changed_at <= :time
                       ORDER BY changed_at DESC LIMIT 1) = 1
            """, {"chat": chat_id, "message": message_id, "reactor": reactor_id, "time": reacted_at})
            return result.rowcount == 1

    def award_daily(self, local_date, checked_at=None):
        if checked_at is None:
            checked_at = time.time()
        with self.transaction() as db:
            if not db.execute("INSERT OR IGNORE INTO daily(day) VALUES (?)",
                              (local_date,)).rowcount:
                return 0
            result = db.execute("""
                INSERT OR IGNORE INTO awards
                SELECT messages.user_id, ?
                FROM messages
                GROUP BY messages.user_id
                HAVING count(*) >= ?
                   AND (
                       SELECT enabled FROM consent
                       WHERE consent.user_id = messages.user_id
                       ORDER BY changed_at DESC LIMIT 1
                   ) = 1
            """, (local_date, AWARD_MESSAGE_COUNT))
            awarded = result.rowcount + self._award_silence(db, local_date, checked_at)
            error_awards = db.execute("""
                INSERT OR IGNORE INTO error_awards
                SELECT messages.user_id, ?
                FROM messages
                GROUP BY messages.user_id
                HAVING count(*) >= ?
                   AND (
                       SELECT enabled FROM consent
                       WHERE consent.user_id = messages.user_id
                       ORDER BY changed_at DESC LIMIT 1
                   ) = 1
            """, (local_date, ERROR_AWARD_MESSAGE_COUNT))
            awarded += error_awards.rowcount
            elephant = db.execute("""
                INSERT OR IGNORE INTO elephant_awards
                SELECT counts.user_id, ?
                FROM elephant_letter_counts AS counts
                WHERE counts.count >= ?
                  AND (SELECT enabled FROM consent WHERE user_id = counts.user_id
                       ORDER BY changed_at DESC LIMIT 1) = 1
            """, (local_date, ELEPHANT_AWARD_LETTER_COUNT))
            awarded += elephant.rowcount
            tiktoker = db.execute("""
                INSERT OR IGNORE INTO tiktoker_awards
                SELECT video.user_id, ?
                FROM short_video_messages AS video
                GROUP BY video.user_id
                HAVING count(*) >= ?
                   AND (SELECT enabled FROM consent WHERE user_id = video.user_id
                        ORDER BY changed_at DESC LIMIT 1) = 1
            """, (local_date, TIKTOKER_AWARD_MESSAGE_COUNT))
            awarded += tiktoker.rowcount
            reactions = db.execute("""
                INSERT OR IGNORE INTO reaction_awards
                SELECT DISTINCT message.user_id, ?
                FROM (
                    SELECT chat_id, message_id FROM message_reactions
                    GROUP BY chat_id, message_id HAVING count(*) >= ?
                ) AS qualified
                JOIN messages AS message USING (chat_id, message_id)
                WHERE (SELECT enabled FROM consent WHERE user_id = message.user_id
                       ORDER BY changed_at DESC LIMIT 1) = 1
            """, (local_date, REACTION_AWARD_COUNT))
            awarded += reactions.rowcount
            group_pending = db.execute("SELECT 1 FROM group_awards WHERE digest_day = ? AND digest_sent = 0 LIMIT 1", (local_date,)).fetchone()
            if not awarded and not group_pending:
                db.execute("UPDATE daily SET sent = 1 WHERE day = ?", (local_date,))
            return awarded

    @staticmethod
    def _award_silence(db, local_date, checked_at):
        candidates = db.execute("""
            SELECT activity.user_id, activity.sent_at,
                   (SELECT min(started.changed_at) FROM consent AS started
                    WHERE started.user_id = activity.user_id AND started.enabled = 1
                      AND NOT EXISTS (
                          SELECT 1 FROM consent AS stopped
                          WHERE stopped.user_id = started.user_id AND stopped.enabled = 0
                            AND stopped.changed_at >= started.changed_at
                      )),
                   COALESCE((SELECT max(tier) FROM silence_awards
                             WHERE user_id = activity.user_id), 0)
            FROM last_activity AS activity
        """)
        awards = [
            (user_id, current_tier + 1, local_date)
            for user_id, last_message, consent_since, current_tier in candidates
            if consent_since is not None and current_tier < len(SILENCE_TIERS)
            and checked_at - max(last_message, consent_since) >= SILENCE_TIERS[current_tier].days * SECONDS_PER_DAY
        ]
        db.executemany("INSERT INTO silence_awards VALUES (?, ?, ?)", awards)
        return len(awards)

    def profile(self, user_id):
        with self.transaction() as db:
            consent = db.execute("SELECT enabled FROM consent WHERE user_id = ? "
                                 "ORDER BY changed_at DESC LIMIT 1", (user_id,)).fetchone()
            award = db.execute("SELECT day FROM awards WHERE user_id = ?", (user_id,)).fetchone()
            return bool(consent and consent[0]), award[0] if award else None

    def apply_group_award(self, slug, name, description, user_ids, day):
        members = tuple(sorted(user_ids))
        with self.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = self._group_award(db, slug)
            if existing:
                if (existing.name, existing.description, existing.user_ids) != (name, description, members):
                    raise ValueError("Уже выданную групповую ачивку нельзя изменять")
                return False
            sent = db.execute("SELECT sent FROM daily WHERE day = ?", (day,)).fetchone()
            digest_day = (date.fromisoformat(day) + timedelta(days=1)).isoformat() if sent and sent[0] else day
            db.execute("INSERT INTO group_awards (slug, name, description, day, digest_day) VALUES (?, ?, ?, ?, ?)",
                       (slug, name, description, day, digest_day))
            db.executemany("INSERT INTO group_award_members VALUES (?, ?)",
                           ((slug, user_id) for user_id in members))
            return True

    @staticmethod
    def _group_award(db, slug):
        row = db.execute("SELECT slug, name, description, day FROM group_awards WHERE slug = ?", (slug,)).fetchone()
        if row is None:
            return None
        members = tuple(user_id for user_id, in db.execute(
            "SELECT user_id FROM group_award_members WHERE slug = ? ORDER BY user_id", (slug,)))
        return GroupAward(*row, members)

    def group_award(self, slug):
        with self.transaction() as db:
            return self._group_award(db, slug)

    def group_awards_for_user(self, user_id):
        with self.transaction() as db:
            slugs = [slug for slug, in db.execute(
                "SELECT slug FROM group_award_members WHERE user_id = ? ORDER BY slug", (user_id,))]
            return [self._group_award(db, slug) for slug in slugs]

    def discovered_group_awards(self):
        with self.transaction() as db:
            return db.execute("SELECT slug, name FROM group_awards").fetchall()

    def group_digest_sent(self, slug):
        with self.transaction() as db:
            row = db.execute("SELECT digest_sent FROM group_awards WHERE slug = ?", (slug,)).fetchone()
            return bool(row and row[0])

    def mark_group_digest_sent(self, slug):
        with self.transaction() as db:
            db.execute("UPDATE group_awards SET digest_sent = 1 WHERE slug = ?", (slug,))

    def silence_history(self, user_id):
        with self.transaction() as db:
            return db.execute("""
                SELECT tier, day FROM silence_awards
                WHERE user_id = ? AND tier BETWEEN 1 AND ?
                ORDER BY tier
            """, (user_id, len(SILENCE_TIERS))).fetchall()

    def reaction_award_day(self, user_id):
        with self.transaction() as db:
            row = db.execute("SELECT day FROM reaction_awards WHERE user_id = ?", (user_id,)).fetchone()
            return row[0] if row else None

    def elephant_award_day(self, user_id):
        with self.transaction() as db:
            row = db.execute("SELECT day FROM elephant_awards WHERE user_id = ?", (user_id,)).fetchone()
            return row[0] if row else None

    def tiktoker_award_day(self, user_id):
        with self.transaction() as db:
            row = db.execute("SELECT day FROM tiktoker_awards WHERE user_id = ?", (user_id,)).fetchone()
            return row[0] if row else None

    def error_award_day(self, user_id):
        with self.transaction() as db:
            row = db.execute("SELECT day FROM error_awards WHERE user_id = ?", (user_id,)).fetchone()
            return row[0] if row else None

    def achievement_holders(self, slug):
        with self.transaction() as db:
            if slug in SILENCE_BY_SLUG:
                tier, _ = SILENCE_BY_SLUG[slug]
                return db.execute(
                    "SELECT user_id, day FROM silence_awards WHERE tier = ? ORDER BY user_id",
                    (tier,),
                ).fetchall()
            if slug == REACTION_AWARD_SLUG:
                return db.execute(
                    "SELECT user_id, day FROM reaction_awards ORDER BY user_id",
                ).fetchall()
            if slug == ELEPHANT_AWARD_SLUG:
                return db.execute(
                    "SELECT user_id, day FROM elephant_awards ORDER BY user_id",
                ).fetchall()
            if slug == TIKTOKER_AWARD_SLUG:
                return db.execute(
                    "SELECT user_id, day FROM tiktoker_awards ORDER BY user_id",
                ).fetchall()
            if slug == ERROR_AWARD_SLUG:
                return db.execute(
                    "SELECT user_id, day FROM error_awards ORDER BY user_id",
                ).fetchall()
            if slug == AWARD_SLUG:
                return db.execute(
                    "SELECT user_id, day FROM awards ORDER BY user_id",
                ).fetchall()
            if self._group_award(db, slug):
                return db.execute("""SELECT user_id, day FROM group_award_members
                                    JOIN group_awards USING (slug) WHERE slug = ? ORDER BY user_id""", (slug,)).fetchall()
            return []

    def achievement_discovered(self, slug=AWARD_SLUG):
        with self.transaction() as db:
            if slug in SILENCE_BY_SLUG:
                number, _ = SILENCE_BY_SLUG[slug]
                return db.execute("SELECT 1 FROM silence_awards WHERE tier = ? LIMIT 1",
                                  (number,)).fetchone() is not None
            if slug == REACTION_AWARD_SLUG:
                return db.execute("SELECT 1 FROM reaction_awards LIMIT 1").fetchone() is not None
            if slug == ELEPHANT_AWARD_SLUG:
                return db.execute("SELECT 1 FROM elephant_awards LIMIT 1").fetchone() is not None
            if slug == TIKTOKER_AWARD_SLUG:
                return db.execute("SELECT 1 FROM tiktoker_awards LIMIT 1").fetchone() is not None
            if slug == ERROR_AWARD_SLUG:
                return db.execute("SELECT 1 FROM error_awards LIMIT 1").fetchone() is not None
            return (self._group_award(db, slug) is not None or
                    slug == AWARD_SLUG and db.execute("SELECT 1 FROM awards LIMIT 1").fetchone() is not None)

    def pending_digest(self):
        with self.transaction() as db:
            row = db.execute("SELECT day FROM daily WHERE sent = 0 ORDER BY day LIMIT 1").fetchone()
            if row is None:
                return None
            day = row[0]
            users = [user_id for user_id, in db.execute(
                "SELECT user_id FROM awards WHERE day = ? ORDER BY user_id", (day,),
            )]
            groups = [AwardBatch(AWARD_NAME, AWARD_PATH, users)] if users else []
            error_users = [user_id for user_id, in db.execute(
                "SELECT user_id FROM error_awards WHERE day = ? ORDER BY user_id", (day,),
            )]
            if error_users:
                groups.append(AwardBatch(ERROR_AWARD_NAME, ERROR_AWARD_PATH, error_users))
            reaction_users = [user_id for user_id, in db.execute(
                "SELECT user_id FROM reaction_awards WHERE day = ? ORDER BY user_id", (day,),
            )]
            if reaction_users:
                groups.append(AwardBatch(REACTION_AWARD_NAME, REACTION_AWARD_PATH, reaction_users))
            elephant_users = [user_id for user_id, in db.execute(
                "SELECT user_id FROM elephant_awards WHERE day = ? ORDER BY user_id", (day,),
            )]
            if elephant_users:
                groups.append(AwardBatch(ELEPHANT_AWARD_NAME, ELEPHANT_AWARD_PATH, elephant_users))
            tiktoker_users = [user_id for user_id, in db.execute(
                "SELECT user_id FROM tiktoker_awards WHERE day = ? ORDER BY user_id", (day,),
            )]
            if tiktoker_users:
                groups.append(AwardBatch(TIKTOKER_AWARD_NAME, TIKTOKER_AWARD_PATH, tiktoker_users))
            tiers = db.execute("""
                SELECT tier, user_id FROM silence_awards
                WHERE day = ? AND tier BETWEEN 1 AND ?
                ORDER BY tier, user_id
            """, (day, len(SILENCE_TIERS)))
            for tier, members in groupby(tiers, key=lambda row: row[0]):
                achievement = SILENCE_TIERS[tier - 1]
                groups.append(AwardBatch(achievement.name, achievement.path, [user_id for _, user_id in members],
                                         SERIES_BY_SLUG.get(achievement.slug)))
            for slug, name in db.execute("SELECT slug, name FROM group_awards WHERE digest_day = ? AND digest_sent = 0 ORDER BY slug", (day,)):
                member_ids = [user_id for user_id, in db.execute(
                    "SELECT user_id FROM group_award_members WHERE slug = ? ORDER BY user_id", (slug,))]
                groups.append(AwardBatch(name, f"/achievements/{slug}", member_ids))
            return day, groups

    def mark_digest_sent(self, local_date):
        with self.transaction() as db:
            db.execute("UPDATE daily SET sent = 1 WHERE day = ?", (local_date,))
            db.execute("UPDATE group_awards SET digest_sent = 1 WHERE digest_day = ?", (local_date,))
