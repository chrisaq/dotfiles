# Q.zsh — source-safe cq_* command palette (functions + scripts)
#
# This file is meant to be SOURCED from your interactive zsh so it can see cq_* functions:
#   source ~/.config/zsh/Q.zsh
#
# It defines:
#   - Q: main entry (supports subcommands for testing)
#   - Q_widget: optional zle widget for inserting templates into BUFFER
#
# It DOES NOT autorun at shell startup.

# ----------------------------
# Config (override via env vars)
# ----------------------------
: "${Q_PREFIX:=cq_}"
: "${Q_EXTRA_DIRS:=}"                         # colon-separated extra dirs to scan for scripts
: "${Q_DESC_JOIN:= · }"                       # joiner for multiple desc tags
: "${Q_META_JOIN:= · }"                       # joiner between desc and usage in display
: "${Q_DEFAULT_PLACEHOLDER:=(no description)}"

: "${Q_FZF_CMD:=fzf}"
# Extra fzf options, appended LAST so they override the built-ins (fzf: later wins).
# The built-ins already set --ansi --delimiter --with-nth --nth --layout --border
# (plus --preview when Q_ENABLE_PREVIEW=1), so leave this empty unless you want to
# override something.
: "${Q_FZF_OPTS:=}"

# 1 = show the preview pane.
: "${Q_ENABLE_PREVIEW:=1}"
# How many source lines the preview shows before truncating.
: "${Q_PREVIEW_LINES:=48}"

Q_err() { print -ru2 -- "Q: $*" }

Q_help() {
  cat <<'EOF'
Q [--] [ARGS...]             Pick a command. Options stop at the first argument.
Q --select NAME [--] [ARGS...]  Select without the picker.
  #:no-args: true runs immediately with ARGS. Otherwise Q prepares an
  editable shell command with quoted ARGS and displays usage separately.
  Typed interactive Q queues the command. --select and noninteractive Q
  print it to stdout with usage on stderr. Ctrl+Q saves an unfinished
  line for the next prompt and puts the new command in the editor.

Q --parse-file PATH | --parse-function NAME   Print desc, usage, no_args
Q --collect-functions | --collect-scripts     List candidates
Q --dump-index | --dump-fzf-input             Show resolved entries
Q --explain NAME                              Show winner and shadowed paths
Q --doctor [--strict]                         Warn about headers and conflicts
                                              (--strict fails on warnings)
Q --test | --help
Use leading #:desc:, #:usage:, #:no-args: headers before any code.
In functions use : "#:desc: text" etc. Missing or invalid flags mean edit.
Functions win, then PATH order, then Q_EXTRA_DIRS (colon-separated).
Q_PREFIX=cq_  Q_FZF_CMD=fzf  Q_FZF_OPTS='' (additional picker options)
Q_ENABLE_PREVIEW=1  Q_PREVIEW_LINES=48  Q_DEFAULT_PLACEHOLDER='(no description)'
Q_DESC_JOIN joins descriptions. Q_META_JOIN separates description and usage.
EOF
}

