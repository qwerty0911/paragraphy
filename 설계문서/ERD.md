# Paragraphy ERD

> 현재 SQLModel 구현(`backend/src/backend/orm/models.py`)을 기준으로 작성한 논리 ERD다. 기본 데이터베이스는 SQLite이며, `DATABASE_URL` 환경변수로 연결 대상을 변경할 수 있다.

```mermaid
erDiagram
    USERS ||--o{ ANALYSIS_SESSIONS : owns
    USERS o|--o{ PROBLEMS : creates
    USERS ||--o{ USER_SKILL_REPORTS : owns
    USERS ||--o{ COACH_MESSAGES : receives

    PROBLEMS ||--o{ RUBRICS : has
    PROBLEMS ||--o{ ANALYSIS_SESSIONS : selected_for
    USER_SKILL_REPORTS o|--o{ PROBLEMS : generates

    ANALYSIS_SESSIONS ||--o{ USER_ANSWERS : contains
    USER_ANSWERS ||--o| ANALYSIS_RESULTS : graded_by
    ANALYSIS_RESULTS ||--o| CHAT_SESSIONS : has
    CHAT_SESSIONS ||--o{ CHAT_MESSAGES : contains

    USER_SKILL_REPORTS ||--o{ COACH_MESSAGES : delivers

    USERS {
        uuid id PK
        text user_name
        string email "nullable"
        datetime created_at
    }

    PROBLEMS {
        uuid id PK
        string title
        text content
        text model_answer "nullable"
        bool created_by_user
        uuid user_id FK "nullable"
        uuid source_report_id FK "nullable"
        string university "nullable"
        int year "nullable"
    }

    RUBRICS {
        uuid id PK
        uuid problem_id FK
        string criteria
        text description "nullable"
    }

    ANALYSIS_SESSIONS {
        uuid id PK
        uuid user_id FK
        uuid problem_id FK
        datetime created_at
        string user_problem_unique "UNIQUE(user_id, problem_id)"
    }

    USER_ANSWERS {
        uuid id PK
        uuid session_id FK
        text user_answer
        string status "draft | submitted"
        string name
        datetime created_at
    }

    ANALYSIS_RESULTS {
        uuid id PK
        uuid answer_id FK
        json grammar_result
        json criteria_scores
        text overall_comment "nullable"
        datetime created_at
    }

    CHAT_SESSIONS {
        uuid id PK
        uuid result_id FK
        datetime created_at
    }

    CHAT_MESSAGES {
        uuid id PK
        uuid chat_id FK
        string role
        text content
        datetime created_at
    }

    USER_SKILL_REPORTS {
        uuid id PK
        uuid user_id FK
        string period_type
        datetime period_start
        datetime period_end
        int review_count
        json skill_scores
        text overall_skill_comment
        text next_learning_goal
        json recommended_actions
        datetime created_at
        string user_period_unique "UNIQUE(user_id, period_type, period_start, period_end)"
    }

    COACH_MESSAGES {
        uuid id PK
        uuid user_id FK
        uuid skill_report_id FK
        string recipient_email
        string message_type
        string title
        text content
        string status
        datetime scheduled_at "nullable"
        datetime sent_at "nullable"
        datetime created_at
    }
```

## 관계 및 제약

- `ANALYSIS_SESSIONS`는 `user_id + problem_id` unique 제약으로 사용자·문제 조합당 하나만 존재한다. 동일 문제의 여러 풀이 기록은 `USER_ANSWERS`의 여러 행으로 관리한다.
- `USER_ANSWERS`는 독립적으로 원문을 보존한다. 채점 실패나 재채점 여부와 관계없이 답안 원문을 잃지 않는 것이 목적이다.
- `ANALYSIS_RESULTS`는 답안에 선택적으로 연결된다. 현재 응용 로직은 답안당 하나의 결과를 유지하고 재채점 시 기존 결과를 갱신한다.
- `CHAT_SESSIONS`와 `CHAT_MESSAGES`는 채점 결과에 종속된다. 답안 또는 세션 삭제 시 서비스 삭제 함수가 연결된 결과·채팅을 순서대로 삭제한다.
- `PROBLEMS.user_id`는 직접 입력 문제 소유자이며, 공식 문제는 null일 수 있다.
- `USERS.email`은 주간 리포트 자동 발송 주소이며, `NULL`이면 자동 이메일을 보내지 않는다.
- `PROBLEMS.source_report_id`는 주간 역량 리포트에서 생성된 맞춤 문제의 출처를 나타낸다.
- `USER_SKILL_REPORTS`는 사용자·기간 조합 unique 제약으로 같은 주간 리포트를 중복 생성하지 않는다. 기간은 한국 시간 기준 월요일 12:00부터 다음 월요일 12:00까지다.
- `RUBRICS`에는 현재 `max_score` 컬럼이 없다. 점수 5점 표준은 Agent와 채점 결과 계약에서 적용된다.
- `grammar_result`와 `criteria_scores`는 구조화된 JSON으로 저장된다. 문법 결과는 Grading LLM 출력에 포함되지 않고 별도 맞춤법 통합에서 생성된다.

## 관계형 DB 외부의 추천 인덱스

추천 문제 코퍼스는 관계형 DB의 `PROBLEMS`에 자동 저장되지 않는다. `agent/src/agent/data/writing_prompts.json`의 문항을 Chroma 컬렉션 `essay_grading_reference`에 색인하며, 추천 요청 시에만 조회한다. 사용자가 추천 문항을 확정하면 그때 `PROBLEMS`와 `RUBRICS`에 저장한다.
