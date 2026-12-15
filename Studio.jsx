import { CopyAction } from "./src/ServerCopies";
import React, { useEffect, useRef, useState } from "react";
import {
  Upload,
  Trash2,
  Check,
  ArrowRight,
  Save,
  Film,
  SlidersHorizontal,
  Download,
  RefreshCw,
  ScanFace,
  AlertTriangle,
  CheckCircle2,
  XCircle,
  Sparkles,
  Cpu,
} from "lucide-react";
import Player from "./Player";
import { capabilities } from "./src/api/client";
import { upload } from "./src/api/media";
import {
  cancelDetection,
  getDetection,
  getTrackThumbnail,
  startDetection,
  validateReference,
} from "./src/api/detection";
import {
  cancel as cancelJob,
  downloadOutput,
  getJob,
  submit as submitJob,
} from "./src/api/jobs";
import {
  SETTING_FIELDS,
  mapSettingsToBackend,
  snapshot,
} from "./src/api/projects";

export const blank = () => ({
  id: crypto.randomUUID(),
  name: "Untitled project",
  refs: [null, null],
  refsByTrack: {},
  refValidation: {},
  serverVideoId: null,
  serverRefIds: {},
  tracks: [],
  frames: [],
  sceneCuts: [],
  detectionId: null,
  detectionBenchmark: null,
  generatedVideo: null,
  generatedJob: null,
  generatedStart: 0,
  activeTrackId: null,
  active: 0,
  multiple: false,
  settings: {},
  output: {},
  start: 0,
  end: 0,
});

export function useURL(file) {
  const [url, set] = useState();
  useEffect(() => {
    let src = file ? URL.createObjectURL(file) : undefined;
    set(src);
    return () => {
      if (src) URL.revokeObjectURL(src);
    };
  }, [file]);
  return url;
}

function TrackThumb({ blob, alt }) {
  const src = useURL(blob);
  return src ? <img src={src} alt={alt} /> : <ScanFace />;
}

function deviceLabel(dev, ep) {
  if (dev === "dml" || ep === "DmlExecutionProvider") return "GPU (DirectML)";
  if (dev === "cuda" || ep === "CUDAExecutionProvider") return "GPU (CUDA)";
  if (dev === "cpu" || ep === "CPUExecutionProvider") return "CPU";
  return "Offline";
}

const STAGE_LABELS = {
  queued: "Queued",
  validating: "Validating inputs",
  loading_model: "Loading GHOST 1.0 model",
  preparing_reference: "Extracting reference identity",
  decoding: "Decoding video",
  replacing_faces: "Replacing faces (AI inference)",
  blending: "Blending & temporal smoothing",
  rendering: "Encoding MP4 & preserving audio",
  validating_output: "Validating output playback",
  completed: "Completed",
  failed: "Failed",
  cancelled: "Cancelled",
};

async function verifyPreview(blob, signal) {
  if (!blob?.size || blob.type.split(";")[0] !== "video/mp4")
    throw Error("The local server returned an invalid video.");
  const video = document.createElement("video"),
    url = URL.createObjectURL(blob);
  try {
    await new Promise((resolve, reject) => {
      const fail = () =>
        reject(Error("This browser could not decode the MP4 preview."));
      const timer = setTimeout(fail, 20000);
      const finish = () => {
        clearTimeout(timer);
        signal.removeEventListener("abort", finish);
        if (
          signal.aborted ||
          !video.videoWidth ||
          !Number.isFinite(video.duration) ||
          video.duration <= 0
        )
          fail();
        else resolve();
      };
      signal.addEventListener("abort", finish, { once: true });
      video.onerror = finish;
      video.onloadeddata = finish;
      video.preload = "auto";
      video.muted = true;
      video.src = url;
    });
  } finally {
    video.onerror = video.onloadeddata = null;
    video.removeAttribute("src");
    video.load();
    URL.revokeObjectURL(url);
  }
}

