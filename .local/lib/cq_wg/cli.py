"""Typer entry points for the WireGuard workbench."""

import subprocess
import sys

import typer

from . import backend

app = typer.Typer(
    help="Inspect, diagnose, and manage WireGuard tunnels.",
    invoke_without_command=True,
    no_args_is_help=False,
    add_completion=False,
    context_settings={"help_option_names": ["-h", "--help"]},
    pretty_exceptions_enable=False,
)


def run(action, *args):
    try:
        result = subprocess.run(backend.command(action, *args))
    except (backend.ControllerError, OSError) as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    except KeyboardInterrupt as error:
        raise typer.Exit(130) from error
    if result.returncode:
        raise typer.Exit(result.returncode if result.returncode > 0 else 128 - result.returncode)


@app.callback()
def main(ctx: typer.Context):
    if ctx.invoked_subcommand is None:
        if sys.stdin.isatty() and sys.stdout.isatty():
            tui()
        else:
            typer.echo(ctx.get_help())


@app.command()
def tui():
    """Open the WireGuard dashboard."""
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        typer.echo("The dashboard requires an interactive terminal. Try cq_wg status.", err=True)
        raise typer.Exit(2)
    from .dashboard import WireGuardApp

    WireGuardApp().run()


@app.command()
def status(json_output: bool = typer.Option(False, "--json", help="Print the cached snapshot as JSON.")):
    """Read cached status without probes or sudo."""
    run("status", *(["--json"] if json_output else []))


@app.command()
def config():
    """Show the configuration path and whether the controller loaded it."""
    run("config")


def run_probe(action, interfaces, verbose, target, ping_count, ping_timeout, dry_run=False):
    args = list(interfaces)
    if verbose:
        args.append("--verbose")
    if dry_run:
        args.append("--dry-run")
    for address in target or []:
        args.extend(("--target", address))
    if ping_count is not None:
        args.extend(("--ping-count", str(ping_count)))
    if ping_timeout is not None:
        args.extend(("--ping-timeout", str(ping_timeout)))
    run(action, *args)


@app.command()
def diag(
    iface: str | None = typer.Argument(None),
    verbose: bool = False,
    target: list[str] | None = typer.Option(None, "--target", help="Probe an IP address through the tunnel."),
    ping_count: int | None = typer.Option(None, min=1, max=5),
    ping_timeout: int | None = typer.Option(None, min=1, max=5),
):
    """Diagnose one profile, defaulting to the split tunnel."""
    run_probe("diag", [iface] if iface else [], verbose, target, ping_count, ping_timeout)


@app.command()
def check(
    iface: list[str] | None = typer.Argument(None),
    verbose: bool = False,
    target: list[str] | None = typer.Option(None, "--target", help="Probe an IP address through the tunnel."),
    ping_count: int | None = typer.Option(None, min=1, max=5),
    ping_timeout: int | None = typer.Option(None, min=1, max=5),
):
    """Check the specified profiles, or both by default."""
    run_probe("check", iface or [], verbose, target, ping_count, ping_timeout)


@app.command()
def reset(
    iface: str | None = typer.Argument(None),
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview recovery without changing tunnel state."),
    verbose: bool = False,
    target: list[str] | None = typer.Option(None, "--target", help="Probe an IP address through the tunnel."),
    ping_count: int | None = typer.Option(None, min=1, max=5),
    ping_timeout: int | None = typer.Option(None, min=1, max=5),
):
    """Repair and verify one profile, defaulting to the split tunnel."""
    run_probe("reset", [iface] if iface else [], verbose, target, ping_count, ping_timeout, dry_run)


@app.command()
def reconnect():
    """Reconnect or repair the tunnel selected by policy."""
    run("reconnect")


@app.command()
def home():
    """Select the split tunnel on this Wi-Fi network."""
    run("home")


@app.command()
def full():
    """Select the full tunnel after checking its endpoint route."""
    run("full")


@app.command()
def off():
    """Disconnect for this Wi-Fi network."""
    run("off")


@app.command()
def auto():
    """Clear the manual override and resume automatic policy."""
    run("auto")


@app.command()
def portal(url: str | None = typer.Option(None, "--url", help="Override the configured portal URL.")):
    """Pause the tunnel while logging into a captive portal."""
    run("portal", *(["--url", url] if url is not None else []))
