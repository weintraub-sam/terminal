# AGENTS.md

Project setup notes:

- Use `uv` for dependency management and running commands.
- Install deps with `uv sync`.
- Add runtime deps with `uv add <package>` and dev deps with `uv add --dev <package>`.
- Keep importable code under `src/terminal/`.
- Update `pyproject.toml` when changing project metadata or scripts.
