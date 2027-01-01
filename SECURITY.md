# Security

The latest published release candidate is the focus for fixes. Clean Windows installation and update remain unverified.

Report suspected vulnerabilities through [private vulnerability reporting](https://github.com/maxime35510/TranscribAll/security/advisories/new). Include the affected version, expected behavior, impact and minimal reproduction using synthetic data. Never include secrets, private links or user files. If reporting is unavailable, open an issue requesting a private contact without sharing vulnerability details.

The local server has no password. Use a trusted computer and close the backend after use. Other local processes or users may reach it. Keep the loopback binding, Windows Defender and organizational protections enabled. See [security boundaries](docs/ARCHITECTURE.md#security-boundaries).