# Parser outputs are dynamically scoped to the current invocation.
Q_parse_text() {
  emulate -L zsh
  local raw line key val quote
  local -i ended=0
  Q_P_DESC='' Q_P_USAGE='' Q_P_NO_ARGS='' Q_P_WARN=''
  for raw in "${(@f)1}"; do
    line="${raw#"${raw%%[![:space:]]*}"}"
    line="${line%"${line##*[![:space:]]}"}"
    [[ -z $line ]] && continue
    if [[ $line == :[[:space:]]* ]]; then
      line=${line#:}
      line=${line#"${line%%[![:space:]]*}"}
      quote=$line[1]
      if [[ ($quote == \" || $quote == \') && $line[-1] == $quote ]]; then
        line=$line[2,-2]
        line=${line#"${line%%[![:space:]]*}"}
      else
        line=:
      fi
    fi
    if [[ $line != \#* ]]; then
      [[ $q_mode == doctor ]] || break
      ended=1
      continue
    fi
    [[ $line == \#:* ]] || continue
    if (( ended )); then Q_P_WARN+='misplaced header; '; continue; fi
    line=${line#\#:}
    key=${line%%:*}
    if [[ -z $key || $line != *:* ]]; then Q_P_WARN+='malformed tag; '; continue; fi
    val=${line#*:}
    val=${val#"${val%%[![:space:]]*}"}
    val=${val%"${val##*[![:space:]]}"}
    case $key in
      desc) [[ -z $val ]] || Q_P_DESC+="${Q_P_DESC:+$Q_DESC_JOIN}$val" ;;
      usage) Q_P_USAGE=$val ;;
      no-args)
        case ${(L)val} in
          1|true|yes|y|on) Q_P_NO_ARGS=true ;;
          0|false|no|n|off) Q_P_NO_ARGS=false ;;
          *) Q_P_WARN+='invalid no-args; '; Q_P_NO_ARGS=false ;;
        esac ;;
      *) Q_P_WARN+="unknown tag $key; " ;;
    esac
  done
  [[ $Q_P_WARN != *'invalid no-args;'* ]] || Q_P_NO_ARGS=false
  return 0
}

Q_parse_metadata_from_file() {
  local file=$1 line header=''
  [[ -f $file && -r $file ]] || return 1
  if [[ $q_mode == doctor ]]; then
    header=$(<"$file") || return 1
  else
    while IFS= read -r line || [[ -n $line ]]; do
      case ${line#"${line%%[![:space:]]*}"} in
        ''|'#'*|':'[[:space:]]*) header+="$line"$'\n' ;;
        *) break ;;
      esac
    done < "$file" || return 1
  fi
  Q_parse_text "$header"
}

Q_parse_metadata_from_function() {
  (( $+functions[$1] )) || return 1
  Q_parse_text "$functions[$1]"
}

Q_print_metadata() {
  print -rl -- "desc=$Q_P_DESC" "usage=$Q_P_USAGE" "no_args=$Q_P_NO_ARGS"
}

Q_parse_metadata_from_lines() {
  emulate -L zsh
  local Q_P_DESC Q_P_USAGE Q_P_NO_ARGS Q_P_WARN q_mode
  Q_parse_text "$(cat)"
  Q_print_metadata
}

# First candidate wins. Keep the symlink basename (some scripts use $0).
Q_register() {
  local n=$1 kind=$2 src=$3
  if (( $+Q_IDX_source_type[$n] )); then
    q_shadow[$n]+=$'\n'"  $src"
    return 0
  fi
  if [[ $kind == script ]]; then
    Q_parse_metadata_from_file "$src" || {
      Q_P_DESC='' Q_P_USAGE='' Q_P_NO_ARGS='' Q_P_WARN='unreadable source'
    }
  else
    Q_parse_metadata_from_function "$n" || return 1
  fi
  Q_IDX_source_type[$n]=$kind
  Q_IDX_source_path[$n]=$src
  Q_IDX_desc[$n]=$Q_P_DESC
  Q_IDX_usage[$n]=$Q_P_USAGE
  Q_IDX_no_args[$n]=$Q_P_NO_ARGS
  q_action[$n]='Edit command'
  [[ $Q_P_NO_ARGS == true ]] && q_action[$n]='Run immediately'
  q_warn[$n]=$Q_P_WARN
}

Q_build_index() {
  local n dir p first
  local -A seen
  local -a dirs
  if [[ $q_mode != scripts ]]; then
    for n in ${(k)functions}; do
      [[ $n == "$Q_PREFIX"* ]] || continue
      if [[ $q_mode == functions ]]; then print -r -- "$n"
      else Q_register "$n" function '<function>'; fi
    done
  fi
  [[ $q_mode != functions ]] || return 0
  dirs=("${path[@]}")
  [[ -z $Q_EXTRA_DIRS ]] || dirs+=(${(s/:/)Q_EXTRA_DIRS})
  for dir in "${dirs[@]}"; do
    dir=${dir:-.}
    dir=${dir:a}
    [[ -d $dir && -z ${seen[$dir]} ]] || continue
    seen[$dir]=1
    for p in "$dir"/"$Q_PREFIX"*(N); do
      [[ -f $p ]] || continue
      case $p in *.bak|*.old|*.orig|*'~'|*-back) continue ;; esac
      if [[ ! -x $p ]]; then
        if [[ $q_mode == doctor && -r $p ]]; then
          first=''
          IFS= read -r first < "$p" || :
          [[ $first == '#!'* || $p == *.(sh|zsh|bash|py|pl|rb) ]] && q_orphans+=("$p")
        fi
        continue
      fi
      if [[ $q_mode == scripts ]]; then print -r -- "$p"
      else Q_register "${p:t}" script "$p"; fi
    done
  done
  q_names=("${(@ok)Q_IDX_source_type}")
  return 0
}

Q_doctor() {
  local n
  local -i warnings=0
  for n in "${q_names[@]}"; do
    [[ -n $Q_IDX_desc[$n] ]] || q_warn[$n]+='missing #:desc:; '
    [[ -n $Q_IDX_usage[$n] ]] || q_warn[$n]+='missing #:usage:; '
    [[ -n $Q_IDX_no_args[$n] ]] || q_warn[$n]+='missing #:no-args:; '
    [[ -z $q_shadow[$n] ]] || q_warn[$n]+="shadowed:$q_shadow[$n]"
    if [[ -n $q_warn[$n] ]]; then
      print -r -- "$n: ${q_warn[$n]%; }"
      warnings=1
    fi
  done
  for n in "${q_orphans[@]}"; do
    print -r -- "not executable: $n"
    warnings=1
  done
  print -r -- "indexed entries: $#q_names"
  (( !warnings || !q_strict ))
}

Q_build_fzf_lines() {
  local n meta usage
  local -i id=0
  for n in "${q_names[@]}"; do
    meta=$Q_IDX_desc[$n]
    usage=$Q_IDX_usage[$n]
    [[ -z $usage ]] || meta+="${meta:+$Q_META_JOIN}$usage"
    printf '%s\t        \033[90m%s\033[0m\t%d\n' "${n//[[:cntrl:]]/ }" "${meta//[[:cntrl:]]/ }" $((++id)) || return 1
  done
}

# The preview reads data, never shell code from the selected command.
Q_make_preview_cache() {
  local n src id=0
  for n in "${q_names[@]}"; do
    (( ++id ))
    src=$Q_IDX_source_path[$n]
    if [[ $src == *$'\n'* ]]; then src='<unsupported multiline path>'; fi
    if [[ $Q_IDX_source_type[$n] == function ]]; then
      print -r -- "$functions[$n]" > "$cache/$id.fn" || return 1
    fi
    {
      print -r -- "$src"
      print -r -- "$n ($Q_IDX_source_type[$n])  Action: $q_action[$n]"
      print -r -- "${Q_IDX_desc[$n]:-$Q_DEFAULT_PLACEHOLDER}"
      print -r -- "${Q_IDX_usage[$n]:-(no usage)}"
      print -r -- "──── $src ────"
    } > "$cache/$id" || return 1
  done
  cat > "$cache/show" <<'PREVIEW'
dir=$1 id=$2 max=$3
case $id in ''|*[!0-9]*) exit 1 ;; esac
{
  IFS= read -r src || exit 1
  while IFS= read -r line; do printf '%s\n' "$line"; done
} < "$dir/$id"
if [ -f "$dir/$id.fn" ]; then src=$dir/$id.fn; fi
if [ -f "$src" ] && [ -r "$src" ]; then
  awk -v max="$max" 'NR>max {print "… truncated"; exit} {print}' "$src"
else
  printf '%s\n' '(source not readable)'
fi
PREVIEW
}

Q_run_fzf() {
  local cache='' chosen id rc=0
  local -a opts
  opts=(--ansi --delimiter $'\t' --with-nth 1,2 --nth 1,2 --layout reverse --border)
  {
    case ${(L)Q_ENABLE_PREVIEW} in
      1|true|yes|on)
        [[ $Q_PREVIEW_LINES == <1-> ]] || { Q_err 'Q_PREVIEW_LINES must be positive'; return 2; }
        cache=$(mktemp -d -t qprev.XXXXXXXX) || return 1
        Q_make_preview_cache || return 1
        opts+=(--preview-window right:62%:wrap --preview 'sh "$Q_CACHE/show" "$Q_CACHE" {3} "$Q_LIMIT"')
        ;;
    esac
    [[ -z $Q_FZF_OPTS ]] || opts+=("${(@Q)${(z)Q_FZF_OPTS}}")
    chosen=$(Q_build_fzf_lines | command env -i PATH="$PATH" HOME="$HOME" \
      TERM="${TERM:-xterm-256color}" LANG="${LANG:-C.UTF-8}" \
      Q_CACHE="$cache" Q_LIMIT="$Q_PREVIEW_LINES" "$Q_FZF_CMD" "${opts[@]}") || rc=$?
    (( rc == 0 )) || return $rc
    id=${chosen##*$'\t'}
    [[ $chosen != *$'\n'* && $chosen == *$'\t'*$'\t'* && $id == <1-> && $id -le $#q_names ]] ||
      { Q_err 'expected exactly one picker row'; return 1; }
    q_selected=$q_names[$id]
    [[ ${chosen%%$'\t'*} == "${q_selected//[[:cntrl:]]/ }" ]] ||
      { Q_err 'unexpected picker result'; return 1; }
  } always {
    [[ -z $cache ]] || command rm -rf -- "$cache"
  }
}

Q_dispatch() {
  local q_target=$q_selected q_usage=$Q_IDX_usage[$q_selected] q_line q_arg
  [[ -n $q_selected && -n $Q_IDX_source_type[$q_selected] ]] ||
    { Q_err "unknown selection: $q_selected"; return 1; }
  if [[ $Q_IDX_source_type[$q_selected] == script ]]; then
    q_target=$Q_IDX_source_path[$q_selected]
    [[ -f $q_target && -x $q_target ]] || { Q_err "no longer executable: $q_target"; return 1; }
  fi
  if [[ $Q_IDX_no_args[$q_selected] == true ]]; then
    "$q_target" "$@"
    return $?
  fi

  if [[ $Q_IDX_source_type[$q_selected] == script && -z ${aliases[$q_selected]} &&
        ${commands[$q_selected]:-} == "$q_target" ]]; then
    q_target=$q_selected
  fi
  q_line=${(q)q_target}
  if (( $+aliases[$q_target] )); then q_line=${(qq)q_target}; fi
  for q_arg in "$@"; do q_line+=" ${(qq)q_arg}"; done
  q_line+=' '
  if [[ $q_mode == widget ]]; then
    [[ -z $BUFFER ]] || zle .push-line || return 1
    BUFFER=$q_line CURSOR=$#q_line
    zle reset-prompt
    [[ -z $q_usage ]] || zle -M "$q_usage"
  else
    [[ -z $q_usage ]] || print -ru2 -- "$q_usage"
    if [[ $q_mode == run && -o interactive && -t 1 && $ZSH_SUBSHELL == 0 ]]; then
      print -z -- "$q_line"
    else
      print -r -- "$q_line"
    fi
  fi
}

Q_assert_eq() {
  local got="$1" want="$2" msg="$3"
  if [[ "$got" != "$want" ]]; then
    Q_err "ASSERT FAIL: $msg"
    Q_err "  got:  $got"
    Q_err "  want: $want"
    return 1
  fi
  return 0
}

Q_run_tests() {
  local tmp; tmp="$(mktemp -d)" || return 1
  local fail=0
  {

    local s1="$tmp/cq_script1" s2="$tmp/cq_script2"
    print -rl -- '#!/usr/bin/env bash' '#:desc: Script one' '#:usage: cq_script1 <x>' '#:no-args: false' 'echo hi' > "$s1"
    Q_parse_metadata_from_file "$s1" || return 1
    Q_assert_eq "$Q_P_DESC" "Script one" "file description" || fail=1
    Q_assert_eq "$Q_P_USAGE" "cq_script1 <x>" "file usage" || fail=1
    Q_assert_eq "$Q_P_NO_ARGS" "false" "explicit false" || fail=1

    print -rl -- '#:desc: Only a description' 'echo hi' '#:no-args: true' > "$s2"
    Q_parse_metadata_from_file "$s2" || return 1
    Q_assert_eq "$Q_P_USAGE" "" "absent usage" || fail=1
    Q_assert_eq "$Q_P_NO_ARGS" "" "ignore tags after code" || fail=1
    Q_parse_text ': "#:desc: function header"'
    Q_assert_eq "$Q_P_DESC" "function header" "quoted metadata" || fail=1
    Q_parse_text '#:no-args: typo'
    Q_assert_eq "$Q_P_NO_ARGS" false "invalid flags are editable" || fail=1
  } always {
    command rm -rf -- "$tmp"
  }
  (( fail == 0 )) || return 1
  print -r -- "Q tests: OK"
  return 0
}

Q_main() {
  emulate -L zsh
  local q_mode=$1 q_opt q_selected q_name q_strict=0
  shift
  local Q_P_DESC Q_P_USAGE Q_P_NO_ARGS Q_P_WARN
  local -A Q_IDX_source_type Q_IDX_source_path Q_IDX_desc Q_IDX_usage Q_IDX_no_args q_warn q_shadow q_action
  local -a q_names q_orphans

  if [[ $q_mode == run ]]; then
    case $1 in
      --) shift ;;
      -h|--help|--test|--collect-functions|--collect-scripts|--dump-index|--dump-fzf-input|--doctor|--parse-file|--parse-function|--select|--explain)
        q_opt=$1; shift
        q_mode=${q_opt#--}
        case $q_mode in
          parse-file|parse-function|select|explain)
            [[ -n $1 && $1 != --* ]] || { Q_err "$q_opt requires an operand"; return 2; }
            q_selected=$1; shift ;;
          doctor) if [[ $1 == --strict ]]; then q_strict=1; shift; fi ;;
          collect-*) q_mode=${q_mode#collect-} ;;
        esac
        if [[ $q_mode == select ]]; then
          if [[ $1 == -- ]]; then shift
          elif [[ $1 == --* || $1 == -h ]]; then Q_err 'use -- before command options'; return 2; fi
        elif (( $# )); then Q_err "unexpected argument after $q_opt: $1"; return 2
        fi ;;
      -?*) Q_err "unknown option: $1 (use -- to forward options)"; return 2 ;;
    esac
  fi
  case $q_mode in
    -h|help) Q_help; return ;;
    test) Q_run_tests; return ;;
    parse-file|parse-function)
      "Q_parse_metadata_from_${q_mode#parse-}" "$q_selected" ||
        { Q_err "cannot parse: $q_selected"; return 1; }
      Q_print_metadata; return ;;
  esac

  Q_build_index || return 1
  case $q_mode in
    functions|scripts) return 0 ;;
    doctor) Q_doctor ;;
    dump-index)
      for q_name in "${q_names[@]}"; do
        print -r -- "$q_name | $Q_IDX_source_type[$q_name] | no-args=$Q_IDX_no_args[$q_name] | desc=$Q_IDX_desc[$q_name] | usage=$Q_IDX_usage[$q_name] | src=$Q_IDX_source_path[$q_name]"
      done ;;
    dump-fzf-input) Q_build_fzf_lines ;;
    explain)
      [[ -n $Q_IDX_source_type[$q_selected] ]] || { Q_err "unknown command: $q_selected"; return 1; }
      print -rl -- "Command: $q_selected" "Type: $Q_IDX_source_type[$q_selected]" \
        "Source: $Q_IDX_source_path[$q_selected]" "Action: $q_action[$q_selected]" \
        "Description: $Q_IDX_desc[$q_selected]" "Usage: $Q_IDX_usage[$q_selected]"
      [[ -z $q_shadow[$q_selected] ]] || print -r -- "Shadowed candidates:$q_shadow[$q_selected]" ;;
    select) Q_dispatch "$@" ;;
    run|widget)
      (( $#q_names )) || { Q_err "no $Q_PREFIX* commands found"; return 1; }
      Q_run_fzf || return $?
      Q_dispatch "$@" ;;
  esac
}

Q_widget() {
  [[ -o interactive ]] && zle || { Q_err 'Q_widget requires ZLE'; return 1; }
  local q_widget_rc=0
  Q_main widget || q_widget_rc=$?
  zle redisplay
  return $q_widget_rc
}

Q() { Q_main run "$@" }

