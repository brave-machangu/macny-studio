"""Persist an audit record of an LLM call and log it to the event ledger."""

from sqlalchemy.orm import Session

from app.core import eventlog
from app.llm.client import LLMResult
from app.models import Agent, LLMCall


def record_llm_call(
    session: Session,
    result: LLMResult,
    *,
    agent: Agent,
    purpose: str,
    campaign_id: str | None,
    fallback_used: bool,
) -> LLMCall:
    row = LLMCall(
        campaign_id=campaign_id,
        agent_id=agent.id,
        purpose=purpose,
        model=result.model,
        prompt_sha256=result.prompt_sha256,
        schema_name=result.schema_name,
        outcome=result.outcome,
        attempts=result.attempts,
        duration_ms=result.duration_ms,
        validation_errors=list(result.errors),
        result=result.value.model_dump(mode="json") if result.value is not None else None,
        fallback_used=fallback_used,
    )
    session.add(row)
    session.flush()
    summary = (
        f"{agent.handle} {purpose}: {result.model} {result.outcome} after {result.attempts} "
        f"attempt(s) in {result.duration_ms} ms"
    )
    if fallback_used:
        summary += "; labelled template fallback used"
    eventlog.append(
        session,
        actor=agent.handle,
        action="llm.call",
        outcome=result.outcome,
        explanation=summary + ".",
        evidence_refs=[f"llm_call:{row.id}"],
        campaign_id=campaign_id,
    )
    return row
