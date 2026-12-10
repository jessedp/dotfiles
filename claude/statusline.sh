#!/usr/bin/env bash
# Claude Code status line: model · dir · git branch · session id.
# Input: JSON on stdin with .model.display_name, .workspace.current_dir,
# .session_id and .transcript_path (this session's JSONL log).
# The time of the last response is not shown here: Claude Code prints it
# itself at the end of each turn ("✻ Worked for 23s · done 6:05 PM"; the
# `timeFormat` setting takes a strftime pattern if a date is wanted).

input=$(cat)

model=$(printf '%s' "$input" | jq -r '.model.display_name // .model.id // "?"')
dir=$(printf '%s' "$input" | jq -r '.workspace.current_dir // .cwd // "."')

# Session id, as `claude --resume <id>` takes it. The transcript is named
# <id>.jsonl, which covers a release that leaves .session_id out.
session=$(printf '%s' "$input" | jq -r '.session_id // empty')
if [ -z "$session" ]; then
  transcript=$(printf '%s' "$input" | jq -r '.transcript_path // empty')
  [ -n "$transcript" ] && session=$(basename "$transcript" .jsonl)
fi

# Shorten $HOME to ~ for display
pretty_dir=${dir/#$HOME/\~}

# Current git branch (empty if not in a repo)
branch=$(git -C "$dir" rev-parse --abbrev-ref HEAD 2>/dev/null)

# \033[36m cyan · \033[33m yellow · \033[35m magenta · \033[2m dim · \033[0m reset
out=$(printf '\033[36m%s\033[0m \033[2m·\033[0m \033[33m%s\033[0m' "$model" "$pretty_dir")
[ -n "$branch" ]  && out+=$(printf ' \033[2m·\033[0m \033[35m%s\033[0m' "$branch")
[ -n "$session" ] && out+=$(printf ' \033[2m·\033[0m \033[2m%s\033[0m' "$session")

printf '%s' "$out"
