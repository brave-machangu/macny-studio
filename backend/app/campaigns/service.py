"""Campaign creation, versioning and fact locking."""

from datetime import date
from decimal import Decimal

from pydantic import ValidationError
from sqlalchemy import event, inspect, select, update
from sqlalchemy.orm import Session

from app.campaigns.schemas import CampaignCreate
from app.core import eventlog
from app.core.facts import CampaignFacts
from app.models import Campaign

FACT_COLUMNS = (
    "business_name",
    "location",
    "product",
    "objective",
    "target_audience",
    "brand_colors",
    "currency",
    "original_price",
    "discount_percent",
    "sale_price",
    "start_date",
    "end_date",
    "call_to_action",
    "website",
    "additional_claims",
    "duration_seconds",
    "video_format",
    "creative_style",
    "facts_sha256",
)

# Allowed status transitions (later phases extend this table).
TRANSITIONS: dict[str, set[str]] = {
    "submitted": {"planning", "cancelled"},
    # planning = ATLAS creative strategy (LLM); discovering = producer + verifier discovery
    "planning": {"discovering", "planned", "planning_failed", "cancelled"},
    "discovering": {"planned", "planning_failed", "cancelled"},
    "planned": {"planning", "rendering", "cancelled"},
    "planning_failed": {"planning", "cancelled"},
    "rendering": {"awaiting_verification", "render_failed", "cancelled"},
    "render_failed": {"rendering", "planning", "cancelled"},
    "awaiting_verification": {"verifying", "cancelled"},
    # verifying -> awaiting_verification: interrupted by infrastructure (no verdict, no blame)
    "verifying": {
        "verified",
        "verification_failed",
        "needs_review",
        "awaiting_verification",
        "cancelled",
    },
    # verified = awaiting human approval of a PASS
    "verified": {"approved", "human_rejected", "cancelled"},
    "needs_review": {"approved", "human_rejected", "awaiting_verification", "cancelled"},
    # the single automatic reassignment goes through 'reassigning'
    "verification_failed": {"reassigning", "needs_human", "cancelled"},
    "reassigning": {"rendering", "needs_human", "cancelled"},
    "needs_human": {"planning", "human_rejected", "cancelled"},
    "human_rejected": {"planning", "cancelled"},
    "approved": {"released", "cancelled"},
    "released": set(),
    "cancelled": set(),
}

# Frontend-facing lifecycle stage for every stored status (docs/PHASE_5_WALKTHROUGH.md).
STAGES: dict[str, str] = {
    "submitted": "created",
    "planning": "planning",
    "discovering": "discovering",
    "planned": "planned",
    "rendering": "rendering",
    "awaiting_verification": "awaiting_verification",
    "verifying": "verifying",
    "verification_failed": "reassigning",
    "reassigning": "reassigning",
    "needs_review": "needs_review",
    "verified": "awaiting_human_approval",
    "approved": "approved",
    "released": "released",
    "cancelled": "cancelled",
    "planning_failed": "failed",
    "render_failed": "failed",
    "needs_human": "failed",
    "human_rejected": "rejected",
}
# States in which no automated work is pending (a human or a retry must act next).
RESTING = {
    "submitted",
    "planned",
    "planning_failed",
    "render_failed",
    "awaiting_verification",
    "verified",
    "needs_review",
    "needs_human",
    "human_rejected",
    "approved",
    "released",
    "cancelled",
}
CANCELLABLE = {s for s, nxt in TRANSITIONS.items() if "cancelled" in nxt}


class CampaignError(Exception):
    def __init__(self, code: str, detail: str, status: int = 409) -> None:
        super().__init__(detail)
        self.code = code
        self.status = status


class FactsLockedError(CampaignError):
    def __init__(self, fields: list[str]) -> None:
        super().__init__(
            "facts_locked",
            f"Campaign facts are locked; cannot change {', '.join(fields)}. "
            "Create a new version instead.",
        )
        self.fields = fields


@event.listens_for(Session, "before_flush")
def _guard_locked_facts(session: Session, _ctx, _instances) -> None:
    """Database-layer guard: no code path may modify a locked campaign's facts."""
    for obj in session.dirty:
        if not isinstance(obj, Campaign):
            continue
        state = inspect(obj)
        was_locked = state.attrs.locked.history.deleted or [obj.locked]
        if not any(was_locked):
            continue
        changed = [c for c in FACT_COLUMNS if state.attrs[c].history.has_changes()]
        if changed or state.attrs.locked.history.has_changes():
            raise FactsLockedError(changed or ["locked"])


def facts_of(c: Campaign) -> CampaignFacts:
    def dec(v: str | None) -> Decimal | None:
        return None if v is None else Decimal(v)

    return CampaignFacts(
        business_name=c.business_name,
        product=c.product,
        currency=c.currency,
        start_date=date.fromisoformat(c.start_date),
        end_date=date.fromisoformat(c.end_date),
        call_to_action=c.call_to_action,
        location=c.location,
        website=c.website,
        original_price=dec(c.original_price),
        discount_percent=dec(c.discount_percent),
        sale_price=dec(c.sale_price),
        additional_claims=tuple(c.additional_claims or ()),
    )


