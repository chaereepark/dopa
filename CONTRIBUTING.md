# Contributing

Bug reports, ideas and pull requests are welcome.

- **Security problem?** Do not open an issue: see [SECURITY.md](SECURITY.md).
- **Bigger change** (a new source, a new page, a config key)? Open an issue first so we can agree on
  the shape.

## Development

```sh
git clone https://github.com/chaereepark/dopa && cd dopa
uv sync --extra dev
uv run pytest -q                  # no network, no real accounts
uv run dopa app                   # the app, on your own config
```

Tests never call `claude`, `gh` or the network: sources are fed recorded results. A new source or
rule needs a test next to the similar ones in `tests/`.

The UI is one file, `src/dopa/web/index.html` (no build step). Every user-facing string goes through
the `en` / `ko` string tables; add both when you add one.

## Pull requests

- Dopa is under the [PolyForm Shield 1.0.0](LICENSE) license. By sending a pull request you agree that your
  change is licensed under the same terms and that the maintainer may also license it under other terms later.

- One topic per pull request, with a line under "Unreleased" in `CHANGELOG.md`.
- No real names, mail addresses, company names or screenshots of real data in tests, docs or images.
  `tools/demo_data.py` builds a fictional vault for screenshots.
