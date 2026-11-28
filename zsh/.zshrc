# ZSHRC created and maintained by Ravindran S

[[ $- != *i* ]] && return
export PATH="$PATH:/home/ravi/.local/bin"
export OPENAI_KEY="API_KEY_HERE"

plugins=(git zsh-autosuggestions zsh-syntax-highlighting)

autoload -Uz compinit colors add-zsh-hook
compinit
colors

zstyle ':completion:*' menu select
zstyle ':completion:*' matcher-list 'm:{a-zA-Z}={A-Za-z}'
zstyle ':completion:*:default' list-colors ${(s.:.)LS_COLORS}
zstyle ':completion:*' rehash true

ZSH_AUTOSUGGEST_HIGHLIGHT_STYLE='fg=#888888'

alias cls='clear'
alias sdn='shutdown now'
alias ex='exit'
alias ls='ls --color=auto'
alias grep='grep --color=auto'
alias showimg='display_image'
alias update='sudo pacman -Syu'
alias la='ls -a'
alias ll='ls -alh'
alias cat='bat'
alias chatgpt='source /home/ravi/chatgpt-env/bin/activate && chmod +x chat.py && ./chat.py'
alias metrics='sys'
alias todo='cd todo-tui && cargo run && cd'
alias gs='git status'
alias ga='git add .'
alias gc='git commit -m'
alias gp='git push'
alias gl='git pull'
alias gb='git branch'
alias gd='git diff'
alias health='linux-health && go run ./cmd/linux-health && cd'
alias jarvis='bash /home/ravi/Jarvis/launch.sh'
alias rustbook='firefox ~/book/book/index.html'
alias gclone='git clone'
# Custom two-line prompt. Dynamic names are literal text, never shell code.
unsetopt prompt_subst

