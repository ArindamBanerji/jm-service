"""Hosted HTTP contracts. All payloads reject unknown fields."""
from __future__ import annotations

from datetime import date
from typing import Any, Annotated, Generic, Literal, TypeVar
from uuid import UUID
from jm_hosted.contracts import MachineId, Name as Name, Opaque as Opaque, ReferenceId, SpaceName, UtcTimestamp, screen_text
from pydantic import AfterValidator
from jm_hosted.timing import normalize_timestamp
from jm_hosted.scoring.uncertainty import uncertainty_score as distance_uncertainty
from typing import Self
from pydantic import model_validator, AwareDatetime, PrivateAttr, BaseModel, ConfigDict, Field, HttpUrl, Json

Unit = Annotated[float, Field(strict=True, ge=0, le=1, allow_inf_nan=False)]
PlanName = Literal["free", "starter", "pro", "business", "enterprise"]
EvidencePolicy = Literal["reported", "attested_only"]
EvidenceSource = Literal["reported", "attested"]
Verdict = Literal["CONFIRM", "OVERRIDE", "NO_LABEL"]
class Wire(BaseModel):
    model_config = ConfigDict(extra="forbid")
class TenantCreate(Wire):
    email: str = Field(min_length=3, max_length=254)
    zdr: bool = Field(default=False, strict=True)
class TenantCreated(Wire):
    tenant_id: UUID
    zdr: bool
StoredTag = Annotated[str, Field(strict=True, min_length=1, max_length=64,
    pattern=r"^((run|entity|framework|version|dataset|row|total|failed|status|entity_id|framework_version|dataset_revision|row_index|total_rows):)?[A-Za-z0-9_-]+$")]
ReferenceTag = Annotated[StoredTag, AfterValidator(screen_text)]

class Reference(Wire):
    reference_id: ReferenceId
    reference_tags: list[ReferenceTag] = Field(default_factory=list, max_length=5)
class BrainConfig(Wire):
    enabled: bool = False
    k: int = Field(default=10, strict=True, ge=1, le=100)
    risk_threshold: Unit = 0.5
    outcome_schema: Literal["quality_v1"] = "quality_v1"


class PolicyDates(Wire):
    effective_from: date | None = None
    effective_until: date | None = None

    @model_validator(mode="after")
    def ordered_dates(self) -> Self:
        if self.effective_from and self.effective_until and self.effective_from >= self.effective_until:
            raise ValueError("effective_from must precede effective_until")
        return self


ScorerType = Literal["profile", "glvq"]
PrototypeCount = Annotated[int, Field(strict=True, ge=2, le=8)]


class SpaceCreate(PolicyDates):
    scorer_type: ScorerType = "profile"
    prototypes_per_category: PrototypeCount = 3
    brain: BrainConfig | None = None
    name: SpaceName
    categories: list[SpaceName] = Field(min_length=1, max_length=32)
    actions: list[SpaceName] = Field(min_length=2, max_length=32)
    factors: list[SpaceName] = Field(min_length=1, max_length=64)
    prior: list[Unit] | None = Field(default=None, max_length=32 * 32 * 8 * 64,
        description="Flat category/action/factor cold prior, or category/action/prototype/factor for GLVQ.")
    oracle_policy: MachineId
    evidence_policy: EvidencePolicy = "reported"
    # Category-specific overrides retain the space checkpoint geometry.  They
    # are intentionally additive so existing spaces and scorer snapshots load
    # unchanged.
    category_scorers: dict[SpaceName, ScorerType] = Field(default_factory=dict)
    category_prototypes: dict[SpaceName, PrototypeCount] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_category_scorers(self) -> Self:
        unknown = set(self.category_scorers) | set(self.category_prototypes)
        if unknown - set(self.categories):
            raise ValueError("Category scorer override names must exist in categories")
        return self

    @property
    def prototype_slots(self) -> int:
        return self.prototypes_per_category if self.scorer_type == "glvq" else 1


class ScorerUpdate(Wire):
    scorer_type: ScorerType
    prototypes_per_category: PrototypeCount | None = None
    prior: list[Unit] | None = Field(default=None, max_length=32 * 32 * 8 * 64,
        description="Flat category/action/factor cold prior, or category/action/prototype/factor for GLVQ.")


