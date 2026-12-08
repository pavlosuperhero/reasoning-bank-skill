#!/usr/bin/env python3
"""Interactive and CLI installer for the portable `reasoning-bank` Agent Skill.

Supports both User scope (personal/global across repos) and Project scope (inside a
Git repository) for popular coding-agent CLIs and IDEs, using only the Python
standard library.
"""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parent
CANONICAL_SKILL = REPO_ROOT / "reasoning-bank" / "SKILL.md"
MEMORY_CORE_SRC = REPO_ROOT / "memory_core"
MEMORY_CORE_RUNTIME_FILES: tuple[str, ...] = (
    "__init__.py",
    "engine.py",
    "applies_when.py",
    "writer.py",
    "store.py",
    "cli.py",
    "candidate_previews.py",
    "bootstrap.py",
)
CLI_LAUNCHER_CONTENT = (
    "#!/usr/bin/env python3\n"
    '"""Bundled stdlib Memory Core CLI launcher for the reasoning-bank skill."""\n'
    "from pathlib import Path\n"
    "import sys\n\n"
    "sys.path.insert(0, str(Path(__file__).resolve().parent))\n"
    "from memory_core.cli import main\n\n"
    'if __name__ == "__main__":\n'
    "    raise SystemExit(main())\n"
)
SKILL_NAME = "reasoning-bank"

ALL_CLIENTS: tuple[str, ...] = (
    "claude",
    "codex",
    "agy",
    "gemini",
    "copilot",
    "cursor",
    "opencode",
    "windsurf",
    "cline",
)

# Relative paths from user home (~)
USER_REL_TARGETS: dict[str, tuple[str, str]] = {
    "claude": ("Claude Code", ".claude/skills"),
    "codex": ("OpenAI Codex (CLI & IDE)", ".agents/skills"),
    "agy": ("Google Antigravity CLI (agy)", ".gemini/config/skills"),
    "gemini": ("Google Gemini CLI (gemini)", ".gemini/skills"),
    "copilot": ("GitHub Copilot (CLI & VS Code)", ".copilot/skills"),
    "cursor": ("Cursor (Agent & CLI)", ".cursor/skills"),
    "opencode": ("OpenCode", ".config/opencode/skills"),
    "windsurf": ("Windsurf (Cascade)", ".codeium/windsurf/skills"),
    "cline": ("Cline / Roo Code", ".cline/skills"),
    "universal": ("Universal shared path (.agents/skills)", ".agents/skills"),
}

# Relative paths from Git repository root
PROJECT_REL_TARGETS: dict[str, tuple[str, str]] = {
    "claude": ("Claude Code", ".claude/skills"),
    "codex": ("OpenAI Codex (CLI & IDE)", ".agents/skills"),
    "agy": ("Google Antigravity CLI (agy)", ".agents/skills"),
    "gemini": ("Google Gemini CLI (gemini)", ".gemini/skills"),
    "copilot": ("GitHub Copilot (CLI & VS Code)", ".github/skills"),
    "cursor": ("Cursor (Agent & CLI)", ".cursor/skills"),
    "opencode": ("OpenCode", ".opencode/skills"),
    "windsurf": ("Windsurf (Cascade)", ".windsurf/skills"),
    "cline": ("Cline / Roo Code", ".cline/skills"),
    "universal": ("Universal shared path (.agents/skills)", ".agents/skills"),
}

