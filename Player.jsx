import React, { useEffect, useRef, useState } from "react";
import {
  Play,
  Pause,
  Maximize,
  StepBack,
  StepForward,
  ZoomIn,
  ZoomOut,
  Volume2,
  VolumeX,
  Film,
  Layers,
  Minus,
  Plus,
  ScanFace,
  Orbit,
} from "lucide-react";
import { useURL } from "./Studio";

const time = (n) =>
  Math.floor(n / 60)
    .toString()
    .padStart(2, "0") +
  ":" +
  (n % 60).toFixed(2).padStart(5, "0");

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

function Strip({ file, url, duration }) {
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
      stop = true;
      v.removeAttribute("src");
      v.load();
    };
  }, [url, duration, file]);
  return (
    <>
      <div className="frames">
        {frames.map((f, i) => (
          <img key={i} src={f} />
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
}

export default function Player({ p, update, tab, tell }) {
  let url = useURL(p.video),
    genUrl = useURL(p.generatedVideo),
    v = useRef(),
    gv = useRef(),
    box = useRef(),
    canvas = useRef(),
    [mode, view] = useState("Original"),
    [pos, seek] = useState(0),
    [playing, play] = useState(false),
    [zoom, scale] = useState(1),
    [width, size] = useState(1),
    [split, slide] = useState(50),
    [muted, mute] = useState(false),
    [fps, rate] = useState(30),
    [showPoints, setPoints] = useState(true),
    [showOverlay, setOverlay] = useState(true);
  const d = p.duration || 0;
  const tracks = p.tracks || [];
  const frames = p.frames || [];
  const sceneCuts = p.sceneCuts || [];
  const genOffset = p.generatedStart || 0;

  useEffect(() => {
    view("Original");
    play(false);
    scale(1);
    rate(p.video?.name === "Synthetic sample original.mp4" ? 24 : 30);
    seek(0);
  }, [url]);

  // Switch automatically to Side by side / Generated when a fresh generated video arrives
  useEffect(() => {
    if (genUrl) {
      view((cur) => (cur === "Original" ? "Slider" : cur));
    }
  }, [genUrl]);

  useEffect(() => {
    if (!playing) return;
    let frame;
    const follow = () => {
      if (!v.current || v.current.paused) return;
      tick();
      frame = requestAnimationFrame(follow);
    };
    follow();
    return () => cancelAnimationFrame(frame);
  }, [playing, p.end, url, genUrl]);

  // Keep generated video synced to original video time
  function syncGenerated(t) {
    const el = gv.current;
    if (!el || !genUrl) return;
    const target = Math.max(0, t - genOffset);
    if (Number.isFinite(el.duration) && el.duration > 0) {
      const clamped = Math.min(el.duration, target);
      if (Math.abs(el.currentTime - clamped) > 0.08) {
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
      const rect = cvs.parentElement?.getBoundingClientRect();
      if (!rect || !rect.width || !rect.height) return;
      const dpr = window.devicePixelRatio || 1;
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
    const ro = new ResizeObserver(draw);
    if (cvs.parentElement) ro.observe(cvs.parentElement);
    return () => ro.disconnect();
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

  function jump(n) {
    if (url && v.current) {
      const target = Math.max(0, Math.min(d, n));
      v.current.currentTime = target;
      seek(target);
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
      if (gv.current && genUrl) {
        syncGenerated(v.current?.currentTime || pos);
        gv.current.play().catch(() => {});
      }
    }
  }

  function tick() {
    if (!v.current) return;
    let t = v.current.currentTime;
    if (t >= p.end && !v.current.paused) {
      v.current.pause();
      gv.current?.pause();
      jump(p.end);
    } else {
      seek(t);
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

  // Audio source selection: mute original when viewing Generated-only if generated has audio
  const originalMuted = muted || (mode === "Generated" && Boolean(genUrl));
  const generatedMuted = muted || mode !== "Generated";

  return (
    <>
      <div className="viewer" ref={box}>
        <div className="segments">
          {["Original", "Generated", "Side by side", "Slider"].map((t) => (
            <button key={t} aria-pressed={mode === t} onClick={() => view(t)}>
              {t}
            </button>
          ))}
        </div>
        <div className={"screen " + (mode === "Side by side" ? "dual" : "")}>
          <div className="footage">
            {url ? (
              <>
                <video
                  ref={v}
                  src={url}
                  style={{
                    transform: "scale(" + zoom + ")",
                    opacity: mode === "Generated" && genUrl ? 0 : 1,
                  }}
                  muted={originalMuted}
                  playsInline
                  onLoadedMetadata={() => jump(p.start)}
                  onTimeUpdate={tick}
                  onPlay={() => {
                    play(true);
                    if (gv.current && genUrl) gv.current.play().catch(() => {});
                  }}
                  onPause={() => {
                    play(false);
                    gv.current?.pause();
                  }}
                  onError={() => tell("Could not play video")}
                />
                <canvas
                  ref={canvas}
                  className="overlay"
                  aria-label="Face detection overlay"
                />
                {mode === "Side by side" && (
                  <span className="view-pill">Original</span>
                )}
              </>
            ) : (
              <div>
                <Film />
                <h3>Original preview</h3>
                <small>Add a video in Media inputs</small>
              </div>
            )}
          </div>

          {mode !== "Original" &&
            (genUrl ? (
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
                  style={{ transform: "scale(" + zoom + ")" }}
                  muted={generatedMuted}
                  playsInline
                  onLoadedMetadata={() => syncGenerated(pos)}
                />
                {mode === "Side by side" && (
                  <span className="view-pill ai-pill">Generated (AI)</span>
                )}
              </div>
            ) : (
              <div
                className="placeholder"
                style={
                  mode === "Slider"
                    ? { left: split + "%", borderLeft: "2px solid white" }
                    : {}
                }
              >
                <Layers />
                Generated preview
                <small>Run Generate Video to create an AI preview</small>
              </div>
            ))}

          {mode === "Slider" && genUrl && (
            <div className="split-line" style={{ left: split + "%" }} />
          )}

          {mode === "Slider" && (
            <input
              className="mask"
              type="range"
              aria-label="Preview divider"
              value={split}
              onChange={(e) => slide(+e.target.value)}
            />
          )}
        </div>
        <div className="transport row">
          {control("Previous frame", StepBack, () => {
            v.current?.pause();
            gv.current?.pause();
            jump(pos - 1 / fps);
          })}
          {control(playing ? "Pause" : "Play", playing ? Pause : Play, toggle)}
          {control("Next frame", StepForward, () => {
            v.current?.pause();
            gv.current?.pause();
            jump(pos + 1 / fps);
          })}
          <small>
            {time(pos)} / {time(d)}
          </small>
          {control(
            showOverlay ? "Hide face overlay" : "Show face overlay",
            ScanFace,
            () => setOverlay((s) => !s),
            !frames.length,
            showOverlay && frames.length > 0,
          )}
          {control(
            showPoints ? "Hide landmarks" : "Show landmarks",
            Orbit,
            () => setPoints((v) => !v),
            !frames.length || !showOverlay,
            showPoints && showOverlay,
          )}
          {control("Mute audio", muted ? VolumeX : Volume2, () => mute(!muted))}
          {control("Zoom out", ZoomOut, () => scale(zoom - 0.25), zoom <= 1)}
          {control(
            "Zoom in",
            ZoomIn,
            () => scale(zoom + 0.25),
            zoom >= 3 || !url,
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
        </div>
      </div>
      <div className={"timeline " + (tab === "Timeline" ? "shown" : "")}>
        <div className="row">
          <b>Timeline</b>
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
            <Strip file={p.video} url={url} duration={d} />
            {tracks.length > 0 ? (
              tracks.map((t) => {
                const isActive = t.track_id === p.activeTrackId;
                const assigned = Boolean(p.refsByTrack?.[t.track_id]);
                return (
                  <div
                    className={
                      "lane detected" + (isActive ? " active-lane" : "")
                    }
                    key={t.track_id}
                    onClick={() => update({ activeTrackId: t.track_id })}
                    title={`${t.label} (${t.track_id}) · ${Math.round(t.confidence * 100)}% conf`}
                  >
                    <span className="lane-label">
                      {t.label} ({t.track_id}) ·{" "}
                      {Math.round(t.confidence * 100)}%
                      {assigned ? " · Assigned" : ""}
                      {t.uncertainty_score > 0.28 ? " · Uncertain" : ""}
                    </span>
                    {d > 0 &&
                      (t.segments || []).map((seg, si) => {
                        const left = Math.max(
                          0,
                          Math.min(100, (seg.start / d) * 100),
                        );
                        const right = Math.max(
                          left + 0.6,
                          Math.min(100, (seg.end / d) * 100),
                        );
                        return (
                          <span
                            key={si}
                            className={
                              "seg" +
                              (seg.uncertain ? " uncertain" : "") +
                              (assigned ? " assigned" : "")
                            }
                            style={{
                              left: left + "%",
                              width: right - left + "%",
                            }}
                          />
                        );
                      })}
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
            {d > 0 &&
              sceneCuts.map((cut, ci) => (
                <div
                  key={ci}
                  className="cut-mark"
                  style={{ left: (cut.timestamp / d) * 100 + "%" }}
                  title={`Scene cut at ${time(cut.timestamp)}`}
                />
              ))}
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
            disabled={!url || pos >= p.end}
            onClick={() => update({ start: pos })}
          >
            In {time(p.start)}
          </button>
          <button
            disabled={!url || pos <= p.start}
            onClick={() => update({ end: pos })}
          >
            Out {time(p.end)}
          </button>
          <button disabled={!url} onClick={() => update({ start: 0, end: d })}>
            Reset
          </button>
          <select
            title="Frame stepping rate"
            aria-label="Frame stepping rate"
            value={fps}
            onChange={(e) => rate(+e.target.value)}
          >
            {[24, 25, 30, 50, 60].map((n) => (
              <option key={n} value={n}>
                {n} fps
              </option>
            ))}
          </select>
        </div>
      </div>
    </>
  );
}
