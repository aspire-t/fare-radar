import pytest

from fare_radar.config import Blogger
from fare_radar.models import Note
from fare_radar.source import LoginExpiredError, McpNoteSource


def test_list_notes_maps_user_profile_response():
    class FakeCaller:
        def call(self, name, arguments):
            assert name == "user_profile"
            assert arguments == {"user_id": "4304988717", "xsec_token": "tok"}
            return {"notes": [{"note_id": "n1", "display_title": "标题一", "xsec_token": "t1"}]}

    src = McpNoteSource(FakeCaller())
    notes = src.list_notes(Blogger("XIAOYANYA115", "4304988717", "博主A", "tok"))
    assert notes == [Note("n1", "4304988717", "标题一", "t1")]


def test_raises_login_expired_error():
    class FakeCaller:
        def call(self, name, arguments):
            raise RuntimeError("not logged in")

    with pytest.raises(LoginExpiredError):
        McpNoteSource(FakeCaller()).list_notes(Blogger("XIAOYANYA115", "4304988717", "博主A", "tok"))


def test_refresh_token_from_search():
    class FakeCaller:
        def call(self, name, arguments):
            assert name == "search_feeds" and arguments["keyword"] == "XIAOYANYA115"
            return {"feeds": [{"xsec_token": "fresh"}]}

    assert McpNoteSource(FakeCaller()).refresh_token(
        Blogger("XIAOYANYA115", "4304988717", "博主A", "old")
    ) == "fresh"
