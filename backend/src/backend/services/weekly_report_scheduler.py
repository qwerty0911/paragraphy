"""In-process scheduler for the weekly report batch.

The scheduling loop is intentionally separate from the report workflow so it
can later be moved to a dedicated worker or external job without changing the
report-generation code.
"""

import asyncio
import logging

from backend.services.weekly_report import (
    _as_kst,
    generate_weekly_reports_for_period,
    latest_completed_weekly_period,
    next_weekly_report_at,
)

logger = logging.getLogger(__name__)


async def run_weekly_report_scheduler(stop_event: asyncio.Event) -> None:
    """서버가 켜질 때 한 번, 그 뒤 매주 월요일 정오(KST)에 배치를 돌린다.

    켜질 때 도는 것은 월요일 정오에 서버가 꺼져 있어 놓친 주를 채우기 위해서다. 이미 만든
    리포트와 보낸 메일은 배치가 건너뛰므로, 놓친 게 없으면 아무 일도 하지 않는다.
    """
    while not stop_event.is_set():
        # 다음 시각을 배치보다 먼저 정한다. 배치가 도는 동안 월요일 정오가 지나도 그 주를
        # 건너뛰지 않는다.
        next_run = next_weekly_report_at()
        period_start, period_end = latest_completed_weekly_period()
        logger.info(
            "Running weekly report batch for %s to %s",
            period_start.isoformat(),
            period_end.isoformat(),
        )
        try:
            await generate_weekly_reports_for_period(period_start, period_end)
        except Exception:
            logger.exception("Weekly report batch failed")

        wait_seconds = max(0.1, (next_run - _as_kst()).total_seconds())
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=wait_seconds)
        except TimeoutError:
            pass
