"""Shared retry/streaming constants for the Dataverse client.

State token for the review lock and the retry/backoff pools; no
behaviour of its own.
"""

import requests

_STREAM_CHUNK = 1 << 20

# Canonical state token for "locked for review". This is a *data* contract
# shared by the client, the engine and the dashboard cache — not interface
# copy, so it is deliberately not translated. The GUI renders it through its
# own display-state mapping (``dashboard.display_state.review``).
STATE_IN_REVIEW = "In Review"

# Network failures worth one retry cycle (timeouts included: a stalled
# bundle stream otherwise restarts from zero with no second chance).
_RETRYABLE_NETWORK = (
    requests.exceptions.ConnectionError,
    requests.exceptions.ChunkedEncodingError,
    requests.exceptions.Timeout,
    ConnectionResetError,
)

# HTTP statuses worth retrying (throttle / transient overload / gateway).
_RETRYABLE_STATUS = (429, 500, 502, 503, 504)

# One GET/stream gets this many attempts (the first try plus two retries).
_RETRY_ATTEMPTS = 3

# Exponential backoff between transport retries: nominally 3s before the
# second attempt and 6s before the third (±20% jitter, capped). The worst
# added delay is ~11s, so a genuinely down instance still fails promptly.
_RETRY_BACKOFF_BASE_SECONDS = 3.0
_RETRY_BACKOFF_CAP_SECONDS = 12.0

# A server-sent Retry-After longer than this is clamped: a curator should
# not watch a frozen request for minutes because a proxy sent a bad value.
_MAX_RETRY_AFTER = 30.0

# Refusal classification substrings (used by the classifier).
_REFUSAL_VERSIONS = "/versions/"
_REFUSAL_COMPARE = "/compare/"

# Version specifiers probed for one dataset, in the order the app asks.
_VERSION_DRAFT = ":draft"
_VERSION_PUBLISHED = ":latest-published"
