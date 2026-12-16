#!/usr/bin/env bash
set -euo pipefail

UPSTREAM_REMOTE="${UPSTREAM_REMOTE:-upstream}"
UPSTREAM_URL="${UPSTREAM_URL:-git@github.adrian9778:deepseek-ai/deepseek-harness.git}"
MAIN_REMOTE="${MAIN_REMOTE:-origin}"
MAIN_BRANCH="${MAIN_BRANCH:-master}"
DOCS_BRANCH="${DOCS_BRANCH:-adrian}"
SYNC_MODE="${SYNC_MODE:-merge}"
CODEGRAPH_INDEX="${CODEGRAPH_INDEX:-auto}"
IGNORE_DIRS=(".codegraph" ".progress")

DRY_RUN=0
[[ "${1:-}" == "--dry-run" ]] && DRY_RUN=1

log()  { printf '\033[1;34m[sync]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[sync]\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31m[sync]\033[0m %s\n' "$*" >&2; exit 1; }

run() {
  if (( DRY_RUN )); then log "(dry-run) $*"; else log "$*"; "$@"; fi
}

cd_to_git_root() {
  local toplevel
  toplevel="$(git rev-parse --show-toplevel 2>/dev/null)" || die "不在 git 仓库里"
  cd "$toplevel"
}

STASHED=0
STASH_SHA=""
stash_workdir() {
  if [[ -z "$(git status --porcelain)" ]]; then STASHED=0; return; fi
  if (( DRY_RUN )); then log "(dry-run) git stash push --include-untracked ..."; STASHED=0; return; fi
  local out
  out="$(git stash push --include-untracked -m "sync.sh auto-stash $(date '+%F %T')")" || die "stash 失败"
  log "$out"
  STASHED=1
  STASH_SHA="$(git rev-parse 'stash@{0}' 2>/dev/null || true)"
}

restore_one_stash() {
  if (( ! STASHED )); then return; fi
  if [[ -z "$STASH_SHA" ]]; then warn "未记录到本次 stash 的 SHA, 跳过自动还原, 请手动 git stash list 检查"; return; fi
  local match
  match="$(git stash list --format='%H %gd' | awk -v s="$STASH_SHA" '$1==s{print $2; exit}')"
  if [[ -z "$match" ]]; then warn "本次 stash 已不在栈中, 跳过还原"; STASHED=0; return; fi
  if git stash apply --index "$match"; then
    git stash drop "$match" >/dev/null 2>&1 || true
    STASHED=0
  else
    warn "stash 还原有冲突, 本次改动仍完整保留在 $match, 请手动处理(不要 git stash clear)"
  fi
}
restore_stash() { restore_one_stash; }

BACKUP_BRANCH=""
cleanup_backup() {
  if [[ -n "$BACKUP_BRANCH" ]] && git show-ref --verify -q "refs/heads/$BACKUP_BRANCH"; then
    run git branch -D "$BACKUP_BRANCH"
  fi
}

restore_on_failure() {
  local rc=$?
  trap - EXIT
  git checkout -f "$DOCS_BRANCH" >/dev/null 2>&1 || true
  git rebase --abort >/dev/null 2>&1 || true
  git merge --abort >/dev/null 2>&1 || true
  if [[ -n "$BACKUP_BRANCH" ]] && git show-ref --verify -q "refs/heads/$BACKUP_BRANCH"; then
    if [[ "$(git branch --show-current)" == "$DOCS_BRANCH" ]]; then
      git reset --hard "$BACKUP_BRANCH" >/dev/null 2>&1 || true
    else
      git reset --hard >/dev/null 2>&1 || true
      git branch -f "$DOCS_BRANCH" "$BACKUP_BRANCH" >/dev/null 2>&1 || true
    fi
  else
    git reset --hard >/dev/null 2>&1 || true
  fi
  if (( STASHED )); then
    warn "中途失败(rc=$rc), 恢复现场与 stash 改动"
    restore_one_stash
  fi
  if [[ -n "$BACKUP_BRANCH" ]]; then
    warn "$DOCS_BRANCH 已恢复到同步前状态, $BACKUP_BRANCH 保留作回滚锚点, 确认后 git branch -D $BACKUP_BRANCH"
  fi
  exit "$rc"
}

