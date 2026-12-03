#!/bin/sh
# Pulls the printer's local RTSPS camera feed and pushes it out to YouTube
# Live via RTMP. Outbound-only — no inbound port needed on your network.
#
# Confirmed working camera-stream printers: X1, X1C, X1E, X2D, P2S, H2-series.
# (A1/A1 Mini/P1P/P1S use a different proprietary port-6000 protocol and
# need a decoder like https://github.com/synman/bambu-go2rtc instead of this.)
set -u

: "${BAMBU_IP:?BAMBU_IP is required}"
: "${BAMBU_ACCESS_CODE:?BAMBU_ACCESS_CODE is required}"
: "${YOUTUBE_STREAM_KEY:?YOUTUBE_STREAM_KEY is required}"

RTSPS_URL="rtsps://bblp:${BAMBU_ACCESS_CODE}@${BAMBU_IP}:322/streaming/live/1"
RTMP_URL="rtmp://a.rtmp.youtube.com/live2/${YOUTUBE_STREAM_KEY}"

case "${RELAY_VIDEO:-encode}" in
  copy)
    VIDEO_OPTS="-c:v copy" ;;
  *)
    VIDEO_OPTS="-c:v libx264 -preset veryfast -tune zerolatency -pix_fmt yuv420p \
      -r 30 -g 60 -keyint_min 60 -sc_threshold 0 \
      -b:v 4500k -maxrate 4500k -bufsize 9000k" ;;
esac

echo "$(date '+%H:%M:%S') Starting camera relay: printer -> YouTube Live"

while true; do
  # Video is re-encoded by default (RELAY_VIDEO=encode). Copying the
  # printer's H.264 straight through (RELAY_VIDEO=copy) is cheaper, but then
  # keyframe spacing and timestamps are whatever the camera sends (ffmpeg
  # warns "Timestamps are unset"), and YouTube can sit on "Preparing stream"
  # forever: data arrives with "Excellent" health but the broadcast never
  # goes live. YouTube wants a
  # keyframe at least every 2-4s, so force one every 2s (-g 2x fps, no
  # scene-cut keyframes) at a constant ~4.5 Mbps, YouTube's 1080p30 rate.
  #
  # -timeout (microseconds) makes a stalled camera connection fail instead of
  # hanging forever, so this loop can reconnect. The printer allows only one
  # camera client at a time; a second one (e.g. Bambu Studio, or a test) can
  # kick this relay off and leave ffmpeg waiting on a dead socket.
  #
  # ffmpeg prints its input and output URLs, which contain the printer's
  # access code and the YouTube stream key, so mask both before they reach
  # `docker compose logs`. -nostats drops the \r progress line, which would
  # otherwise sit in sed's buffer.
  # shellcheck disable=SC2086  # VIDEO_OPTS is a word list on purpose
  ffmpeg -hide_banner -nostats -rtsp_transport tcp -timeout 10000000 \
    -thread_queue_size 512 -i "$RTSPS_URL" \
    -f lavfi -i anullsrc=channel_layout=stereo:sample_rate=44100 \
    -map 0:v:0 -map 1:a:0 \
    $VIDEO_OPTS \
    -c:a aac -b:a 128k \
    -shortest -fflags +genpts \
    -f flv "$RTMP_URL" 2>&1 \
    | sed -u -e "s#${YOUTUBE_STREAM_KEY}#<stream-key>#g" -e "s#${BAMBU_ACCESS_CODE}#<access-code>#g"

  echo "$(date '+%H:%M:%S') ffmpeg exited (printer offline or stream dropped) — retrying in 10s"
  sleep 10
done
