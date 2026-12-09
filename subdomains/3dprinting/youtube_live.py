"""
Look up the video ID of the channel's currently live YouTube broadcast.

Why: YouTube ends a broadcast when the encoder stops (auto-stop) and may give
the next start a new video ID, so a fixed YOUTUBE_VIDEO_ID in .env goes stale.
This asks the YouTube Data API for the active broadcast instead, which keeps
the stream unlisted (no need to make it public for a channel-live embed).

Stdlib only, so both publish-to-s3.py and youtube_auth.py can import it.
Needs an OAuth refresh token with the youtube.readonly scope — see
youtube_auth.py and infra/3dprinting/SETUP.md step 8e.
"""

import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request

log = logging.getLogger("youtube_live")

TOKEN_URL = "https://oauth2.googleapis.com/token"
API_BASE = "https://www.googleapis.com/youtube/v3"
SCOPE = "https://www.googleapis.com/auth/youtube.readonly"
# Lets the printer publisher create and start its own broadcast for each print
# (BroadcastManager below). Read-only tokens still work for the lookup.
MANAGE_SCOPE = "https://www.googleapis.com/auth/youtube"

# A broadcast that has data arriving but hasn't gone live after this long gets
# an explicit "go live" call, in case auto-start didn't fire.
START_NUDGE_SEC = 60
# Each create/bind/transition call costs ~50 units of the 10,000/day quota,
# so cap how many a single print can spend.
MAX_WRITES_PER_PRINT = 12


def embed_url(video_id):
    return f"https://www.youtube-nocookie.com/embed/{video_id}?autoplay=1&mute=1"


