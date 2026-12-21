"""Integration-only browser compatibility wrapper for legacy standalone relative URLs.

The original module UIs were written for server roots. The unified server hosts
them at /modules/Mxx/. Rewriting only root-absolute calls in the HTML response
preserves their standalone sources and isolated launchers.
"""
from __future__ import annotations

import re

def scoped_html(html: str, module: str) -> str:
    if module in ("M01", "M02", "M03", "M04"):
        return html.replace('fetch("/calculate"', f'fetch("/modules/{module}/calculate"')
    if module == "M05":
        return (html.replace("fetch('/snapshot?", f"fetch('/modules/{module}/snapshot?")
                .replace("fetch('/context')", f"fetch('/modules/{module}/context')"))
    if module in ("M06", "M07"):
        # Existing journal/analytics pages call req("/api/...") exclusively.
        # Rebase only those route strings; leave all other content untouched.
        return re.sub(r'(?P<quote>[\x22\x27])/api/', lambda m: m.group("quote") + f"/modules/{module}/api/", html)
    raise ValueError("unknown module")
