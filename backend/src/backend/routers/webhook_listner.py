import hashlib
import hmac
import os
import subprocess

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Request, status

router = APIRouter(
    prefix="/webhook",
    tags=["webhook"],
)

# GitHub webhook의 "Secret"과 같은 값. 설정하지 않으면 배포 웹훅은 꺼진다.
DEPLOY_WEBHOOK_SECRET = os.getenv("DEPLOY_WEBHOOK_SECRET", "")


def run_git_pull():
    subprocess.run(["git", "pull", "origin", "main"], check=True)


def _valid_signature(body: bytes, signature: str | None) -> bool:
    if not DEPLOY_WEBHOOK_SECRET or not signature:
        return False
    expected = (
        "sha256="
        + hmac.new(DEPLOY_WEBHOOK_SECRET.encode(), body, hashlib.sha256).hexdigest()
    )
    return hmac.compare_digest(expected, signature)


@router.post("/deploy", status_code=status.HTTP_202_ACCEPTED)
async def deploy_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    x_hub_signature_256: str | None = Header(default=None),
):
    """GitHub push webhook. X-Hub-Signature-256(HMAC-SHA256) 서명이 맞을 때만 동작한다."""
    if not DEPLOY_WEBHOOK_SECRET:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    if not _valid_signature(await request.body(), x_hub_signature_256):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid signature"
        )
    background_tasks.add_task(run_git_pull)
    return {"status": "Pull triggered"}
