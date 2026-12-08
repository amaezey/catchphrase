#!/bin/zsh

export PATH="$HOME/.local/share/mise/shims:$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
launcher_dir=${0:A:h}
cd -- "$launcher_dir" || exit 1
exec uv run --locked --script recurring_text.py --app "$@"
