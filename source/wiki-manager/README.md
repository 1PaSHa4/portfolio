# Wiki Manager

A Python MCP adapter for Russian and Komi Wikipedia. This is the local prototype described in the [project case study](../../cases/wiki-manager.md).

## Tools

| Tool | Purpose |
| --- | --- |
| `wiki_info` | Read site information |
| `wiki_search` | Find articles |
| `wiki_read` | Retrieve wikitext and revision metadata |
| `wiki_auth_check` | Check authentication, rights and blocks |
| `wiki_diff` | Prepare a single revision-bound edit for review |
| `wiki_edit` | Apply an approved, single-use draft |

## Running the local prototype

The snapshot requires Python and a compatible MCP Python SDK exposing `mcp.server.mcpserver.MCPServer`. The original dependency version was not captured; a clean-install compatibility test is pending. Run `python wiki_server.py` from a local MCP client using stdio. Public read tools need no Wikipedia credentials.

For authenticated operations, configure `WIKI_USERNAME` and `WIKI_PASSWORD` with your own MediaWiki bot credentials in the process environment. Never commit credentials. Review each proposed diff before approving the edit. Respect local wiki rules, account rights and blocks.

The included Windows launcher is an optional historical deployment example: it expects files in `C:\wiki-manager`, uses Windows DPAPI for locally stored credentials and requires a separately obtained compatible tunnel client. Its executable and third-party distribution files are intentionally not included. Running the local stdio server does not require the tunnel.

## Status

Public reads were verified on Komi Wikipedia in the original environment. A complete authenticated-write test and a clean dependency installation are not claimed for this public snapshot. The source is shared for inspection; no new license grant is implied by this publication.
