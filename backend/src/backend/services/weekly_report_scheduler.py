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
    """Wait for Monday noon KST and run the batch until shutdown."""
    while not stop_event.is_set():
        next_run = next_weekly_report_at()
        wait_seconds = max(0.1, (next_run - _as_kst()).total_seconds())
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=wait_seconds)
        except TimeoutError:
            pass
        else:
            return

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
