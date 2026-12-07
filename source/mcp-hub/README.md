# Personal MCP Hub

A Cloudflare Workers MCP server integrating Telegram, MediaWiki and OpenRadar. This is a sanitized source snapshot of a working personal deployment, not a hosted service for public use.

## Architecture

```mermaid
flowchart LR
  Client[MCP client] --> Public["/mcp: public read-only demo"]
  Client --> OAuth["Owner-only OAuth"]
  OAuth --> Private["/private/mcp"]
  Private --> Radar[OpenRadar API]
  Private --> Wiki[MediaWiki API]
  Private --> TG["Telegram account Durable Objects"]
  Wiki --> Drafts["Wiki draft Durable Object"]
  TG --> MTProto["Telegram MTProto / WASM"]
```

- Public demo: ping, UTC time and Wikipedia search.
- Private API: GitHub owner identity verification, separate OAuth resource and restricted client.
- Telegram: explicit account slots, fixed module schemas, read/search, send/reply, edit, forward, pins, archive and other scoped operations. Writes use preview/confirmation; group creation/deletion and reactions are experimental.
- MediaWiki: site information, search, revisions, authentication check, revision-bound preview and reviewed edits.
- OpenRadar: scoped personal API adapter with held previews for mutations.

## Deployment prerequisites

Node.js, npm, Cloudflare Workers, a dedicated KV namespace, and a GitHub OAuth application. The repository has placeholder values by design. Before deploying your own instance:

1. Set a unique Worker name and your own OAuth KV namespace ID in `wrangler.jsonc`.
2. Set `ORIGIN` to your own HTTPS Worker origin (no trailing slash) and `OWNER_ID` to your own numeric GitHub user ID in `auth.js`. Register the matching GitHub OAuth callback URL `<origin>/github/callback`. Replace the placeholder contact URL in `wiki.js`.
3. Install dependencies with `npm install`. Configure your own secrets using Cloudflare's secret storage, never Git.
4. Configure `GITHUB_CLIENT_ID` and `GITHUB_CLIENT_SECRET`. Optional integrations require their own credentials: `OPENRADAR_TOKEN`, `WIKI_USERNAME`, `WIKI_PASSWORD`, and the Telegram slots `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`, `TELEGRAM_SESSION` (plus the corresponding `TELEGRAM_WORK_*` keys).
5. Deploy with `npm run deploy`. Verify that anonymous and invalid-token calls cannot access private tools before connecting any personal account. The public route must expose only the demo tools. The private OAuth client allowlist is intentionally specific to ChatGPT.

The Windows-only optional QR setup utility under `setup/telegram` uses your own Telegram API application credentials and authenticates a device locally. Session strings grant account access; never disclose them or upload them to GitHub. Disable clipboard history and clear the clipboard after transferring a session into secret storage.

## Validation and limitations

The original deployment passed owner/authentication checks and live Telegram tests for read, search, sending, replying, forwarding, editing, pins and deletion on two own accounts. Reactions and new group operations have not passed a full live test. Media transfer is metadata-only. MediaWiki authenticated writes were blocked by the upstream service from the original cloud IP. Do not circumvent platform restrictions.

The sanitized snapshot has not undergone a clean deployment test or independent security audit. It excludes the original deployment's identifiers, credentials, sessions, historical commits, runtime state and third-party binaries. Confirmation tokens enforce a one-time application step; they are not independent proof of human consent. Treat remote content as untrusted data.

[Portfolio case study](../../cases/mcp-hub.md). No new license grant is implied by this source publication.