INVOCATION_HINTS: dict[str, str] = {
    "claude": "Claude Code: `/skills` to inspect, `/reasoning-bank <task>` to invoke.",
    "codex": "OpenAI Codex: `$` picker or `/skills`, `$reasoning-bank <task>` to invoke.",
    "agy": "Google Antigravity (agy): `/skills reload`, then `/reasoning-bank <task>` or `agy -p '/reasoning-bank ...'`.",
    "gemini": "Google Gemini CLI: `/skills` to inspect, ask naturally or invoke `/reasoning-bank <task>`.",
    "copilot": "GitHub Copilot: `/skills list` (CLI) or `/` picker (VS Code >= 1.109), then `/reasoning-bank <task>`.",
    "cursor": "Cursor: open Agent chat, auto-discovered or `/` slash picker for `reasoning-bank`.",
    "opencode": "OpenCode: auto-discovered at session start via native skill tool.",
    "windsurf": "Windsurf (Cascade): auto-discovered via progressive disclosure when relevant.",
    "cline": "Cline / Roo Code: auto-discovered from skills directory on relevant tasks.",
    "universal": "Universal (`.agents/skills/`): discovered by Codex, Antigravity, Gemini CLI, Copilot, Cursor, OpenCode, Windsurf, and Cline.",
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

    expanded = list(ALL_CLIENTS) if "all" in clients else list(dict.fromkeys(clients))
    grouped: dict[Path, list[str]] = {}
    base_home = home_dir or Path.home()

    for c in expanded:
        if c not in USER_REL_TARGETS:
            raise ValueError(f"Unknown client: {c!r}")
        if scope == "user":
            dest = base_home / USER_REL_TARGETS[c][1] / SKILL_NAME / "SKILL.md"
        else:
            if project_root is None:
                raise ValueError("project_root is required for project scope")
            dest = project_root / PROJECT_REL_TARGETS[c][1] / SKILL_NAME / "SKILL.md"
        grouped.setdefault(dest, []).append(c)

    return list(grouped.items())


def _planned_bundle_files(dest_skill_md: Path, *, include_core: bool) -> list[tuple[Path, bytes, bool]]:
    """Return [(dest_path, expected_bytes, make_executable)] for one skill directory."""
    skill_dir = dest_skill_md.parent
    files: list[tuple[Path, bytes, bool]] = [(dest_skill_md, CANONICAL_SKILL.read_bytes(), False)]
    if include_core:
        scripts_dir = skill_dir / "scripts"
        core_dest = scripts_dir / "memory_core"
        for fname in MEMORY_CORE_RUNTIME_FILES:
            files.append((core_dest / fname, (MEMORY_CORE_SRC / fname).read_bytes(), False))
        # Keep the builder's relative import path to its sibling memory_core package.
        builder = Path("memory/load_store.py")
        files.append((scripts_dir / builder, (REPO_ROOT / builder).read_bytes(), False))
        files.append((scripts_dir / "memory_core_cli.py", CLI_LAUNCHER_CONTENT.encode("utf-8"), True))
    return files


def install_skill(
    scope: str,
    clients: list[str],
    *,
    project_root: Path | None = None,
    home_dir: Path | None = None,
    force: bool = False,
    dry_run: bool = False,
    include_core: bool = True,
) -> list[dict]:
    destinations = compute_destinations(scope, clients, project_root=project_root, home_dir=home_dir)
    results = []

    for dest_file, client_keys in destinations:
        bundle = _planned_bundle_files(dest_file, include_core=include_core)
        any_missing = False
        any_differs = False
        for target_path, expected_bytes, _ in bundle:
            if not target_path.exists():
                any_missing = True
            elif target_path.read_bytes() != expected_bytes:
                if not force:
                    raise FileExistsError(
                        f"Existing skill file differs at {target_path}. Re-run with --force to replace after reviewing diff."
                    )
                any_differs = True

        if not any_missing and not any_differs:
            status = "up_to_date"
        elif any_differs:
            status = "updated"
        else:
            status = "installed"

        if not dry_run and status in {"installed", "updated"}:
            for target_path, expected_bytes, make_exec in bundle:
                target_path.parent.mkdir(parents=True, exist_ok=True)
                target_path.write_bytes(expected_bytes)
                if make_exec:
                    target_path.chmod(0o755)
                if target_path.read_bytes() != expected_bytes:
                    raise RuntimeError(f"Post-install byte verification failed for {target_path}")

        results.append(
            {
                "path": str(dest_file),
                "clients": client_keys,
                "bundled_core": include_core,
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

    print("\n2. Choose target client(s) (comma-separated, e.g. 1,3 or 10):")
    print("   [1]  Claude Code")
    print("   [2]  OpenAI Codex (CLI & IDE)")
    print("   [3]  Google Antigravity CLI (agy)")
    print("   [4]  Google Gemini CLI (gemini)")
    print("   [5]  GitHub Copilot (CLI & VS Code >= 1.109)")
    print("   [6]  Cursor (Agent & CLI)")
    print("   [7]  OpenCode")
    print("   [8]  Windsurf (Cascade)")
    print("   [9]  Cline / Roo Code")
    print("   [10] Universal shared path (.agents/skills — avoids duplicates across most CLIs)")
    print("   [11] All client-specific directories (deduplicated)")
    raw_clients = input("Clients [1-11] (default 10): ").strip() or "10"
    cmap = {
        "1": "claude",
        "2": "codex",
        "3": "agy",
        "4": "gemini",
        "5": "copilot",
        "6": "cursor",
        "7": "opencode",
        "8": "windsurf",
        "9": "cline",
        "10": "universal",
        "11": "all",
    }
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
        help="Comma-separated clients: claude,codex,agy,gemini,copilot,cursor,opencode,windsurf,cline,universal,all",
    )
    parser.add_argument("--target", type=Path, help="Target Git repository path (required/used for --scope project)")
    parser.add_argument("--force", action="store_true", help="Overwrite an existing modified skill file")
    parser.add_argument("--dry-run", action="store_true", help="Show planned install paths without writing files")
    parser.add_argument(
        "--no-core",
        action="store_true",
        help="Install only SKILL.md without the bundled stdlib scripts/memory_core CLI",
    )
    args = parser.parse_args()

    if not args.scope and not args.client:
        if not sys.stdin.isatty():
            raise SystemExit(
                "Non-interactive session requires explicit --scope (user|project) and "
                "--client (claude|codex|agy|gemini|copilot|cursor|opencode|windsurf|cline|universal|all)."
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
        include_core=not args.no_core,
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
