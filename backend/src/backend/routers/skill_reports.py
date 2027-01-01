"""Endpoints for persisted, LLM-generated weekly skill reports."""

import os
from email.utils import parseaddr
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, HTTPException, status
from shared.schema.recommend import RecommendRequest
from shared.schema.rubric import RubricGenerationRequest

from backend.depends import (
    AnalysisResultDBDep,
    CoachMessageDBDep,
    MemberOnlyDep,
    ProblemDBDep,
    RecommendAgentDep,
    RubricAgentDep,
    RubricDBDep,
    SkillReportAgentDep,
    UserSkillReportDBDep,
    UserUUIDDep,
    ai_metered,
)
from backend.schema.coach_message import (
    CoachMessageCreate,
    CoachMessagePublic,
    SendWeeklyReportEmailRequest,
)
from backend.schema.problem.input import ProblemCreate
from backend.schema.problem.response import ProblemPublicWithRubrics
from backend.schema.rubric.input import RubricCreate
from backend.schema.skill_report import UserSkillReportPublic
from backend.services import ai_usage
from backend.services.email import render_weekly_report_html, send_weekly_report_email
from backend.services.weekly_report import (
    create_weekly_report,
    recent_weekly_period,
)

router = APIRouter(prefix="/skill-reports", tags=["skill-reports"])


def _daily_email_limit() -> int:
    """한 계정이 하루에 보낼 수 있는 리포트 메일 수. 0 이하이면 끔."""
    return int(os.getenv("REPORT_EMAIL_DAILY_LIMIT", "").strip() or 5)


SKILL_LABELS = {
    "claim": "주장",
    "evidence_relevance": "이유·근거의 적절성",
    "evidence_sufficiency": "이유·근거의 충분성",
    "counterargument": "다른 입장에 대한 고려",
    "passage_summary": "지문 요약",
}


@router.get("/", response_model=list[UserSkillReportPublic])
def get_skill_report_list(
    user_id: UserUUIDDep,
    report_db: UserSkillReportDBDep,
) -> list[UserSkillReportPublic]:
    reports = report_db.get_by_user(user_id)
    return [UserSkillReportPublic.model_validate(report) for report in reports]


@router.get("/{report_id}", response_model=UserSkillReportPublic)
def get_skill_report(
    report_id: UUID,
    user_id: UserUUIDDep,
    report_db: UserSkillReportDBDep,
) -> UserSkillReportPublic:
    report = report_db.get(report_id)
    if report is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="리포트를 찾을 수 없습니다."
        )
    if report.user_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="리포트에 접근할 수 없습니다."
        )
    return UserSkillReportPublic.model_validate(report)


@router.post(
    "/{report_id}/generated-problem",
    response_model=ProblemPublicWithRubrics,
    dependencies=[ai_metered("report_problem")],
)
async def generate_problem_from_report(
    report_id: UUID,
    user_id: UserUUIDDep,
    report_db: UserSkillReportDBDep,
    problem_db: ProblemDBDep,
    rubric_db: RubricDBDep,
    recommend_agent: RecommendAgentDep,
    rubric_agent: RubricAgentDep,
) -> ProblemPublicWithRubrics:
    report = report_db.get(report_id)
    if report is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="리포트를 찾을 수 없습니다."
        )
    if report.user_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="리포트에 접근할 수 없습니다."
        )

    if not report.skill_scores:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="취약 역량 정보가 없는 리포트입니다.",
        )

    weakest = min(report.skill_scores, key=lambda score: score.score)
    weakest_label = SKILL_LABELS.get(weakest.key, weakest.key)
    generated = await recommend_agent.run(
        RecommendRequest(
            keyword=(
                f"{weakest_label} 역량을 보완하는 논증적 글쓰기. "
                f"학습 개선 방향: {weakest.improvement}"
            ),
            force_generate=True,
            user_identifier=str(user_id),
            session_id=str(report.id),
        )
    )
    if generated.generated is None:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="맞춤 문제 생성에 실패했습니다.",
        )

    # 채점 기준까지 만든 뒤에 저장한다. 먼저 저장하면 기준 생성이 실패했을 때 채점할 수
    # 없는 문제가 목록에 남는다.
    rubrics = await rubric_agent.run(
        RubricGenerationRequest(
            content=generated.generated.content,
            model_answer=None,
            user_identifier=str(user_id),
        )
    )
    problem = problem_db.create(
        ProblemCreate(
            user_id=user_id,
            source_report_id=report.id,
            created_by_user=True,
            title=generated.generated.title,
            content=generated.generated.content,
            model_answer=None,
        )
    )
    for rubric in rubrics.rubrics:
        rubric_db.create(
            RubricCreate(
                problem_id=problem.id,
                criteria=rubric.criteria,
                description=rubric.description,
            )
        )
    # 루브릭 관계를 다시 조회해 응답에 함께 담는다.
    saved_problem = problem_db.get(problem.id)
    return ProblemPublicWithRubrics.model_validate(saved_problem)


