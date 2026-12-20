import json
import logging
import os
from pathlib import Path
from typing import Any

import frontmatter
from dotenv import load_dotenv
from sqlmodel import Session

from backend.orm.crud import CRUDProblem, CRUDRubric
from backend.orm.models import Problems
from backend.orm.session import create_db_and_table, db_engine
from backend.schema.problem.input import ProblemCreate, ProblemUpdate
from backend.schema.rubric.input import RubricCreate

logger = logging.getLogger(__name__)

load_dotenv()
# 비워 두면 레포의 essay_problems 폴더를 쓴다.
problem_path = Path(
    os.getenv("PROBLEM_PATH") or Path(__file__).resolve().parents[4] / "essay_problems"
)


def _parse_md_file(file_path: Path) -> tuple[dict[str, Any], str] | None:
    try:
        post = frontmatter.load(file_path)
    except (OSError, ValueError, KeyError) as e:
        logger.warning(f"Failed to parse frontmatter from {file_path}: {e}")
        return None

    metadata = post.metadata
    if not isinstance(metadata, dict):
        return None

    required_keys = ("title", "university", "year", "type")
    if not all(k in metadata for k in required_keys):
        return None

    file_type = str(metadata.get("type", "")).strip().lower()
    if file_type not in ("problem", "solution"):
        return None

    title = str(metadata.get("title", "")).strip()
    university = str(metadata.get("university", "")).strip()
    try:
        year = int(metadata["year"])
    except ValueError, TypeError:
        return None

    if not title or not university:
        return None

    cleaned_metadata = {
        "title": title,
        "university": university,
        "year": year,
        "type": file_type,
    }
    return cleaned_metadata, post.content.strip()


def _load_rubrics(directory: Path) -> list[dict[str, Any]]:
    rubrics = []
    for json_file in sorted(directory.glob("*.json")):
        try:
            with open(json_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                for item in data:
                    if isinstance(item, dict) and "criteria" in item:
                        rubrics.append(
                            {
                                "criteria": str(item["criteria"]).strip(),
                                "description": (
                                    str(item["description"]).strip()
                                    if item.get("description") is not None
                                    else None
                                ),
                            }
                        )
            elif isinstance(data, dict) and "rubrics" in data:
                for item in data["rubrics"]:
                    if isinstance(item, dict) and "criteria" in item:
                        rubrics.append(
                            {
                                "criteria": str(item["criteria"]).strip(),
                                "description": (
                                    str(item["description"]).strip()
                                    if item.get("description") is not None
                                    else None
                                ),
                            }
                        )
        except (OSError, json.JSONDecodeError, KeyError, ValueError) as e:
            logger.warning(f"Failed to load rubric json from {json_file}: {e}")
    return rubrics


def load_problem(session: Session | None = None) -> list[Problems]:
    directory = problem_path

    if not directory.exists() or not directory.is_dir():
        # 기출문제 원본은 저장소에 없다. 새로 클론한 환경에서도 서버는 떠야 한다.
        logger.warning("기본 문제 폴더가 없어 시드를 건너뜁니다: %s", directory)
        return []

    # Group files by (directory, university, year, title)
    grouped: dict[tuple[Path, str, int, str], dict[str, Any]] = {}

    for next_file in sorted(directory.glob("**/*.md")):
        parsed = _parse_md_file(next_file)
        if parsed is None:
            continue

        metadata, content = parsed
        key = (
            next_file.parent,
            metadata["university"],
            metadata["year"],
            metadata["title"],
        )

        if key not in grouped:
            grouped[key] = {
                "parent_dir": next_file.parent,
                "university": metadata["university"],
                "year": metadata["year"],
                "title": metadata["title"],
                "problem_content": None,
                "solution_content": None,
            }

        if metadata["type"] == "problem":
            grouped[key]["problem_content"] = content
        elif metadata["type"] == "solution":
            grouped[key]["solution_content"] = content

    loaded_problems: list[Problems] = []
    stats = {"created": 0, "updated": 0, "unchanged": 0}

    def _process(db_session: Session):
        problem_db = CRUDProblem(db_session)
        rubric_db = CRUDRubric(db_session)

        for item in grouped.values():
            if not item["problem_content"]:
                continue

            title = item["title"]
            university = item["university"]
            year = item["year"]
            content = item["problem_content"]
            model_answer = item["solution_content"]
            rubrics_data = _load_rubrics(item["parent_dir"])

            # (제목, 대학, 연도)가 같은 기본 문제가 이미 있으면 새로 만들지 않는다.
            # → 서버를 몇 번 재시작해도, DB를 새로 만들어도 중복 없이 '없으면 넣기'.
            existing_problem = problem_db.get_by_details(
                title=title,
                university=university,
                year=year,
                created_by_user=False,
            )

            if existing_problem is None:
                problem = problem_db.create(
                    ProblemCreate(
                        title=title,
                        content=content,
                        model_answer=model_answer,
                        created_by_user=False,
                        university=university,
                        year=year,
                        user_id=None,
                    )
                )
                rubric_db.create_multi(_rubric_creates(problem.id, rubrics_data))
                stats["created"] += 1
                loaded_problems.append(problem)
                continue

            # 이미 있으면 파일 내용이 바뀐 경우에만 갱신한다.
            problem = existing_problem
            changed = False
            if (problem.content, problem.model_answer) != (content, model_answer):
                problem = (
                    problem_db.update(
                        problem.id,
                        ProblemUpdate(content=content, model_answer=model_answer),
                    )
                    or problem
                )
                changed = True

            current_rubrics = [
                {"criteria": r.criteria, "description": r.description}
                for r in rubric_db.get_by_problem(problem.id)
            ]
            if _rubric_key(current_rubrics) != _rubric_key(rubrics_data):
                rubric_db.delete_by_problem(problem.id)
                rubric_db.create_multi(_rubric_creates(problem.id, rubrics_data))
                changed = True

            stats["updated" if changed else "unchanged"] += 1
            loaded_problems.append(problem)

    if session is not None:
        _process(session)
    else:
        with Session(db_engine) as db_session:
            _process(db_session)

    logger.info(
        "기본 문제 시드: 새로 추가 %(created)d, 갱신 %(updated)d, 그대로 %(unchanged)d",
        stats,
    )
    return loaded_problems


def _rubric_key(rubrics: list[dict[str, Any]]) -> list[tuple[str, str | None]]:
    return sorted((r["criteria"], r["description"]) for r in rubrics)


def _rubric_creates(
    problem_id, rubrics_data: list[dict[str, Any]]
) -> list[RubricCreate]:
    return [
        RubricCreate(
            problem_id=problem_id,
            criteria=r_item["criteria"],
            description=r_item["description"],
        )
        for r_item in rubrics_data
    ]


if __name__ == "__main__":
    # 수동 실행: uv run python -m backend.misc.db_loader
    logging.basicConfig(level=logging.INFO)
    create_db_and_table()
    print(f"Loading essay problems from: {problem_path}")
    problems = load_problem()
    print(f"Successfully loaded {len(problems)} problem(s).")
