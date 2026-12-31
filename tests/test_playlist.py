from app.playlist import PairingControl, Playlist

def test_playlist_queue_crud_and_persistence(tmp_path):
    path = tmp_path / "playlist.json"
    queue = Playlist(str(path))
    first = queue.add("https://example.test/a.mp3", "A")
    second = queue.add("https://example.test/b.mp3", "B")
    assert queue.next().id == second.id
    assert queue.move(second.id, 0)
    assert queue.remove(first.id)
    loaded = Playlist(str(path))
    assert [row["title"] for row in loaded.snapshot()["items"]] == ["B"]
    loaded.clear()
    assert loaded.snapshot()["items"] == []

def test_pairing_requires_valid_code_and_issues_bearer_token():
    queue = Playlist()
    control = PairingControl(queue, lambda action, payload: {"action": action})
    assert control.pair("wrong") is None
    token = control.pair(control.pairing_code)
    assert token and control.authorized(token)
    control.revoke_all()
    assert not control.authorized(token)
