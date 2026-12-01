#!/usr/bin/env python3
"""Interactive and CLI installer for the portable `reasoning-bank` Agent Skill.

Supports both User scope (personal/global across repos) and Project scope (inside a
Git repository) for Claude Code, OpenAI Codex, Google Antigravity (`agy`), and
GitHub Copilot (CLI & VS Code >= 1.109), using only the Python standard library.
"""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parent
CANONICAL_SKILL = REPO_ROOT / "reasoning-bank" / "SKILL.md"
SKILL_NAME = "reasoning-bank"

USER_TARGETS: dict[str, tuple[str, Path]] = {
    "claude": ("Claude Code", Path.home() / ".claude" / "skills"),
    "codex": ("OpenAI Codex", Path.home() / ".agents" / "skills"),
    "agy": ("Google Antigravity (agy)", Path.home() / ".gemini" / "config" / "skills"),
    "copilot": ("GitHub Copilot (CLI & VS Code)", Path.home() / ".copilot" / "skills"),
}

PROJECT_REL_TARGETS: dict[str, tuple[str, str]] = {
    "claude": ("Claude Code", ".claude/skills"),
    "codex": ("OpenAI Codex", ".agents/skills"),
    "agy": ("Google Antigravity (agy)", ".agents/skills"),
    "copilot": ("GitHub Copilot (CLI & VS Code)", ".github/skills"),
}

INVOCATION_HINTS: dict[str, str] = {
    "claude": "Claude Code: `/skills` to inspect, `/reasoning-bank <task>` to invoke.",
    "codex": "OpenAI Codex: `$` picker or `/skills`, `$reasoning-bank <task>` to invoke.",
    "agy": "Google Antigravity (agy): `/skills reload`, then `/reasoning-bank <task>` or `agy -p '/reasoning-bank ...'`.",
    "copilot": "GitHub Copilot: `/skills list` (CLI) or `/` picker (VS Code >= 1.109), then `/reasoning-bank <task>`.",
}


