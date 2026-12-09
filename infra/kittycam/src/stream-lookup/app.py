"""
Keeps kittycam.chrispivonka.com pointed at whatever is live on the kitty cam
YouTube channel.

Runs every minute (EventBridge schedule). Asks the YouTube Data API for the
channel's active broadcast and writes its video ID to stream.json, which the
page reads. When nothing is live it writes an empty url, so the page shows
"offline". YouTube can give each broadcast a new video ID, so this replaces
running scripts/go-live.sh by hand after every OBS start.

Credentials live in Secrets Manager (SECRET_ID, in SECRETS_REGION) as JSON:
{"client_id", "client_secret", "refresh_token"}. Fill it with
`python3 subdomains/3dprinting/youtube_auth.py --aws-secret kittycam/youtube`
(see infra/kittycam/SETUP.md). Until the secret exists this does nothing, so
stream.json keeps whatever go-live.sh last wrote.
"""

import json
import logging
import os

import boto3
from youtube_live import YouTubeLive

log = logging.getLogger()
log.setLevel(logging.INFO)

BUCKET = os.environ["BUCKET"]
SECRET_ID = os.environ.get("SECRET_ID", "kittycam/youtube")
SECRETS_REGION = os.environ.get("SECRETS_REGION", "us-west-2")
STREAM_KEY = "stream.json"

s3 = boto3.client("s3")
secrets = boto3.client("secretsmanager", region_name=SECRETS_REGION)

_youtube = None  # reused across warm invocations so the access token is cached


def _youtube_client():
    global _youtube
    if _youtube is None:
        creds = json.loads(secrets.get_secret_value(SecretId=SECRET_ID)["SecretString"])
        _youtube = YouTubeLive(
            creds["client_id"], creds["client_secret"], creds["refresh_token"]
        )
    return _youtube


def _current_url():
    try:
        body = s3.get_object(Bucket=BUCKET, Key=STREAM_KEY)["Body"].read()
        return json.loads(body).get("url") or ""
    except s3.exceptions.NoSuchKey:
        return None
    except (ValueError, AttributeError):
        return None


def handler(event, context):
    global _youtube
    try:
        youtube = _youtube_client()
    except secrets.exceptions.ResourceNotFoundException:
        log.info("Secret %s not set up yet; leaving stream.json alone", SECRET_ID)
        return {"changed": False, "reason": "no-secret"}

    ok, video_id = youtube.active_video_id()
    if not ok:
        # Lookup failed (network, quota, revoked token): keep what's there, and
        # re-read the secret next time in case it was just replaced.
        _youtube = None
        return {"changed": False, "reason": "lookup-failed"}

    wanted = video_id or ""
    if _current_url() == wanted:
        return {"changed": False, "url": wanted}

    s3.put_object(
        Bucket=BUCKET,
        Key=STREAM_KEY,
        Body=json.dumps({"url": wanted}).encode(),
        ContentType="application/json",
        CacheControl="no-cache, no-store, must-revalidate",
    )
    log.info("stream.json -> %s", wanted or "(offline)")
    return {"changed": True, "url": wanted}
