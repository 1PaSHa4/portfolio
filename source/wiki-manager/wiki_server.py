
import json
import urllib.request
import urllib.parse
from typing import Literal
from mcp.server.mcpserver import MCPServer

mcp = MCPServer("Wiki Manager")
Language = Literal["ru", "kv"]

def api(lang, **params):
    params.update(format="json", formatversion=2)
    url = (
        f"https://{lang}.wikipedia.org/w/api.php?"
        + urllib.parse.urlencode(params)
    )
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "PersonalWikiManager/0.1 (MCP research client)"
        }
    )
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.load(response)

@mcp.tool()
def wiki_info(lang: Language = "ru") -> dict:
    """Get public Wikipedia site information."""
    return api(lang, action="query", meta="siteinfo",
               siprop="general|statistics")

@mcp.tool()
def wiki_search(query: str, lang: Language = "ru") -> dict:
    """Search Wikipedia articles by text."""
    return api(lang, action="query", list="search",
               srsearch=query, srlimit=10)

@mcp.tool()
def wiki_read(title: str, lang: Language = "ru") -> dict:
    """Read article wikitext and revision metadata."""
    return api(lang, action="query", prop="revisions",
               titles=title, redirects=1,
               rvprop="ids|timestamp|content",
               rvslots="main")

import os
import http.cookiejar

def authenticated_api(lang):
    if lang not in ("ru", "kv"):
        raise ValueError("Unsupported language")

    username = os.environ.get("WIKI_USERNAME")
    password = os.environ.get("WIKI_PASSWORD")

    if not username or not password:
        raise RuntimeError("Credentials not configured")

    endpoint = f"https://{lang}.wikipedia.org/w/api.php"

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    session = urllib.request.build_opener(
        NoRedirect(),
        urllib.request.HTTPCookieProcessor(
            http.cookiejar.CookieJar()
        )
    )

    def request(post=False, **params):
        params.update(format="json", formatversion=2)
        data = urllib.parse.urlencode(params).encode()

        req = urllib.request.Request(
            endpoint if post else endpoint + "?" + data.decode(),
            data=data if post else None,
            headers={
                "User-Agent": "PersonalWikiManager/0.2 (MCP client)"
            }
        )

        with session.open(req, timeout=30) as response:
            result = json.load(response)

        if "error" in result:
            raise RuntimeError(result["error"]["code"])

        return result

    token = request(
        action="query",
        meta="tokens",
        type="login"
    )["query"]["tokens"]["logintoken"]

    login = request(
        post=True,
        action="login",
        lgname=username,
        lgpassword=password,
        lgtoken=token
    )

    if login["login"]["result"] != "Success":
        raise RuntimeError("Login failed: " + login["login"].get("reason", "Unknown reason"))

    return request


@mcp.tool()
def wiki_auth_check(lang: Language = "ru") -> dict:
    """Check authentication, permissions and blocks without editing."""
    try:
        request = authenticated_api(lang)

        user = request(
            action="query",
            meta="userinfo",
            uiprop="rights|groups|blockinfo|editcount",
            **{"assert": "user"}
        )["query"]["userinfo"]

        rights = user.get("rights", [])

        return {
            "language": lang,
            "authenticated": bool(user.get("id")) and not user.get("anon"),
            "username": user.get("name"),
            "editcount": user.get("editcount"),
            "can_edit": "edit" in rights,
            "can_create": "createpage" in rights,
            "autoconfirmed": "autoconfirmed" in rights,
            "blocked": any(k in user for k in (
                "blockid", "blockedby", "blockreason"
            )),
            "block_reason": user.get("blockreason"),
            "block_expiry": user.get("blockexpiry")
        }

    except Exception as exc:
        return {
            "authenticated": False,
            "error": str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__,
"username_configured": bool(os.environ.get("WIKI_USERNAME")),
"password_configured": bool(os.environ.get("WIKI_PASSWORD"))
        }

import difflib
import secrets
import time
import threading
from mcp.types import ToolAnnotations

pending_edits = {}
edit_lock = threading.Lock()


