"""Run with: python3 -m unittest test_youtube_live  (stdlib only, no network)."""

import io
import json
import unittest
import urllib.error
from unittest import mock

import youtube_live
from youtube_live import YouTubeLive


def fake_urlopen(routes):
    def opener(req, timeout=None):
        url = req.full_url if hasattr(req, "full_url") else req
        for prefix, result in routes.items():
            if url.startswith(prefix):
                if isinstance(result, Exception):
                    raise result
                return io.BytesIO(json.dumps(result).encode())
        raise AssertionError(f"unexpected request: {url}")

    return opener


TOKEN = {"access_token": "tok", "expires_in": 3600}


class ActiveVideoId(unittest.TestCase):
    def setUp(self):
        self.yt = YouTubeLive("id", "secret", "refresh")

    def lookup(self, broadcasts):
        routes = {youtube_live.TOKEN_URL: TOKEN, youtube_live.API_BASE: broadcasts}
        with mock.patch("urllib.request.urlopen", fake_urlopen(routes)):
            return self.yt.active_video_id()

    def test_returns_live_broadcast(self):
        self.assertEqual(
            self.lookup(
                {"items": [{"id": "abc", "status": {"lifeCycleStatus": "live"}}]}
            ),
            (True, "abc"),
        )

    def test_nothing_live_is_ok_but_empty(self):
        self.assertEqual(self.lookup({"items": []}), (True, None))

    def test_ignores_ended_broadcasts(self):
        self.assertEqual(
            self.lookup(
                {"items": [{"id": "old", "status": {"lifeCycleStatus": "complete"}}]}
            ),
            (True, None),
        )

    def test_picks_the_live_one_among_several(self):
        items = [
            {"id": "x", "status": {"lifeCycleStatus": "ready"}},
            {"id": "y", "status": {"lifeCycleStatus": "live"}},
        ]
        self.assertEqual(self.lookup({"items": items}), (True, "y"))

    def test_http_error_reports_failure_not_empty(self):
        err = urllib.error.HTTPError(
            "u", 403, "quota", {}, io.BytesIO(b'{"error":{"message":"quotaExceeded"}}')
        )
        routes = {youtube_live.TOKEN_URL: TOKEN, youtube_live.API_BASE: err}
        with mock.patch("urllib.request.urlopen", fake_urlopen(routes)):
            self.assertEqual(self.yt.active_video_id(), (False, None))

    def test_token_failure_reports_failure(self):
        err = urllib.error.HTTPError(
            "u", 400, "bad", {}, io.BytesIO(b'{"error":"invalid_grant"}')
        )
        with mock.patch(
            "urllib.request.urlopen", fake_urlopen({youtube_live.TOKEN_URL: err})
        ):
            self.assertEqual(self.yt.active_video_id(), (False, None))

    def test_asks_for_all_broadcast_types_with_a_single_filter(self):
        urls = []

        def opener(req, timeout=None):
            urls.append(req.full_url)
            return io.BytesIO(
                json.dumps(
                    TOKEN
                    if req.full_url.startswith(youtube_live.TOKEN_URL)
                    else {"items": []}
                ).encode()
            )

        with mock.patch("urllib.request.urlopen", opener):
            self.yt.active_video_id()
        q = urls[-1]
        self.assertIn("broadcastType=all", q)
        self.assertIn("broadcastStatus=active", q)
        self.assertNotIn("mine=", q)

    def test_falls_back_to_mine_when_status_filter_is_rejected(self):
        urls = []

        def opener(req, timeout=None):
            urls.append(req.full_url)
            if req.full_url.startswith(youtube_live.TOKEN_URL):
                return io.BytesIO(json.dumps(TOKEN).encode())
            if "broadcastStatus=" in req.full_url:
                raise urllib.error.HTTPError(
                    req.full_url, 400, "bad", {}, io.BytesIO(b"{}")
                )
            return io.BytesIO(
                json.dumps(
                    {
                        "items": [
                            {"id": "old", "status": {"lifeCycleStatus": "complete"}},
                            {"id": "now", "status": {"lifeCycleStatus": "live"}},
                        ]
                    }
                ).encode()
            )

        with mock.patch("urllib.request.urlopen", opener):
            self.assertEqual(self.yt.active_video_id(), (True, "now"))
        self.assertIn("mine=true", urls[-1])

    def test_access_token_is_cached(self):
        calls = []

        def opener(req, timeout=None):
            calls.append(req.full_url)
            return io.BytesIO(
                json.dumps(
                    TOKEN
                    if req.full_url.startswith(youtube_live.TOKEN_URL)
                    else {"items": []}
                ).encode()
            )

        with mock.patch("urllib.request.urlopen", opener):
            self.yt.active_video_id()
            self.yt.active_video_id()
        self.assertEqual(sum(c.startswith(youtube_live.TOKEN_URL) for c in calls), 1)