ensure_upstream_remote() {
  if git remote get-url "$UPSTREAM_REMOTE" >/dev/null 2>&1; then return; fi
  if [[ -z "$UPSTREAM_URL" ]]; then
    die "上游 remote $UPSTREAM_REMOTE 不存在, 且未设置 UPSTREAM_URL, 请在脚本顶部或环境变量里提供上游地址"
  fi
  if (( DRY_RUN )); then log "(dry-run) git remote add $UPSTREAM_REMOTE $UPSTREAM_URL"; return; fi
  git remote add "$UPSTREAM_REMOTE" "$UPSTREAM_URL"
  log "已添加上游 remote $UPSTREAM_REMOTE -> $UPSTREAM_URL"
}

sync_main() {
  ensure_upstream_remote
  run git fetch --no-tags "$UPSTREAM_REMOTE" --prune
  run git fetch "$MAIN_REMOTE" --prune
  if (( DRY_RUN )); then
    log "(dry-run) 跳过 main 与上游比对/硬重置(需要真实 fetch 后的新 ref)"
    run git push --force-with-lease "$MAIN_REMOTE" "$MAIN_BRANCH"
    return
  fi
  local local_main upstream_main
  local_main="$(git rev-parse "$MAIN_BRANCH")"
  upstream_main="$(git rev-parse "$UPSTREAM_REMOTE/$MAIN_BRANCH")"
  if [[ "$local_main" == "$upstream_main" ]]; then
    log "master 已与上游一致"
  else
    local ahead
    ahead="$(git rev-list --count "${UPSTREAM_REMOTE}/${MAIN_BRANCH}..${MAIN_BRANCH}")"
    if [[ "$ahead" -gt 0 ]]; then
      warn "本地 $MAIN_BRANCH 有 $ahead 个 fork 独有提交, 将被 reset --hard 丢弃(reflog 可找回)"
    fi
    run git checkout "$MAIN_BRANCH"
    run git reset --hard "$UPSTREAM_REMOTE/$MAIN_BRANCH"
  fi
  run git push --force-with-lease "$MAIN_REMOTE" "$MAIN_BRANCH"
}

sync_work() {
  if ! git show-ref --verify -q "refs/heads/$DOCS_BRANCH"; then
    if git ls-remote --exit-code --heads "$MAIN_REMOTE" "$DOCS_BRANCH" >/dev/null 2>&1; then
      run git checkout -b "$DOCS_BRANCH" "$MAIN_REMOTE/$DOCS_BRANCH"
    else
      run git checkout -b "$DOCS_BRANCH"
      run git push -u "$MAIN_REMOTE" "$DOCS_BRANCH"
    fi
    return
  fi
  run git checkout "$DOCS_BRANCH"
  run git fetch "$MAIN_REMOTE" --prune
  if git ls-remote --exit-code --heads "$MAIN_REMOTE" "$DOCS_BRANCH" >/dev/null 2>&1; then
    if [[ "$(git rev-parse "$DOCS_BRANCH")" != "$(git rev-parse "$MAIN_REMOTE/$DOCS_BRANCH")" ]]; then
      die "本地 $DOCS_BRANCH 与 $MAIN_REMOTE/$DOCS_BRANCH 不一致, 先手动处理再同步"
    fi
  else
    run git push -u "$MAIN_REMOTE" "$DOCS_BRANCH"
  fi
  if [[ "$(git rev-parse "$MAIN_REMOTE/$DOCS_BRANCH")" == "$(git rev-parse "$MAIN_BRANCH")" ]]; then
    log "$DOCS_BRANCH 已与 main 一致, 无需对齐"
    cleanup_backup
    return
  fi

  local backup="${DOCS_BRANCH}-backup"
  run git branch -f "$backup" "$DOCS_BRANCH"
  BACKUP_BRANCH="$backup"
  local base unique
  base="$(git merge-base "$DOCS_BRANCH" "$MAIN_BRANCH")"
  unique="$(git rev-list --count "$base..$DOCS_BRANCH")"
  if [[ "$unique" -eq 0 ]]; then
    log "无独有提交, 快进到 main"
    run git reset --hard "$MAIN_BRANCH"
    cleanup_backup
    return
  fi

  if [[ "$SYNC_MODE" == "rebase" ]]; then
    log "$DOCS_BRANCH 有 $unique 个独有提交, [rebase] 重放到 $MAIN_BRANCH 之后(逐个保留, 历史重写, 需强推)"
    run git rebase "$MAIN_BRANCH"
    run git push --force-with-lease "$MAIN_REMOTE" "$DOCS_BRANCH"
    run git reset --hard "$MAIN_REMOTE/$DOCS_BRANCH"
  else
    log "$DOCS_BRANCH 有 $unique 个独有提交, [merge] 把 $MAIN_BRANCH 合并进来(原提交 SHA 不变, 不重写历史, 普通推送)"
    if git merge-base --is-ancestor "$MAIN_BRANCH" "$DOCS_BRANCH"; then
      log "$MAIN_BRANCH 已包含在 $DOCS_BRANCH 中, 无需合并"
    else
      run git merge "$MAIN_BRANCH" --no-edit -m "merge: 同步 $MAIN_BRANCH 到 $DOCS_BRANCH"
    fi
    run git push "$MAIN_REMOTE" "$DOCS_BRANCH"
  fi
  cleanup_backup
}

