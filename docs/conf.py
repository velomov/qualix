"""Sphinx configuration. Build with ``make docs``; the pages are Markdown (MyST)."""

import os
import re
from pathlib import Path
from typing import Optional

from docutils import nodes
from sphinx import addnodes

DOCS = Path(__file__).resolve().parent
ROOT = DOCS.parent
SOURCE_URL = "https://github.com/velomov/qualix/blob/main/"

project = "Qualix"
# Read from the source, so that the build does not need Qualix to be installed
release = re.search(
    r'__version__ = "([^"]+)"',
    (ROOT / "qualix-core/src/qualix/version.py").read_text(encoding="utf-8"),
).group(1)
version = ".".join(release.split(".")[:2])

extensions = ["myst_parser"]
exclude_patterns = ["_build", "archive"]
myst_heading_anchors = 3
# Some JSON examples are shortened with "...", which is not valid JSON
suppress_warnings = ["misc.highlighting_failure"]

html_theme = "furo"
html_baseurl = "https://velomov.github.io/qualix/"  # canonical links
html_title = f"Qualix {release}"
html_show_copyright = False  # the copyright holders are in LICENSE

# Files outside docs/ that a page of the site includes: links to them stay in the site
INCLUDED = {
    "qualix-web/README.md": "web/index",
    "qualix-web/API.md": "web/api",
    "qualix-vscode/README.md": "vscode",
    **{
        f"qualix-plugins/qualix_{page.stem}/README.md": f"plugins/{page.stem}"
        for page in (DOCS / "plugins").glob("*.md")
        if page.stem != "index"
    },
}


def repository_path(target: str, docname: str) -> Optional[str]:
    """Path from the repository root of a link target, or None if it is not a file outside docs/."""
    # MyST gives an absolute path (without .md) for a missing document, else the link as written
    base = (DOCS / docname).parent
    for candidate in (target, f"{target}.md"):
        path = Path(os.path.normpath(base / candidate))
        if path.exists() and ROOT in path.parents and DOCS not in (path, *path.parents):
            return path.relative_to(ROOT).as_posix()
    return None


def resolve_repository_links(app, doctree):
    """Make links to repository files work in the site: to their page, else to GitHub.

    The sources keep ordinary relative links, which also work on GitHub and in editors.
    """
    docname = app.env.docname
    for node in list(doctree.findall(addnodes.pending_xref)) + list(
        doctree.findall(addnodes.download_reference)
    ):
        if node.get("reftype") != "myst":
            continue
        path = repository_path(node["reftarget"], docname)
        if path is None:
            continue
        if path in INCLUDED:
            link = addnodes.pending_xref(
                refdomain="doc",
                reftype="myst",
                refdoc=docname,
                reftarget=INCLUDED[path],
                reftargetid=node.get("reftargetid"),
                refexplicit=True,
            )
        else:
            anchor = f"#{node['reftargetid']}" if node.get("reftargetid") else ""
            link = nodes.reference(refuri=SOURCE_URL + path + anchor, internal=False)
        link += node.children
        node.replace_self(link)


def setup(app):
    # Before Sphinx collects the files to copy as downloads (priority 500)
    app.connect("doctree-read", resolve_repository_links, priority=100)
    return {"parallel_read_safe": True, "parallel_write_safe": True}
