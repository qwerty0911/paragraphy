"""채점 워커 진입점: ``python -m backend.worker``

API와 같은 이미지로 별도 컨테이너에서 띄운다(docker-compose의 ``worker`` 서비스).
REDIS_URL이 있어야 하고, SIGTERM을 받으면 처리 중인 작업을 마친 뒤 종료한다.
"""

import asyncio
import logging
import signal

from dotenv import load_dotenv

load_dotenv()

from backend.services.grading_queue import get_queue
from backend.services.grading_worker import run_worker


async def main() -> None:
    queue = get_queue()
    if queue.name != "redis":
        raise SystemExit(
            "REDIS_URL이 없습니다. 메모리 큐는 API 프로세스 안에서만 돕니다."
        )
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    try:
        await run_worker(queue, stop)
    finally:
        await queue.close()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    asyncio.run(main())
