import React, { useEffect, useRef, useState } from "react";
import {
  Play,
  Pause,
  Maximize,
  SlidersHorizontal,
  StepBack,
  StepForward,
  ZoomIn,
  ZoomOut,
  Volume2,
  VolumeX,
  Minus,
  Plus,
  ScanFace,
  Orbit,
} from "lucide-react";
import { request } from "./src/api/client";
import { useURL } from "./Studio";

function time(n){
const ticks=Math.round((n||0)*100);
return Math.floor(ticks/6000).toString().padStart(2,"0")+":"+((ticks%6000)/100).toFixed(2).padStart(5,"0");
}
function findNearestFrame(frames, timestamp) {
  if (!frames || !frames.length) return null;
  let lo = 0,
    hi = frames.length - 1;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (frames[mid].timestamp < timestamp) lo = mid + 1;
    else hi = mid;
  }
  let best = frames[lo];
  if (lo > 0) {
    const prev = frames[lo - 1];
    if (
      Math.abs(prev.timestamp - timestamp) <
      Math.abs(best.timestamp - timestamp)
    )
      best = prev;
  }
  return Math.abs(best.timestamp - timestamp) <= 0.4 ? best : null;
}

const Strip = React.memo(function Strip({ file, url, duration }) {
  const [frames, set] = useState([]),
    [audio, wave] = useState([]);
  useEffect(() => {
    set([]);
    wave([]);
    if (!url) return;
    let stop = false,
      v = document.createElement("video"),
      c = document.createElement("canvas");
    c.width = 128;
    c.height = 72;
    v.muted = true;
    v.preload = "auto";
    let i = 0;
    v.onloadedmetadata = () => (v.currentTime = 0.04 * duration);
    v.onseeked = () => {
      if (stop) return;
      const ratio = Math.max(128 / v.videoWidth, 72 / v.videoHeight);
      const w = v.videoWidth * ratio,
        h = v.videoHeight * ratio;
      c.getContext("2d").drawImage(v, (128 - w) / 2, (72 - h) / 2, w, h);
      let img = c.toDataURL("image/jpeg", 0.6);
      set((a) => [...a, img]);
      if (++i < 12) v.currentTime = ((i + 0.5) * duration) / 12;
      else {
        v.onseeked = null;
        v.removeAttribute("src");
        v.load();
      }
    };
    v.src = url;
    if (file && file.size < 80000000 && duration < 600) {
      (async () => {
        let ctx = new OfflineAudioContext(1, 1, 8000),
          buffer = await ctx.decodeAudioData(await file.arrayBuffer());
        if (stop) return;
        let a = buffer.getChannelData(0),
          step = Math.ceil(a.length / 220);
        const peaks = Array.from({ length: 220 }, (_, n) => {
          let peak = 0;
          for (let j = n * step; j < Math.min(a.length, (n + 1) * step); j += 4)
            peak = Math.max(peak, Math.abs(a[j]));
          return peak;
        });
        const maximum = Math.max(0.001, ...peaks);
        wave(peaks.map((peak) => peak / maximum));
      })().catch(() => {});
    }
    return () => {
      v.onloadedmetadata = v.onseeked = null;
      stop = true;
      v.removeAttribute("src");
      v.load();
    };
  }, [url, duration, file]);
  return (
    <>
      <div className="frames">
        {frames.map((f, i) => (
          <img key={i} alt="" src={f} />
        ))}
      </div>
      {audio.length > 0 && (
        <div className="wave">
          {audio.map((v, i) => (
            <i key={i} style={{ height: 2 + v * 93 + "%" }} />
          ))}
        </div>
      )}
    </>
  );
});
// Aggregate to a fixed-width pair of paths. A long track never creates
// thousands of positioned elements or reruns this loop on every player tick.
const Segments = React.memo(function Segments({ segments, d, assigned }) {
  const parts = [[], []];
  for (const seg of segments || []) {
    const left = Math.max(0, Math.floor((1200 * seg.start) / d));
    const right = Math.min(
      1200,
      Math.max(left + 1, Math.ceil((1200 * seg.end) / d)),
    );
    const list = parts[Number(!!seg.uncertain)];
    if (list.length && left <= list.at(-1)[1])
      list.at(-1)[1] = Math.max(list.at(-1)[1], right);
    else if (left < right) list.push([left, right]);
  }
  return (
    <svg aria-hidden="true" viewBox="0 0 1200 20" preserveAspectRatio="none">
      {parts.map((runs, i) => (
        <path
          key={i}
          stroke={i ? "#ffb84d77" : assigned ? "#00d2eb55" : "#7c4dff66"}
          strokeWidth="18"
          d={runs.map(([x, y]) => "M" + x + " 10H" + y).join("")}
        />
      ))}
    </svg>
  );
});
const Markers = React.memo(function Markers({ p }) {
  const d = p.duration;
  if (!d) return null;
  const cuts = new Set(),
    uncertain = new Set(),
    skipped = new Set();
  const bin = (t) => Math.min(1199, Math.max(0, Math.floor((t / d) * 1200)));
  for (const cut of p.sceneCuts || []) cuts.add(bin(cut.timestamp));
  for (const frame of p.frames || [])
    if (frame.faces.some((x) => x.uncertain))
      uncertain.add(bin(frame.timestamp));
  for (const [a, b] of p.generatedJob?.benchmark?.skipped_ranges || [])
    for (let i = bin(a); i <= bin(b ?? p.end); i++) skipped.add(i);
  if (!p.generatedJob && !cuts.size && !uncertain.size) return null;
  return (
    <svg
      className="milestones"
      role="img"
      aria-label="White scene cuts, amber uncertainty, pink skipped intervals"
      viewBox="0 0 1200 12"
      preserveAspectRatio="none"
    >
      {p.generatedJob && (
        <rect
          x={bin(p.start)}
          width={(1200 * (p.end - p.start)) / d}
          height="3"
          fill="#ac8aff"
        />
      )}
      {[cuts, uncertain, skipped].map((set, i) => (
        <path
          key={i}
          stroke={["white", "#ffbd53", "#fc729e"][i]}
          strokeWidth={2}
          d={[...set].map((x) => "M" + x + " " + i * 4 + "v4").join("")}
        />
      ))}
    </svg>
  );
});
export default function Player({ p, update, tell, locked, empty,playhead }) {
  let url = useURL(p.video),
    genUrl = useURL(p.generatedVideo),
    v = useRef(),
    gv = useRef(),
    box = useRef(),
    canvas = useRef(),
    [mode, setMode] = useState("Original"),
    [pos, seek] = useState(0),
    [playing, play] = useState(false),
    [zoom, scale] = useState(1),
    [width, size] = useState(1),
    [split, slide] = useState(50),
    [muted, mute] = useState(false),
    [showPoints, setPoints] = useState(true),
    [showOverlay, setOverlay] = useState(true);
  const d = p.duration || 0;
  const resumeAt=playhead.current?.id===p.id?playhead.current.seconds:p.start;
  function remember(seconds){playhead.current={id:p.id,seconds};seek(seconds);}
  const tracks = p.tracks || [];
  const frames = p.frames || [];
  const [clock, index] = useState([]),
    [speed, setSpeed] = useState(1),
    [volume, setVolume] = useState(1),
    [loop, repeat] = useState(false),
    [waiting, buffer] = useState(false);
  const redraw = useRef(null);
  useEffect(() => {
    index([]);
    if (!p.serverVideoId) return;
    const ctrl = new AbortController();
    request("/media/" + encodeURIComponent(p.serverVideoId) + "?clock=true", {
      signal: ctrl.signal,
    })
      .then(({ data }) => {
        if (!ctrl.signal.aborted && Array.isArray(data)) index(data);
      })
      .catch(() => {});
    return () => ctrl.abort();
  }, [p.serverVideoId]);
  function view(next) {
    if (next !== "Original" && (pos < p.start || pos > p.end))
      jump(Math.max(p.start, Math.min(pos, p.end)));
    if (next !== "Original") scale(1);
    setMode(next);
    if (genUrl && !p.reviewed) update({ reviewed: true });
  }
  function step(direction) {
    if (!clock.length) return;
    v.current?.pause();
    gv.current?.pause();
    let lo = 0,
      hi = clock.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (clock[mid] <= pos + direction * 0.0001) lo = mid + 1;
      else hi = mid;
    }
    const timestamp = clock[direction > 0 ? lo : lo - 1];
    if (timestamp != null) jump(timestamp);
  }
  useEffect(() => {
    for (const el of [v.current, gv.current])
      if (el) {
        el.playbackRate = speed;
        el.volume = volume;
      }
    if (gv.current) {
      syncGenerated(v.current?.currentTime ?? 0);
      if (playing && !v.current?.paused) gv.current.play().catch(() => {});
    }
  }, [speed, volume, mode, url, genUrl]);
  const keys = useRef(null);
  keys.current = (e) => {
    if (
      !url ||
      e.defaultPrevented ||
      !e.target.closest(".editor") ||
      e.altKey ||
      e.ctrlKey ||
      e.metaKey ||
      e.target.closest(
        "input,button,select,textarea,a,summary,dialog,[role=button],[contenteditable]",
      ) ||
      document.querySelector("dialog[open],:popover-open")
    )
      return;
    const action = {
      Space: toggle,
      ArrowLeft: () => step(-1),
      ArrowRight: () => step(1),
      KeyM: () => mute((x) => !x),
      KeyL: () => repeat((x) => !x),
      KeyC: () =>
        genUrl && view(mode === "Original" ? "Generated" : "Original"),
    }[e.code];
    if (action) {
      e.preventDefault();
      action();
    }
  };
  useEffect(() => {
    const listener = (e) => keys.current(e);
    window.addEventListener("keydown", listener);
    return () => window.removeEventListener("keydown", listener);
  }, []);
  const genOffset = p.generatedStart || 0;

  useEffect(() => {
    setMode("Original");
    setOverlay(true);
    play(false);
    scale(1);
    seek(resumeAt);
    buffer(false);
  }, [url]);

  // Switch automatically to Side by side / Generated when a fresh generated video arrives
  useEffect(() => {
    if (genUrl) {
      setMode("Slider");
      scale(1);
      const moment = v.current?.readyState ? v.current.currentTime : resumeAt;
      jump(moment >= p.start && moment <= p.end ? moment : p.start);
      setOverlay(false);
    } else setMode("Original");
  }, [genUrl]);

  useEffect(() => {
    if (!playing) return;
    let frame;
    const follow = () => {
      if (!v.current || v.current.paused) return;
      tick();
      frame =
        v.current.requestVideoFrameCallback?.(follow) ??
        requestAnimationFrame(follow);
    };
    follow();
    const video = v.current;
    return () => {
      if (video?.cancelVideoFrameCallback)
        video.cancelVideoFrameCallback(frame);
      else cancelAnimationFrame(frame);
    };
  }, [playing, p.start, p.end, url, genUrl, loop, mode]);

  // Keep generated video synced to original video time
  function syncGenerated(t) {
    const el = gv.current;
    if (!el || !genUrl) return;
    const target = Math.max(0, t - genOffset);
    if (Number.isFinite(el.duration) && el.duration > 0) {
      const clamped = Math.min(el.duration, target);
      if (
        Math.abs(el.currentTime - clamped) >
        (v.current?.paused ? 0.001 : Math.min(0.045, 0.8 / (p.sourceFps || 24)))
      ) {
        el.currentTime = clamped;
      }
    }
  }

  // Draw synchronized detection overlay boxes & facial keypoints onto canvas
  useEffect(() => {
    const cvs = canvas.current;
    const vid = v.current;
    if (!cvs) return;
    const ctx = cvs.getContext("2d");
    const draw = () => {
      if (!showOverlay || !frames.length || mode === "Generated") {
        if (cvs.width) cvs.width = 0;
        return;
      }
      const rect = cvs.parentElement?.getBoundingClientRect();
      if (!rect || !rect.width || !rect.height) return;
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      const cw = Math.round(rect.width * dpr);
      const ch = Math.round(rect.height * dpr);
      if (cvs.width !== cw || cvs.height !== ch) {
        cvs.width = cw;
        cvs.height = ch;
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, rect.width, rect.height);
      if (
        !showOverlay ||
        !vid ||
        !vid.videoWidth ||
        !frames.length ||
        mode === "Generated"
      )
        return;

      const nearest = findNearestFrame(frames, pos);
      if (
        !nearest ||
        !nearest.faces.length ||
        Math.abs(nearest.timestamp - pos) >
          0.65 / (p.detectionBenchmark?.effective_sample_fps || 5)
      )
        return;

      const vr = vid.videoWidth / vid.videoHeight;
      const cr = rect.width / rect.height;
      let baseW, baseH;
      if (vr > cr) {
        baseW = rect.width;
        baseH = rect.width / vr;
      } else {
        baseH = rect.height;
        baseW = rect.height * vr;
      }
      const drawW = baseW * zoom;
      const drawH = baseH * zoom;
      const offX = (rect.width - drawW) / 2;
      const offY = (rect.height - drawH) / 2;

      const trackMeta = new Map(tracks.map((t) => [t.track_id, t]));
      for (const face of nearest.faces) {
        const [nx, ny, nw, nh] = face.bbox_norm;
        const x = offX + nx * drawW;
        const y = offY + ny * drawH;
        const w = nw * drawW;
        const h = nh * drawH;
        const isActive = face.track_id === p.activeTrackId;
        const hasRef = Boolean(p.refsByTrack?.[face.track_id]);
        const meta = trackMeta.get(face.track_id);
        const label = face.track_id;

        const stroke = face.uncertain
          ? "#ffb84d"
          : isActive
            ? "#b48bff"
            : hasRef
              ? "#00e5ff"
              : "#8c93a8";

        ctx.save();
        ctx.strokeStyle = stroke;
        ctx.lineWidth = isActive ? 2.2 : 1.5;
        if (face.uncertain) ctx.setLineDash([5, 4]);
        ctx.strokeRect(x, y, w, h);
        ctx.setLineDash([]);

        const text = `${label} · ${Math.round(face.confidence * 100)}%${face.uncertain ? " ?" : ""}`;
        ctx.font = "600 11px Inter, system-ui, sans-serif";
        const tw = ctx.measureText(text).width + 12;
        const ty = Math.max(4, y - 22);
        ctx.fillStyle = "rgba(10, 10, 18, 0.84)";
        ctx.fillRect(x, ty, tw, 18);
        ctx.fillStyle = stroke;
        ctx.fillText(text, x + 6, ty + 12.5);

        if (showPoints && face.keypoints_norm) {
          ctx.fillStyle = isActive ? "#00e5ff" : stroke;
          for (const pt of Object.values(face.keypoints_norm)) {
            const px = offX + pt[0] * drawW;
            const py = offY + pt[1] * drawH;
            ctx.beginPath();
            ctx.arc(px, py, isActive ? 2.6 : 2.0, 0, Math.PI * 2);
            ctx.fill();
          }
        }

        if (
          showPoints &&
          isActive &&
          meta?.landmarks &&
          meta.best_frame === nearest.frame_index
        ) {
          ctx.fillStyle = "rgba(196, 165, 255, 0.72)";
          for (const group of Object.values(meta.landmarks)) {
            for (const pt of group) {
              const px = offX + pt[0] * drawW;
              const py = offY + pt[1] * drawH;
              ctx.fillRect(px - 1, py - 1, 2, 2);
            }
          }
        }
        ctx.restore();
      }
    };

    draw();
    redraw.current = draw;
  }, [
    pos,
    zoom,
    showOverlay,
    showPoints,
    p.detectionBenchmark,
    frames,
    tracks,
    p.activeTrackId,
    p.refsByTrack,
    url,
    mode,
  ]);
  useEffect(() => {
    const cvs = canvas.current;
    if (!cvs) return;
    const ro = new ResizeObserver(() => redraw.current?.());
    if (cvs.parentElement) ro.observe(cvs.parentElement);
    return () => ro.disconnect();
  }, [url]);

  function jump(n) {
    if (url && v.current) {
      const target =
        genUrl && mode !== "Original"
          ? Math.max(p.start, Math.min(p.end, n))
          : Math.max(0, Math.min(d, n));
      v.current.currentTime = target;
      remember(target);
      syncGenerated(target);
    }
  }

  function toggle() {
    if (playing) {
      v.current?.pause();
      gv.current?.pause();
    } else {
      if (pos >= p.end || pos < p.start) jump(p.start);
      v.current?.play().catch(() => tell("Playback unavailable"));
    }
  }

  function tick() {
    if (!v.current) return;
    let t = v.current.currentTime;
    if (t >= p.end && !v.current.paused) {
      if (loop) {
        jump(p.start);
        if (gv.current?.paused) gv.current.play().catch(() => {});
        return;
      }
      v.current.pause();
      gv.current?.pause();
      jump(p.end);
    } else {
      remember(t);
      syncGenerated(t);
    }
  }

  function control(title, Icon, fn, disabled = !url, active = false) {
    return (
      <button
        {...{ title, disabled }}
        aria-label={title}
        aria-pressed={active || undefined}
        onClick={fn}
      >
        <Icon />
      </button>
    );
  }

  // The source stays the only audio clock, even while switching views.
  if (!p.video) return empty;
  const gap = Math.min(0.001, d);
  function trim(edge, value) {
    const t =
      edge === "start"
        ? Math.max(0, Math.min(value, p.end - gap))
        : Math.min(d, Math.max(value, p.start + gap));
    v.current?.pause();
    update({ [edge]: t });
    if(v.current) { v.current.currentTime=t; remember(t); }
  }
  return (
    <>
      <div
        className="viewer"
        ref={box}
        tabIndex={0}
        role="region"
        aria-label="Video preview"
      >
        <div className="review-bar">
          <small>
            {genUrl
              ? mode === "Original"
                ? "Original"
                : mode === "Generated"
                  ? "Result"
                  : "Original  /  Result"
              : "Generate a preview to compare"}
          </small>
          <div
            className="segments"
            role="group"
            aria-label="Comparison view"
          >
            {["Original", "Generated", "Side by side", "Slider"].map((t) => (
              <button
                key={t}
                disabled={!genUrl && t !== "Original"}
                title={
                  !genUrl && t !== "Original"
                    ? "Generate a preview to compare"
                    : undefined
                }
                aria-pressed={mode === t}
                onClick={() => {
                  view(t);
                }}
              >
                {t}
              </button>
            ))}
          </div>
          {genUrl && mode !== "Original" && (
            <span className="disclosed">AI-generated</span>
          )}
        </div>
        <div className={"screen " + (mode === "Side by side" ? "dual" : "")}>
          <div className="footage">
            <>
              <video
                ref={v}
                src={url}
                style={{
                  transform: "scale(" + zoom + ")",
                  opacity: mode === "Generated" && genUrl ? 0 : 1,
                }}
                muted={muted}
                playsInline
                onLoadedMetadata={() => jump(resumeAt)}
                onTimeUpdate={() => {
                  if (!playing) tick();
                }}
                onWaiting={() => {
                  buffer(true);
                  gv.current?.pause();
                }}
                onPlaying={() => {
                  buffer(false);
                  syncGenerated(v.current.currentTime);
                  gv.current
                    ?.play()
                    .catch(() => tell("Generated playback unavailable"));
                }}
                onCanPlay={() => buffer(false)}
                onEnded={() => {
                  if (loop) {
                    jump(p.start);
                    v.current?.play().catch(() => {});
                  }
                }}
                onPlay={() => {
                  play(true);
                }}
                onPause={() => {
                  play(false);
                  gv.current?.pause();
                  syncGenerated(v.current?.currentTime || 0);
                }}
                onError={() => tell("Could not play video")}
              />
              <canvas
                ref={canvas}
                className="overlay"
                aria-label="Face detection overlay"
              />
              {genUrl && (mode === "Slider" || mode === "Side by side") && (
                <span className="source-tag source-original" aria-hidden="true">
                  Original
                </span>
              )}
            </>
          </div>

          {mode !== "Original" && genUrl && (
            <div
              className={
                "footage generated-pane " +
                (mode === "Slider" ? "slider-pane" : "")
              }
              style={
                mode === "Slider"
                  ? {
                      clipPath: `inset(0 0 0 ${split}%)`,
                    }
                  : {}
              }
            >
              <video
                ref={gv}
                src={genUrl}
                disablePictureInPicture
                muted
                playsInline
                onLoadedMetadata={() =>
                  syncGenerated(v.current?.currentTime ?? pos)
                }
                onError={() =>
                  tell("Generated preview unavailable. Reload to retry.")
                }
              />
              {(mode === "Slider" || mode === "Side by side") && (
                <span className="source-tag source-result" aria-hidden="true">
                  Result
                </span>
              )}
            </div>
          )}

          {mode === "Slider" && genUrl && (
            <div
              className="split-line"
              style={{ left: split + "%" }}
              aria-hidden="true"
            >
              <span>‹ ›</span>
            </div>
          )}

          {mode === "Slider" && (
            <input
              className="mask"
              type="range"
              aria-label="Preview divider"
              min="0"
              max="100"
              aria-valuetext={
                split + "% original, " + (100 - split) + "% result"
              }
              value={split}
              onChange={(e) => slide(+e.target.value)}
            />
          )}
        </div>
        {waiting && url && <small role="status">Buffering…</small>}
        <div className="transport row">
          {control(
            "Previous frame",
            StepBack,
            () => {
              step(-1);
            },
            !clock.length,
          )}
          {control(playing ? "Pause" : "Play", playing ? Pause : Play, toggle)}
          {control(
            "Next frame",
            StepForward,
            () => {
              step(1);
            },
            !clock.length,
          )}
          <small>
            {time(pos)} / {time(d)}
          </small>
          {control(
            muted ? "Unmute audio" : "Mute audio",
            muted ? VolumeX : Volume2,
            () => mute(!muted),
          )}
          {control(
            "Fullscreen",
            Maximize,
            () =>
              document.fullscreenElement
                ? document.exitFullscreen()
                : box.current
                    .requestFullscreen?.()
                    .catch(() => tell("Fullscreen unavailable")),
            false,
          )}
          <button
            popoverTarget="playback-options"
            aria-label="Playback options"
            title="Playback options"
          >
            <SlidersHorizontal />
          </button>
          <div
            className="play-options"
            id="playback-options"
            popover="auto"
            role="group"
            aria-label="Playback and tracking"
          >
            <strong>Playback</strong>
            <select
              aria-label="Playback speed"
              value={speed}
              onChange={(e) => setSpeed(+e.target.value)}
            >
              {[0.25, 0.5, 1, 1.5, 2].map((n) => (
                <option key={n} value={n}>
                  {n}×
                </option>
              ))}
            </select>
            <label>
              Volume{" "}
              <input
                aria-label="Volume"
                type="range"
                min="0"
                max="1"
                step=".05"
                value={volume}
                onChange={(e) => {
                  setVolume(+e.target.value);
                  mute(false);
                }}
              />
            </label>
            <button aria-pressed={loop} onClick={() => repeat(!loop)}>
              Loop trim
            </button>

            <div className="row">
              {" "}
              {control(
                showOverlay ? "Hide face overlay" : "Show face overlay",
                ScanFace,
                () => setOverlay((s) => !s),
                !frames.length || mode === "Generated",
                showOverlay && frames.length > 0,
              )}
              {control(
                showPoints ? "Hide landmarks" : "Show landmarks",
                Orbit,
                () => setPoints((v) => !v),
                !frames.length || !showOverlay,
                showPoints && showOverlay,
              )}
              {control(
                "Zoom out",
                ZoomOut,
                () => scale(zoom - 0.25),
                zoom <= 1,
              )}
              {control(
                "Zoom in",
                ZoomIn,
                () => scale(zoom + 0.25),
                zoom >= 3 || !url || mode !== "Original",
              )}
            </div>
            <small>
              Focus the preview for shortcuts. Space plays, arrows step, M
              mutes, L loops and C compares.
            </small>
            <button popoverTarget="playback-options" popoverTargetAction="hide">
              Done
            </button>
          </div>
          <button
            className="ab"
            disabled={!genUrl}
            title={
              genUrl
                ? "Switch between Original and Result (C)"
                : "Generate a preview to compare"
            }
            onClick={() => view(mode === "Original" ? "Generated" : "Original")}
          >
            Toggle A/B
          </button>
        </div>
      </div>
      <div className="timeline">
        <div className="row">
          <b>Timeline</b>
          <strong>{time(Math.max(0, p.end - p.start))} selected</strong>
          <small>
            {tracks.length > 0
              ? `${tracks.length} face track${tracks.length === 1 ? "" : "s"} detected`
              : url
                ? "Local preview"
                : "Waiting for video"}
          </small>
          {control(
            "Reduce timeline zoom",
            Minus,
            () => size(width - 1),
            width === 1,
          )}
          {control(
            "Increase timeline zoom",
            Plus,
            () => size(width + 1),
            width === 6 || !url,
          )}
        </div>
        <div className="scroll">
          <div className="track" style={{ width: width * 100 + "%" }}>
            {d > 0 && (
              <div className="trim-rail">
                {["start", "end"].map((edge) => (
                  <input
                    key={edge}
                    type="range"
                    aria-label={"Trim " + edge}
                    disabled={locked}
                    className={"handle " + edge}
                    min="0"
                    max={d}
                    step="any"
                    value={p[edge]}
                    aria-valuetext={time(p[edge])}
                    onKeyDown={(e) => {
                      const delta = {
                        ArrowLeft: -0.01,
                        ArrowDown: -0.01,
                        ArrowRight: 0.01,
                        ArrowUp: 0.01,
                        PageUp: 1,
                        PageDown: -1,
                      }[e.key];
                      if (delta) {
                        e.preventDefault();
                        trim(edge, p[edge] + delta);
                      }
                    }}
                    onChange={(e) => trim(edge, +e.target.value)}
                  />
                ))}
              </div>
            )}
            <Strip file={p.video} url={url} duration={d} />
            {tracks.length > 0 ? (
              tracks.map((t) => {
                const isActive = t.track_id === p.activeTrackId;
                const assigned = Boolean(
                  p.refsByTrack?.[t.track_id] && (p.multiple || isActive),
                );
                return (
                  <div
                    className={
                      "lane detected" + (isActive ? " active-lane" : "")
                    }
                    key={t.track_id}
                    role="button"
                    aria-pressed={isActive}
                    aria-disabled={locked}
                    tabIndex={locked ? -1 : 0}
                    onKeyDown={(e) => {
                      if (["Enter", " "].includes(e.key)) {
                        e.preventDefault();
                        e.stopPropagation();
                        e.currentTarget.click();
                      }
                    }}
                    onClick={() =>
                      !locked && update({ activeTrackId: t.track_id })
                    }
                    title={`${t.label} (${t.track_id}) · ${Math.round(t.confidence * 100)}% conf`}
                  >
                    <span className="lane-label">
                      {t.label} ({t.track_id}) ·{" "}
                      {Math.round(t.confidence * 100)}%
                      {assigned ? " · Assigned" : ""}
                      {t.uncertainty_score > 0.28 ? " · Uncertain" : ""}
                    </span>
                    {d > 0 && (
                      <Segments
                        segments={t.segments}
                        d={d}
                        assigned={assigned}
                      />
                    )}
                  </div>
                );
              })
            ) : (
              <div className="lane muted-lane">
                {url
                  ? "Analyze video in Media inputs to detect and track faces"
                  : "Face tracks will appear here after video analysis"}
              </div>
            )}
            <Markers p={p} />
            {d > 0 && (
              <>
                <div
                  className="bounds"
                  style={{
                    left: (p.start / d) * 100 + "%",
                    right: (1 - p.end / d) * 100 + "%",
                  }}
                />
                <div
                  className="cursor"
                  style={{ left: (pos / d) * 100 + "%" }}
                />
                <input
                  aria-label="Seek timeline"
                  type="range"
                  min="0"
                  max={d}
                  step=".001"
                  value={pos}
                  className="mask"
                  onChange={(e) => jump(+e.target.value)}
                />
              </>
            )}
          </div>
        </div>
        <div className="row trim">
          <button
            disabled={locked || !url || pos >= p.end}
            onClick={() => trim("start", pos)}
          >
            In {time(p.start)}
          </button>
          <button
            disabled={locked || !url || pos <= p.start}
            onClick={() => trim("end", pos)}
          >
            Out {time(p.end)}
          </button>
          <button
            disabled={locked || !url}
            onClick={() => update({ start: 0, end: d })}
          >
            Reset
          </button>
          <small className="clock-pill">
            {clock.length ? "Source PTS" : "Analyze to enable frame steps"}
          </small>
          {!!tracks.length && (
            <small className="legend">
              Cuts · <span>Uncertain</span> ·{" "}
              <em>Skipped {p.generatedJob?.skipped_frames ?? "—"}</em>
            </small>
          )}
        </div>
      </div>
    </>
  );
}