class Space(Wire):
    id: UUID
    created_at: UtcTimestamp | None = None
    config: SpaceCreate
    revision: int
    evidence_policy: EvidencePolicy = "reported"


class ScorerUpdateResult(Space):
    warning: str | None = None


class ScoreIn(Wire):
    task_id: UUID | None = None
    reference: Reference
    category: Name
    factors: dict[Name, Unit] | None = None
    # UUID values continue to address persistent entity records; arbitrary
    # strings are accepted for additive Entity Memory target encoding.
    entity_id: UUID | str | None = None
    agent_id: UUID | None = None
class ExplicitScoreIn(ScoreIn):
    # Explicit selection takes precedence even when a caller supplies a date.
    as_of: Any = Field(default=None, exclude=True)


class RoutedScoreIn(ScoreIn):
    as_of: date


class Ranked(Wire):
    action: Name
    probability: Unit
    distance: float
class Score(Wire):
    task_id: UUID | None = Field(default=None, exclude_if=lambda value: value is None)
    receipt_id: UUID
    action: Name
    ranked: list[Ranked]
    uncertainty_score: Unit = Field(default_factory=lambda data: distance_uncertainty(r.distance for r in data["ranked"]))
    confidence: Unit
    category: Name
    tier: Literal["SHADOW","PROPOSE","ACT"]
    revision: int
    feedback_url: str | None = None
    propagated_factors: dict[str, Unit] = Field(default_factory=dict)
    entity_offset: float = 0.0
    entity_count: int = 0
    entity_stats: dict[str, float | int] | None = None
class RoutedScore(Score):
    routed_space_id: UUID
    routed_space_name: str


class SignedEvidence(Wire):
    key_id: Opaque
    state: Literal["pending", "review", "immature", "ambiguous", "success"]
    successful_action: Name | None = None
    signature: str = Field(pattern=r"^[0-9a-f]{128}$", min_length=128, max_length=128)
class ObservedTime(Wire):
    observed_at: AwareDatetime
    _legacy_observed_at: str = PrivateAttr()

    def model_post_init(self, context: Any) -> None:
        # Older persisted replay digests included the original numeric offset.
        self._legacy_observed_at = self.observed_at.isoformat()
        self.observed_at = normalize_timestamp(self.observed_at)


class VerifyIn(ObservedTime):
    task_id: UUID | None = None
    outcome_quality: Unit | None = Field(default=None, description=(
        "Measured quality from the tenant's oracle, from 0 to 1 (higher is better). "
        "Include the numeric outcome_quality and outcome_schema='quality_v1' in signed evidence claims."
    ))
    receipt_id: UUID
    evidence_id: MachineId
    executed_action: Name
    factors: dict[Name, Unit] | None = None
    signed_evidence: SignedEvidence | None = None

class Gate(Wire):
    category: Name
    verified: int
    alpha: Unit
    q: Unit | None
    signal: float
    theta: float | None
    status: Literal["OPEN","CLOSED"]
    evidence_basis: Literal["reported", "attested", "mixed"]
    reported_count: int
    attested_count: int
class GateView(Wire):
    revision: int
    categories: list[Gate]
class RoutedSpace(Space):
    gate: GateView


class Verification(Wire):
    outcome_quality: Unit | None = None
    entity_alert: dict[str, Any] | None = None
    receipt_id: UUID
    evidence_id: Name
    verdict: Verdict
    resolved_action: Name | None
    gate: Gate
    learned: bool
    propagated_to: list[str] = Field(default_factory=list)
    propagation_errors: list[str] = Field(default_factory=list)
    revision: int
    evidence_source: EvidenceSource
class Jev(Wire):
    scored: int
    paired: int
    coverage: Unit | None
    cold_accuracy: Unit | None
    learned_accuracy: Unit | None
    delta: float | None
    catchup_n: int | None
class LedgerEntry(Wire):
    reference_id: Opaque
    reference_tags: list[StoredTag] = Field(max_length=5)
    factors: list[Unit] | None = None
    event_id: UUID
    at: UtcTimestamp
    kind: Literal["score","verification"]
    data: Score | Verification
class PageQuery(Wire):
    limit: int = Field(default=50, ge=1, le=100)
    cursor: str | None = None
T = TypeVar("T")
class Page(Wire, Generic[T]):
    items: list[T]
    next_cursor: str | None