ensure_ignored() {
  local name="$1"
  local cur
  cur="$(git branch --show-current)"
  if [[ "$cur" == "$MAIN_BRANCH" ]]; then
    git check-ignore -q "$name/" 2>/dev/null || \
      warn "$name/ 未被 gitignore 覆盖, 但当前分支是 $MAIN_BRANCH(reset --hard 会抹掉它): 请在 $DOCS_BRANCH 的 .gitignore 里加 $name/"
    return
  fi
  local -a paths=()
  while IFS= read -r p; do paths+=("$p"); done < <(find . -type d -name "$name" -not -path './.git/*' 2>/dev/null)
  (( ${#paths[@]} == 0 )) && paths=("$name")
  local p missing=0
  for p in "${paths[@]}"; do
    git check-ignore -q "$p/" 2>/dev/null || missing=1
  done
  (( missing == 0 )) && return 0
  p="${paths[0]}"
  if [[ ! -e "$p" ]]; then return; fi
  printf -v append_line "\n%s/" "$name"
  printf '%s\n' "$append_line" >> "$PWD/.gitignore"
  warn "$name/ 未被 gitignore 覆盖, 已在 $cur 的 .gitignore 追加 $name/(未提交)"
}

finalize_codegraph() {
  [[ "$CODEGRAPH_INDEX" == "off" ]] && return
  local d
  for d in "${IGNORE_DIRS[@]}"; do
    ensure_ignored "$d"
  done
  if ! command -v codegraph >/dev/null 2>&1; then
    if [[ "$CODEGRAPH_INDEX" == "on" ]]; then die "CODEGRAPH_INDEX=on 但 PATH 上没有 codegraph"; fi
    warn "PATH 上没有 codegraph, 跳过索引刷新"
    return
  fi
  run codegraph status
  if [[ -d .codegraph ]]; then
    run codegraph sync
  else
    run codegraph init -y
  fi
}

main() {
  cd_to_git_root
  [[ -n "$(git branch --show-current)" ]] || die "detached HEAD, 先切到分支"
  [[ "$SYNC_MODE" == "merge" || "$SYNC_MODE" == "rebase" ]] || die "非法 SYNC_MODE=$SYNC_MODE (只支持 merge|rebase)"
  log "同步模式: $SYNC_MODE; 上游: $UPSTREAM_REMOTE; 主分支: $MAIN_BRANCH; 工作分支: $DOCS_BRANCH"
  stash_workdir
  trap restore_on_failure EXIT
  sync_main
  sync_work
  trap - EXIT
  restore_stash
  finalize_codegraph
  log "同步完成: $MAIN_BRANCH 已对齐 $UPSTREAM_REMOTE/$MAIN_BRANCH, $DOCS_BRANCH 已对齐 $MAIN_BRANCH"
}

main "$@"