class FakeApi:
    """Stands in for YouTubeLive._api: records calls, answers from a script."""

    def __init__(self, streams, broadcasts=None, errors=None):
        self.streams = streams
        self.broadcasts = broadcasts or {}
        self.errors = errors or {}
        self.calls = []
        self._access_token = "tok"
        self.already_live = None
        self.listed = []  # what a "mine" broadcast listing returns

    def active_video_id(self):
        return True, self.already_live

    def _api(self, path, params, json_body=None, method=None):
        self.calls.append((method or "GET", path, params, json_body))
        if path in self.errors:
            raise self.errors[path]
        if path == "liveStreams":
            return {"items": self.streams}
        if path == "liveBroadcasts" and method == "DELETE":
            self.broadcasts.pop(params["id"], None)
            return {}
        if path == "liveBroadcasts" and "mine" in params:
            return {"items": self.listed}
        if path == "liveBroadcasts" and method == "POST":
            self.broadcasts["new1"] = "created"
            return {"id": "new1"}
        if path == "liveBroadcasts":
            st = self.broadcasts.get(params["id"])
            return (
                {"items": [{"id": params["id"], "status": {"lifeCycleStatus": st}}]}
                if st
                else {"items": []}
            )
        return {}

    def writes(self):
        return [c[1] for c in self.calls if c[0] == "POST"]

    def deleted(self):
        return [c[2]["id"] for c in self.calls if c[0] == "DELETE"]


def stream(key="k", active=True):
    return {
        "id": "s1",
        "cdn": {"ingestionInfo": {"streamName": key}},
        "status": {"streamStatus": "active" if active else "inactive"},
    }


