python := if path_exists(".venv/bin/python") == "true" { ".venv/bin/python" } else if path_exists(".venv/Scripts/python.exe") == "true" { ".venv/Scripts/python.exe" } else { "python3" }
ruff := if path_exists(".venv/bin/ruff") == "true" { ".venv/bin/ruff" } else if path_exists(".venv/Scripts/ruff.exe") == "true" { ".venv/Scripts/ruff.exe" } else { "ruff" }

# Show available recipes
default:
    @just --list

# Run linter and format checks
lint:
    {{ruff}} check .
    {{ruff}} format --check .

# Auto-fix lint issues and format code
format:
    {{ruff}} check --fix .
    {{ruff}} format .

# Run Django test suite
test:
    DJANGO_DEBUG=1 DJANGO_LOG_LEVEL=ERROR {{python}} manage.py test

# Run all local validation checks
check: lint test

# Install prek git hooks for linting and semantic commits
hooks:
    prek install
    prek install --hook-type commit-msg

# Back up the database and private documents (see docs/deployment.md)
backup:
    deploy/backup.sh
