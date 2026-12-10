"""Error-copy mapping: a guestbook refusal must not blame the Base URL."""

from ui.dialogs import describe_error


def test_guestbook_error_gets_guestbook_headline():
    headline, details = describe_error(
        "You may not download this file without the required Guestbook "
        "response for guestbookID 24. Reload the dataset metadata so the "
        "download window can show the guestbook fields, then try again."
    )
    assert "Guestbook" in headline
    assert "URL or collection" not in headline
    assert "guestbookID 24" in details


def test_rejected_guestbook_answers_get_a_correction_headline():
    headline, _ = describe_error(
        "Dataverse rejected the guestbook response: Guestbook Response entry "
        "is required but not present (Position)."
    )
    assert "guestbook answers" in headline.lower()


def test_terms_refusal_shows_the_shared_action():
    headline, details = describe_error(
        "400 Client Error\nThe dataset's terms must be accepted before this download. "
        "Open the dataset in Dataverse, review and accept its terms, then try again. "
        "[refusal: terms_required]"
    )
    assert "Accept the dataset's terms" in headline
    assert "review and accept its terms" in details


def test_restricted_file_refusal_does_not_blame_the_token():
    headline, details = describe_error(
        "403 Client Error\nThis account may not download the restricted file. "
        "Request file access on the dataset's Dataverse page, or ask a curator "
        "to grant access. [refusal: restricted_file]"
    )
    assert "restricted" in headline.lower()
    assert "Request file access" in details
    assert "API token" not in headline