class EnsureLive(unittest.TestCase):
    def test_uses_a_broadcast_that_is_already_live_and_creates_nothing(self):
        api = FakeApi([stream()])
        api.already_live = "studio1"
        m = youtube_live.BroadcastManager(api, "k")
        self.assertEqual(m.ensure_live(), (True, "studio1"))
        self.assertEqual(api.writes(), [])

    def test_first_check_creates_and_binds_a_fresh_broadcast(self):
        api = FakeApi([stream()])
        m = youtube_live.BroadcastManager(api, "k")
        self.assertEqual(m.ensure_live(), (True, None))
        self.assertEqual(api.writes(), ["liveBroadcasts", "liveBroadcasts/bind"])
        posts = [c for c in api.calls if c[0] == "POST"]
        body = posts[0][3]
        self.assertTrue(body["contentDetails"]["enableAutoStart"])
        self.assertTrue(body["contentDetails"]["enableAutoStop"])
        self.assertEqual(body["status"]["privacyStatus"], "unlisted")
        self.assertEqual(
            posts[1][2], {"id": "new1", "streamId": "s1", "part": "id,contentDetails"}
        )

    def test_returns_video_id_once_live(self):
        api = FakeApi([stream()])
        m = youtube_live.BroadcastManager(api, "k")
        m.ensure_live()
        api.broadcasts["new1"] = "live"
        self.assertEqual(m.ensure_live(), (True, "new1"))
        self.assertEqual(len(api.writes()), 2)  # no extra writes

    def test_nudges_live_when_data_arrives_but_it_never_starts(self):
        api = FakeApi([stream(active=True)])
        m = youtube_live.BroadcastManager(api, "k")
        m.ensure_live()
        api.broadcasts["new1"] = "ready"
        m.bound_at -= youtube_live.START_NUDGE_SEC + 1
        self.assertEqual(m.ensure_live(), (True, None))
        self.assertEqual(api.writes()[-1], "liveBroadcasts/transition")
        self.assertEqual(api.calls[-1][2]["broadcastStatus"], "live")
        m.ensure_live()  # within the nudge interval: no second transition
        self.assertEqual(api.writes().count("liveBroadcasts/transition"), 1)

    def test_no_nudge_without_data(self):
        api = FakeApi([stream(active=False)])
        m = youtube_live.BroadcastManager(api, "k")
        m.ensure_live()
        api.broadcasts["new1"] = "ready"
        m.bound_at -= 1000
        m.ensure_live()
        self.assertNotIn("liveBroadcasts/transition", api.writes())

    def test_recreates_after_broadcast_completes(self):
        api = FakeApi([stream()])
        m = youtube_live.BroadcastManager(api, "k")
        m.ensure_live()
        api.broadcasts["new1"] = "complete"
        m.ensure_live()
        self.assertEqual(api.writes().count("liveBroadcasts"), 2)

    def test_reset_starts_over_for_the_next_print(self):
        api = FakeApi([stream()])
        m = youtube_live.BroadcastManager(api, "k")
        m.ensure_live()
        m.reset()
        self.assertIsNone(m.broadcast_id)
        m.ensure_live()
        self.assertEqual(api.writes().count("liveBroadcasts"), 2)

    def test_unknown_stream_key_reports_failure_and_writes_nothing(self):
        api = FakeApi([stream(key="other")])
        m = youtube_live.BroadcastManager(api, "k")
        self.assertEqual(m.ensure_live(), (False, None))
        self.assertEqual(api.writes(), [])

    def test_read_only_token_disables_management(self):
        body = json.dumps(
            {
                "error": {
                    "message": "Request had insufficient authentication scopes.",
                    "errors": [{"reason": "insufficientPermissions"}],
                }
            }
        ).encode()
        err = urllib.error.HTTPError("u", 403, "forbidden", {}, io.BytesIO(body))
        api = FakeApi([stream()])
        api.errors["liveBroadcasts"] = err
        m = youtube_live.BroadcastManager(api, "k")
        self.assertEqual(m.ensure_live(), (False, None))
        self.assertTrue(m.disabled)
        self.assertEqual(m.ensure_live(), (False, None))

    def test_deletes_leftover_unstarted_broadcasts_bound_to_the_stream(self):
        # Yesterday's broadcast left in "ready" made YouTube auto-start it instead of today's.
        api = FakeApi([stream()])
        api.listed = [
            {
                "id": "old_ready",
                "status": {"lifeCycleStatus": "ready"},
                "contentDetails": {"boundStreamId": "s1"},
            },
            {
                "id": "old_created",
                "status": {"lifeCycleStatus": "created"},
                "contentDetails": {"boundStreamId": "s1"},
            },
            {
                "id": "done",
                "status": {"lifeCycleStatus": "complete"},
                "contentDetails": {"boundStreamId": "s1"},
            },
            {
                "id": "live_other",
                "status": {"lifeCycleStatus": "live"},
                "contentDetails": {"boundStreamId": "s1"},
            },
            {
                "id": "other_key",
                "status": {"lifeCycleStatus": "ready"},
                "contentDetails": {"boundStreamId": "s2"},
            },
        ]
        m = youtube_live.BroadcastManager(api, "k")
        m.ensure_live()
        self.assertEqual(sorted(api.deleted()), ["old_created", "old_ready"])
        self.assertEqual(api.writes(), ["liveBroadcasts", "liveBroadcasts/bind"])

    def test_reset_deletes_a_broadcast_that_never_went_live(self):
        api = FakeApi([stream()])
        m = youtube_live.BroadcastManager(api, "k")
        m.ensure_live()
        api.broadcasts["new1"] = "ready"
        m.reset()
        self.assertEqual(api.deleted(), ["new1"])

    def test_reset_keeps_a_broadcast_that_went_live(self):
        api = FakeApi([stream()])
        m = youtube_live.BroadcastManager(api, "k")
        m.ensure_live()
        api.broadcasts["new1"] = "live"
        m.reset()
        self.assertEqual(api.deleted(), [])

    def test_stops_nudging_after_invalid_transition(self):
        body = json.dumps(
            {
                "error": {
                    "message": "Invalid transition",
                    "errors": [{"reason": "invalidTransition"}],
                }
            }
        ).encode()
        api = FakeApi([stream(active=True)])
        m = youtube_live.BroadcastManager(api, "k")
        m.ensure_live()
        api.broadcasts["new1"] = "ready"
        api.errors["liveBroadcasts/transition"] = urllib.error.HTTPError(
            "u", 403, "forbidden", {}, io.BytesIO(body)
        )
        m.bound_at -= 1000
        m.ensure_live()
        self.assertFalse(m.nudge_works)
        m.last_nudge -= 1000
        m.ensure_live()
        self.assertEqual(api.writes().count("liveBroadcasts/transition"), 1)

    def test_write_budget_caps_quota_use(self):
        api = FakeApi([stream()])
        m = youtube_live.BroadcastManager(api, "k")
        for _ in range(50):
            api.broadcasts.pop("new1", None)  # broadcast keeps vanishing
            m.broadcast_id = None
            m.ensure_live()
        self.assertLessEqual(len(api.writes()), youtube_live.MAX_WRITES_PER_PRINT)


if __name__ == "__main__":
    unittest.main()
