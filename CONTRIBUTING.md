# Contributing to MiniSkydive VN

Thank you for your interest in contributing to **MiniSkydive VN**!

---

## 1. Branch & Scope Guidelines

- **Target Branch**: Open all Pull Requests against `main`. Keep each PR focused on **one clear issue or feature**.
- **Platform Scope**: This repository targets **Windows 10/11 x64** (`src/skydive_agent/`, `windows/`, `native/`).
- **Zero Secrets**: Never commit `.env.local`, `*.dpapi`, API keys, tokens, or personal endpoints.

---

## 2. Local Development & Verification

Requirements: Python `3.11` or `3.12` (64-bit), plus optional toolchains (Go `1.24+` for `windows/launcher`, Rust MSVC `x86_64` for `native/`).

```powershell
# Python test suite (zero external LLM API calls)
.\.venv\Scripts\python.exe -m pytest -q

# Windows Go launcher tests
cd windows\launcher
go test -v ./...
```

---

## 3. Issue & PR Conventions

- **PR Title**: Concise conventional format, e.g. `fix(windows): ...`, `feat(vision): ...`, `docs(readme): ...`.
- **Issue Linking**: Reference related issues on their own line in the PR description (`Fixes #123` or `Refs #123`).
- **CI Checks**: Every PR targeting `main` runs the Windows CI workflow ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)).
