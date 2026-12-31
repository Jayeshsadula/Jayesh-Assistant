"""
Regression test for a real bug: every new sign-in was refused for a few seconds with
"Token used too early", because the computer's clock was behind Google's.
"""

import pytest

from app.authentication import firebase
from app.utils.exceptions import UnauthorizedError


@pytest.fixture
def token_from_the_future(monkeypatch):
    """Stand in for Firebase, which refuses a token stamped further ahead than it is told to allow."""
    monkeypatch.setattr(firebase, "_init_firebase_app", lambda: None)

    def _set(seconds):
        def verify(id_token, check_revoked=False, clock_skew_seconds=0):
            if seconds > clock_skew_seconds:
                raise firebase.firebase_auth.InvalidIdTokenError("Token used too early")
            return {"uid": "user-1"}

        monkeypatch.setattr(firebase.firebase_auth, "verify_id_token", verify)

    return _set


def test_accepts_a_new_sign_in_when_the_clock_is_a_little_slow(token_from_the_future):
    token_from_the_future(seconds=4)
    assert firebase.verify_id_token("token").uid == "user-1"


def test_still_refuses_a_token_from_far_in_the_future(token_from_the_future):
    token_from_the_future(seconds=3600)
    with pytest.raises(UnauthorizedError):
        firebase.verify_id_token("token")