def _http_json(url, data=None, headers=None, timeout=15, json_body=None, method=None):
    headers = dict(headers or {})
    if json_body is not None:
        body = json.dumps(json_body).encode()
        headers["Content-Type"] = "application/json"
    else:
        body = urllib.parse.urlencode(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


class YouTubeLive:
    def __init__(self, client_id, client_secret, refresh_token):
        self.client_id = client_id
        self.client_secret = client_secret
        self.refresh_token = refresh_token
        self._access_token = None
        self._expires_at = 0

    def _token(self):
        if self._access_token and time.time() < self._expires_at - 60:
            return self._access_token
        data = _http_json(
            TOKEN_URL,
            data={
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "refresh_token": self.refresh_token,
                "grant_type": "refresh_token",
            },
        )
        self._access_token = data["access_token"]
        self._expires_at = time.time() + int(data.get("expires_in", 3600))
        return self._access_token

    def _api(self, path, params, json_body=None, method=None):
        return _http_json(
            f"{API_BASE}/{path}?" + urllib.parse.urlencode(params),
            headers={"Authorization": f"Bearer {self._token()}"},
            json_body=json_body,
            method=method,
        )

    def _list_broadcasts(self, **params):
        return _http_json(
            f"{API_BASE}/liveBroadcasts?"
            + urllib.parse.urlencode({"part": "id,status", **params}),
            headers={"Authorization": f"Bearer {self._token()}"},
        )

    def active_video_id(self):
        """
        Returns (ok, video_id): ok=False means the lookup itself failed (network,
        revoked token, quota) so the caller should fall back; ok=True with
        video_id None means the API answered and nothing is live right now.
        Never raises.

        broadcastType must be "all": the default ("event") only returns scheduled
        event broadcasts and would skip persistent ones. The API doc says to give
        exactly one of broadcastStatus / id / mine, so ask for active broadcasts
        first, and if the API rejects that combination fall back to listing the
        channel's own broadcasts and filtering here.
        """
        try:
            try:
                data = self._list_broadcasts(
                    broadcastStatus="active", broadcastType="all", maxResults=5
                )
            except urllib.error.HTTPError as e:
                if e.code != 400:
                    raise
                log.info(
                    "liveBroadcasts rejected broadcastStatus=active (HTTP 400); listing own broadcasts instead"
                )
                data = self._list_broadcasts(
                    mine="true", broadcastType="all", maxResults=50
                )
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = json.loads(e.read().decode()).get("error", {})
                detail = (
                    detail.get("message") if isinstance(detail, dict) else str(detail)
                )
            except Exception:
                pass
            log.warning("YouTube lookup failed: HTTP %s %s", e.code, detail or "")
            if e.code in (400, 401):
                self._access_token = None  # force a fresh token next time
            return False, None
        except Exception as e:
            log.warning("YouTube lookup failed: %s", e)
            return False, None

        for item in data.get("items") or []:
            if (item.get("status") or {}).get("lifeCycleStatus") in (
                "live",
                "liveStarting",
                "testing",
            ):
                return True, item.get("id")
        return True, None


def _http_error_reason(e):
    """('reason', 'message') from a YouTube API HTTPError body, best effort."""
    try:
        err = json.loads(e.read().decode()).get("error", {})
        if isinstance(err, dict):
            reasons = [x.get("reason", "") for x in err.get("errors") or []]
            return (reasons[0] if reasons else ""), err.get("message", "")
        return "", str(err)
    except Exception:
        return "", ""


class BroadcastManager:
    """
    Makes sure a broadcast goes live on the printer's stream key during a print.

    Why: Studio's built-in "go live now" broadcast can get stuck on "Preparing
    stream" (data arriving, health Excellent, never live) after an overnight
    auto-stop, and only a person in Studio can unstick it. Instead, for each
    print this finds the channel's stream for YOUTUBE_STREAM_KEY, creates a
    fresh unlisted broadcast with auto-start/auto-stop, binds the stream to it,
    and, if data is arriving but it still hasn't started after a minute, tells
    YouTube to go live. Auto-stop ends it when the relay stops after the print.

    Needs a token with the full youtube scope (youtube_auth.py asks for it). With
    a read-only token the first write fails with 403; this then reports
    disabled=True and the caller falls back to YouTubeLive.active_video_id().
    """

    LIVE = ("live", "liveStarting")
    UNSTARTED = ("created", "ready")

    def __init__(self, yt, stream_key, title="3D printer live"):
        self.yt = yt
        self.stream_key = stream_key
        self.title = title
        self.disabled = False
        self.reset()

    def reset(self):
        """
        Call when a print ends, so the next print gets a fresh broadcast.

        A broadcast of ours that never went live is deleted here. Left in "ready"
        with auto-start on and bound to the printer stream, YouTube would start
        it (the oldest one) the next time data arrives, instead of the next
        print's broadcast, and that one would sit on "Preparing stream".
        """
        if getattr(self, "broadcast_id", None) and not self.disabled:
            try:
                current = self._broadcast(self.broadcast_id)
                status = ((current or {}).get("status") or {}).get("lifeCycleStatus")
                if status in self.UNSTARTED:
                    self._delete(self.broadcast_id)
                    log.info(
                        "YouTube: deleted broadcast %s, which never went live",
                        self.broadcast_id,
                    )
            except Exception as e:
                log.warning(
                    "YouTube: could not clean up broadcast %s: %s", self.broadcast_id, e
                )
        self.broadcast_id = None
        self.nudge_works = True
        self.bound_at = 0
        self.writes = 0
        self.last_nudge = 0
        self._stream_id = None

    # -- API helpers -------------------------------------------------------
    def _write(self, path, params, json_body=None):
        if self.writes >= MAX_WRITES_PER_PRINT:
            raise RuntimeError("write budget for this print used up")
        self.writes += 1
        return self.yt._api(path, params, json_body=json_body, method="POST")

    def _delete(self, broadcast_id):
        self.yt._api("liveBroadcasts", {"id": broadcast_id}, method="DELETE")

    def _delete_leftovers(self, stream_id):
        """
        Delete unstarted broadcasts still bound to the printer stream (from an
        earlier print, a crash, or a restart). YouTube auto-starts the oldest
        bound one when data arrives, so any leftover steals the stream.
        """
        data = self.yt._api(
            "liveBroadcasts",
            {
                "part": "id,status,contentDetails",
                "mine": "true",
                "broadcastType": "all",
                "maxResults": 50,
            },
        )
        for item in data.get("items") or []:
            bound = (item.get("contentDetails") or {}).get("boundStreamId")
            status = (item.get("status") or {}).get("lifeCycleStatus")
            if (
                bound == stream_id
                and status in self.UNSTARTED
                and item.get("id") != self.broadcast_id
            ):
                try:
                    self._delete(item["id"])
                    log.info(
                        "YouTube: deleted leftover broadcast %s (%s) bound to the printer stream",
                        item["id"],
                        status,
                    )
                except Exception as e:
                    log.warning(
                        "YouTube: could not delete leftover broadcast %s: %s",
                        item.get("id"),
                        e,
                    )

    def _find_stream(self):
        data = self.yt._api(
            "liveStreams", {"part": "id,cdn,status", "mine": "true", "maxResults": 50}
        )
        for item in data.get("items") or []:
            if ((item.get("cdn") or {}).get("ingestionInfo") or {}).get(
                "streamName"
            ) == self.stream_key:
                return item
        return None

    def _broadcast(self, broadcast_id):
        data = self.yt._api(
            "liveBroadcasts", {"part": "id,status,contentDetails", "id": broadcast_id}
        )
        items = data.get("items") or []
        return items[0] if items else None

    def _create_and_bind(self, stream_id):
        self._delete_leftovers(stream_id)
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        created = self._write(
            "liveBroadcasts",
            {"part": "id,snippet,status,contentDetails"},
            json_body={
                "snippet": {"title": self.title, "scheduledStartTime": now},
                "status": {
                    "privacyStatus": "unlisted",
                    "selfDeclaredMadeForKids": False,
                },
                "contentDetails": {
                    "enableAutoStart": True,
                    "enableAutoStop": True,
                    "latencyPreference": "normal",
                    "enableDvr": False,
                    "monitorStream": {"enableMonitorStream": False},
                },
            },
        )
        bid = created["id"]
        self._write(
            "liveBroadcasts/bind",
            {"id": bid, "streamId": stream_id, "part": "id,contentDetails"},
        )
        self.broadcast_id = bid
        self.bound_at = time.time()
        log.info(
            "YouTube: created broadcast %s for this print and bound the printer stream to it",
            bid,
        )

    # -- main entry --------------------------------------------------------
    def ensure_live(self):
        """
        Returns (ok, video_id) like YouTubeLive.active_video_id(): video_id is
        set once the broadcast is live (or starting). Never raises.
        """
        if self.disabled:
            return False, None
        # Something already live on the channel (e.g. Studio's own "go live now"
        # broadcast picked up the stream): embed that, don't compete with it.
        ok, live_id = self.yt.active_video_id()
        if ok and live_id:
            return True, live_id
        try:
            stream = self._find_stream()
            if not stream:
                log.warning(
                    "YouTube: no stream on this channel uses YOUTUBE_STREAM_KEY; "
                    "check the key in .env matches Studio"
                )
                return False, None
            self._stream_id = stream["id"]
            data_arriving = (stream.get("status") or {}).get("streamStatus") == "active"

            current = self._broadcast(self.broadcast_id) if self.broadcast_id else None
            status = ((current or {}).get("status") or {}).get("lifeCycleStatus")
            if status in self.LIVE:
                return True, self.broadcast_id
            if current is None or status in ("complete", "revoked"):
                self._create_and_bind(self._stream_id)
                return True, None

            # Bound and waiting. Auto-start normally takes it live once data
            # arrives; if it hasn't within a minute, ask YouTube directly.
            now = time.time()
            if (
                self.nudge_works
                and data_arriving
                and now - self.bound_at >= START_NUDGE_SEC
                and now - self.last_nudge >= START_NUDGE_SEC
            ):
                self.last_nudge = now
                try:
                    self._write(
                        "liveBroadcasts/transition",
                        {
                            "broadcastStatus": "live",
                            "id": self.broadcast_id,
                            "part": "id,status",
                        },
                    )
                    log.info(
                        "YouTube: data arriving but broadcast still %s; asked it to go live",
                        status,
                    )
                except urllib.error.HTTPError as e:
                    reason, msg = _http_error_reason(e)
                    if reason == "invalidTransition":
                        # YouTube refuses manual go-live here; only a fresh connect
                        # (auto-start) works. camera-relay/controller.sh reconnects the
                        # relay when the page has no stream, so stop spending quota.
                        self.nudge_works = False
                        log.info(
                            "YouTube: go-live refused (invalidTransition); waiting for the relay to reconnect"
                        )
                    elif reason != "redundantTransition":
                        log.warning(
                            "YouTube: go-live request failed: HTTP %s %s %s",
                            e.code,
                            reason,
                            msg,
                        )
            return True, None
        except urllib.error.HTTPError as e:
            reason, msg = _http_error_reason(e)
            scope_problem = reason in (
                "insufficientPermissions",
                "ACCESS_TOKEN_SCOPE_INSUFFICIENT",
            ) or (
                "insufficient" in (msg or "").lower() and "scope" in (msg or "").lower()
            )
            if e.code == 403 and scope_problem:
                self.disabled = True
                log.warning(
                    "YouTube: the saved token can't create broadcasts (read-only). Run "
                    "`python3 youtube_auth.py` once to allow it; until then only the lookup runs."
                )
            else:
                log.warning(
                    "YouTube: broadcast check failed: HTTP %s %s %s",
                    e.code,
                    reason,
                    msg,
                )
            if e.code in (400, 401):
                self.yt._access_token = None
            return False, None
        except Exception as e:
            log.warning("YouTube: broadcast check failed: %s", e)
            return False, None