@router.post(
    "/weekly",
    response_model=UserSkillReportPublic,
    status_code=status.HTTP_201_CREATED,
    dependencies=[ai_metered("weekly_report")],
)
async def create_weekly_skill_report(
    user_id: UserUUIDDep,
    result_db: AnalysisResultDBDep,
    report_db: UserSkillReportDBDep,
    agent: SkillReportAgentDep,
) -> UserSkillReportPublic:
    """지금까지 최근 7일의 채점 결과로 리포트를 만든다.

    정기 발송(매주 월요일 정오)은 스케줄러가 완료된 주간 기준으로 따로 만든다.
    직접 요청할 때는 이번 주에 채점한 답안도 바로 분석되도록 최근 7일을 쓴다.
    """
    period_start, period_end = recent_weekly_period()
    created = await create_weekly_report(
        user_id,
        period_start,
        period_end,
        result_db,
        report_db,
        agent,
    )
    if created is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "최근 7일 동안 채점한 답안이 없어요. "
                "답안을 채점한 뒤 다시 리포트를 만들어 주세요."
            ),
        )
    return UserSkillReportPublic.model_validate(created)


@router.post(
    "/{report_id}/email",
    response_model=CoachMessagePublic,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[MemberOnlyDep],
)
async def email_weekly_skill_report(
    report_id: UUID,
    request: SendWeeklyReportEmailRequest,
    user_id: UserUUIDDep,
    report_db: UserSkillReportDBDep,
    message_db: CoachMessageDBDep,
    background_tasks: BackgroundTasks,
) -> CoachMessagePublic:
    """Queue an HTML email for an existing weekly report."""
    _, parsed_address = parseaddr(request.recipient_email)
    if "@" not in parsed_address:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="유효한 수신자 이메일을 입력하세요.",
        )
    report = report_db.get(report_id)
    if report is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="리포트를 찾을 수 없습니다."
        )
    if report.user_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="리포트에 접근할 수 없습니다."
        )

    # 받는 주소를 자유롭게 적을 수 있어서, 스팸 발송에 쓰이지 않게 횟수를 묶는다. 실패한 발송도
    # 센다. 사용자 행을 잠가 동시에 눌러도 한도를 넘지 않는다.
    limit = _daily_email_limit()
    ai_usage.lock_user(message_db.session, user_id)
    if limit > 0 and (message_db.count_since(user_id, ai_usage.today_start()) >= limit):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"리포트 메일은 하루 {limit}번까지 보낼 수 있어요. 내일 다시 시도해 주세요.",
        )

    message = message_db.create(
        CoachMessageCreate(
            user_id=user_id,
            skill_report_id=report.id,
            recipient_email=parsed_address,
            title="이번 주 논술 리포트가 도착했어요",
            content=render_weekly_report_html(report),
        )
    )
    background_tasks.add_task(send_weekly_report_email, message.id)
    return CoachMessagePublic.model_validate(message)