def _row_from_brief(brief: CampaignCreate) -> Campaign:
    def s(v: Decimal | None) -> str | None:
        return None if v is None else str(v)

    row = Campaign(
        business_name=brief.business_name,
        location=brief.location,
        product=brief.product,
        objective=brief.objective,
        target_audience=brief.target_audience,
        brand_colors=list(brief.brand_colors),
        currency=brief.currency,
        original_price=s(brief.original_price),
        discount_percent=s(brief.discount_percent),
        sale_price=s(brief.sale_price),
        start_date=brief.start_date.isoformat(),
        end_date=brief.end_date.isoformat(),
        call_to_action=brief.call_to_action,
        website=brief.website,
        additional_claims=list(brief.additional_claims),
        duration_seconds=brief.duration_seconds,
        video_format=brief.video_format,
        creative_style=brief.creative_style,
        facts_sha256="",
    )
    row.facts_sha256 = facts_of(row).sha256()
    return row


def create_campaign(
    session: Session, brief: CampaignCreate, *, today: date, parent: Campaign | None = None
) -> Campaign:
    """Create a campaign submitted for execution: its facts are locked immediately."""
    if brief.start_date < today:
        raise CampaignError("start_in_past", "start_date must not be in the past", 422)
    row = _row_from_brief(brief)
    row.status = "submitted"
    row.locked = True
    if parent is not None:
        row.parent_campaign_id = parent.id
        row.version = parent.version + 1
    session.add(row)
    session.flush()
    eventlog.append(
        session,
        actor="OPERATOR",
        action="campaign.version_created" if parent else "campaign.created",
        outcome="success",
        explanation=(
            f"Campaign '{row.business_name} – {row.product}' v{row.version} submitted; "
            f"facts locked (sha256 {row.facts_sha256[:12]}…)."
        ),
        evidence_refs=[f"campaign:{row.id}"] + ([f"campaign:{parent.id}"] if parent else []),
        campaign_id=row.id,
    )
    session.commit()
    return row


def brief_of(c: Campaign) -> dict:
    """The campaign's fact fields as a CampaignCreate-compatible dict."""
    return {
        "business_name": c.business_name,
        "location": c.location,
        "product": c.product,
        "objective": c.objective,
        "target_audience": c.target_audience,
        "brand_colors": c.brand_colors,
        "currency": c.currency,
        "original_price": c.original_price,
        "discount_percent": c.discount_percent,
        "sale_price": c.sale_price,
        "start_date": c.start_date,
        "end_date": c.end_date,
        "call_to_action": c.call_to_action,
        "website": c.website,
        "additional_claims": c.additional_claims,
        "duration_seconds": c.duration_seconds,
        "video_format": c.video_format,
        "creative_style": c.creative_style,
    }


def create_version(session: Session, parent: Campaign, changes: dict, *, today: date) -> Campaign:
    data = brief_of(parent)
    unknown = set(changes) - set(data)
    if unknown:
        raise CampaignError("unknown_fields", f"Unknown fields: {sorted(unknown)}", 422)
    data.update(changes)
    pricing_changed = {"discount_percent", "original_price"} & set(changes)
    if pricing_changed and "sale_price" not in changes:
        data["sale_price"] = None  # recomputed from the new inputs by validation
    try:
        brief = CampaignCreate.model_validate(data)
    except ValidationError as exc:
        msgs = "; ".join(e["msg"] for e in exc.errors())
        raise CampaignError("validation_error", msgs, 422) from exc
    return create_campaign(session, brief, today=today, parent=parent)


def refuse_edit(session: Session, campaign: Campaign, fields: list[str]) -> FactsLockedError:
    """Record (and commit) the refusal of an edit to a locked campaign, then return the error."""
    session.rollback()
    err = FactsLockedError(fields)
    eventlog.append(
        session,
        actor="OPERATOR",
        action="campaign.edit_refused",
        outcome="rejected",
        explanation=f"Edit to locked facts refused ({', '.join(fields)}); new version required.",
        evidence_refs=[f"campaign:{campaign.id}"],
        campaign_id=campaign.id,
    )
    session.commit()
    return err


def transition(session: Session, campaign: Campaign, new_status: str, actor: str) -> None:
    allowed = TRANSITIONS.get(campaign.status, set())
    if new_status not in allowed:
        raise CampaignError(
            "illegal_transition", f"Cannot move campaign from {campaign.status} to {new_status}"
        )
    old = campaign.status
    campaign.status = new_status
    eventlog.append(
        session,
        actor=actor,
        action="campaign.status_changed",
        outcome="success",
        explanation=f"Campaign status {old} → {new_status}.",
        evidence_refs=[f"campaign:{campaign.id}"],
        campaign_id=campaign.id,
        data={"state": new_status, "previous_state": old},
    )


def transition_if(
    session: Session, campaign_id: str, expected: str, new_status: str, actor: str
) -> bool:
    """Atomic compare-and-set status change for background workers.

    Reads nothing from the identity map: the UPDATE only applies if the stored status is still
    ``expected``, so an operator's concurrent cancel can never be overwritten.
    """
    if new_status not in TRANSITIONS.get(expected, set()):
        raise CampaignError("illegal_transition", f"Cannot move from {expected} to {new_status}")
    result = session.execute(
        update(Campaign)
        .where(Campaign.id == campaign_id, Campaign.status == expected)
        .values(status=new_status)
        .execution_options(synchronize_session="fetch")
    )
    if result.rowcount != 1:
        return False
    eventlog.append(
        session,
        actor=actor,
        action="campaign.status_changed",
        outcome="success",
        explanation=f"Campaign status {expected} → {new_status}.",
        evidence_refs=[f"campaign:{campaign_id}"],
        campaign_id=campaign_id,
        data={"state": new_status, "previous_state": expected},
    )
    return True


def list_campaigns(session: Session) -> list[Campaign]:
    return list(session.execute(select(Campaign).order_by(Campaign.created_at.desc())).scalars())
