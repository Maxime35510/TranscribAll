# TranscribAll on GitHub Pages

## What happens to a Short

The previous site passed the link through `checkLinks` and downloaded a text file with a quality comment. The desktop parser skips comment lines. That path never called a recognizer. A valid video ID only establishes URL syntax. It says nothing about permissions, availability, captions or audio.

Paste one or more video links into **Workspace → YouTube links** or import a UTF-8 TXT or CSV. Imports append to the current list. The site keeps the first occurrence of each ID and shows duplicate counts and rejected lines. **Copy links for Windows** writes canonical watch URLs without tracking fields. If clipboard access fails, select the text manually or use **Save links only (.txt)**.

Run `start.bat`, open **New batch** in the local workspace and paste or import the links. Set the suggested quality there and select **Start transcribing**. Windows tries captions first. Authorize audio separately only with permission. Review warnings before using a transcript.

## Architecture and alternatives

| Approach | Feasibility |
| --- | --- |
| User-controlled transfer | Works with rc.2 on [static Pages hosting](https://docs.github.com/en/pages/getting-started-with-github-pages/what-is-github-pages). No server, probes, tokens or clipboard reads. Clipboard history or sync and saved files may retain links. |
| Local workspace | The existing Windows launcher opens its own loopback UI. Going directly there is shortest for installed users. It can validate URLs and process batches without visiting Pages. |
| Automatic launch or prefill | rc.2 registers no [Windows protocol handler](https://learn.microsoft.com/en-us/windows/apps/develop/launch/handle-uri-activation) and has no trusted import route. A link to a fixed port cannot authenticate the listener or start an absent process. No cross-origin API requests, localhost detection, CORS changes or user input in navigation URLs. A future desktop release could register an import file type, validate bounded input and preview a batch before the user starts it. |
| Browser captions | The [IFrame API](https://developers.google.com/youtube/iframe_api_reference#onApiChange) controls playback and caption display. It exposes no transcript reader. The [official caption download API](https://developers.google.com/youtube/v3/docs/captions/download) requires authorization and permission to edit captions. Public playback alone is insufficient. |
| Hosted service | Separate infrastructure would require a privacy and authorization model, abuse controls, operational support and a cost decision. It would still have to respect access restrictions. No service or API key was added. |

## Browser media

React and TypeScript render the UI. Vite builds assets for `/TranscribAll/`. Hash routes work on refresh. Existing fragments including `#demo` (YouTube preparation), `#overview`, `#install`, `#faq` and `#privacy` remain valid. The workspace stays mounted across navigation so a draft or an active job survives switching views.

The document loads same-origin code and fonts. The dedicated module worker starts only after file selection, consent and **Transcribe locally**. The runtime preparation script verifies pinned archives and copies only required files and notices. Each new worker checks all seven model assets against expected size and SHA-256, including cached copies. Downloads omit credentials and referrers. The application keeps media, links and draft text in memory. The theme preference and model cache use browser storage. Use a trusted device and origin. GitHub Pages repositories under the same hostname share an origin and browser storage.

Recognition is experimental. The existing clear-speech benchmark reported roughly 10% English and 30% French word error. These are historical results. The smoke tests below check functionality, not accuracy. CPU is the default. WebGPU may fall back to CPU. Model preparation reports bytes, recognition reports completed audio ranges and token counts. For a single chunk, tokens may advance while the completed fraction stays at zero. Cancellation terminates the worker and ignores late decode results. Completed drafts stay editable. ZIP includes all nonempty drafts on the page using generated paths. Reload to discard the session.

## Build and check from the repository root

Use Node 24 and Python 3.11. The build stages runtime files under `output/runtime`, replaces the generated `_site` directory and does not download any model.

```powershell
npm ci --prefix website
python .github/browser-runtime.py
npm run build --prefix website
npm audit --prefix website
npm test --prefix website
```

The UI suite uses headless Edge by default. For Firefox, install the matching Playwright Firefox build with `node website/node_modules/playwright-core/cli.js install firefox`, set `$env:BROWSER = "firefox"` and rerun the tests. CI uses Chrome. The server binds to loopback under the Pages prefix. Screenshots and test exports go under ignored `output/playwright`. Some tests drive isolated worker messages for deterministic timeouts and error handling. They are separate from inference.

### Optional real speech test

Use authorized [FLEURS](https://huggingface.co/datasets/google/fleurs) English and French dev recordings at the relative paths in `.github/test-media.cjs`. Set `FIXTURES` to their parent directory. To use previously downloaded weights, set `MODEL_DIR` to a folder with the seven pinned files by basename. To approve a live download instead, leave `MODEL_DIR` unset and set `ALLOW_MODEL_DOWNLOAD=yes` for this test. Run `node .github/test-media.cjs`. Optional `DEVICE=webgpu` requests WebGPU. `ENGLISH_VIDEO` may point to a video containing the same English recording. Check the reported device. No fixtures, weights or recordings are deployed.
