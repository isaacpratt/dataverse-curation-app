"""Dataverse client package - the Native/Search API client.

Public surface: the names below are what the app and its tests import.
Everything else lives in a focused submodule and is imported from there:

- ``curation.client.constants`` - retry/backoff pools, stream chunk, state tokens
- ``curation.client.errors``    - DownloadCancelled, GuestbookRequired
- ``curation.client.http``      - redirect-safe GET, retry policy, error messages
- ``curation.client.parsers``   - pure payload parsers/normalizers (no network)
- ``curation.client.caches``    - identity/labels/metadatablock caches (memory + disk)
- ``curation.client.client``    - DataverseClient: session, retries, downloads, guestbook
"""

from curation.client.access import size_unavailable
from curation.client.caches import (
    get_cached_allowed_labels,
    get_cached_inventory,
    get_cached_metadata_fields,
    invalidate_inventory_cache,
    note_inventory_version,
    read_allowed_labels_cache,
    read_metadata_fields_cache,
    set_cached_allowed_labels,
    set_cached_inventory,
    set_cached_metadata_fields,
    write_allowed_labels_cache,
    write_metadata_fields_cache,
)
from curation.client.client import DataverseClient
from curation.client.constants import STATE_IN_REVIEW
from curation.client.errors import DownloadCancelled, GuestbookRequired
from curation.client.parsers import (
    extract_file_restrictions,
    extract_title,
    is_draft_dataset,
    locks_indicate_review,
    normalize_files,
    note_review_submission,
    parse_allowed_labels,
    parse_curation_states_csv,
    parse_curation_status,
    parse_dataset_versions,
    parse_metadatablock_display_names,
    parse_metadatablock_fields,
    parse_metadatablock_names,
    parse_timestamps,
    parse_version_compare,
    search_item_state,
    top_level_collection,
)
from curation.client.refusals import (
    Refusal,
    classify_refusal,
    expected_api_reason,
    probe_skip_reason,
    refusal_action,
    refusal_code,
    version_probe_order,
)

__all__ = [
    "STATE_IN_REVIEW",
    "DataverseClient",
    "DownloadCancelled",
    "GuestbookRequired",
    "Refusal",
    "classify_refusal",
    "expected_api_reason",
    "extract_file_restrictions",
    "extract_title",
    "get_cached_allowed_labels",
    "get_cached_inventory",
    "get_cached_metadata_fields",
    "invalidate_inventory_cache",
    "is_draft_dataset",
    "locks_indicate_review",
    "normalize_files",
    "note_inventory_version",
    "note_review_submission",
    "parse_allowed_labels",
    "parse_curation_states_csv",
    "parse_curation_status",
    "parse_dataset_versions",
    "parse_metadatablock_display_names",
    "parse_metadatablock_fields",
    "parse_metadatablock_names",
    "parse_timestamps",
    "parse_version_compare",
    "probe_skip_reason",
    "read_allowed_labels_cache",
    "read_metadata_fields_cache",
    "refusal_action",
    "refusal_code",
    "search_item_state",
    "set_cached_allowed_labels",
    "set_cached_inventory",
    "set_cached_metadata_fields",
    "size_unavailable",
    "top_level_collection",
    "version_probe_order",
    "write_allowed_labels_cache",
    "write_metadata_fields_cache",
]