@mcp.tool(annotations=ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=False,
    openWorldHint=True
))
def wiki_diff(
    title: str,
    base_revision: int,
    new_text: str,
    summary: str,
    lang: Language = "ru"
) -> dict:
    """Prepare a single edit and return its diff for human review.
    Does not publish anything to Wikipedia."""

    data = api(
        lang,
        action="query",
        prop="revisions",
        titles=title,
        rvprop="ids|timestamp|content",
        rvslots="main"
    )

    page = data["query"]["pages"][0]

    if "missing" in page:
        raise ValueError("Page does not exist")

    if page["ns"] != 0 and not (
        lang == "ru" and page["title"] == "Википедия:Песочница"
    ):
        raise ValueError("Unsupported namespace")

    revision = page["revisions"][0]

    if revision["revid"] != base_revision:
        raise ValueError("Revision changed. Read the page again.")

    old_text = revision["slots"]["main"]["content"]

    if old_text == new_text:
        raise ValueError("No changes")

    if not new_text.strip() or len(new_text.encode("utf-8")) > 2097152:
        raise ValueError("Invalid article text")

    if not summary.strip() or len(summary.encode("utf-8")) > 500:
        raise ValueError("Invalid edit summary")

    diff = "\n".join(difflib.unified_diff(
        old_text.splitlines(),
        new_text.splitlines(),
        fromfile="Current revision",
        tofile="Proposed revision",
        lineterm=""
    ))

    if len(diff) > 40000:
        raise ValueError("Diff too large for individual review")

    edit_id = secrets.token_hex(16)

    with edit_lock:
        pending_edits.clear()
        pending_edits[edit_id] = {
            "lang": lang,
            "title": page["title"],
            "pageid": page["pageid"],
            "revision": base_revision,
            "text": new_text,
            "summary": summary,
            "expires": time.monotonic() + 1800
        }

    return {
        "edit_id": edit_id,
        "title": page["title"],
        "language": lang,
        "base_revision": base_revision,
        "summary": summary,
        "diff": diff,
        "expires_in_minutes": 30,
        "published": False
    }


@mcp.tool(annotations=ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=True,
    idempotentHint=False,
    openWorldHint=True
))
def wiki_edit(edit_id: str) -> dict:
    """Publish one previously reviewed edit only after
    explicit user approval. Never retry a rejected edit automatically."""

    with edit_lock:
        draft = pending_edits.pop(edit_id, None)

    if not draft:
        raise ValueError("Unknown or already used edit ID")

    if time.monotonic() > draft["expires"]:
        raise ValueError("Edit approval expired")

    request = authenticated_api(draft["lang"])

    user = request(
        action="query",
        meta="userinfo",
        uiprop="rights|blockinfo",
        **{"assert": "user"}
    )["query"]["userinfo"]

    if any(k in user for k in (
        "blockid", "blockedby", "blockreason"
    )):
        raise RuntimeError("Editing blocked by Wikipedia")

    if "edit" not in user.get("rights", []):
        raise RuntimeError("No edit permission")

    current = request(
        action="query",
        pageids=draft["pageid"],
        prop="revisions",
        rvprop="ids",
        **{"assert": "user"}
    )["query"]["pages"][0]

    if current["revisions"][0]["revid"] != draft["revision"]:
        raise RuntimeError("Edit conflict. Prepare a new diff.")

    token = request(
        action="query",
        meta="tokens",
        **{"assert": "user"}
    )["query"]["tokens"]["csrftoken"]

    result = request(
        post=True,
        action="edit",
        pageid=draft["pageid"],
        text=draft["text"],
        summary=draft["summary"],
        baserevid=draft["revision"],
        token=token,
        nocreate=1,
        notminor=1,
        watchlist="nochange",
        **{"assert": "user"}
    )["edit"]

    if result.get("result") != "Success" or not result.get("newrevid"):
        return {
            "published": False,
            "result": result.get("result"),
            "captcha_required": "captcha" in result
        }

    rev = result["newrevid"]
    host = f"https://{draft['lang']}.wikipedia.org"

    return {
        "published": True,
        "title": draft["title"],
        "old_revision": draft["revision"],
        "new_revision": rev,
        "diff_url": (
            f"{host}/w/index.php?"
            f"diff={rev}&oldid={draft['revision']}"
        )
    }


if __name__ == "__main__":
    mcp.run(transport="stdio")
