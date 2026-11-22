"""Textual dashboard for cached health and explicit WireGuard actions."""

from dataclasses import dataclass
from functools import partial
import subprocess

from rich.text import Text
from textual.app import App, ComposeResult, SuspendNotSupported
from textual.binding import Binding
from textual.command import DiscoveryHit, Hit, Hits, Provider
from textual.containers import Horizontal, HorizontalScroll, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.theme import Theme
from textual.widgets import Button, DataTable, Footer, Header, Static

from . import backend


@dataclass(frozen=True)
class Action:
    label: str
    command: str
    arguments: tuple[str, ...] = ()
    selected: bool = False
    effect: str = ""


ACTIONS = {
    "diagnose": Action("Diagnose selected", "diag", ("--verbose",), selected=True),
    "check": Action("Check both", "check", ("--verbose",)),
    "preview": Action("Preview repair", "reset", ("--dry-run",), selected=True),
    "repair": Action("Repair selected", "reset", selected=True,
                     effect="Restore this profile in place and verify tunnel traffic."),
    "reconnect": Action("Reconnect", "reconnect",
                        effect="Resume or repair the tunnel selected by the Wi-Fi policy or manual override."),
    "split": Action("Connect split", "home",
                    effect="Use the split tunnel for this Wi-Fi network."),
    "full": Action("Connect full", "full",
                   effect="Switch the default route to the full tunnel if its endpoint has a safe underlay route."),
    "disconnect": Action("Disconnect", "off",
                         effect="Turn off WireGuard for this Wi-Fi network."),
    "automatic": Action("Resume automatic policy", "auto",
                        effect="Clear the manual override and apply the current Wi-Fi policy."),
    "portal": Action("Captive portal login", "portal",
                     effect="Pause WireGuard, open the login page, and restore policy when you return."),
}

STATE_COLOR = {"ok": "green", "off": "dim", "fault": "red", "pending": "yellow", "unknown": "dim"}


class ConfirmAction(ModalScreen[bool]):
    DEFAULT_CSS = """
    ConfirmAction { align: center middle; }
    ConfirmAction > Vertical { width: 90%; max-width: 66; height: auto; padding: 1 2;
                               border: round $warning; background: $surface; }
    ConfirmAction Horizontal { height: 3; margin-top: 1; }
    ConfirmAction Button { margin-right: 1; }
    """
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, title, effect):
        super().__init__()
        self.title_text = title
        self.effect = effect

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(Text(self.title_text, style="bold"))
            yield Static(Text(self.effect))
            with Horizontal():
                yield Button("Cancel", id="cancel")
                yield Button("Continue", id="confirm", variant="warning")

    def on_mount(self):
        self.query_one("#cancel", Button).focus()

    def action_cancel(self):
        self.dismiss(False)

    def on_button_pressed(self, event):
        event.stop()
        self.dismiss(event.button.id == "confirm")


class Guide(ModalScreen[None]):
    DEFAULT_CSS = """
    Guide { align: center middle; }
    Guide > Vertical { width: 90%; max-width: 68; height: auto; padding: 1 2;
                       border: round $primary; background: $surface; }
    """
    BINDINGS = [Binding("escape", "close", "Close")]

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(
                "Choose a profile in the table to diagnose or repair it.\n"
                "Refresh reads cached policy status. Diagnose and Check both run live probes.\n"
                "Preview repair describes the changes the controller would make.\n"
                "Ctrl+P opens the command palette. Use cq_wg --help for CLI commands."
            )
            yield Button("Close", id="close")

    def action_close(self):
        self.dismiss()

    def on_button_pressed(self, event):
        event.stop()
        self.action_close()


class WireGuardCommands(Provider):
    async def discover(self) -> Hits:
        for key, action in ACTIONS.items():
            yield DiscoveryHit(action.label, partial(self.app.request_action, key), help=action.effect)

    async def search(self, query: str) -> Hits:
        matcher = self.matcher(query)
        for key, action in ACTIONS.items():
            score = matcher.match(action.label)
            if score:
                yield Hit(score, matcher.highlight(action.label), partial(self.app.request_action, key),
                          text=action.label, help=action.effect)