SpacePage = Page[Space]
LedgerPage = Page[LedgerEntry]
class Choice(Wire):
    type: Literal["choice"]
    options: list[Name]
class CompatIn(Wire):
    space_id: UUID
    state: Json[ScoreIn]
    questions: dict[Name, Choice]
class CompatOut(Wire):
    answers: dict[str, Ranked]
    jm: Score
class DailyDecisions(Wire):
    day: date
    count: int


class Usage(Wire):
    tenant_id: str
    month: date
    plan: PlanName
    scored: int
    verified: int
    quota: int | None
    tier: str
    decisions_this_month: int
    decisions_limit: int | None
    spaces_used: int
    spaces_limit: int | None
    entities_used: int
    entities_limit: int | None
    scans_this_month: int
    scans_limit: int | None
    billing_period_start: date
    billing_period_end: date
    days_remaining: int
    usage_pct: float
    accrued_usd: str
    daily: list[DailyDecisions] | None = None
    key_role: str | None = None
    key_id: str | None = None
    space_limit: int | None = None


class HookIn(Wire):
    url: HttpUrl
    events: set[Verdict] = Field(min_length=1)
class HookPatch(Wire):
    active: bool
class Hook(Wire):
    id: UUID
    url: HttpUrl
    events: set[Verdict]
    active: bool
class HookCreated(Hook):
    signing_secret: str
HookPage = Page[Hook]
class Health(Wire):
    status: Literal["ok","unavailable"]
    version: str
class MisconfiguredHealth(Wire):
    status: Literal["misconfigured"] = "misconfigured"
    missing: list[str]

class Error(Wire):
    code: str
    message: str
    request_id: UUID


class EpochCreate(Wire):
    categories: list[Name] = Field(min_length=1, max_length=32)
    actions: list[Name] = Field(min_length=2, max_length=32)
    factors: list[Name] = Field(min_length=1, max_length=64)
    expressions: dict[Name, dict[str, Any]] = Field(default_factory=dict, max_length=64)
    prior: Any
    parent_epoch: int | None = Field(default=None, ge=0)


class EpochActivate(Wire):
    expected_epoch: int | None = Field(default=None, ge=0)
    warm_start: Any | None = None


class Epoch(Wire):
    id: UUID
    epoch: int
    state: Literal["draft", "active", "retired"]
    geometry_hash: str
    categories: list[str]
    actions: list[str]
    factors: list[str]
    expressions: dict[str, dict[str, Any]]
    prior: Any
    parent_epoch: int | None = None


class EntityHook(Wire):
    id: UUID
    entity_id: UUID | None
    epoch: int
    hook_type: str
    source_receipt_id: UUID
    source_observation_id: UUID | None
    source_watermark: UtcTimestamp | None
    payload: dict[str, Any]
    applies_to_epoch: bool


DreamRuleType = Literal["stale_field_decay", "recompute"]
DreamStatus = Literal["queued", "running", "completed", "failed", "cancelled", "skipped"]


class DreamRuleCreate(Wire):
    name: Name
    rule_type: DreamRuleType
    definition: dict[str, Any]


class DreamRule(Wire):
    id: UUID
    space_id: UUID
    name: Name
    rule_version: int = Field(ge=1)
    rule_type: DreamRuleType
    definition: dict[str, Any]
    status: Literal["active", "disabled"]


class DreamRunCreate(Wire):
    rule_id: UUID


class DreamRun(Wire):
    id: UUID
    space_id: UUID
    rule_id: UUID
    rule_version: int = Field(ge=1)
    epoch: int = Field(ge=0)
    trigger: Literal["manual", "scheduled", "catchup"]
    status: DreamStatus
    scheduled_for: UtcTimestamp | None = None
    created_at: UtcTimestamp | None = None


class DreamScheduleCreate(Wire):
    rule_id: UUID
    interval_seconds: int = Field(ge=60, le=604800)
    enabled: bool = False


class DreamSchedule(Wire):
    id: UUID
    space_id: UUID
    rule_id: UUID
    interval_seconds: int = Field(ge=60, le=604800)
    enabled: bool
    next_run_at: UtcTimestamp | None = None
    revision: int = Field(ge=1)


EpochPage = Page[Epoch]
EntityHookPage = Page[EntityHook]
DreamRulePage = Page[DreamRule]
DreamRunPage = Page[DreamRun]
DreamSchedulePage = Page[DreamSchedule]
