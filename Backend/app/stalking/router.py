"""Stateless Stalking Check-up endpoints (SRS 4.9, FR-STK-1..5). No device scanning."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from app.core.i18n import TemplateCatalog, negotiate
from app.stalking.engine import evaluate_stalking
from app.stalking.questions import load_questions

router = APIRouter(tags=["stalking"])


def _templates(request: Request) -> TemplateCatalog:
    cat: TemplateCatalog = request.app.state.templates
    return cat


TemplatesDep = Annotated[TemplateCatalog, Depends(_templates)]


class QuestionOut(BaseModel):
    id: str
    text: str


class QuestionsOut(BaseModel):
    language: str
    fallback: bool
    questions: list[QuestionOut]


class StalkingEvalIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answers: dict[str, bool] = Field(default_factory=dict)
    lang: str | None = Field(default=None, max_length=16)


class RankedActionOut(BaseModel):
    action_id: str
    priority: int
    text: str
    safe_device_required: bool


class StalkingEvalOut(BaseModel):
    language: str
    fallback: bool
    risk_score: int
    risk_level: str
    safe_order_warning: str
    actions: list[RankedActionOut]


@router.get(
    "/stalking/questions", response_model=QuestionsOut, summary="Stalking check-up questions."
)
def stalking_questions(
    request: Request, templates: TemplatesDep, lang: str | None = None
) -> QuestionsOut:
    target = negotiate(lang, request.headers.get("accept-language"))
    qs = load_questions(templates, target)
    return QuestionsOut(
        language=target,
        fallback=any(q.fallback for q in qs),
        questions=[QuestionOut(id=q.id, text=q.text) for q in qs],
    )


@router.post(
    "/stalking/evaluate",
    response_model=StalkingEvalOut,
    summary="Stateless stalking evaluation returning ranked actions and safe-order warning.",
)
def stalking_evaluate(
    body: StalkingEvalIn, request: Request, templates: TemplatesDep
) -> StalkingEvalOut:
    target = negotiate(body.lang, request.headers.get("accept-language"))
    ev = evaluate_stalking(body.answers, templates, target)
    return StalkingEvalOut(
        language=target,
        fallback=ev.fallback,
        risk_score=ev.risk_score,
        risk_level=ev.risk_level,
        safe_order_warning=ev.safe_order_warning,
        actions=[
            RankedActionOut(
                action_id=a.action_id,
                priority=a.priority,
                text=a.text,
                safe_device_required=a.safe_device_required,
            )
            for a in ev.actions
        ],
    )
