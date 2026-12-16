# Brewfile - what only the Mac mini needs, on top of dotfiles' Brewfile and
# Brewfile.apps. Usage: brew bundle --file Brewfile

# Jump Desktop Connect is already installed outside Homebrew on the reference
# mini. Keep it; its app, daemon and permissions are in docs/MINI_PROFILE.md.
# Select its cask separately when preparing a new host.

# Monitoring (docs/MONITORING.md). The panel expects Python in /opt/homebrew.
brew "netdata"
brew "macmon"
brew "smartmontools"
brew "btop"           # live view in a terminal over SSH
brew "python@3.14"

# Model proxy (docs/MINI.md). Its config, logins and the custom panel are
# copied by hand, never stored here.
brew "cliproxyapi"
