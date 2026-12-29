# Contributing

Thanks for your interest in improving the Automated Google Maps B2B Lead Scraper. Contributions of all sizes are welcome: bug reports, tests, documentation, and new features.

## Report Bugs and Request Features

1. Check existing issues first to avoid duplicates.
2. Open an issue using the **Bug report** or **Feature request** template.
3. For bugs, include your OS, Python version, exact command, and the full error output.

## Local Development Setup

Requires Python 3.10 or newer.

```bash
# 1. Fork the repository and clone your fork
git clone https://github.com/<your-username>/<repo-name>.git
cd <repo-name>

# 2. Create and activate a virtual environment
python -m venv .venv
# Linux / macOS
source .venv/bin/activate
# Windows (PowerShell)
.venv\Scripts\Activate.ps1

# 3. Install dependencies and the Chromium browser
pip install -r requirements.txt
playwright install chromium
```

## Running Tests

Tests cover the pure helper functions in `scraper.py` and do not need a browser or network access.

```bash
python -m pytest -v
```

Run a single test or group:

```bash
python -m pytest tests/test_scraper.py -k "phone"
```

## Code Style

- Follow **PEP 8** and keep lines at or under **100 characters**.
- Use clear, descriptive names and short docstrings for public functions.
- Keep pure helper functions in `scraper.py` small and testable with no browser or network side effects.
- Do not add new dependencies unless the feature truly needs them. Add any new runtime dependency to `requirements.txt`.
- Keep all security guardrails intact: CSV formula injection protection, SSRF checks in `is_public_url`, path validation for `--output`, and proxy secret masking.

Run the same checks as CI before you open a pull request:

```bash
python -m py_compile scraper.py app.py
flake8 scraper.py app.py tests --max-line-length=100 --extend-ignore=E203,W503
python -m pytest -v
```

## Submitting a Pull Request

1. Create a topic branch from `main`:
   ```bash
   git checkout -b feature/short-description
   ```
2. Make focused changes. Keep one pull request per feature or fix.
3. Add or update tests for your change.
4. Run the checks above and make sure they pass.
5. Commit with a clear message that explains why the change is needed.
6. Push your branch and open a pull request against `main`. Describe what changed, how you tested it, and link any related issue.

## Good First Issues

Look for issues labeled `good first issue` or pick an item from the Roadmap in `README.md`. If you want to work on a larger feature, comment on the issue first so others know.

## License

By contributing, you agree that your contributions are licensed under the MIT License in `LICENSE`.
