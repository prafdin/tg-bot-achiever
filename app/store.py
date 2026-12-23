from dataclasses import replace

import sqlite3
import time
from datetime import date, timedelta
from contextlib import closing, contextmanager
from app.rules import AwardBatch, AwardGrant, GroupAward, Observation, load_rules
from app.coins import initialize as initialize_coins, credit_award, validate_reward


class Store:
    def __init__(self, path, *, rules_factory=load_rules):
        self.path = path
        self.rules = rules_factory(self)
        with self.transaction() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS consent (
                    user_id INTEGER, changed_at REAL, enabled INTEGER,
                    PRIMARY KEY (user_id, changed_at)
                );
                CREATE TABLE IF NOT EXISTS observed_messages (
                    chat_id INTEGER, message_id INTEGER, user_id INTEGER, sent_at INTEGER,
                    PRIMARY KEY (chat_id, message_id)
                );
                CREATE TABLE IF NOT EXISTS daily (
                    day TEXT PRIMARY KEY, sent INTEGER NOT NULL DEFAULT 0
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
            self.rules.initialize(db)
            # Older versions keep group rewards in this table without an amount.
            columns = {row[1] for row in db.execute('PRAGMA table_info(group_awards)')}
            if 'reward_amount' not in columns:
                db.execute('ALTER TABLE group_awards ADD COLUMN reward_amount INTEGER NOT NULL DEFAULT 1')
            initialize_coins(db)
            if not db.in_transaction:
                db.execute('BEGIN IMMEDIATE')
            self._credit_rule_awards(db)
            for slug, day, amount, identity in db.execute(
                'SELECT slug, day, reward_amount, user_id FROM group_awards JOIN group_award_members USING (slug)'
            ).fetchall():
                credit_award(db, self._group_grant(slug, identity, day, amount))

    @contextmanager
    def transaction(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            yield db

    def set_consent(self, user_id, enabled, changed_at):
        with self.transaction() as db:
            db.execute("INSERT OR REPLACE INTO consent VALUES (?, ?, ?)",
                       (user_id, changed_at, enabled))

    @staticmethod
    def _consented(db, user_id, at):
        return db.execute("SELECT enabled FROM consent WHERE user_id = ? AND changed_at <= ? "
                          "ORDER BY changed_at DESC LIMIT 1", (user_id, at)).fetchone() == (1,)

    def consent_enabled(self, user_id):
        with self.transaction() as db:
            return self._consented(db, user_id, float('inf'))

    def record_message(self, chat_id, message_id, user_id, sent_at, *, is_reply=False,
                       telegram_message=None):
        with self.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            if not self._consented(db, user_id, sent_at):
                return False
            if not db.execute("INSERT OR IGNORE INTO observed_messages VALUES (?, ?, ?, ?)",
                              (chat_id, message_id, user_id, sent_at)).rowcount:
                return False
            message = telegram_message or {}
            reply = message.get('reply_to_message') or {}
            original = db.execute("SELECT user_id FROM observed_messages WHERE chat_id = ? "
                                  "AND message_id = ? AND sent_at <= ?", 
                                  (chat_id, reply.get('message_id'), sent_at)).fetchone()
            other_id = original[0] if original else (reply.get('from') or {}).get('id')
            event = Observation(chat_id, message_id, user_id, sent_at, message, is_reply,
                                original is not None, self._consented(db, other_id, sent_at), other_id)
            return self.rules.observe_message(db, event)

    def record_reaction(self, chat_id, message_id, reactor_id, reacted_at, *,
                        reaction_count=1, source_update_id=None):
        with self.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            if not self._consented(db, reactor_id, reacted_at):
                return False
            original = db.execute("SELECT user_id FROM observed_messages WHERE chat_id = ? "
                                  "AND message_id = ? AND sent_at <= ?",
                                  (chat_id, message_id, reacted_at)).fetchone()
            other_id = original[0] if original else None
            event = Observation(chat_id, message_id, reactor_id, reacted_at, {}, False,
                                original is not None, self._consented(db, other_id, reacted_at), other_id,
                                reaction_count=reaction_count, source_update_id=source_update_id)
            return self.rules.observe_reaction(db, event)

    def award_daily(self, local_date, checked_at=None):
        with self.transaction() as db:
            db.execute('BEGIN IMMEDIATE')
            if not db.execute('INSERT OR IGNORE INTO daily(day) VALUES (?)', (local_date,)).rowcount:
                return 0
            awarded = self.rules.award_daily(db, local_date, time.time() if checked_at is None else checked_at)
            self._credit_rule_awards(db)
            pending = db.execute('SELECT 1 FROM group_awards WHERE digest_day = ? AND digest_sent = 0',
                                 (local_date,)).fetchone()
            if not awarded and not pending:
                db.execute('UPDATE daily SET sent = 1 WHERE day = ?', (local_date,))
            return awarded

    def _credit_rule_awards(self, db):
        for grant in self.rules.award_grants(db):
            credit_award(db, grant)

    @staticmethod
    def _group_grant(slug, user_id, day, amount):
        return AwardGrant(f'group:{slug}', user_id, slug, day, amount)

    def coin_balance(self, user_id):
        with self.transaction() as db:
            return db.execute('SELECT COALESCE(sum(amount), 0) FROM coin_operations WHERE user_id = ?',
                              (user_id,)).fetchone()[0]

    def profile_awards(self, user_id):
        current, history = self.rules.profile_awards(user_id)
        for group in self.group_awards_for_user(user_id):
            award = {'name': group.name, 'path': group.path, 'day': group.day,
                     'grant_id': f'group:{group.slug}'}
            current.append(award)
            history.append(award)
        with self.transaction() as db:
            amounts = dict(db.execute(
                "SELECT grant_id, amount FROM coin_operations WHERE user_id = ? AND kind = 'award'", (user_id,)))
        for award in history:
            award['reward_amount'] = amounts[award['grant_id']]
        return current, sorted(history, key=lambda a: a['day'], reverse=True)

    def achievement_discovered(self, slug):
        return self.group_award(slug) is not None or self.rules.achievement_discovered(slug)

    def achievement_holders(self, slug):
        group = self.group_award(slug)
        if group:
            return [(identity, group.day) for identity in group.user_ids]
        return self.rules.achievement_holders(slug)

    def discovered(self):
        awards = self.rules.discovered()
        for slug, name in self.discovered_group_awards():
            detail = self.rules.group_image(slug)
            awards.append({'name': name, 'path': f'/achievements/{slug}', **detail})
        return sorted(awards, key=lambda a: (a['name'].casefold(), a['path']))

    def detail(self, slug):
        group = self.group_award(slug)
        if group:
            return {'award_name': group.name, 'description': group.description,
                    'criterion': 'Общая ачивка участников', 'reward_amount': group.reward_amount,
                    **self.rules.group_image(slug)}
        return {**self.rules.detail(slug), 'reward_amount': self.rules.reward_amount(slug)}

    def pending_digest(self):
        with self.transaction() as db:
            row = db.execute('SELECT day FROM daily WHERE sent = 0 ORDER BY day LIMIT 1').fetchone()
            if row is None:
                return None
            day = row[0]
            groups = [replace(batch, reward_amount=self.rules.reward_amount(batch.path.rsplit('/', 1)[-1]))
                      for batch in self.rules.digest(db, day)]
            for slug, name, amount in db.execute('SELECT slug, name, reward_amount FROM group_awards WHERE digest_day = ? AND digest_sent = 0 ORDER BY slug', (day,)):
                members = [uid for uid, in db.execute('SELECT user_id FROM group_award_members WHERE slug = ? ORDER BY user_id', (slug,))]
                groups.append(AwardBatch(name, f'/achievements/{slug}', members, reward_amount=amount))
            return day, groups

    def apply_group_award(self, slug, name, description, user_ids, day, *, reward_amount):
        validate_reward(reward_amount)
        members = tuple(sorted(user_ids))
        with self.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = self._group_award(db, slug)
            if existing:
                if (existing.name, existing.description, existing.user_ids, existing.reward_amount) != (name, description, members, reward_amount):
                    raise ValueError("Уже выданную групповую ачивку нельзя изменять")
                return False
            sent = db.execute("SELECT sent FROM daily WHERE day = ?", (day,)).fetchone()
            digest_day = (date.fromisoformat(day) + timedelta(days=1)).isoformat() if sent and sent[0] else day
            db.execute("INSERT INTO group_awards (slug, name, description, day, digest_day, reward_amount) VALUES (?, ?, ?, ?, ?, ?)",
                       (slug, name, description, day, digest_day, reward_amount))
            db.executemany("INSERT INTO group_award_members VALUES (?, ?)",
                           ((slug, user_id) for user_id in members))
            for identity in members:
                credit_award(db, self._group_grant(slug, identity, day, reward_amount))
            return True

    @staticmethod
    def _group_award(db, slug):
        row = db.execute("SELECT slug, name, description, day, reward_amount FROM group_awards WHERE slug = ?", (slug,)).fetchone()
        if row is None:
            return None
        members = tuple(user_id for user_id, in db.execute(
            "SELECT user_id FROM group_award_members WHERE slug = ? ORDER BY user_id", (slug,)))
        return GroupAward(*row[:4], members, row[4])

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

    def mark_digest_sent(self, local_date):
        with self.transaction() as db:
            db.execute("UPDATE daily SET sent = 1 WHERE day = ?", (local_date,))
            db.execute("UPDATE group_awards SET digest_sent = 1 WHERE digest_day = ?", (local_date,))

