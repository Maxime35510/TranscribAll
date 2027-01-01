# Security

The latest published release candidate is the focus for fixes. Clean Windows installation and update remain unverified.

Report suspected vulnerabilities through [private vulnerability reporting](https://github.com/maxime35510/TranscribAll/security/advisories/new). Include the affected version, expected behavior, impact and minimal reproduction using synthetic data. Never include secrets, private links or user files. If reporting is unavailable, open an issue requesting a private contact without sharing vulnerability details.

The local server has no password. Use a trusted computer and close the backend after use. Other local processes or users may reach it. Keep the loopback binding, Windows Defender and organizational protections enabled. See [security boundaries](docs/ARCHITECTURE.md#security-boundaries).

## Website privacy and downloads

The site checks links without fetching them. Local media and transcripts stay in the browser. Hosting providers see normal requests including IP addresses. After confirmation, model files come from Hugging Face and its delivery network. The worker checks lengths and SHA-256 against a fixed revision even on cache hits. The page's Content Security Policy does not extend to the worker, because GitHub Pages cannot send the header that would do so; the worker's own code limits what it requests. Clear models in the workspace or remove site data. Close the tab to discard drafts. Downloads remain on disk.

Verify downloads with PowerShell `Get-FileHash -Algorithm SHA256 .\filename.zip` using the actual name. Compare the entire digest to the release checksum. Stop on mismatch or security blocks. The Windows package is unsigned. Checksums alone cannot verify identity.
