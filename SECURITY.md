# Security policy

The public repository includes an experimental Python CLI, historical research code and fitted model artifacts. There is no supported stable release. Please report problems with permission boundaries, private data handling, checkpoint integrity or unintended delegation.

The preview requests read-only access to the project. Local monitoring can record usage metadata. A live Codex session can send context to a provider. Use synthetic projects for evaluation, verify downloaded files before use, and never treat a model prediction as authorization. Historical research scripts may write lab artifacts, invoke other software or rely on external services. Inspect each script and its inputs before running it in an isolated workspace.

## Reporting a concern

1. Open the [Security tab](https://github.com/Bee-Flow/codex-co-driver/security). If **Report a vulnerability** is available, use it for a private report.
2. If private reporting is unavailable, contact Bee Flow through the contact information on its [organization profile](https://github.com/Bee-Flow) to request a private channel. If needed, open a public issue containing only a request for a private contact.
3. Once a private channel is confirmed, describe the affected file, version or behavior, potential impact and minimal synthetic reproduction. Include a commit reference if relevant.

Never post sensitive details in public issues, discussions or pull requests. Omit credentials, private code, personal data and production logs even from private examples. If a credential was exposed, revoke or rotate it promptly.

## Review priorities

We welcome scrutiny of approval boundaries, unintended context sharing between agents, local history retention and situations where an unverified outcome could influence future decisions.
