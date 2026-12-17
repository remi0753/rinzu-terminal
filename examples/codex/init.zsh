if (( ! $+aliases[codex] && ! $+functions[codex] )); then
  function codex {
    emulate -L zsh
    local arg tool=${RINZU_RZUI_TOOL-}
    for arg in "$@"; do
      [[ $arg == -- ]] && break
      if [[ $arg == --no-daemon && -f $tool && -x $tool ]]; then
        tool=${tool//\\/\\\\}
        tool=${tool//\"/\\\"}
        set -- -c "mcp_servers.rzui={command=\"$tool\",args=[\"mcp\"],tool_timeout_sec=135}" "$@"
        break
      fi
    done
    command codex "$@"
  }
fi
