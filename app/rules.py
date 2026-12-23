"""Internal contracts, versioned together with the private rules package."""
from dataclasses import dataclass
from typing import Protocol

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


@dataclass(frozen=True)
class AwardGrant:
    grant_id: str
    user_id: int
    slug: str
    day: str
    reward_amount: int
    subject: str = 'participant'


@dataclass(frozen=True)
class AwardBatch:
    name: str
    path: str
    user_ids: list[int]
    series_position: SeriesPosition | None = None
    reward_amount: int | None = None


@dataclass(frozen=True)
class GroupAward:
    slug: str
    name: str
    description: str
    day: str
    user_ids: tuple[int, ...]
    reward_amount: int

    @property
    def path(self):
        return f"/achievements/{self.slug}"



@dataclass(frozen=True)
class Observation:
    chat_id: int
    message_id: int
    user_id: int
    sent_at: float
    message: dict
    is_reply: bool = False
    original_observed: bool = False
    other_consented: bool = False
    original_user_id: int | None = None
    external_processing_allowed: bool = False
    # Added reaction types only; removals do not produce observations.
    reaction_count: int = 1
    source_update_id: int | None = None


class Rules(Protocol):
    def initialize(self, db): ...
    def award_grants(self, db): ...
    def reward_amount(self, slug: str) -> int: ...
    def observe_message(self, db, event: Observation) -> bool: ...
    def observe_reaction(self, db, event: Observation) -> bool: ...
    def award_daily(self, db, day: str, checked_at: float) -> int: ...
    def profile_awards(self, user_id: int) -> tuple[list, list]: ...
    def discovered(self) -> list[dict]: ...
    def detail(self, slug: str) -> dict: ...
    def achievement_discovered(self, slug: str) -> bool: ...
    def achievement_holders(self, slug: str) -> list: ...
    def digest(self, db, day: str) -> list[AwardBatch]: ...
    def reserved(self, slug: str) -> bool: ...
    def group_image(self, slug: str) -> dict: ...
    def canonical_slug(self, slug: str) -> str: ...


def load_rules(store):
    # No production fallback: silently running without rules loses observations.
    from achiever_rules import Rules
    return Rules(store)
