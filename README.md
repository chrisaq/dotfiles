# dotfiles README / HOWTO

There are multiple ways of keeping dotfiles in git.

I prefer the bare repository approach because it uses standard tools, lets me edit config files in their original place with any editor, and doesn't place symlinks all over `$HOME`.

Basically all you need is a git alias — or two if you want per-machine configs (`dotfiles` for shared, `dotlocal` for host-specific). You can also manage both repos with `cq_dotfiles-tui`.

Background: [dotfiles in bare repository](https://www.atlassian.com/git/tutorials/dotfiles)

## Shell aliases

Add these to `~/.zshrc` or `~/.bashrc`:

```sh
alias dotfiles="git --git-dir=$HOME/.local/share/dotfiles.git --work-tree=$HOME"
alias dcassm="dotfiles commit --all --gpg-sign --signoff --message"
alias dotlocal="git --git-dir=$HOME/.local/share/dotfiles-$(hostnamectl --static).git --work-tree=$HOME"
alias dlazygit="lazygit --git-dir=$HOME/.local/share/dotfiles.git --work-tree=$HOME"
alias llazygit="lazygit --git-dir=$HOME/.local/share/dotfiles-$(hostnamectl --static).git --work-tree=$HOME"
```

## Setting up a new dotfiles repo from scratch

```sh
GITHUBUSER=yourusername

git init --bare "$HOME/.local/share/dotfiles.git"
dotfiles config status.showUntrackedFiles no
printf '%s\n' '*' >> "$HOME/.local/share/dotfiles.git/info/exclude"

dotfiles add -f ~/.bashrc ~/.zshrc
dotfiles commit -m 'Initial commit'
dotfiles remote add origin "git@github.com:${GITHUBUSER}/dotfiles.git"
dotfiles push -u origin master
```

> Using `info/exclude` with `*` and `status.showUntrackedFiles no` keeps ignore-all rules local to the bare repo without needing a `$HOME/.gitignore` file. Use `dotfiles add -f <path>` when tracking new files.

## Full checkout on a vanilla machine

> **WARNING:** `dotfiles checkout` overwrites existing files of the same name in `$HOME`. For opinionated distros (like Omarchy), use the sparse-checkout workflow below instead.

```sh
GITHUBUSER=yourusername

git clone --bare "git@github.com:${GITHUBUSER}/dotfiles.git" "$HOME/.local/share/dotfiles.git"
dotfiles config remote.origin.fetch '+refs/heads/*:refs/remotes/origin/*'
dotfiles config status.showUntrackedFiles no
printf '%s\n' '*' >> "$HOME/.local/share/dotfiles.git/info/exclude"

dotfiles fetch origin
dotfiles branch --set-upstream-to=origin/master master
dotfiles checkout
```

If `dotfiles checkout` refuses due to pre-existing files, back up or remove the conflicting files first, then re-run `dotfiles checkout`.

## Selective checkout on opinionated distros (e.g. Omarchy)

Opinionated distros manage their own `~/.config/` files (Hyprland, Neovim, terminals, theming, etc.). To share scripts and safe CLI configs without clobbering distro configs, use **sparse-checkout** with a **local host branch** plus `dotlocal`.

### 1. Clone bare with a sparse-checkout allowlist

```sh
GITHUBUSER=yourusername

git clone --bare "git@github.com:${GITHUBUSER}/dotfiles.git" "$HOME/.local/share/dotfiles.git"
dotfiles config remote.origin.fetch '+refs/heads/*:refs/remotes/origin/*'
dotfiles config status.showUntrackedFiles no
dotfiles config core.sparseCheckout true
dotfiles config core.sparseCheckoutCone false
printf '%s\n' '*' >> "$HOME/.local/share/dotfiles.git/info/exclude"

cat <<'EOF' > "$HOME/.local/share/dotfiles.git/info/sparse-checkout"
/.local/bin/
/.local/lib/
/.config/zsh/
/.zshenv
/.config/atuin/
/.config/bat/
/.config/btop/themes/
/.config/cq/
/.config/fd/
/.config/khard/
/.config/mutt/
/.config/readline/
/.config/bpython/
/.config/yazi/
EOF

dotfiles fetch origin
dotfiles read-tree -mu HEAD
```

### 2. Untrack colliding distro-managed files on a local host branch

If any sparse-excluded files already exist on disk (e.g. Omarchy's `hyprland.lua`, `nvim/init.lua`, `alacritty.toml`), Git still reports them as modified/deleted. Create a local host branch and untrack only those colliding paths so `dotfiles status` stays clean and `dotfiles pull` works safely:

```sh
HOST="$(hostnamectl --static)"

dotfiles checkout -b "$HOST"
# Check which colliding paths show up in `dotfiles status -s`, then untrack them:
dotfiles rm --cached --sparse \
  .config/alacritty/alacritty.toml \
  .config/ghostty/config \
  .config/git/config \
  .config/herdr/config.toml \
  .config/hypr/hyprland.lua \
  .config/kitty/kitty.conf \
  .config/nvim/init.lua \
  .config/opencode/opencode.json \
  .config/tmux/tmux.conf \
  .pi/agent
dotfiles commit -m "${HOST}: untrack distro-managed configs"

# Merge upstream updates cleanly, and prevent accidentally pushing the host branch to origin/master:
dotfiles config pull.rebase false
dotfiles config push.default simple
dotfiles branch --set-upstream-to=origin/master "$HOST"
```

### 3. Updating or expanding the allowlist

- Pull shared updates from `origin/master`: `dotfiles pull`
- Materialize another path from `dotfiles.git`: append it to `~/.local/share/dotfiles.git/info/sparse-checkout` and run `dotfiles read-tree -mu HEAD`.

## Per-machine config (`dotlocal`)

`dotlocal` uses the same bare-repo pattern for host-specific configs (and distro overrides on Omarchy), keyed by `hostnamectl --static`.

### Setting the machine hostname first

Make sure the static hostname matches how you want the machine (and its `dotlocal` repo) named:

```sh
sudo hostnamectl set-hostname mac13
```

If `/etc/hosts` references the old hostname, update it there too. (If you already initialized `dotlocal` under an old hostname, rename `~/.local/share/dotfiles-<old>.git` to `~/.local/share/dotfiles-<new>.git`.)

### Initializing `dotlocal`

```sh
GITHUBUSER=yourusername
HOST="$(hostnamectl --static)"

git init --bare "$HOME/.local/share/dotfiles-${HOST}.git"
dotlocal config status.showUntrackedFiles no
printf '%s\n' '*' >> "$HOME/.local/share/dotfiles-${HOST}.git/info/exclude"

# Optional: connect a per-machine remote
dotlocal remote add origin "git@github.com:${GITHUBUSER}/dotfiles-${HOST}.git"

# Track host-specific files
dotlocal add -f ~/.config/hypr/bindings.lua
dotlocal commit -m 'Initial host config'
dotlocal push -u origin master
```

### Moving files from shared `dotfiles` to `dotlocal`

When a shared config needs to diverge per machine:

```sh
dotfiles rm --cached <file>        # or `dotfiles rm -r --cached <dir>`
dotlocal add -f <file>
```
