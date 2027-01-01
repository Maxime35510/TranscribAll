# Contributing to TranscribAll

Start with a small reproducible example in [Issues](https://github.com/maxime35510/TranscribAll/issues). For a security concern use [SECURITY.md](SECURITY.md). Never attach real transcripts, links, databases, credentials or raw logs.

1. Fork the repository, create a branch from main and read [the architecture](docs/ARCHITECTURE.md).
2. On Windows with Python 3.11 and Node.js LTS, prepare a local environment at the repository root.

```powershell
py -3.11 -m venv .venv
.venv\Scripts\python.exe -m pip install -r backend/requirements-dev.txt -c backend/constraints.txt -c backend/constraints-ytdlp.txt
Set-Location backend
..\.venv\Scripts\python.exe -m pytest
Set-Location ../frontend
npm ci
npx tsc --noEmit
npm run build
npm run test:ui
Set-Location ..
python .github/browser-runtime.py
node .github/build-site.mjs
node .github/test-logic.mjs
```

3. Add regression tests with fabricated inputs. The UI suite uses Edge or Chrome with a fake provider. Serve the generated `_site` folder under a test subpath for website changes. Try both themes, keyboard navigation, mobile layout, cancellation and ZIP extraction. With Edge and an isolated Node environment exposing playwright-core and axe-core through NODE_PATH, run `node .github/test-site.cjs` at the repository root. This checks navigation, local imports, privacy and accessibility with a stand-in for the speech model: it says nothing about accuracy. CI runs only `test-logic.mjs`, so run the browser test yourself. Keep real media and recognition output out of Git.
4. Open a pull request describing the change, tests and any remaining limitations. Include screenshots for visible changes using synthetic data only.

Keep the app on loopback. Preserve authorization before audio access, confirmation before model downloads, review warnings and completed work. Keep the website independent from the backend. Do not disable OS protections to run a test.

Contributions are under the [MIT license](LICENSE). Include applicable notices for new dependencies.