# Read the distro name from the system once when loading this config.
_PROMPT_DISTRO=$(
  if [[ -r /etc/os-release ]]; then
    source /etc/os-release
  elif [[ -r /usr/lib/os-release ]]; then
    source /usr/lib/os-release
  fi
  print -r -- "${NAME:-Linux}"
)
_PROMPT_DISTRO=${_PROMPT_DISTRO//\%/%%}

git_prompt() {
  local report branch line x y
  local -i staged=0 changed=0 untracked=0
  report=$(command git --no-optional-locks status --porcelain=v1 --branch 2>/dev/null) || return
  local -a entries
  entries=("${(@f)report}")
  branch=${entries[1]#\#\# }
  branch=${branch%%...*}
  branch=${branch#No commits yet on }
  branch=${branch#Initial commit on }
  [[ $branch == 'HEAD (no branch)' ]] && branch=$(command git rev-parse --short HEAD 2>/dev/null)
  branch=${branch//\%/%%}
  for line in "${entries[@]:1}"; do
    x=${line[1]}; y=${line[2]}
    if [[ $x == '?' ]]; then
      (( untracked++ ))
    else
      [[ $x != ' ' ]] && (( staged++ ))
      [[ $y != ' ' ]] && (( changed++ ))
    fi
  done
  local result="%F{141} ${branch}%f"
  (( staged )) && result+=" %F{120}+${staged}%f"
  (( changed )) && result+=" %F{222}~${changed}%f"
  (( untracked )) && result+=" %F{117}?${untracked}%f"
  print -r -- "$result"
}

# Original two-line design, rebuilt from the actual terminal size.
# Segments are measured (visible characters, colour codes stripped) and the
# least useful ones are dropped first, so git info survives in narrow tiles:
#   full -> distro icon + user -> drop user -> drop git -> truncate the path.
_prompt_vislen() {   # visible length of a prompt string
  setopt localoptions extendedglob
  local s=${(%)1}
  s=${s//$'\e'\[[0-9;]#m/}
  print -r -- ${#s}
}
_build_responsive_prompt() {
  local -i width=${COLUMNS:-80} budget=$(( ${COLUMNS:-80} > 8 ? ${COLUMNS:-80} - 3 : 2 ))
  local sep=' %F{245}·%f '
  local head='%F{81}╭─%f '
  local distro="%F{141} ${_PROMPT_DISTRO}%f"
  local user='%F{250} %n%f'
  local tux='%F{141}%f %F{250}%n%f'
  local dir='%F{117} %~%f'
  local git=$_PROMPT_GIT
  local -a variants
  variants=(
    "${distro}${sep}${user}${sep}${dir}${git:+${sep}${git}}"
    "${tux}${sep}${dir}${git:+${sep}${git}}"
    "${dir}${git:+${sep}${git}}"
    "${dir}"
  )
  local v top="${head}${variants[-1]}"
  for v in "${variants[@]}"; do
    if (( $(_prompt_vislen "${head}${v}") <= budget )); then
      top="${head}${v}"; break
    fi
  done
  PROMPT=$'\n'"%${budget}<…<${top}%<<"$'\n''%F{81}╰─%f %(?.%F{120}.%F{203})❯%f '
  RPROMPT=''
  typeset -g _PROMPT_WIDTH=$width
}
precmd() {
  typeset -g _PROMPT_GIT="$(git_prompt)"
  _build_responsive_prompt
  return 0
}
_prompt_resize_redraw() {
  if (( ${_PROMPT_WIDTH:-0} != COLUMNS )); then
    _build_responsive_prompt
    zle reset-prompt
  fi
}
autoload -Uz add-zle-hook-widget
add-zle-hook-widget -d line-pre-redraw _prompt_resize_redraw 2>/dev/null
add-zle-hook-widget line-pre-redraw _prompt_resize_redraw

# Remove the previous size-aware wrapper when sourcing this file.
unfunction fastfetch 2>/dev/null


setopt APPEND_HISTORY SHARE_HISTORY HIST_EXPIRE_DUPS_FIRST INC_APPEND_HISTORY
HISTFILE=~/.zsh_history
HISTSIZE=1000
SAVEHIST=1000

autoload -U up-line-or-beginning-search down-line-or-beginning-search
bindkey '^[[A' history-beginning-search-backward
bindkey '^[[B' history-beginning-search-forward
bindkey "${terminfo[kcuu1]}" backward-history
bindkey "${terminfo[kcud1]}" forward-history

setopt correct_all auto_cd auto_pushd autoparamslash

sys() {
  if [ -f "/home/ravi/sys/bin/activate" ]; then
    source /home/ravi/sys/bin/activate
    sysdash
    deactivate
  else
    echo "Error: venv not found"
  fi
}

autoload -Uz bracketed-paste-magic
zle -N bracketed-paste bracketed-paste-magic
zle-line-init() { zle -R }
zle -N zle-line-init




# Notify only for long-running commands; concise, developer-oriented status.
notify_long_command() {
  local command_status=$? command_text
  (( SECONDS > 10 )) || return
  command_text=$(fc -ln -1 | sed -E "s/^[[:space:]]+//; s/[[:space:]]+/ /g")
  if (( command_status == 0 )); then
    notify-send -a "zsh" -i terminal "✓ Done · ${SECONDS}s" "$command_text"
    canberra-gtk-play -f /usr/share/sounds/oxygen/stereo/completion-success.ogg >/dev/null 2>&1 &!
  else
    notify-send -a "zsh" -i dialog-error "✗ Exit ${command_status} · ${SECONDS}s" "$command_text"
    canberra-gtk-play -f /usr/share/sounds/oxygen/stereo/message-connectivity-error.ogg >/dev/null 2>&1 &!
  fi
}

add-zsh-hook precmd notify_long_command



export NVM_DIR="$HOME/.nvm"
[ -s "$NVM_DIR/nvm.sh" ] && . "$NVM_DIR/nvm.sh"
[ -s "$NVM_DIR/bash_completion" ] && . "$NVM_DIR/bash_completion"

source ~/.zsh/zsh-autosuggestions/zsh-autosuggestions.zsh
source ~/.zsh/zsh-syntax-highlighting/zsh-syntax-highlighting.zsh

# Run once at the first prompt, after Kitty/Zsh have established the pane size.
_fastfetch_startup() {
  add-zsh-hook -d precmd _fastfetch_startup
  [[ -t 1 && $TERM == xterm-kitty && -z $SSH_CONNECTION ]] || return 0
  [[ ${KITTY_WINDOW_ID:-1} == 1 ]] || return 0
  [[ ${FASTFETCH_SHOWN_WINDOW:-} != "${KITTY_PID:-kitty}:${KITTY_WINDOW_ID:-1}" ]] || return 0
  [[ ${_FASTFETCH_SHELL_SHOWN:-0} == 0 ]] || return 0
  (( COLUMNS >= 110 && LINES >= 30 )) || return 0
  (( $+commands[fastfetch] )) || return 0
  # A new Kitty process starts with window ID 1 too. Ask Hyprland about
  # workspace neighbours instead of trusting the initial terminal dimensions.
  if [[ -n $HYPRLAND_INSTANCE_SIGNATURE ]]; then
    (( $+commands[hyprctl] && $+commands[jq] )) || return 0
    local clients
    clients=$(command hyprctl -j clients 2>/dev/null) || return 0
    print -r -- "$clients" | command jq -e --argjson pid "${KITTY_PID:-0}" '
      . as $clients
      | [ .[] | select(.pid == $pid and (.class | ascii_downcase) == "kitty") ] as $own
      | if ($own | length) != 1 then false
        else $own[0].workspace.id as $workspace
        | [ $clients[] | select(.workspace.id == $workspace
            and (.class | ascii_downcase) == "kitty") ] | length == 1
        end
    ' >/dev/null 2>&1 || return 0
  fi
  typeset -g _FASTFETCH_SHELL_SHOWN=1
  export FASTFETCH_SHOWN_WINDOW="${KITTY_PID:-kitty}:${KITTY_WINDOW_ID:-1}"
  command fastfetch
}
# A local marker avoids repeating Fastfetch when sourcing this file.
(( ${_FASTFETCH_SHELL_SHOWN:-0} )) || add-zsh-hook precmd _fastfetch_startup


# Added by Antigravity CLI installer
export PATH="/home/ravi/.local/bin:$PATH"

# opencode
export PATH="/home/ravi/.opencode/bin:$PATH"
