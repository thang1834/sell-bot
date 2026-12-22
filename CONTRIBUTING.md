# Contributing

- Identifiers and code comments in English; user-facing strings in
  Vietnamese/English via the i18n catalog (no hard-coded display strings).
- Every PR description must fully describe the work: purpose, approach,
  UI/API changes, tests run, caveats. Commit bodies on `claude/*` branches
  feed the auto PR template, so write them in full.
- Issues: problem + measurements, cause, steps, done criteria, with labels,
  Project, assignee and milestone.
- Run before pushing: `pytest -q`, `ruff check src tests scripts`,
  `python scripts/check_links.py`.
- Update CHANGELOG.md, docs and the Project board in the same change;
  bookkeeping is part of done.
- Never commit real secrets, bot tokens or customer data.