class WireGuardApp(App):
    TITLE = "cq_wg"
    SUB_TITLE = "WireGuard"
    COMMANDS = App.COMMANDS | {WireGuardCommands}
    BINDINGS = [
        Binding("r", "refresh", "Refresh"),
        Binding("d", "diagnose", "Diagnose"),
        Binding("question_mark", "guide", "Guide"),
        Binding("f1", "guide", "Guide", show=False),
        Binding("ctrl+t", "switch_theme", "Theme"),
        Binding("q", "quit", "Quit"),
    ]
    CSS = """
    #summary { height: auto; max-height: 4; padding: 0 1; }
    #body { height: 1fr; }
    #profiles { width: 42%; height: 1fr; border: round $primary; }
    #details { width: 58%; height: 1fr; border: round $surface-lighten-2; padding: 0 1; }
    #output { height: auto; }
    #actions { height: 4; padding: 0 1; }
    #actions Button { margin-right: 1; }
    .narrow #body { layout: vertical; }
    .narrow #profiles { width: 100%; height: 6; }
    .narrow #details { width: 100%; height: 1fr; }
    """

    def __init__(self):
        super().__init__()
        self.profiles = {}
        self.selected = None
        self.snapshot = {}
        self.last_output = ""
        self.register_theme(Theme(
            name="catppuccin-macchiato", primary="#8aadf4", secondary="#c6a0f6", accent="#c6a0f6",
            foreground="#cad3f5", background="#24273a", surface="#1e2030", panel="#363a4f",
            success="#a6da95", warning="#eed49f", error="#ed8796", dark=True,
        ))

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(id="summary")
        with Horizontal(id="body"):
            yield DataTable(id="profiles", cursor_type="row")
            with VerticalScroll(id="details"):
                yield Static(id="output")
        with HorizontalScroll(id="actions"):
            for key, action in ACTIONS.items():
                yield Button(action.label, id=key)
        yield Footer()

    def on_mount(self):
        self.theme = "catppuccin-macchiato"
        table = self.query_one("#profiles", DataTable)
        for name in ("Profile", "Interface", "State"):
            table.add_column(name, key=name.lower())
        self.action_refresh()
        self.set_interval(5, self.action_refresh)
        table.focus()

    def on_resize(self, event):
        self.screen_stack[0].set_class(event.size.width < 90, "narrow")

    def check_action(self, action, parameters):
        return not isinstance(self.screen, ModalScreen)

    def action_switch_theme(self):
        self.theme = "catppuccin-latte" if self.theme == "catppuccin-macchiato" else "catppuccin-macchiato"

    def action_guide(self):
        self.push_screen(Guide())

    def action_refresh(self):
        if isinstance(self.screen, ModalScreen):
            return
        try:
            self.snapshot = backend.status()
        except (backend.ControllerError, OSError, subprocess.TimeoutExpired) as error:
            self.snapshot = {"level": "unknown", "detail": str(error), "profiles": self.profiles}
        profiles = self.snapshot.get("profiles", {})
        table = self.query_one("#profiles", DataTable)
        if profiles != self.profiles:
            self.profiles = profiles
            table.clear()
            for mode in ("home", "full"):
                if mode in profiles:
                    table.add_row("Split" if mode == "home" else "Full", profiles[mode], "", key=mode)
            if table.row_count:
                desired = self.snapshot.get("desired")
                preferred = self.selected if self.selected in profiles else desired
                keys = [mode for mode in ("home", "full") if mode in profiles]
                self.selected = preferred if preferred in keys else keys[0]
                table.move_cursor(row=keys.index(self.selected))
            else:
                self.selected = None
        active = self.snapshot.get("active")
        for mode, iface in profiles.items():
            if active is None:
                state = "unknown"
            elif self.snapshot.get("desired") == mode:
                state = self.snapshot["level"]
            else:
                state = "active" if iface in active else "off"
            table.update_cell(mode, "state", Text(state, style=STATE_COLOR.get(state, "yellow")),
                              update_width=True)
        self.repaint_details()

    def repaint_details(self):
        state = self.snapshot
        desired, source, active = state.get("desired"), state.get("source"), state.get("active")
        desired = self.profiles.get(desired, desired) or "Unknown"
        active_text = "Unknown" if active is None else ", ".join(active) or "None"
        self.query_one("#summary", Static).update(
            Text(f"Desired: {desired} ({source or 'unavailable'})  ·  Active: {active_text}")
        )
        age = state.get("age_seconds")
        freshness = (f"{age}s ago" if state.get("fresh") and age is not None
                     else "Stale" if age is not None else "Unavailable")
        lines = [f"Selected: {self.profiles.get(self.selected, 'None')}",
                 f"Cached status: {freshness}", state.get("detail") or ""]
        if state.get("config_path"):
            lines.append(f"Config: {state['config_path']}")
        if self.last_output:
            lines.extend(("", self.last_output))
        self.query_one("#output", Static).update(Text("\n".join(lines)))
        for key, action in ACTIONS.items():
            if action.selected:
                self.query_one(f"#{key}", Button).disabled = self.selected not in self.profiles

    def on_data_table_row_highlighted(self, event):
        key = event.row_key.value
        if key in self.profiles:
            self.selected = key
            self.repaint_details()

    def on_button_pressed(self, event):
        if event.button.id in ACTIONS:
            self.request_action(event.button.id)

    def action_diagnose(self):
        self.request_action("diagnose")

    def request_action(self, key):
        action = ACTIONS[key]
        target = self.profiles.get(self.selected) if action.selected else None
        if action.selected and target is None:
            self.notify("Select a configured profile.", severity="warning")
            return
        args = (action.command, *((target,) if target else ()), *action.arguments)
        title = f"{action.label} · {target}" if target else action.label
        if action.effect:
            if action.command in ("home", "full") and action.command in self.profiles:
                title += f" · {self.profiles[action.command]}"
            effect = action.effect
            active = self.snapshot.get("active")
            if action.command in ("off", "auto", "reconnect", "portal") and active:
                effect += "\nCurrent tunnel: " + ", ".join(active)
            self.push_screen(ConfirmAction(title, effect),
                             lambda accepted: self.execute(title, args) if accepted else None)
        else:
            self.execute(title, args)

    def execute(self, title, args):
        try:
            command = backend.command(*args)
            with self.suspend():
                print(f"\n{title}\n", flush=True)
                try:
                    if args[0] == "portal":
                        result = subprocess.run(command)
                        output = ""
                    else:
                        result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                                text=True, errors="replace")
                        output = result.stdout.strip()
                    code = result.returncode
                except KeyboardInterrupt:
                    output, code = "Interrupted.", 130
                except OSError as error:
                    output, code = str(error), 1
        except (backend.ControllerError, SuspendNotSupported) as error:
            output, code = str(error) or "Run this action from an interactive terminal.", 1
        self.last_output = f"{title} · Exit {code}" + (f"\n{output}" if output else "")
        self.action_refresh()
        self.query_one("#details", VerticalScroll).scroll_home(animate=False)
        self.notify(f"{title}: {'completed' if code == 0 else 'exit ' + str(code)}",
                    severity="information" if code == 0 else "warning")
