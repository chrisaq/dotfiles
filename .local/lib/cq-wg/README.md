# WireGuard workstation utilities

Install the controller and policy timer on a Linux workstation that already has
systemd-networkd WireGuard profiles and uses `iw` for Wi-Fi association status.

```sh
sudo ~/.local/lib/cq-wg/install
cq_wg_policy status
cq_wg_diag wg-home
cq_wg_reset wg-home --dry-run
```

All CQ WireGuard settings are in `/etc/cq-wg.json`. On first install the
installer copies the supplied defaults from `config.json`. Later installs
preserve the machine's configuration. To replace it, edit a copy and pass that
JSON file to the installer. Profile names refer to existing networkd devices.

```json
{
  "profiles": {"home": "wg-home", "full": "wg-full"},
  "policy": {"home": [], "full": [], "off": [], "default": "home"},
  "portal_url": "http://neverssl.com/",
  "diagnostics": {"targets": [], "ping_count": 1, "ping_timeout": 1}
}
```

Empty diagnostic targets use the profile's DNS server as the default probe
target. Command-line probe options and `cq_wg portal --url` override these
settings for one run.

Networkd profiles should declare an address, peer endpoint, and their intended
routes. Define the profile's DNS servers and route domains in its `[Network]`
section. The controller uses the installed networkd files for these settings.
Install `dig` for active DNS checks. Without it, diagnostics report that DNS
reachability could not be verified.

Run `cq_wg_policy auto` to clear a manual Wi-Fi override. `cq_wg_portal` pauses
the current tunnel for an interactive login. Waybar reads the policy snapshot
and can show a pending handshake. Use `cq_wg_diag` for an active check.

Click the Waybar WireGuard indicator to open its menu. Reconnect checks and
repairs the selected tunnel. After a manual disconnect, it resumes the prior
manual mode or falls back to the Wi-Fi policy. If that policy leaves WireGuard
off, choose an explicit tunnel from the menu.

## Dashboard and CLI

Run `cq_wg` in a terminal or choose **Open WireGuard dashboard** from
the Waybar menu. The dashboard reads cached status on startup and every five
seconds. Select a profile with the arrow keys, press `d` to diagnose it, or open
the command palette with Ctrl+P. Actions that change WireGuard require
confirmation in the dashboard. Diagnostics and repair results appear in the
details pane. Press `?` for help.

```sh
cq_wg --help
cq_wg config                         # active configuration path and load state
cq_wg status --json
cq_wg check --verbose
cq_wg reset wg-home --dry-run
cq_wg portal
```

The dashboard requires `uv` and an up-to-date installed controller. Update
the controller with the same standalone installer shown above. The
`cq_wg_*` commands remain available.
