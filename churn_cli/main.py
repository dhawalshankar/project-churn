import hashlib
import json
import os
import subprocess
import sys
import urllib.request
from contextlib import contextmanager
import click
import questionary
from importlib.metadata import version as pkg_version
from . import scanner
from .scanner import scan
from .compressor import compress
from .generator import generate, generate_docs, GenerationError
from .output import save, save_docs, load_cache, save_cache, read_existing_doc
from . import config as cfgmod
from .doctor import run_doctor, render_report

LEVEL_CHOICES = {
    "Fresher  (0-1 yr)": "fresher",
    "Mid      (1-3 yr)": "mid",
    "Senior   (3-5 yr)": "senior",
}

VALID_DOC_TYPES = {"readme", "prd", "arch", "pdf"}
DOC_ORDER = ["readme", "prd", "arch"]  # generation + file order

PACKAGE_NAME = "churn-cli"


def _persist_config(operation, *args):
    """Show a clean CLI error instead of claiming an unsuccessful write succeeded."""
    try:
        operation(*args)
    except cfgmod.ConfigSaveError as exc:
        raise click.ClickException(str(exc)) from exc


def _get_latest_version_from_pypi() -> str | None:
    try:
        url = f"https://pypi.org/pypi/{PACKAGE_NAME}/json"
        with urllib.request.urlopen(url, timeout=5) as resp:
            data = json.loads(resp.read().decode())
        return data["info"]["version"]
    except Exception:
        return None


def _run_update():
    current = pkg_version(PACKAGE_NAME)
    click.echo(f"🔍 Checking for updates... (current: v{current})")

    latest = _get_latest_version_from_pypi()
    if latest is None:
        click.echo("⚠️  Could not reach PyPI to check the latest version. Check your internet connection.")
        return

    if latest == current:
        click.echo(f"✅ You're already on the latest version (v{current}).")
        return

    click.echo(f"⬆️  New version available: v{latest} (current: v{current})")
    click.echo("📦 Installing update...")

    result = subprocess.run(
        [sys.executable, "-m", "pip", "install", "--upgrade", PACKAGE_NAME],
        capture_output=True, text=True
    )

    if result.returncode == 0:
        click.echo(f"✅ Updated to v{latest}! You're all set.")
    else:
        click.echo("❌ Update failed. pip output:")
        click.echo((result.stderr or result.stdout).strip())


def _update_flag_callback(ctx, param, value):
    if not value or ctx.resilient_parsing:
        return
    _run_update()
    ctx.exit()


@contextmanager
def resolve_project(project_path: str):
    """Yields a local directory to scan. If project_path is a GitHub URL, clones it
    into a temp dir first and deletes the clone once the caller's block finishes
    (success or failure)."""
    if scanner.is_github_url(project_path):
        token = cfgmod.get_github_token()
        click.echo(f"🌐 Cloning {project_path} ...")
        try:
            temp_dir = scanner.clone_repo(project_path, token or None)
        except RuntimeError as e:
            click.echo(f"❌ Could not clone repo: {e}")
            if not token:
                click.echo("ℹ️  If this is a private repo, run `churn auth github` to set a token.")
            raise SystemExit(1)

        try:
            yield temp_dir
        finally:
            scanner.cleanup_clone(temp_dir)
            click.echo("🧹 Cleaned up cloned repo")
    else:
        yield project_path


@click.group()
@click.version_option(version=pkg_version(PACKAGE_NAME), prog_name="churn")
@click.option('--update', is_flag=True, expose_value=False, is_eager=True,
              callback=_update_flag_callback, help='Update churn-cli to the latest version from PyPI')
def cli():
    """Churn — read your codebase. Get interview prep or full documentation."""
    pass


@cli.command()
def update():
    """Update churn-cli to the latest version from PyPI."""
    _run_update()


@cli.command()
@click.argument('project_path')
@click.option('--questions', '-q', default=10, show_default=True, help='Number of questions to generate')
@click.option('--level', '-l', type=click.Choice(['fresher', 'mid', 'senior']), default=None, help='Skip prompt, set level directly')
@click.option('--output', '-o', default='churn-output.md', show_default=True, help='Output file path')
@click.option('--format', '-f', 'fmt', type=click.Choice(['md', 'json']), default='md', show_default=True, help='Output format')
@click.option('--ignore', '-i', multiple=True, help='Extra folders to ignore (can use multiple times)')
def interview(project_path, questions, level, output, fmt, ignore):
    """Generate level-wise interview Q&A from a codebase."""

    if not level:
        choice = questionary.select(
            "Select experience level:",
            choices=list(LEVEL_CHOICES.keys())
        ).ask()
        if not choice:
            click.echo("No level selected. Exiting.")
            return
        level = LEVEL_CHOICES[choice]

    with resolve_project(project_path) as local_path:
        click.echo("🔍 Scanning...")
        files = scan(local_path, extra_ignore=set(ignore))
        click.echo(f"📁 Found {len(files)} files")
        click.echo("⚡ Compressing...")
        code = compress(files, base_dir=local_path)

    click.echo("🤖 Generating questions...")
    try:
        data = generate(code, level, n=questions)
    except GenerationError as exc:
        raise click.ClickException(str(exc)) from exc
    save(data, level, path=output, fmt=fmt)


