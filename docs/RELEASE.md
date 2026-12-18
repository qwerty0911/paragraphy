# 버전과 배포 표시

## 한눈에

- **버전은 손으로 올리지 않는다.** `dev` → `main` 병합(= 배포)마다 CD가 다음 버전 `vX.Y.Z`를 정하고,
  배포가 성공하면 그 커밋에 태그와 GitHub Release를 만든다. PR마다 버전을 올리지 않는다.
- 화면 왼쪽 사이드바 맨 아래(모바일은 열린 메뉴 맨 아래)에 `v1.4.0 · a1b2c3d`가 보인다.
  해시를 누르면 GitHub 커밋으로 가고, 마우스를 올리면 배포 시각(KST)이 나온다.
- 백엔드는 `GET /api/version`이 같은 정보를 준다. 사이드바와 비교하면 프론트·백엔드가 같은 배포인지 알 수 있다.

```json
{ "version": "v1.4.0", "commit": "a1b2c3d…", "commit_short": "a1b2c3d", "build_time": "2026-12-19T10:00:00+09:00" }
```

## 버전 정하는 규칙 (`.github/scripts/next-version.sh`)

직전 태그 이후 `main`에 들어온 커밋 메시지(병합 커밋에 담긴 PR 제목 포함)를 본다. Conventional Commits 기준.

| 들어온 커밋 | 올리는 자리 | 예 |
| --- | --- | --- |
| `feat:` / `feat(scope):` 가 하나라도 있음 (또는 `타입!:`, `BREAKING CHANGE`) | minor | v1.3.2 → v1.4.0 |
| 그 밖 (`fix`, `refactor`, `docs`, `chore`, `perf`, `test` …) | patch | v1.3.2 → v1.3.3 |
| 태그가 아직 하나도 없음 | 시작 버전 | **v1.0.0** |
| 이미 태그가 붙은 커밋을 다시 배포 | 그대로 | v1.4.0 |

- major(v2.0.0)는 자동으로 올리지 않는다. 필요하면 아래처럼 직접.
- 배포가 실패하면 태그를 만들지 않는다. 그래서 다음 배포가 같은 번호를 다시 쓴다(빈 번호가 생기지 않음).

시작 버전이 v1.0.0인 이유: 이미 공개 주소에서 실제 사용자가 쓰는 서비스라 0.x(불안정)로 둘 이유가 없다.

## 직접 정하고 싶을 때

GitHub → **Actions → Deploy (Raspberry Pi) → Run workflow** (`main`)

- `bump`: `patch` / `minor` / `major` 중 하나 (기본 `auto`)
- `version`: `v2.0.0`처럼 직접 입력하면 그 번호로 배포·태그

## 어떻게 들어가나

```
version 작업 (GitHub 호스트 runner, 읽기 전용)
  └ 태그·커밋 메시지로 다음 버전 계산
deploy 작업 (파이 self-hosted runner)
  ├ APP_VERSION / GIT_COMMIT / BUILD_TIME 을 셸 환경변수로 두고 compose up --build
  │   docker-compose.prod.yml 의 build args → backend/Dockerfile(ENV), frontend/Dockerfile(VITE_*)
  └ 헬스체크: /api/version 의 commit 이 배포 대상과 같은지까지 확인 (다르면 롤백)
release 작업 (GitHub 호스트 runner, contents: write)
  └ 태그 + Release (변경 내역은 병합된 PR 목록으로 자동 생성)
```

- 파이에는 GitHub push 권한이 없다(그대로 둔다). 태그는 `GITHUB_TOKEN`으로 GitHub 쪽에서만 만든다.
  저장소의 기본 Workflow permissions는 읽기 전용 그대로 두고, `release` 작업만 YAML에서 `contents: write`를 받는다.
- 파이에서 수동으로 `docker compose -f docker-compose.prod.yml up -d --build`를 하면 값이 비어 사이드바에 `dev`로 보인다.
  로컬 개발(`docker compose up`, `npm run dev`)도 `dev`.
- 롤백 때는 직전 버전·커밋으로 다시 빌드하므로 표시도 이전 버전으로 돌아간다.
