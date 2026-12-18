#!/usr/bin/env bash
# 배포할 커밋의 버전(vX.Y.Z)을 정한다. deploy.yml 의 version 작업이 부른다.
#
#   next-version.sh <sha> [bump] [version]
#     bump    : auto(기본) | patch | minor | major
#     version : 직접 지정 (예: v2.0.0). 주면 bump 는 무시
#
# 규칙
#   1) version 을 직접 줬으면 그것 (이미 다른 커밋에 있는 태그면 실패)
#   2) 이 커밋에 이미 vX.Y.Z 태그가 있으면 그것 (재배포)
#   3) 태그가 하나도 없으면 INITIAL_VERSION (기본 v1.0.0)
#   4) 아니면 직전 태그 이후 커밋 메시지(병합 커밋에 들어간 PR 제목 포함)를 보고
#      feat: / feat(scope): / 타입!: / BREAKING CHANGE 가 있으면 minor, 그 밖에는 patch 를 올린다.
#      (major 는 자동으로 올리지 않는다. 필요하면 bump=major 나 version 으로 직접)
#
# 출력 (GITHUB_OUTPUT 형식): version=, prev_version=, new_tag=true|false
set -euo pipefail

SHA="${1:?sha 필요}"
BUMP="${2:-auto}"
OVERRIDE="${3:-}"
INITIAL_VERSION="${INITIAL_VERSION:-v1.0.0}"
SEMVER='^v[0-9]+\.[0-9]+\.[0-9]+$'

semver_tags() { git tag --list 'v*' "$@" | grep -E "$SEMVER" | sort -V || true; }

# 이 커밋 이전(포함)에 있는 가장 최근 버전 = 지금 운영 중인 버전
PREV="$(semver_tags --merged "$SHA" | tail -n 1)"
AT_SHA="$(semver_tags --points-at "$SHA" | tail -n 1)"

if [ -n "$OVERRIDE" ]; then
  if ! [[ "$OVERRIDE" =~ $SEMVER ]]; then
    echo "::error::version 은 vX.Y.Z 형식이어야 합니다: $OVERRIDE" >&2
    exit 1
  fi
  if git rev-parse -q --verify "refs/tags/$OVERRIDE" >/dev/null; then
    if [ "$(git rev-parse "$OVERRIDE^{commit}")" != "$(git rev-parse "$SHA^{commit}")" ]; then
      echo "::error::$OVERRIDE 태그가 이미 다른 커밋에 있습니다" >&2
      exit 1
    fi
    VERSION="$OVERRIDE"; NEW=false
  else
    VERSION="$OVERRIDE"; NEW=true
  fi
elif [ -n "$AT_SHA" ]; then
  VERSION="$AT_SHA"; NEW=false
  # 재배포라면 운영 중인 버전은 그 이전 태그
  PREV="$(semver_tags --merged "$SHA" | { grep -vxF "$AT_SHA" || true; } | tail -n 1)"
elif [ -z "$PREV" ]; then
  VERSION="$INITIAL_VERSION"; NEW=true
else
  if [ "$BUMP" = auto ]; then
    BUMP=patch
    if git log --format=%B "$PREV..$SHA" |
      grep -qE '^(feat(\([^)]*\))?!?|[a-z]+(\([^)]*\))?!):|^BREAKING[ -]CHANGE'; then
      BUMP=minor
    fi
  fi
  IFS=. read -r MAJOR MINOR PATCH <<<"${PREV#v}"
  case "$BUMP" in
    major) VERSION="v$((MAJOR + 1)).0.0" ;;
    minor) VERSION="v$MAJOR.$((MINOR + 1)).0" ;;
    patch) VERSION="v$MAJOR.$MINOR.$((PATCH + 1))" ;;
    *) echo "::error::bump 는 auto|patch|minor|major: $BUMP" >&2; exit 1 ;;
  esac
  NEW=true
fi

echo "version=$VERSION"
echo "prev_version=$PREV"
echo "new_tag=$NEW"