def resolve_git_root(path: Path) -> Path:
    proc = subprocess.run(
        ["git", "-C", str(path), "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise ValueError(f"Not a Git repository: {path}")
    return Path(proc.stdout.strip())


def compute_destinations(
    scope: str,
    clients: list[str],
    *,
    project_root: Path | None = None,
    home_dir: Path | None = None,
) -> list[tuple[Path, list[str]]]:
    """Return deduplicated list of (skill_file_path, [client_keys])."""
    if scope not in {"user", "project"}:
        raise ValueError(f"Invalid scope: {scope!r}")
    if not clients:
        raise ValueError("At least one client must be selected")

    expanded = ["claude", "codex", "agy", "copilot"] if "all" in clients else list(dict.fromkeys(clients))
    grouped: dict[Path, list[str]] = {}
    base_home = home_dir or Path.home()

    for c in expanded:
        if c not in USER_TARGETS:
            raise ValueError(f"Unknown client: {c!r}")
        if scope == "user":
            rel_from_home = USER_TARGETS[c][1].relative_to(Path.home())
            dest = base_home / rel_from_home / SKILL_NAME / "SKILL.md"
        else:
            if project_root is None:
                raise ValueError("project_root is required for project scope")
            dest = project_root / PROJECT_REL_TARGETS[c][1] / SKILL_NAME / "SKILL.md"
        grouped.setdefault(dest, []).append(c)

    return list(grouped.items())


def install_skill(
    scope: str,
    clients: list[str],
    *,
    project_root: Path | None = None,
    home_dir: Path | None = None,
    force: bool = False,
    dry_run: bool = False,
) -> list[dict]:
    canonical_bytes = CANONICAL_SKILL.read_bytes()
    destinations = compute_destinations(scope, clients, project_root=project_root, home_dir=home_dir)
    results = []

    for dest_file, client_keys in destinations:
        status = "installed"
        if dest_file.exists():
            if dest_file.read_bytes() == canonical_bytes:
                status = "up_to_date"
            elif not force:
                raise FileExistsError(
                    f"Existing skill differs at {dest_file}. Re-run with --force to replace after reviewing diff."
                )
            else:
                status = "updated"

        if not dry_run and status in {"installed", "updated"}:
            dest_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(CANONICAL_SKILL, dest_file)
            if dest_file.read_bytes() != canonical_bytes:
                raise RuntimeError(f"Post-install byte verification failed for {dest_file}")

        results.append(
            {
                "path": str(dest_file),
                "clients": client_keys,
                "status": f"dry_run:{status}" if dry_run else status,
            }
        )
    return results


def _prompt_interactive() -> tuple[str, list[str], Path | None]:
    print("Install `reasoning-bank` Agent Skill\n")
    print("1. Choose installation scope:")
    print("   [1] User scope    — personal/global across all repositories on this machine")
    print("   [2] Project scope — inside a specific Git repository (shareable via Git)")
    scope_choice = input("Scope [1/2] (default 2): ").strip() or "2"
    scope = "user" if scope_choice == "1" else "project"

    print("\n2. Choose target client(s) (comma-separated, e.g. 1,3 or 5):")
    print("   [1] Claude Code")
    print("   [2] OpenAI Codex")
    print("   [3] Google Antigravity CLI (agy)")
    print("   [4] GitHub Copilot (CLI & VS Code >= 1.109)")
    print("   [5] All supported clients (deduplicated paths)")
    raw_clients = input("Clients [1-5] (default 5): ").strip() or "5"
    cmap = {"1": "claude", "2": "codex", "3": "agy", "4": "copilot", "5": "all"}
    clients = [cmap[p.strip()] for p in raw_clients.split(",") if p.strip() in cmap]
    if not clients:
        raise SystemExit("No valid client selected. Aborting without writing files.")

    project_root = None
    if scope == "project":
        default_dir = str(Path.cwd())
        raw_target = input(f"\n3. Target Git repository path (default: {default_dir}): ").strip() or default_dir
        project_root = resolve_git_root(Path(raw_target).expanduser())

    return scope, clients, project_root


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope", choices=("user", "project"), help="Install in user (personal) or project (repo) scope")
    parser.add_argument(
        "--client",
        help="Comma-separated clients: claude,codex,agy,copilot,all",
    )
    parser.add_argument("--target", type=Path, help="Target Git repository path (required/used for --scope project)")
    parser.add_argument("--force", action="store_true", help="Overwrite an existing modified SKILL.md")
    parser.add_argument("--dry-run", action="store_true", help="Show planned install paths without writing files")
    args = parser.parse_args()

    if not args.scope and not args.client:
        if not sys.stdin.isatty():
            raise SystemExit(
                "Non-interactive session requires explicit --scope (user|project) and --client (claude|codex|agy|copilot|all)."
            )
        scope, clients, project_root = _prompt_interactive()
    else:
        if not args.scope or not args.client:
            raise SystemExit("Provide both --scope and --client in CLI mode (or omit both for interactive prompts).")
        scope = args.scope
        clients = [c.strip() for c in args.client.split(",") if c.strip()]
        project_root = resolve_git_root((args.target or Path.cwd()).expanduser()) if scope == "project" else None

    results = install_skill(
        scope,
        clients,
        project_root=project_root,
        force=args.force,
        dry_run=args.dry_run,
    )
    print("\nInstallation result:")
    used_clients: list[str] = []
    for item in results:
        print(f"  - [{item['status']}] {item['path']} ({', '.join(item['clients'])})")
        used_clients.extend(item["clients"])

    print("\nHow to verify & invoke:")
    for c in dict.fromkeys(used_clients):
        print(f"  - {INVOCATION_HINTS[c]}")
    print(
        "\nNote: Installing the skill does NOT automatically opt a repository into memory.\n"
        "To enable memory in a repository, run `/reasoning-bank set up repository memory` (or merge adoption/AGENTS.md)\n"
        "and confirm tracked-in-Git vs local (.gitignore) storage."
    )


if __name__ == "__main__":
    main()
