"""Public links the app opens in the system browser.

One place for the published documentation and release pages: the Help
pane and the About changelog both link out, and a docs move must not
leave a stale URL in a view.
"""

from engine.feed import REPO_URL

DOCS_URL = "https://isaacpratt.github.io/dataverse-curation-app/"
RELEASES_URL = f"{REPO_URL}/releases"
SOURCE_URL = REPO_URL
ISSUES_URL = f"{REPO_URL}/issues/new"
