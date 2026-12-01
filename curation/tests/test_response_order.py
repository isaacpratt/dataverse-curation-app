"""Storage round-trip for the composer's per-dataset section order."""

from curation.storage import AppState


def test_response_order_round_trip_and_reopen(tmp_path) -> None:
    st = AppState(tmp_path / "state.db")
    assert st.get_response_order("pid") == []
    st.set_response_order("pid", ["c", "a", "b"])
    assert st.get_response_order("pid") == ["c", "a", "b"]
    st.close()

    st2 = AppState(tmp_path / "state.db")
    assert st2.get_response_order("pid") == ["c", "a", "b"]
    st2.close()


def test_response_order_upsert_replaces(tmp_path) -> None:
    st = AppState(tmp_path / "state.db")
    st.set_response_order("pid", ["a", "b"])
    st.set_response_order("pid", ["b", "a"])
    assert st.get_response_order("pid") == ["b", "a"]
    st.close()


def test_response_order_corrupt_payload_falls_back(tmp_path) -> None:
    st = AppState(tmp_path / "state.db")
    st.set_response_order("pid", ["a"])
    with st._lock:
        st._conn.execute(
            "UPDATE response_order SET order_json = ? WHERE dataset_id = ?",
            ("not json", "pid"),
        )
        st._conn.commit()
    assert st.get_response_order("pid") == []
    st.close()