function triggerDownload(blob, name = "morphix-preview.mp4") {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function Media({ file, video = false, change }) {
  const src = useURL(file),
    [error, warn] = useState(""),
    [busy, load] = useState(false),
    [over, drag] = useState(false),
    input = useRef(),
    token = useRef(0);
  async function validate(f) {
    if (!f) return;
    const key = ++token.current;
    warn("");
    load(true);
    let url = URL.createObjectURL(f);
    try {
      if (
        !(
          video
            ? ["video/mp4", "video/webm", "video/quicktime"]
            : ["image/jpeg", "image/png", "image/webp"]
        ).includes(f.type) ||
        !f.size
      )
        throw Error("Choose a supported, non-empty file.");
      if (f.size > (video ? 500 : 20) * 1048576)
        throw Error("File exceeds the size limit.");
      let el = document.createElement(video ? "video" : "img");
      el.muted = true;
      await new Promise((ok, no) => {
        let timeout = setTimeout(no, 15000);
        el[video ? "onloadeddata" : "onload"] = () => {
          clearTimeout(timeout);
          ok();
        };
        el.onerror = () => {
          clearTimeout(timeout);
          no();
        };
        el.src = url;
      });
      if (key !== token.current) return;
      if (video) {
        if (!el.videoWidth || !isFinite(el.duration) || !el.duration)
          throw Error("Video needs a finite duration and playable frames.");
        const c = document.createElement("canvas");
        c.width = 360;
        c.height = (360 * el.videoHeight) / el.videoWidth;
        c.getContext("2d").drawImage(el, 0, 0, c.width, c.height);
        change(f, {
          thumb: c.toDataURL("image/jpeg"),
          end: el.duration,
          start: 0,
          duration: el.duration,
          dimensions: el.videoWidth + " × " + el.videoHeight,
        });
      } else change(f);
    } catch (e) {
      if (key === token.current)
        warn(
          e?.message ||
            "Cannot preview this file. Try a different codec or file.",
        );
    } finally {
      URL.revokeObjectURL(url);
      if (key === token.current) load(false);
    }
  }
  return (
    <div className="media">
      <input
        hidden
        ref={input}
        type="file"
        accept={
          video
            ? "video/mp4,video/webm,video/quicktime"
            : "image/jpeg,image/png,image/webp"
        }
        onChange={(e) => {
          validate(e.target.files[0]);
          e.target.value = "";
        }}
      />
      <button
        className={"drop " + (over ? "over" : "")}
        onDragOver={(e) => {
          e.preventDefault();
          drag(true);
        }}
        onDragLeave={() => drag(false)}
        onDrop={(e) => {
          e.preventDefault();
          drag(false);
          validate(e.dataTransfer.files[0]);
        }}
        onClick={() => input.current.click()}
      >
        {busy ? (
          "Reading media…"
        ) : file ? (
          <>
            {video ? <video muted src={src} /> : <img src={src} />}
            <span>
              {file.name}
              <br />
              {(file.size / 1048576).toFixed(2)} MB
            </span>
            <RefreshCw />
          </>
        ) : (
          <>
            <Upload />
            {video ? "Add original video" : "Add reference face"}
            <small>
              {video ? "MP4, MOV, WebM · 500 MB" : "JPG, PNG, WebP · 20 MB"}
            </small>
          </>
        )}
      </button>
      {file && (
        <button
          className="remove"
          onClick={() => {
            token.current++;
            load(false);
            warn("");
            change(null);
          }}
        >
          <Trash2 />
          Remove
        </button>
      )}
      {error && <p role="alert">{error}</p>}
    </div>
  );
}

const sliders = {
  "Identity strength": [85, "Influence of the assigned portrait"],
  "Expression preservation": [95, "Protect eyelids during blinks and lips during speech"],
  "Skin tone blending": [70, "Match the surrounding skin"],
  "Facial detail enhancement": [55, "Retain fine texture from the original frame"],
  "Motion consistency": [90, "Stabilize motion between frames"],
  "Edge blending": [75, "Soften the face boundary"],
};

const stages = [
  "Analyzing original video",
  "Detecting facial identities",
  "Tracking facial movements",
  "Analyzing reference portrait",
  "Generating facial transformations",
  "Blending facial details",
  "Enhancing temporal consistency",
  "Reconstructing final video",
];

function Toggle({ label, value, set, disabled = false, note = "" }) {
  return (
    <label
      className={"spread" + (disabled ? " unsupported-ctrl" : "")}
      title={note || label}
    >
      <span>
        {label}
        {disabled && <small className="tag-unavail">Unavailable</small>}
      </span>
      <input
        type="checkbox"
        role="switch"
        disabled={disabled}
        checked={disabled ? false : value}
        onChange={() => !disabled && set(!value)}
      />
    </label>
  );
}

export default function Studio({ p, update, modal, store, tell }) {
  const [tab, choose] = useState("Media"),
    [loading, busy] = useState(false),
    [caps, setCaps] = useState(undefined),
    [detState, setDetState] = useState({
      busy: false,
      jobId: null,
      status: "idle",
      progress: 0,
      message: "",
      error: "",
    }),
    [genState, setGenState] = useState({
      busy: false,
      jobId: null,
      state: "idle",
      progress: 0,
      framesDone: 0,
      framesTotal: null,
      fps: null,
      eta: null,
      device: null,
      provider: null,
      skipped: 0,
      uncertain: 0,
      message: "",
      error: "",
    }),
    [refChecking, setRefChecking] = useState(false);

  const detAbort = useRef(null);
  const refAbort = useRef(null);
  const genAbort = useRef(null);
  const activeJobId = useRef(null);
  const activeGenId = useRef(null);
  const [renderDevice, setRenderDevice] = useState("");

  useEffect(() => {
    const ctrl = new AbortController();
    capabilities(ctrl.signal)
      .then((r) => setCaps(r.data))
      .catch(() => setCaps(null));
    return () => {
      ctrl.abort();
      detAbort.current?.abort();
      refAbort.current?.abort();
      genAbort.current?.abort();
    };
  }, []);

  const tracks = p.tracks || [];
  const refsByTrack = p.refsByTrack || {};
  const refValidation = p.refValidation || {};
  const hasTracks = tracks.length > 0;
  const activeTrackId = hasTracks
    ? p.activeTrackId && tracks.some((t) => t.track_id === p.activeTrackId)
      ? p.activeTrackId
      : tracks[0].track_id
    : null;
  const activeTrack = hasTracks
    ? tracks.find((t) => t.track_id === activeTrackId) || tracks[0]
    : null;
  const currentRefFile = hasTracks
    ? refsByTrack[activeTrackId] || null
    : p.refs?.[p.active] || null;
  const currentValidation = activeTrackId
    ? refValidation[activeTrackId] || null
    : refValidation["slot-" + p.active] || null;

  const preset = p.settings["Quality preset"] ?? "balanced";
  const supportedSet = new Set(caps?.supported_transform_fields || []);
  const unsupportedMap = caps?.unsupported_transform_fields || {};
  const isFieldSupported = (label) => {
    const key = SETTING_FIELDS[label]?.[0];
    if (!caps) return false;
    return supportedSet.has(key);
  };

  async function sample() {
    busy(true);
    try {
      const files = await Promise.all(
        ["original.mp4", "result.webp"].map(async (name) => {
          const res = await fetch("/" + name);
          if (!res.ok) throw Error();
          const blob = await res.blob();
          return new File([blob], "Synthetic sample " + name, {
            type: blob.type,
          });
        }),
      );
      detAbort.current?.abort();
      refAbort.current?.abort();
      setRefChecking(false);
      genAbort.current?.abort();
      setDetState({
        busy: false,
        jobId: null,
        status: "idle",
        progress: 0,
        message: "",
        error: "",
      });
      setGenState((s) => ({ ...s, busy: false, state: "idle", error: "" }));
      update({
        video: files[0],
        syntheticDemo: true,
        refs: [files[1], null],
        refsByTrack: {},
        refValidation: {},
        serverVideoId: null,
        serverRefIds: {},
        tracks: [],
        frames: [],
        sceneCuts: [],
        detectionId: null,
        detectionBenchmark: null,
        generatedVideo: null,
        generatedJob: null,
        generatedStart: 0,
        activeTrackId: null,
        multiple: false,
        active: 0,
        start: 0,
        end: 6,
        duration: 6,
        dimensions: "768 × 768",
        thumb: "/original.webp",
        consent: false,
      });
    } catch {
      tell("Sample unavailable. Try adding local media.");
    } finally {
      busy(false);
    }
  }

  const [analysisOptions, configure] = useState({
    max_dim: 640,
    min_face: 16,
    score_threshold: 0.62,
    device: "cpu",
  });
  async function analyzeVideo() {
    if (!p.video) return;
    if (!p.consent) {
      tell("Confirm media permission before analyzing video.");
      return;
    }
    detAbort.current?.abort();
    const ctrl = new AbortController();
    detAbort.current = ctrl;
    activeJobId.current = null;
    setDetState({
      busy: true,
      jobId: null,
      status: "uploading",
      progress: 0,
      message: "Uploading video to local engine…",
      error: "",
    });
    try {
      const { data: uploaded } = await upload(
        p.video,
        "video",
        true,
        ctrl.signal,
      );
      setDetState((s) => ({
        ...s,
        status: "queued",
        progress: 0,
        message: "Starting face detection and tracking…",
      }));
      const { data: created } = await startDetection(
        {
          video_id: uploaded.id,
          consent: true,
          start: p.start,
          end: p.end || undefined,
          ...analysisOptions,
        },
        ctrl.signal,
      );
      const jobId = created.id;
      activeJobId.current = jobId;
      setDetState((s) => ({ ...s, jobId, status: created.state }));

      let latest = created;
      while (
        !ctrl.signal.aborted &&
        !["completed", "failed", "cancelled"].includes(latest.state)
      ) {
        await new Promise((r) => setTimeout(r, 250));
        if (ctrl.signal.aborted) break;
        const { data: poll } = await getDetection(jobId, {
          includeFrames: false,
          signal: ctrl.signal,
        });
        latest = poll;
        const pct = poll.progress ?? 0;
        const label = [
          poll.message || poll.state,
          poll.source_time != null ? poll.source_time.toFixed(2) + " s" : null,
        ]
          .filter(Boolean)
          .join(" · ");
        setDetState((s) => ({
          ...s,
          status: poll.state,
          progress: pct,
          message: label,
        }));
      }

      if (ctrl.signal.aborted) return;

      if (latest.state === "cancelled") {
        setDetState({
          busy: false,
          jobId,
          status: "cancelled",
          progress: 0,
          message: "Video analysis cancelled.",
          error: "",
        });
        return;
      }

      if (latest.state === "failed") {
        throw new Error(latest.error_message || "Face detection failed.");
      }

      const { data: full } = await getDetection(jobId, {
        includeFrames: true,
        signal: ctrl.signal,
      });

      const enrichedTracks = await Promise.all(
        (full.tracks || []).map(async (t) => {
          try {
            const { data: blob } = await getTrackThumbnail(
              jobId,
              t.track_id,
              ctrl.signal,
            );
            return { ...t, thumbBlob: blob };
          } catch {
            return { ...t, thumbBlob: null };
          }
        }),
      );

      if (ctrl.signal.aborted) return;
      const nextRefsByTrack = {};
      if (
        p.syntheticDemo &&
        enrichedTracks.length === 1 &&
        !p.detectionId &&
        p.refs?.[0]
      ) {
        nextRefsByTrack[enrichedTracks[0].track_id] = p.refs[0];
      }

      update({
        serverVideoId: uploaded.id,
        serverRefIds: {},
        refValidation: {},
        tracks: enrichedTracks,
        frames: full.frames || [],
        sceneCuts: full.scene_cuts || [],
        detectionId: jobId,
        detectionBenchmark: full.benchmark || null,
        activeTrackId: enrichedTracks[0]?.track_id || null,
        refsByTrack: nextRefsByTrack,
        generatedVideo: null,
        generatedJob: null,
      });

      const count = enrichedTracks.length;
      const fpsText = full.benchmark?.fps ? ` · ${full.benchmark.fps} fps` : "";
      setDetState({
        busy: false,
        jobId,
        status: "completed",
        progress: 1,
        message:
          count === 0
            ? "No faces detected in this video."
            : `Detected ${count} face track${count === 1 ? "" : "s"}${fpsText}`,
        error: "",
      });

      if (
        enrichedTracks.length > 0 &&
        nextRefsByTrack[enrichedTracks[0].track_id]
      ) {
        runReferenceValidation(
          nextRefsByTrack[enrichedTracks[0].track_id],
          enrichedTracks[0].track_id,
          true,
        );
      }
    } catch (e) {
      if (ctrl.signal.aborted) return;
      setDetState({
        busy: false,
        jobId: activeJobId.current,
        status: "failed",
        progress: 0,
        message: "",
        error: e?.message || "Unable to analyze video.",
      });
    }
  }

  async function stopAnalysis() {
    const jid = activeJobId.current;
    if (jid) {
      try {
        await cancelDetection(jid, "user_requested");
      } catch {
        // ignore
      }
    }
    detAbort.current?.abort();
    setDetState({
      busy: false,
      jobId: jid,
      status: "cancelled",
      progress: 0,
      message: "Video analysis cancelled.",
      error: "",
    });
  }

  async function runReferenceValidation(
    file,
    targetKey,
    consentOk = p.consent,
    faceIndex,
    priorId,
  ) {
    if (!file || !consentOk) return;
    refAbort.current?.abort();
    const ctrl = new AbortController();
    refAbort.current = ctrl;
    setRefChecking(true);
    try {
      const { data: uploaded } = priorId
        ? { data: { id: priorId } }
        : await upload(file, "reference", true, ctrl.signal);
      const { data: analysis } = await validateReference(
        { media_id: uploaded.id, consent: true, face_index: faceIndex },
        ctrl.signal,
      );
      if (ctrl.signal.aborted) return;
      update({
        serverRefIds: {
          ...(priorId || p.detectionId ? p.serverRefIds : {}),
          [targetKey]: uploaded.id,
        },
        refValidation: {
          ...(p.refValidation || {}),
          [targetKey]: analysis,
        },
      });
    } catch (e) {
      if (!ctrl.signal.aborted) {
        update({
          refValidation: {
            ...(p.refValidation || {}),
            [targetKey]: {
              valid: null,
              offline: true,
              issues: [
                {
                  code: "validation_unavailable",
                  severity: "warning",
                  message:
                    e?.message || "Local portrait validation unavailable.",
                },
              ],
            },
          },
        });
      }
    } finally {
      if (!ctrl.signal.aborted) setRefChecking(false);
    }
  }

  async function generateVideo() {
    if (!canGenerate) return;
    genAbort.current?.abort();
    const ctrl = new AbortController();
    genAbort.current = ctrl;
    activeGenId.current = null;
    update({ generatedVideo: null, generatedJob: null });
    setGenState({
      busy: true,
      jobId: null,
      state: "validating",
      progress: 0.02,
      framesDone: 0,
      framesTotal: null,
      fps: null,
      eta: null,
      device: null,
      provider: null,
      skipped: 0,
      uncertain: 0,
      message: "Preparing authorized project snapshot…",
      error: "",
    });

    try {
      const { data: savedProj } = await snapshot(p, ctrl.signal, {
        reuseUploaded: Boolean(p.serverVideoId),
      });
      const { data: created } = await submitJob(
        {
          project_id: savedProj.id,
          device: renderDevice || undefined,
          detection_id: p.detectionId,
          consent: true,
          settings: mapSettingsToBackend(p.settings),
        },
        ctrl.signal,
      );
      const jobId = created.id;
      activeGenId.current = jobId;
      setGenState((s) => ({
        ...s,
        jobId,
        state: created.state,
        message: STAGE_LABELS[created.state] || created.state,
      }));

      let latest = created;
      while (
        !ctrl.signal.aborted &&
        !["completed", "failed", "cancelled"].includes(latest.state)
      ) {
        await new Promise((r) => setTimeout(r, 350));
        if (ctrl.signal.aborted) break;
        const { data: poll } = await getJob(jobId, ctrl.signal);
        latest = poll;
        setGenState((s) => ({
          ...s,
          state: poll.state === "completed" ? "validating_output" : poll.state,
          progress: poll.progress || 0,
          framesDone: poll.frames_done || 0,
          framesTotal: poll.frames_total,
          fps: poll.fps,
          eta: poll.eta_seconds,
          device: poll.active_device || s.device,
          provider: poll.execution_provider || s.provider,
          skipped: poll.skipped_frames || 0,
          uncertain: poll.uncertain_frames || 0,
          message:
            poll.state === "completed"
              ? "Checking generated video…"
              : STAGE_LABELS[poll.state] || poll.state,
        }));
      }

      if (ctrl.signal.aborted) return;

      if (latest.state === "cancelled") {
        setGenState((s) => ({
          ...s,
          busy: false,
          state: "cancelled",
          message: "Generation cancelled.",
        }));
        return;
      }

      if (latest.state === "failed") {
        throw new Error(latest.error_message || "Video generation failed.");
      }

      if (!latest.output_url || !(latest.replaced_frames > 0)) {
        throw new Error("Generation finished without a valid output video.");
      }

      setGenState((s) => ({
        ...s,
        progress: 0.99,
        message: "Loading generated preview video…",
      }));
      const { data: mp4Blob } = await downloadOutput(jobId, ctrl.signal);
      if (ctrl.signal.aborted) return;

      await verifyPreview(mp4Blob, ctrl.signal);
      if (ctrl.signal.aborted) return;
      update({
        generatedVideo: mp4Blob,
        generatedJob: latest,
        generatedStart: p.start || 0,
      });

      setGenState({
        busy: false,
        jobId,
        state: "completed",
        progress: 1,
        framesDone: latest.frames_done || 0,
        framesTotal: latest.frames_total || 0,
        fps: latest.fps,
        eta: 0,
        device: latest.active_device,
        provider: latest.execution_provider,
        skipped: latest.skipped_frames || 0,
        uncertain: latest.uncertain_frames || 0,
        message: `Generated ${latest.replaced_frames}/${latest.frames_done} replaced frames (${deviceLabel(latest.active_device, latest.execution_provider)})`,
        error: "",
      });
      tell("AI face replacement preview ready");
    } catch (e) {
      if (ctrl.signal.aborted) return;
      setGenState((s) => ({
        ...s,
        busy: false,
        state: "failed",
        error: e?.message || "Video generation failed.",
        message: "",
      }));
    }
  }

  async function stopGeneration() {
    const jid = activeGenId.current;
    if (jid) {
      try {
        await cancelJob(jid, "user_requested");
        setGenState((s) => ({
          ...s,
          message: "Waiting for the render to stop…",
        }));
      } catch {
        tell(
          "Cancellation was not confirmed. Check generation progress and retry.",
        );
      }
      return;
    }
    genAbort.current?.abort();
    setGenState((s) => ({
      ...s,
      busy: false,
      state: "cancelled",
      message: "Generation cancelled.",
    }));
  }

  const setting = (key, v) => update({ settings: { ...p.settings, [key]: v } });

  const hasInvalidAssignedRef = hasTracks
    ? Object.entries(refsByTrack).some(
        ([tid, file]) =>
          file &&
          (p.multiple || tid === activeTrackId) &&
          refValidation[tid]?.valid !== true,
      )
    : currentValidation?.valid === false;

  const hasAssignedTrack = hasTracks
    ? p.multiple
      ? tracks.some((t) => Boolean(refsByTrack[t.track_id]))
      : Boolean(activeTrackId && refsByTrack[activeTrackId])
    : false;

  const canGenerate = Boolean(
    p.video &&
    p.consent &&
    p.detectionId &&
    hasTracks &&
    hasAssignedTrack &&
    !hasInvalidAssignedRef &&
    !refChecking &&
    (p.settings["Identity strength"] ?? 85) > 0 &&
    caps?.replacement_available &&
    !detState.busy &&
    !genState.busy,
  );

  const readyForReview = Boolean(
    hasTracks &&
    p.video &&
    p.consent &&
    !hasInvalidAssignedRef &&
    hasAssignedTrack &&
    !detState.busy &&
    !refChecking,
  );
  const readinessMessage = !p.video
    ? "Add a video to start"
    : !p.consent
      ? "Confirm media permission"
      : !caps
        ? caps===undefined?"Checking local engine…":"Local backend offline"
        : !caps.replacement_available
          ? "Replacement model unavailable"
          : !p.detectionId || !hasTracks
            ? "Analyze video to detect target faces"
            : !hasAssignedTrack
              ? "Assign a reference portrait to a detected face"
              : hasInvalidAssignedRef
                ? "Validate or select a reference face"
                : genState.busy
                  ? `${genState.message}${genState.framesTotal ? ` (${genState.framesDone}/${genState.framesTotal})` : ""}`
                  : p.generatedJob
                    ? `Preview ready · ${p.generatedJob.replaced_frames}/${p.generatedJob.frames_done} frames · ${p.generatedJob.audio_preserved ? "Audio preserved" : "No audio"}`
                    : "Ready to generate";

  return (
    <main className="editor">
      <div className="bar row">
        <input
          aria-label="Project name"
          maxLength="80"
          value={p.name}
          onChange={(e) => update({ name: e.target.value })}
        />
        {caps && (
          <span className="device-pill" title={caps.active_execution_provider}>
            <Cpu />
            {p.detectionBenchmark?.detection_provider || "Local analysis"}
          </span>
        )}
        <button title="Save draft" onClick={() => store(p)}>
          <Save />
          Save draft
        </button>
        <a className="btn primary" href="#export">
          Export <ArrowRight />
        </a>
      </div>
      <div className="workspace">
        <aside inert={genState.busy} className={tab === "Media" ? "shown" : ""}>
          <h3>
            <Film />
            Media inputs
          </h3>
          <Media
            video
            file={p.video}
            change={(video, meta) => {
              detAbort.current?.abort();
              refAbort.current?.abort();
              setRefChecking(false);
              genAbort.current?.abort();
              setDetState({
                busy: false,
                jobId: null,
                status: "idle",
                progress: 0,
                message: "",
                error: "",
              });
              setGenState((s) => ({
                ...s,
                busy: false,
                state: "idle",
                error: "",
                message: "",
              }));
              update({
                video,
                refs: [null, null],
                syntheticDemo: false,
                active: 0,
                consent: false,
                thumb: null,
                duration: 0,
                end: 0,
                start: 0,
                dimensions: "",
                serverVideoId: null,
                serverRefIds: {},
                tracks: [],
                frames: [],
                sceneCuts: [],
                detectionId: null,
                detectionBenchmark: null,
                generatedVideo: null,
                generatedJob: null,
                activeTrackId: null,
                refsByTrack: {},
                refValidation: {},
                ...meta,
              });
            }}
          />
          {!p.video && !p.refs.some(Boolean) && (
            <button disabled={loading} className="sample" onClick={sample}>
              {loading ? "Loading…" : "Try synthetic sample"}
            </button>
          )}
          <small>{p.dimensions}</small>

          <label className="consent">
            <input
              type="checkbox"
              checked={!!p.consent}
              onChange={(e) => update({ consent: e.target.checked })}
            />
            I have permission from everyone shown to use the video and assigned
            portraits for this AI transformation. I will not use it for fraud, deceptive impersonation or nonconsensual intimate content.
          </label>

          {p.video && (
            <div className="detect-box">
              <details className="analysis-options">
                <summary>Analysis settings</summary>
                {Object.entries({
                  device: ["auto", "cpu", "dml", "cuda"],
                  max_dim: [320, 480, 640, 960, 1280],
                  min_face: [12, 16, 24, 32, 48, 64, 96],
                  score_threshold: [0.5, 0.62, 0.7, 0.8, 0.9],
                  sample_fps: ["Adaptive", 2, 5, 8, 12, 24, 30],
                }).map(([key, opts]) => (
                  <label key={key} className="spread">
                    {
                      {
                        device: "Device",
                        max_dim: "Input edge (px)",
                        min_face: "Min face (px)",
                        score_threshold: "Confidence",
                        sample_fps: "Sample fps",
                      }[key]
                    }
                    <select
                      disabled={detState.busy}
                      value={analysisOptions[key] ?? "Adaptive"}
                      onChange={(e) =>
                        configure({
                          ...analysisOptions,
                          [key]:
                            key === "device"
                              ? e.target.value
                              : e.target.value === "Adaptive"
                                ? undefined
                                : Number(e.target.value),
                        })
                      }
                    >
                      {opts.map((o) => (
                        <option key={o}>{o}</option>
                      ))}
                    </select>
                  </label>
                ))}
                <small>
                  Uses the current trim. Reanalyzing clears previous
                  assignments.
                </small>
              </details>
              <div className="row spread">
                <button
                  className="primary analyze-btn"
                  disabled={
                    detState.busy || genState.busy || !p.consent || refChecking
                  }
                  onClick={analyzeVideo}
                >
                  <ScanFace />
                  {detState.busy
                    ? "Analyzing…"
                    : hasTracks
                      ? "Re-analyze video"
                      : "Analyze video"}
                </button>
                {detState.busy && (
                  <button className="cancel-btn" onClick={stopAnalysis}>
                    Cancel
                  </button>
                )}
              </div>
              {detState.busy && (
                <progress value={detState.progress || undefined} max={1} />
              )}
              {detState.message && (
                <small role="status" className="detect-msg">
                  {detState.message}
                </small>
              )}
              {p.detectionBenchmark?.detection_provider && !detState.busy && (
                <small>
                  Detector · {p.detectionBenchmark.detection_provider}
                </small>
              )}
              {detState.error && <p role="alert">{detState.error}</p>}
              {!p.consent && !hasTracks && (
                <small className="detect-hint">
                  Confirm permission above to run local face detection.
                </small>
              )}
            </div>
          )}

          <h4>Face mapping</h4>
          <div className="segments">
            {["Single", "Multiple"].map((t, i) => (
              <button
                key={t}
                aria-pressed={p.multiple === !!i}
                onClick={() => update({ multiple: !!i })}
              >
                {t}
              </button>
            ))}
          </div>

          {hasTracks ? (
            <>
              <p className="detect-meta">
                {tracks.length} detected track{tracks.length === 1 ? "" : "s"}
                {p.detectionBenchmark?.frames_analyzed
                  ? ` · ${p.detectionBenchmark.frames_analyzed} frames`
                  : ""}
              </p>
              <div className="faces detected-faces">
                {tracks.map((t) => {
                  const selected = activeTrackId === t.track_id;
                  const assigned = Boolean(refsByTrack[t.track_id]);
                  const uncertain =
                    t.uncertainty_score > 0.28 ||
                    (t.quality_flags && t.quality_flags.length > 0);
                  return (
                    <button
                      key={t.track_id}
                      aria-pressed={selected}
                      onClick={() => update({ activeTrackId: t.track_id })}
                      title={`${t.label} (${t.track_id}) · ${Math.round(t.confidence * 100)}% conf · ${t.appearance_count} frames`}
                    >
                      <TrackThumb blob={t.thumbBlob} alt={t.label} />
                      <span>{t.label}</span>
                      <small>{Math.round(t.confidence * 100)}%</small>
                      {assigned && <Check className="assigned-icon" />}
                      {uncertain && (
                        <AlertTriangle
                          className="warn-icon"
                          aria-label="Tracking uncertainty"
                        />
                      )}
                    </button>
                  );
                })}
              </div>
              {activeTrack && (
                <small className="track-detail">
                  {activeTrack.track_id} · {activeTrack.total_duration}s visible
                  {activeTrack.pose
                    ? ` · yaw ${Math.round(activeTrack.pose.yaw)}°`
                    : ""}
                  {activeTrack.quality_flags?.length
                    ? ` · ${activeTrack.quality_flags.join(", ").replaceAll("_", " ")}`
                    : ""}
                </small>
              )}
            </>
          ) : (
            <p className="detect-meta">
              No faces analyzed yet · Run Analyze video to detect real tracks
            </p>
          )}

          {hasTracks && (
            <>
              <h4>
                Reference for{" "}
                {activeTrack ? activeTrack.label : "analyzed track"}
              </h4>
              <Media
                key={activeTrackId || p.active}
                file={currentRefFile}
                change={(file) => {
                  refAbort.current?.abort();
                  setRefChecking(false);
                  const targetKey = activeTrackId || "slot-" + p.active;
                  const nextVal = { ...(p.refValidation || {}) };
                  const nextRefIds = { ...(p.serverRefIds || {}) };
                  delete nextVal[targetKey];
                  delete nextRefIds[targetKey];
                  if (hasTracks && activeTrackId) {
                    const nextMap = { ...refsByTrack };
                    if (file) nextMap[activeTrackId] = file;
                    else delete nextMap[activeTrackId];
                    update({
                      consent: false,
                      refsByTrack: nextMap,
                      refValidation: nextVal,
                      serverRefIds: nextRefIds,
                    });
                  } else {
                    update({
                      consent: false,
                      refs: p.refs.map((r, i) => (i === p.active ? file : r)),
                      refValidation: nextVal,
                      serverRefIds: nextRefIds,
                    });
                  }
                }}
              />

              {currentRefFile && (
                <div className="ref-validation">
                  {refChecking ? (
                    <small role="status">Validating reference portrait…</small>
                  ) : currentValidation ? (
                    <div
                      className={
                        "val-card " +
                        (currentValidation.valid === false
                          ? "val-error"
                          : currentValidation.issues?.length
                            ? "val-warn"
                            : "val-ok")
                      }
                    >
                      <div className="val-head">
                        {currentValidation.valid === false ? (
                          <XCircle />
                        ) : currentValidation.issues?.length ? (
                          <AlertTriangle />
                        ) : (
                          <CheckCircle2 />
                        )}
                        <span>
                          {currentValidation.valid === false
                            ? currentValidation.selection_required
                              ? "Choose a portrait face"
                              : "Portrait rejected"
                            : currentValidation.restored
                              ? "Saved portrait assignment"
                              : currentValidation.offline
                                ? "Validation unavailable"
                                : `Valid portrait · ${Math.round((currentValidation.quality?.score || 0) * 100)}% quality`}
                        </span>
                      </div>
                      {currentValidation.offline && p.consent && (
                        <button
                          className="sample"
                          onClick={() =>
                            runReferenceValidation(
                              currentRefFile,
                              activeTrackId,
                            )
                          }
                        >
                          Retry portrait analysis
                        </button>
                      )}
                      {currentValidation.face_count > 1 && (
                        <PortraitChoice
                          file={currentRefFile}
                          analysis={currentValidation}
                          choose={(index) =>
                            runReferenceValidation(
                              currentRefFile,
                              activeTrackId || "slot-" + p.active,
                              p.consent,
                              index,
                              currentValidation.media_id,
                            )
                          }
                          disabled={!p.consent}
                        />
                      )}
                      {currentValidation.quality?.face_width > 0 && (
                        <small>
                          {currentValidation.quality.face_width}×
                          {currentValidation.quality.face_height}px
                          {currentValidation.quality.landmarks_detected
                            ? ` · ${currentValidation.quality.dense_landmark_count} landmarks`
                            : ""}
                          {currentValidation.quality.pose
                            ? ` · yaw ${Math.round(currentValidation.quality.pose.yaw)}°`
                            : ""}
                        </small>
                      )}
                      {(currentValidation.issues || []).map((iss, idx) => (
                        <small key={idx} className="val-issue">
                          {iss.message}
                        </small>
                      ))}
                    </div>
                  ) : (
                    p.consent && (
                      <button
                        className="sample"
                        onClick={() =>
                          runReferenceValidation(
                            currentRefFile,
                            activeTrackId || "slot-" + p.active,
                            true,
                          )
                        }
                      >
                        Validate reference portrait
                      </button>
                    )
                  )}
                </div>
              )}
            </>
          )}
          <p>
            Save draft uses this browser. Analysis sends authorized media to the
            local API. <a href="#responsible">Responsible use</a>
          </p>
        </aside>
        <div className="center">
          <Player {...{ p, update, tab, tell }} />
        </div>
        <aside className={tab === "Settings" ? "shown" : ""}>
          <h3>
            <SlidersHorizontal />
            Transformation
          </h3>
          <p className="engine-status">
            {caps?.replacement_available
              ? "GHOST 1.0 · 256 px · Noncommercial research only"
              : caps===undefined?"Checking replacement engine…":"Replacement engine offline"}
          </p>
          <label className="spread">
            Render device
            <select
              disabled={genState.busy}
              value={renderDevice}
              onChange={(e) => setRenderDevice(e.target.value)}
            >
              <option value="">Server default</option>
              <option value="cpu">CPU</option>
              {caps?.dml_runtime_verified && (
                <option value="dml">DirectML</option>
              )}
              {caps?.cuda_runtime_verified && (
                <option value="cuda">CUDA</option>
              )}
            </select>
          </label>
          {(p.settings["Identity strength"] ?? 85) === 0 && (
            <small>Increase identity strength to generate a video.</small>
          )}
          <label className="spread">
            Quality preset
            <select disabled={genState.busy || !isFieldSupported("Quality preset")} value={preset} onChange={e=>setting("Quality preset",e.target.value)}>
              <option value="fast">Fast</option><option value="balanced">Balanced</option><option value="high">High Quality</option>
            </select>
          </label>
          <label className="spread">
            Occlusion protection
            <select disabled={genState.busy || !isFieldSupported("Occlusion protection")} value={p.settings["Occlusion protection"] ?? "enhanced"} onChange={e=>setting("Occlusion protection",e.target.value)}>
              <option value="standard">Contrast</option><option value="enhanced">Contrast + motion</option>
            </select>
          </label>
          <small>Check hands and glasses in preview. Similar skin tones can hide an obstruction.</small>
          {preset==="high" && <small>Optional detail recovery checks identity on every enhanced face and takes longer.</small>}
          {Object.entries(sliders).map(([key, [def, tip]]) => {
            const supported = isFieldSupported(key);
            const backendKey = SETTING_FIELDS[key]?.[0];
            const reason = unsupportedMap[backendKey] || "";
            return (
              <label
                key={key}
                className={"slider" + (supported ? "" : " unsupported-ctrl")}
                title={supported ? tip : reason || "Unavailable with this engine"}
              >
                <span className="spread">
                  <span>
                    {key}
                    {!supported && (
                      <small className="tag-unavail">Unavailable</small>
                    )}
                  </span>
                  <b>{supported ? (p.settings[key] ?? def) + "%" : "—"}</b>
                </span>
                <input
                  type="range"
                  disabled={!supported}
                  value={p.settings[key] ?? def}
                  onChange={(e) => setting(key, +e.target.value)}
                />
              </label>
            );
          })}
          {preset==="high" && (p.settings["Face restoration"] ?? true) && (
            <label className="slider">
              <span className="spread">Restoration strength <b>{p.settings["Restoration strength"] ?? 45}%</b></span>
              <input type="range" disabled={!isFieldSupported("Restoration strength")} value={p.settings["Restoration strength"] ?? 45} onChange={e=>setting("Restoration strength",+e.target.value)} />
            </label>
          )}
          {["Lighting correction", ...(preset==="high"?["Face restoration"]:[]), "Flicker reduction"].map(
            (k) => {
              const supported = isFieldSupported(k);
              const backendKey = SETTING_FIELDS[k]?.[0];
              return (
                <Toggle
                  key={k}
                  label={k}
                  disabled={!supported}
                  note={unsupportedMap[backendKey] || ""}
                  value={p.settings[k] ?? true}
                  set={(v) => setting(k, v)}
                />
              );
            },
          )}

          {genState.state === "cancelled" && (
            <small role="status">Generation cancelled</small>
          )}
          {(genState.busy ||
            genState.error ||
            genState.state === "completed") && (
            <div className="gen-panel">
              <h4>Generation status</h4>
              {genState.busy && (
                <>
                  <small role="status">{genState.message}</small>
                  <progress value={genState.progress} max={1} />
                  <small className="detect-meta">
                    {genState.framesTotal
                      ? `${genState.framesDone}/${genState.framesTotal} frames`
                      : "Initializing…"}
                    {genState.fps ? ` · ${genState.fps} fps` : ""}
                    {genState.eta != null ? ` · ~${genState.eta}s left` : ""}
                  </small>
                  <small className="detect-meta">
                    {genState.provider
                      ? deviceLabel(genState.device, genState.provider)
                      : "Waiting for model initialization"}
                  </small>
                  <button
                    className="cancel-btn"
                    disabled={
                      !genState.jobId || genState.state === "validating_output"
                    }
                    onClick={stopGeneration}
                  >
                    Cancel generation
                  </button>
                </>
              )}
              {genState.error && (
                <>
                  <p role="alert">{genState.error}</p>
                  <button
                    className="sample"
                    disabled={!canGenerate}
                    onClick={generateVideo}
                  >
                    Retry generation
                  </button>
                </>
              )}
              {!genState.busy &&
                genState.state === "completed" &&
                p.generatedJob && (
                  <div className="val-card val-ok">
                    <div className="val-head">
                      <CheckCircle2 />
                      <span>Preview generated</span>
                    </div>
                    {!!p.generatedJob.benchmark?.restoration_rejected && <small>Restoration withheld on {p.generatedJob.benchmark.restoration_rejected} face crops after quality checks.</small>}
                    {!!p.generatedJob.skipped_frames && <small>Review skipped frames. Original footage remains visible.</small>}
                    <small>
                      {p.generatedJob.replaced_frames}/
                      {p.generatedJob.frames_done} frames replaced
                      {p.generatedJob.skipped_frames
                        ? ` · ${p.generatedJob.skipped_frames} skipped`
                        : ""}
                    </small>
                    <small>
                      {deviceLabel(
                        p.generatedJob.active_device,
                        p.generatedJob.execution_provider,
                      )}
                      {p.generatedJob.fps ? ` · ${p.generatedJob.fps} fps` : ""}
                      {p.generatedJob.audio_preserved
                        ? " · Audio preserved"
                        : ""}
                    </small>
                  </div>
                )}
            </div>
          )}
        </aside>
      </div>
      <div className="mobiletabs segments">
        {["Media", "Settings", "Timeline"].map((t) => (
          <button key={t} aria-pressed={tab === t} onClick={() => choose(t)}>
            {t}
          </button>
        ))}
      </div>
      <div className="run row">
        <small role="status">{readinessMessage}</small>
        {p.generatedVideo && (
          <button
            onClick={() =>
              triggerDownload(
                p.generatedVideo,
                `${(p.name || "morphix").replace(/[^a-zA-Z0-9_-]+/g, "-")}-ai-preview.mp4`,
              )
            }
          >
            <Download />
            Download preview
          </button>
        )}
        <button
          disabled={!readyForReview || genState.busy}
          onClick={() =>
            modal(
              <CopyAction
                p={p}
                stages={stages}
                modal={modal}
                done={() => (location.hash = "export")}
              />,
            )
          }
        >
          Save server copy
        </button>
        {genState.busy ? (
          <button className="cancel-btn" onClick={stopGeneration}>
            Cancel generation
          </button>
        ) : (
          <button
            className="primary"
            disabled={!canGenerate}
            onClick={generateVideo}
          >
            <Sparkles />
            Generate Video
          </button>
        )}
      </div>
    </main>
  );
}

const choices = {
  Resolution: ["Original", "720p", "1080p", "4K"],
  "Frame rate": ["Original", "24 fps", "25 fps", "30 fps", "60 fps"],
  Format: ["MP4", "WebM", "MOV"],
  Quality: ["High", "Standard", "Maximum"],
  "Aspect ratio": ["Original", "16:9", "9:16", "1:1"],
};

function PortraitChoice({ file, analysis, choose, disabled }) {
  const src = useURL(file);
  return (
    <div className="portrait-choices">
      {analysis.faces.map((face, i) => {
        const [x, y, w, h] = face.bbox_norm;
        return (
          <button
            key={i}
            disabled={disabled}
            title={"Choose reference face " + (i + 1)}
            aria-pressed={analysis.face_index === i}
            onClick={() => choose(i)}
          >
            <span
              style={{
                position: "relative",
                overflow: "hidden",
                width: 52,
                height: 52,
                display: "block",
              }}
            >
              <img
                alt=""
                src={src}
                style={{
                  position: "absolute",
                  width: 100 / w + "%",
                  height: 100 / h + "%",
                  left: (-100 * x) / w + "%",
                  top: (-100 * y) / h + "%",
                  maxWidth: "none",
                }}
              />
            </span>
            {i + 1}
          </button>
        );
      })}
    </div>
  );
}
export function Export({ p, update, store }) {
  const change = (key, v) => update({ output: { ...p.output, [key]: v } });
  const hasPreview = Boolean(p.generatedVideo);
  const sizeText = hasPreview
    ? `${(p.generatedVideo.size / 1048576).toFixed(2)} MB (MP4 · H.264${p.generatedJob?.audio_preserved ? " + AAC audio" : ""})`
    : "Unavailable until Generate Video completes";

  return (
    <main className="page narrow">
      <div className="eyebrow">Output settings</div>
      <h2>Export Studio</h2>
      <p>
        {p.name} · {p.dimensions || "No video loaded"}
      </p>
      {Object.entries(choices).map(([key, values]) => (
        <label className="spread" key={key}>
          {key}
          <select
            value={p.output[key] || values[0]}
            onChange={(e) => change(key, e.target.value)}
          >
            {values.map((v) => (
              <option key={v}>{v}</option>
            ))}
          </select>
        </label>
      ))}
      <Toggle
        label="Preserve original audio"
        value={p.output.audio ?? true}
        set={(v) => change("audio", v)}
      />
      <label className="spread">
        AI-generated content label (mandatory)
        <input type="checkbox" checked disabled />
      </label>
      <p>
        Preview file size — {sizeText}
        <br />
        {hasPreview
          ? "Preview MP4 includes visible AI-generated content disclosure and container metadata."
          : "Run Generate Video in AI Studio to render a downloadable MP4 preview."}
      </p>
      <div className="row">
        <a href="#studio">Back to studio</a>
        <button onClick={() => store(p)}>
          <Save />
          Save draft
        </button>
        <button
          className="primary"
          disabled={!hasPreview}
          onClick={() =>
            triggerDownload(
              p.generatedVideo,
              `${(p.name || "morphix").replace(/[^a-zA-Z0-9_-]+/g, "-")}-ai-preview.mp4`,
            )
          }
        >
          <Download />
          Download preview
        </button>
      </div>
    </main>
  );
}