@cli.command()
@click.argument('project_path')
@click.option('--only', default='readme,prd,arch', show_default=True,
              help='Comma separated: readme, prd, arch, pdf')
@click.option('--output', '-o', default='churn-docs', show_default=True, help='Output folder')
@click.option('--ignore', '-i', multiple=True, help='Extra folders to ignore (can use multiple times)')
@click.option('--force', is_flag=True, default=False,
              help='Regenerate every doc even if the code has not changed since the last run')
def docs(project_path, only, output, ignore, force):
    """Generate README, PRD, ARCHITECTURE (and optional REPORT.pdf) from a codebase."""

    requested = {x.strip().lower() for x in only.split(',') if x.strip()}
    unknown = requested - VALID_DOC_TYPES
    if unknown:
        click.echo(f"⚠️  Unknown doc type(s): {', '.join(sorted(unknown))}. Valid: readme, prd, arch, pdf")

    explicit_types = [d for d in DOC_ORDER if d in requested]
    want_pdf = 'pdf' in requested

    if explicit_types:
        # user asked for specific docs — only those get written as .md files
        needed_types = explicit_types
        write_types = explicit_types
    elif want_pdf:
        # only "pdf" was requested — build the full report, but don't leave
        # loose .md files lying around
        needed_types = DOC_ORDER[:]
        write_types = []
    else:
        # nothing valid was passed at all — fall back to generating everything
        needed_types = DOC_ORDER[:]
        write_types = DOC_ORDER[:]

    with resolve_project(project_path) as local_path:
        click.echo("🔍 Scanning...")
        files = scan(local_path, extra_ignore=set(ignore))
        click.echo(f"📁 Found {len(files)} files")
        click.echo("⚡ Compressing...")
        code = compress(files, base_dir=local_path)

    code_hash = hashlib.sha256(code.encode("utf-8")).hexdigest()

    cache = load_cache(output)
    generated = {}

    for doc_type in needed_types:
        cached_entry = cache.get(doc_type)
        previous = read_existing_doc(output, doc_type)

        if not force and previous and cached_entry and cached_entry.get("hash") == code_hash:
            click.echo(f"✓ {doc_type.upper()} unchanged since last run — skipping")
            generated[doc_type] = previous
            continue

        click.echo(f"🤖 {'Updating' if previous else 'Generating'} {doc_type.upper()}...")
        try:
            generated[doc_type] = generate_docs(
                code, doc_type, project_path, previous_content=previous
            )
        except GenerationError as exc:
            raise click.ClickException(str(exc)) from exc
        cache[doc_type] = {"hash": code_hash}

    # Never mark failed or incomplete generations as cached. In particular,
    # write documents only after every requested response has passed validation.
    save_docs(generated, output_dir=output, write_types=write_types, make_pdf=want_pdf)
    save_cache(output, cache)


@cli.command()
@click.argument('project_path')
def doctor(project_path):
    """Score a project's health — README, docs, license, CI/CD, tests, Docker.

    Runs instantly, no AI call — pure file-presence + heuristic checks."""

    with resolve_project(project_path) as local_path:
        report = run_doctor(local_path)

    click.echo(render_report(report))


# ── auth ──────────────────────────────────────────────────────────────

@cli.group()
def auth():
    """Manage API key authentication."""
    pass


@auth.command("login")
@click.option('--provider', type=click.Choice(cfgmod.SUPPORTED_PROVIDERS), default=None,
              help='Provider to authenticate (default: active provider)')
def auth_login(provider):
    """Set or update the API key for a provider."""
    provider = provider or cfgmod.get_active_provider()
    if provider == "compatible":
        click.echo("Set COMPATIBLE_API_KEY only in the environment for this endpoint. Local servers may not need it.")
        return
    key = questionary.password(f"Enter your {provider.capitalize()} API Key:").ask()
    if not key:
        click.echo("No key entered. Aborted.")
        return
    _persist_config(cfgmod.set_api_key, provider, key)
    click.echo(f"✔ {provider.capitalize()} API key updated successfully.")


@auth.command("logout")
@click.option('--provider', type=click.Choice(cfgmod.SUPPORTED_PROVIDERS), default=None,
              help='Provider to remove key for (default: active provider)')
def auth_logout(provider):
    """Remove the stored API key for a provider."""
    provider = provider or cfgmod.get_active_provider()
    if provider == "compatible":
        click.echo("Unset COMPATIBLE_API_KEY in your shell to stop using it.")
        return
    _persist_config(cfgmod.clear_api_key, provider)
    click.echo(f"⚠ {provider.capitalize()} API key removed.")


@auth.command("status")
def auth_status():
    """Show active provider and masked API key status for all providers."""
    cfg = cfgmod.load_config()
    active = cfg.get("active_provider")
    for p in cfgmod.SUPPORTED_PROVIDERS:
        key, source = cfgmod.get_api_key_with_source(p, config=cfg)
        source_marker = f" ({source})" if source else ""
        marker = " (active)" if p == active else ""
        click.echo(f"{p.capitalize():<10} : {cfgmod.mask_key(key)}{source_marker}{marker}")
    click.echo(f"{'Github':<8} : {cfgmod.mask_key(cfg.get('github_token'))}")
    click.echo(f"Config   : {cfgmod.CONFIG_FILE}")


@auth.command("github")
@click.option('--token', default=None, help='GitHub Personal Access Token (skips the interactive prompt)')
@click.option('--logout', is_flag=True, default=False, help='Remove the stored GitHub token')
def auth_github(token, logout):
    """Set, update, or remove your GitHub token — used to clone repos for interview/docs generation."""
    if logout:
        _persist_config(cfgmod.clear_github_token)
        click.echo("⚠ GitHub token removed.")
        return

    if not token:
        click.echo("ℹ️  Public repos work without a token. A token is only needed for\n"
                    "   private repos or to avoid GitHub's low unauthenticated rate limits.")
        token = questionary.password(
            "Enter your GitHub Personal Access Token (leave blank to skip):"
        ).ask()
        if not token:
            click.echo("No token entered. Skipped.")
            return

    _persist_config(cfgmod.set_github_token, token)
    click.echo("✔ GitHub token saved.")


# ── config ────────────────────────────────────────────────────────────

@cli.group()
def config():
    """View and edit churn configuration."""
    pass


@config.command("show")
def config_show():
    """Print the full config, with API keys masked."""
    cfg = cfgmod.load_config()
    display = json.loads(json.dumps(cfg))
    for p, data in display.get("providers", {}).items():
        data["api_key"] = cfgmod.mask_key(data.get("api_key"))
    if "github_token" in display:
        display["github_token"] = cfgmod.mask_key(display.get("github_token"))
    click.echo(json.dumps(display, indent=2))


@config.command("set")
@click.argument("key")
@click.argument("value")
def config_set(key, value):
    """Set a non-secret config value, e.g. `churn config set theme dark`."""
    if key in ("api_key", "providers", "active_provider"):
        click.echo("⚠️  Use `churn auth login` / `churn config provider` to change credentials or provider.")
        return
    cfg = cfgmod.load_config()
    if value.lower() in ("true", "false"):
        value = value.lower() == "true"
    cfg[key] = value
    _persist_config(cfgmod.save_config, cfg)
    click.echo(f"✔ {key} set to {value}")


@config.command("provider")
@click.argument("provider", required=False, type=click.Choice(cfgmod.SUPPORTED_PROVIDERS))
def config_provider(provider):
    """Switch the active provider (interactive if no argument given)."""
    if not provider:
        choice = questionary.select(
            "Select provider:",
            choices=[p.capitalize() for p in cfgmod.SUPPORTED_PROVIDERS]
        ).ask()
        if not choice:
            click.echo("No provider selected.")
            return
        provider = choice.lower()

    _persist_config(cfgmod.set_active_provider, provider)
    click.echo(f"✔ Active provider set to {provider.capitalize()}")
    if provider == "compatible":
        click.echo("Set CHURN_COMPATIBLE_BASE_URL and CHURN_COMPATIBLE_MODEL. COMPATIBLE_API_KEY is optional.")
    elif provider != "gemini":
        click.echo(f"ℹ️  Run `churn auth login --provider {provider}` if you haven't set a key for it yet.")


@config.command("open")
def config_open():
    """Print (and try to open) the config file location."""
    click.echo(str(cfgmod.CONFIG_FILE))
    import platform
    try:
        if platform.system() == "Windows":
            os.startfile(cfgmod.CONFIG_FILE)
        elif platform.system() == "Darwin":
            subprocess.run(["open", str(cfgmod.CONFIG_FILE)])
        else:
            subprocess.run(["xdg-open", str(cfgmod.CONFIG_FILE)])
    except Exception as e:
        click.echo(f"⚠️  Could not open file automatically: {e}")


if __name__ == '__main__':
    cli()