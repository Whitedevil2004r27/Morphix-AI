import * as delivery from "./src/api/exports";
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
import {
  request,
  capabilities,
  estimateProcessing,
  health,
} from "./src/api/client";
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
  mapOutputToBackend,
  snapshot,
  patchProject,
} from "./src/api/projects";

import { Processing, TimingBreakdown } from "./src/StudioTools";
import {
  deviceLabel,
  formatLiveProgress,
  formatStage,
  summarizeEstimate,
} from "./src/processingTelemetry";
import {
  buildStudioStatusViewModel,
  canRequestStudioEstimate,
  canRunStudioProcessing,
  createPendingRecoveryTracker,
  createRequestGuard,
  dispatchPendingRecovery,
  loadStudioStatus,
  runStudioSubmissionRecovery,
} from "./src/serverStatus";

export function useURL(file) {
  const [url, set] = useState();
  useEffect(() => {
    let src = file ? URL.createObjectURL(file) : undefined;
    set({ file, src });
    return () => {
      if (src) URL.revokeObjectURL(src);
    };
  }, [file]);
  return url?.file === file ? url?.src : undefined;
}

function TrackThumb({ blob, alt }) {
  const src = useURL(blob);
  return src ? <img src={src} alt={alt} /> : <ScanFace />;
}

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

function PreviewDownload({ p, update, onError }) {
  const [busy, setBusy] = useState(false);
  const controller = useRef(null);
  useEffect(
    () => () => controller.current?.abort(),
    [p.generatedJob?.id, p.generatedVideo],
  );
  async function download() {
    if (busy) return;
    const ctrl = new AbortController();
    controller.current = ctrl;
    setBusy(true);
    try {
      // A fresh authorized transfer also rechecks file integrity.
      const { data } = await downloadOutput(p.generatedJob.id, ctrl.signal);
      if (!ctrl.signal.aborted)
        triggerDownload(
          data,
          (p.name || "morphix").replace(/[^a-zA-Z0-9_-]+/g, "-") +
            "-ai-preview.mp4",
        );
    } catch (e) {
      if (ctrl.signal.aborted) return;
      if ([401, 403, 404, 409, 410].includes(e.status))
        update({ generatedVideo: null, generatedJob: null, reviewed: false });
      onError("Download unavailable. Check local access and retention.");
    } finally {
      if (!ctrl.signal.aborted) setBusy(false);
    }
  }
  return (
    <button disabled={busy} onClick={download}>
      <Download />
      Download preview
    </button>
  );
}

function Media({ file, video = false, change, thumb, disabled, dirty,limit }) {
  const maxBytes=limit??(video?500:20)*1048576;
  const src = useURL(file),
    [error, warn] = useState(""),
    [busy, load] = useState(false),
    [over, drag] = useState(false),
    input = useRef(),
    token = useRef(0);
  useEffect(
    () => () => {
      token.current++;
    },
    [file],
  );
  async function validate(f) {
    if (
      !f ||
      disabled ||
      (file &&
        dirty &&
        !window.confirm("Replace this media and discard unsaved edits?"))
    )
      return;
    const key = ++token.current;
    warn("");
    load(true);
    let url = URL.createObjectURL(f),
      el;

    try {
      if (
        !(
          video
            ? ["video/mp4", "video/webm", "video/quicktime"]
            : ["image/jpeg", "image/png", "image/webp"]
        ).includes(f.type) ||
        !f.size ||
        !(video ? /\.(mp4|webm|mov)$/i : /\.(jpe?g|png|webp)$/i).test(f.name) ||
        /[\\/:\x00-\x1f]/.test(f.name)
      )
        throw Error("Choose a supported, non-empty file.");
      if (f.size > maxBytes)
        throw Error("File exceeds the size limit.");
      el = document.createElement(video ? "video" : "img");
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
        const scale = Math.min(360 / el.videoWidth, 360 / el.videoHeight);
        c.width = Math.max(1, Math.round(el.videoWidth * scale));
        c.height = Math.max(1, Math.round(el.videoHeight * scale));
        c.getContext("2d").drawImage(el, 0, 0, c.width, c.height);
        change(f, {
          thumb: c.toDataURL("image/jpeg"),
          end: el.duration,
          start: 0,
          duration: el.duration,
          dimensions: el.videoWidth + " × " + el.videoHeight,
        });
        c.width = c.height = 0;
      } else change(f);
    } catch (e) {
      if (key === token.current)
        warn(
          e?.message ||
            "Cannot preview this file. Try a different codec or file.",
        );
    } finally {
      if (el) {
        el.onerror = el.onload = el.onloadeddata = null;
        el.removeAttribute("src");
        if (video) el.load();
      }
      URL.revokeObjectURL(url);
      if (key === token.current) load(false);
    }
  }
  return (
    <div className="media">
      <input
        hidden
        disabled={disabled}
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
        disabled={disabled}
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
            {video && !thumb ? (
              <video muted preload="metadata" src={src} />
            ) : (
              <img alt="" src={video ? thumb : src} />
            )}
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
            {video ? "Choose or drop a video" : "Add reference face"}
            <small>
              {video ? "MP4, MOV, WebM" : "JPG, PNG, WebP"} · {maxBytes%1048576===0 ? maxBytes/1048576+" MiB" : maxBytes.toLocaleString()+" bytes"}
            </small>
          </>
        )}
      </button>
      {file && (
        <button
          disabled={disabled}
          className="remove"
          onClick={() => {
            if (
              dirty &&
              !window.confirm("Remove media and discard unsaved edits?")
            )
              return;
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
  "Expression preservation": [
    95,
    "Protect eyelids during blinks and lips during speech",
  ],
  "Skin tone blending": [70, "Match the surrounding skin"],
  "Facial detail enhancement": [
    55,
    "Retain fine texture from the original frame",
  ],
  "Motion consistency": [90, "Stabilize motion between frames"],
  "Edge blending": [75, "Soften the face boundary"],
};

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

export default function Studio({
  p,
  update,
  modal,
  store,
  tell,
  saveState,
  travel,
  canUndo,
  canRedo,playhead,
}) {
  const dirty = /saving|unsaved|failed|unavailable/i.test(saveState);
  const [tab, choose] = useState("Media"),
    [loading, busy] = useState(false),
    [studioSnap, setStudioSnap] = useState(null),
    [studioChecking, setStudioChecking] = useState(true),
    [detState, setDetState] = useState({
      busy: false,
      jobId: null,
      status: "idle",
      progress: 0,
      stale: false,
      message: "",
      error: "",
    }),
    [genState, setGenState] = useState({
      busy: false,
      jobId: null,
      state: "idle",
      progress: null,
      framesDone: null,
      framesTotal: null,
      fps: null,
      eta: null,
      device: null,
      provider: null,
      skipped: 0,
      replaced: 0,
      elapsed: null,
      uncertain: 0,
      stale: false,
      cancelling: false,
      updated: 0,
      message: "",
      error: "",
    }),
    [refChecking, setRefChecking] = useState(false);

  const detAbort = useRef(null);
  const refAbort = useRef(null);
  const genAbort = useRef(null);
  const activeJobId = useRef(null);
  const estimateSeq = useRef(0);
  const genRunSeq = useRef(0);
  useEffect(() => {
    if (!detState.busy || detState.stale) return;
    const timer = setTimeout(
      () => setDetState((s) => ({ ...s, stale: true })),
      5000,
    );
    return () => clearTimeout(timer);
  }, [
    detState.busy,
    detState.status,
    detState.progress,
    detState.message,
    detState.stale,
  ]);
  const activeGenId = useRef(null);
  const analyzing = useRef(false);
  const submitting = useRef(false);
  const recoveringSubmission = useRef(false);
  const activeDraftIdRef = useRef(p.id);
  activeDraftIdRef.current = p.id;
  const genBusyRef = useRef(genState.busy);
  genBusyRef.current = genState.busy;
  const cancelSent = useRef(false);
  useEffect(() => {
    if (!genState.busy || genState.stale) return;
    const t = setTimeout(
      () => setGenState((s) => ({ ...s, stale: true })),
      5000,
    );
    return () => clearTimeout(t);
  }, [genState.busy, genState.stale, genState.updated]);
  function recoverSubmission() {
    return runStudioSubmissionRecovery({
      projectId: p.submittingProject,
      draftId: p.id,
      getLiveState: () => ({
        ...studioStatusRef.current,
        draftId: activeDraftIdRef.current,
        submitting: submitting.current,
        recovering: recoveringSubmission.current,
        genBusy: genBusyRef.current,
      }),
      setRecovering: (v) => {
        recoveringSubmission.current = v;
      },
      setAbortController: (c) => {
        genAbort.current = c;
      },
      getAbortController: () => genAbort.current,
      fetchWorkspace: (signal) => request("/workspace", { signal }),
      onStart: () =>
        setGenState((s) => ({
          ...s,
          busy: true,
          error: "",
          message: "Finding submitted job…",
        })),
      onResumeJob: (jobId) => generateVideo(jobId),
      onUnconfirmed: () =>
        setGenState((s) => ({
          ...s,
          busy: false,
          error: "Submission unconfirmed. Check Processing and reconnect.",
        })),
      onBlocked: (snap) =>
        tell(
          snap?.status === "control_plane"
            ? "Control plane connected. Use the full local backend to recover submitted jobs."
            : "Local backend unavailable. Your pending job information is preserved.",
        ),
    });
  }
  const renderDevice = p.device || "auto";
  const [uploadRatio, uploading] = useState(null);
  const [connection, reconnect] = useState(0);
  const studioGuardRef = useRef(null);
  if (!studioGuardRef.current) studioGuardRef.current = createRequestGuard();
  const recoveryTrackerRef = useRef(null);
  if (!recoveryTrackerRef.current) {
    recoveryTrackerRef.current = createPendingRecoveryTracker();
  }
  const studioStatusRef = useRef({
    snapshot: studioSnap,
    checking: studioChecking,
    mounted: true,
  });
  studioStatusRef.current.snapshot = studioSnap;
  studioStatusRef.current.checking = studioChecking;

  const caps =
    studioChecking && !studioSnap
      ? undefined
      : (studioSnap?.capabilities ?? null);

  useEffect(() => {
    const req = studioGuardRef.current.next();
    setStudioChecking(true);
    loadStudioStatus({
      signal: req.signal,
      fetchHealth: health,
      fetchCapabilities: capabilities,
    }).then((next) => {
      if (!req.isCurrent() || next.aborted) return;
      setStudioSnap(next);
      setStudioChecking(false);
    });
    return () => studioGuardRef.current.cancel();
  }, [connection]);

  useEffect(() => {
    dispatchPendingRecovery({
      tracker: recoveryTrackerRef.current,
      snapshot: studioSnap,
      draft: p,
      checking: studioChecking,
      activeDetection: Boolean(
        analyzing.current || detAbort.current || detState.busy,
      ),
      activeGeneration: Boolean(
        submitting.current ||
          recoveringSubmission.current ||
          genAbort.current ||
          genState.busy,
      ),
      onAnalyze: (resumeId) => analyzeVideo(resumeId),
      onGenerate: (resumeId) => generateVideo(resumeId),
      onRecoverSubmission: () => recoverSubmission(),
    });
  }, [
    studioSnap,
    studioChecking,
    p.id,
    p.pendingDetection,
    p.pendingScan,
    p.pendingGeneration,
    p.submittingProject,
  ]);

  useEffect(
    () => () => {
      studioStatusRef.current.mounted = false;
      studioGuardRef.current.cancel();
      detAbort.current?.abort();
      refAbort.current?.abort();
      genAbort.current?.abort();
    },
    [],
  );

  const tracks = p.tracks || [];
  const refsByTrack = p.refsByTrack || {};
  const refValidation = p.refValidation || {};
  const hasTracks = tracks.length > 0;
  const activeTrack = tracks.find((t) => t.track_id === p.activeTrackId);
  const activeTrackId = activeTrack?.track_id || null;
  const currentRefFile = hasTracks
    ? refsByTrack[activeTrackId] || null
    : p.refs?.[p.active] || null;
  const currentValidation = activeTrackId
    ? refValidation[activeTrackId] || null
    : refValidation["slot-" + p.active] || null;

  const preset = p.settings["Quality preset"] ?? "balanced";
  const model = p.settings["Face model"] ?? "ghost_1_256";
  const native512 = model === "simswap_unofficial_512";
  const has512 = caps?.models?.simswap_unofficial_512?.verified &&
    caps?.models?.arcface_converter_simswap?.verified;
  const [timeEstimate, setTimeEstimate] = useState(null);
  const clipDuration = Math.max(
    0.5,
    (p.end ?? p.duration ?? 6) - (p.start ?? 0),
  );
  const [w, h] = String(p.dimensions || "")
    .split(/\s*[×x]\s*/)
    .map(Number);
  const estWidth = w || p.videoMeta?.width || p.meta?.width || 1280;
  const estHeight = h || p.videoMeta?.height || p.meta?.height || 720;
  const estFps = p.sourceFps || p.videoMeta?.fps || p.meta?.fps || 24;
  const estFaces = Math.max(
    1,
    p.multiple ? Object.values(refsByTrack).filter(Boolean).length : 1,
  );
  const studioVm = buildStudioStatusViewModel(studioSnap, {
    checking: studioChecking,
    native512,
    has512,
  });
  const canEstimate = canRequestStudioEstimate(studioSnap, {
    checking: studioChecking,
    native512,
    hasVideo: Boolean(p.video || p.serverVideoId),
    genBusy: genState.busy,
    hasGeneratedJob: Boolean(p.generatedJob),
  });
  useEffect(() => {
    const seq = ++estimateSeq.current;
    setTimeEstimate(null);
    if (!canEstimate) {
      return undefined;
    }
    const ctrl = new AbortController();
    const timer = setTimeout(() => {
      if (
        ctrl.signal.aborted ||
        !studioStatusRef.current.mounted ||
        !canRunStudioProcessing(studioStatusRef.current.snapshot, {
          checking: studioStatusRef.current.checking,
        })
      ) {
        return;
      }
      estimateProcessing(
        {
          duration_seconds: clipDuration,
          width: estWidth,
          height: estHeight,
          source_fps: estFps,
          selected_faces: estFaces,
          quality_preset: preset,
          device: p.device || "auto",
        },
        ctrl.signal,
      )
        .then(({ data }) => {
          if (
            !ctrl.signal.aborted &&
            studioStatusRef.current.mounted &&
            estimateSeq.current === seq &&
            canRunStudioProcessing(studioStatusRef.current.snapshot, {
              checking: studioStatusRef.current.checking,
            })
          ) {
            setTimeEstimate(data);
          }
        })
        .catch(() => {});
    }, 180);
    return () => {
      clearTimeout(timer);
      ctrl.abort();
    };
  }, [
    canEstimate,
    p.video,
    p.serverVideoId,
    p.start,
    p.end,
    clipDuration,
    estWidth,
    estHeight,
    estFps,
    estFaces,
    p.multiple,
    activeTrackId,
    p.detectionId,
    hasTracks,
    preset,
    native512,
    p.device,
    genState.busy,
    p.generatedJob,
  ]);
  const estimateSummary = summarizeEstimate(timeEstimate, {
    detectionDone: Boolean(p.detectionId && hasTracks),
    includeExport: false,
  });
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
  async function analyzeVideo(resume = null) {
    if (
      !canRunStudioProcessing(studioStatusRef.current.snapshot, {
        checking: studioStatusRef.current.checking,
      })
    ) {
      tell(
        studioStatusRef.current.snapshot?.status === "control_plane"
          ? "Control plane connected. Use the full local backend for face analysis."
          : "Local backend unavailable. Browser drafts are unaffected.",
      );
      return;
    }
    if (
      !p.video ||
      analyzing.current ||
      detState.busy ||
      submitting.current ||
      recoveringSubmission.current ||
      genState.busy ||
      (!resume &&
        (p.pendingGeneration || p.pendingDetection || p.submittingProject))
    )
      return;
    if (!p.consent && !resume && !p.pendingScan) {
      tell("Confirm media permission before analyzing video.");
      return;
    }
    const draftId = p.id;
    analyzing.current = true;
    detAbort.current?.abort();
    const ctrl = new AbortController();
    detAbort.current = ctrl;
    const isStale = () =>
      ctrl.signal.aborted ||
      !studioStatusRef.current.mounted ||
      activeDraftIdRef.current !== draftId;
    activeJobId.current = null;
    setDetState({
      busy: true,
      jobId: null,
      status: "uploading",
      progress: 0,
      stale: false,
      message: resume || p.pendingScan ? "Reconnecting to analysis…" : "Uploading video to local engine…",
      error: "",
    });
    try {
      let uploaded = { id: p.serverVideoId };
      if (!uploaded.id) {
        const result = await upload(
          p.video,
          "video",
          true,
          ctrl.signal,
          uploading,
        );
        uploaded = result.data;
        uploading(null);
        if (isStale()) return;
        update({ serverVideoId: uploaded.id, sourceFps: uploaded.fps });
      }
      setDetState((s) => ({
        ...s,
        status: "queued",
        progress: 0,
        stale: false,
        message: "Starting face detection and tracking…",
      }));
      // A lost POST response must never result in another scan on reload.
      if(!resume){
        let previous=[];
        if(p.serverVideoId){
          const {data}=await request("/workspace",{signal:ctrl.signal});
          if(isStale())return;
          previous=data.jobs.filter(j=>j.kind==="detections" && j.video_id===uploaded.id).map(j=>j.id);
        }
        if(p.pendingScan){
          const matches=previous.filter(id=>!p.pendingScan.includes(id));
          if(matches.length!==1) {
            setDetState(s=>({...s,busy:false,message:"",error:"Analysis unconfirmed. Check Processing before reconnecting."}));
            return;
          }
          resume=matches[0];
        }else{
          const checkpoint=update({pendingScan:previous});
          if(!checkpoint || !(await store(checkpoint,true)))throw Error("Save the draft before analyzing.");
          if(isStale())return;
        }
      }
      const { data: created } = resume
        ? await getDetection(resume, {
            includeFrames: false,
            signal: ctrl.signal,
          })
        : await startDetection(
            {
              video_id: uploaded.id,
              consent: true,
              start: p.start,
              end: p.end || undefined,
              ...analysisOptions,
            },
            ctrl.signal,
          );
      if (isStale()) return;
      const jobId = created.id;
      if (!jobId || (created.video_id && created.video_id!==uploaded.id) || (resume && resume !== jobId))
        throw Error("Unexpected analysis response.");
      activeJobId.current = jobId;
      update({
        pendingScan:null,pendingDetection: jobId,
        generatedVideo: null,
        generatedJob: null,
      });
      setDetState((s) => ({ ...s, jobId, status: created.state, stale: false }));

      let latest = created;
      while (!isStale() && !ended.has(latest.state)) {
        await new Promise((r) => setTimeout(r, 250));
        if (isStale()) break;
        const { data: poll } = await getDetection(jobId, {
          includeFrames: false,
          signal: ctrl.signal,
        });
        if (isStale() || activeJobId.current !== jobId) return;
        if (poll.id !== jobId) throw Error("Unexpected analysis response.");
        latest = poll;
        const pct = poll.progress ?? 0;
        const label = [
          poll.message || formatStage(poll.state),
          poll.source_time != null ? poll.source_time.toFixed(2) + " s" : null,
        ]
          .filter(Boolean)
          .join(" · ");
        setDetState((s) => ({
          ...s,
          status: poll.state,
          stale: s.status === poll.state && s.progress === pct && s.message === label && s.stale,
          progress: pct,
          message: label,
        }));
      }

      if (isStale()) return;

      if (latest.state === "cancelled") {
        update({ pendingDetection: null });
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

      if (latest.state !== "completed") {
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

      if (isStale()) return;
      const nextRefsByTrack = {};
      update({
        serverVideoId: uploaded.id,
        serverRefIds: {},
        refValidation: {},
        tracks: enrichedTracks,
        frames: full.frames || [],
        sceneCuts: full.scene_cuts || [],
        detectionId: jobId,
        detectionBenchmark: full.benchmark || null,
        activeTrackId: null,
        pendingDetection: null,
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
    } catch (e) {
      if (
        ctrl.signal.aborted ||
        !studioStatusRef.current.mounted ||
        activeDraftIdRef.current !== draftId
      )
        return;
      uploading(null);
      if (e.status === 404)
        update({
          pendingScan:null,pendingDetection: null,
          serverVideoId: null,
          tracks: [],
          detectionId: null,
          frames: [],
          refsByTrack: {},
          refValidation: {},
          serverRefIds: {},
        });
      else if (e.status!==0 && !(e.status>=500)) update({pendingScan:null,pendingDetection:null});
      setDetState({
        busy: false,
        jobId: activeJobId.current,
        status: "failed",
        progress: 0,
        message: "",
        error: e?.message || "Unable to analyze video.",
      });
    } finally {
      if (detAbort.current === ctrl) {
        detAbort.current = null;
        analyzing.current = false;
      }
    }
  }

  async function stopAnalysis() {
    const jid = activeJobId.current;
    if (jid) {
      setDetState((s) => ({ ...s, cancelling: true }));
      try {
        await cancelDetection(jid, "user_requested");
      } catch {
        setDetState((s) => ({ ...s, cancelling: false }));
        tell("Cancellation not confirmed. Check Processing and retry.");
      }
      return;
    }
  }

  async function runReferenceValidation(
    file,
    targetKey,
    consentOk = p.consent,
    faceIndex,
    priorId,
  ) {
    if (!file || !consentOk) return;
    if (
      !canRunStudioProcessing(studioStatusRef.current.snapshot, {
        checking: studioStatusRef.current.checking,
      })
    ) {
      tell(
        studioStatusRef.current.snapshot?.status === "control_plane"
          ? "Control plane connected. Use the full local backend for portrait validation."
          : "Local backend unavailable. Browser drafts are unaffected.",
      );
      return;
    }
    refAbort.current?.abort();
    const ctrl = new AbortController();
    refAbort.current = ctrl;
    setRefChecking(true);
    try {
      const { data: uploaded } = priorId
        ? { data: { id: priorId } }
        : await upload(file, "reference", true, ctrl.signal, uploading);
      uploading(null);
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
      if (!ctrl.signal.aborted) {
        setRefChecking(false);
        uploading(null);
      }
    }
  }

  async function generateVideo(resume = null) {
    if (
      !canRunStudioProcessing(studioStatusRef.current.snapshot, {
        checking: studioStatusRef.current.checking,
      })
    ) {
      tell(
        studioStatusRef.current.snapshot?.status === "control_plane"
          ? "Control plane connected. Use the full local backend for AI generation."
          : "Local backend unavailable. Your browser draft is unaffected.",
      );
      return;
    }
    if (
      submitting.current ||
      recoveringSubmission.current ||
      (!resume && (p.pendingGeneration || p.submittingProject))
    )
      return;
    if (!resume && !canGenerate) {
      tell("Check your assignment and confirm permission in Media.");
      return;
    }
    if (!resume && p.generatedJob) {
      tell("This preview is current. Open Export to change compression.");
      return;
    }
    if (!resume) {
      const selected = tracks.filter(
        (t) =>
          refsByTrack[t.track_id] &&
          (p.multiple || t.track_id === activeTrackId),
      );
      const summary = selected
        .map((t) => t.label + " → " + refsByTrack[t.track_id].name)
        .join("\n");
      if (
        !selected.length ||
        !window.confirm(
          "Authorize AI generation?\n\n" +
            summary +
            "\n\nI have permission from everyone depicted to transform this video using these assignments.",
        )
      )
        return;
    }
    const draftId = p.id;
    const runSeq = ++genRunSeq.current;
    submitting.current = true;
    cancelSent.current = false;
    genAbort.current?.abort();
    const ctrl = new AbortController();
    genAbort.current = ctrl;
    const isStale = () =>
      ctrl.signal.aborted ||
      genRunSeq.current !== runSeq ||
      !studioStatusRef.current.mounted ||
      activeDraftIdRef.current !== draftId;
    activeGenId.current = resume;
    update({ generatedVideo: null, generatedJob: null });
    setGenState({
      busy: true,
      jobId: null,
      state: "validating",
      progress: null,
      framesDone: null,
      framesTotal: null,
      fps: null,
      eta: null,
      device: null,
      provider: null,
      skipped: 0,
      replaced: 0,
      elapsed: null,
      uncertain: 0,
      stale: false,
      cancelling: false,
      updated: performance.now(),
      message: resume
        ? "Reconnecting to generation…"
        : "Preparing authorized project snapshot…",
      error: "",
    });

    try {
      const { data: savedProj } = resume
        ? { data: { id: p.serverProjectId } }
        : await snapshot(p, ctrl.signal, {
            reuseUploaded: Boolean(p.serverVideoId),
          });
      if (isStale()) return;
      if (!resume) {
        // Commit the unique immutable snapshot ID before a POST can become ambiguous.
        const checkpoint = update({
          submittingProject: savedProj.id,
          serverProjectId: savedProj.id,
        });
        if (!checkpoint || !(await store(checkpoint, true)))
          throw Error("Save the draft before starting generation.");
        if (isStale()) return;
      }
      const { data: created } = resume
        ? await getJob(resume, ctrl.signal)
        : await submitJob(
            {
              project_id: savedProj.id,
              device: renderDevice || undefined,
              detection_id: p.detectionId,
              consent: true,
              settings: mapSettingsToBackend(p.settings),
            },
            ctrl.signal,
          );
      if (isStale()) return;
      const jobId = created.id;
      if (
        !jobId ||
        (resume && jobId !== resume) ||
        (savedProj.id && created.project_id !== savedProj.id)
      )
        throw Error("Generation does not match this draft.");
      if (isStale()) return;
      activeGenId.current = jobId;
      update({
        submittingProject: null,
        pendingGeneration: jobId,
        serverProjectId: savedProj.id,
      });
      setGenState((s) => ({
        ...s,
        jobId,
        stale: false,
        updated: performance.now(),
        state:
          created.state === "completed" ? "validating_output" : created.state,
        framesDone: created.frames_done ?? null,
        framesTotal: created.frames_total ?? null,
        fps: created.fps ?? null,
        eta: created.eta_seconds ?? null,
        elapsed: created.elapsed_ms ?? null,
        device: created.active_device || null,
        provider: created.execution_provider || null,
        onBattery: created.on_battery === true,
        message:
          created.state === "completed"
            ? "Checking output…"
            : created.stage_message || formatStage(created.state),
      }));

      let latest = created;
      while (!isStale() && !ended.has(latest.state)) {
        await new Promise((r) => setTimeout(r, 350));
        if (isStale()) break;
        const { data: poll } = await getJob(jobId, ctrl.signal);
        if (isStale() || activeGenId.current !== jobId) return;
        if (poll.id !== jobId || poll.project_id !== created.project_id)
          throw Error("Unexpected generation response.");
        const changed =
          latest.frames_done !== poll.frames_done ||
          latest.frames_total !== poll.frames_total ||
          latest.state !== poll.state ||
          latest.progress !== poll.progress ||
          latest.stage_message !== poll.stage_message ||
          Boolean(latest.cancel_requested) !== Boolean(poll.cancel_requested);
        latest = poll;
        setGenState((s) => ({
          ...s,
          state: poll.state === "completed" ? "validating_output" : poll.state,
          stale: changed ? false : s.stale,
          updated: changed ? performance.now() : s.updated,
          progress: poll.progress ?? null,
          framesDone: poll.frames_done ?? null,
          framesTotal: poll.frames_total ?? null,
          fps: poll.fps ?? null,
          eta: poll.eta_seconds ?? null,
          device: poll.active_device || s.device,
          provider: poll.execution_provider || s.provider,
          onBattery: poll.on_battery === true,
          skipped: poll.skipped_frames || 0,
          replaced: poll.replaced_frames || 0,
          elapsed: poll.elapsed_ms ?? null,
          uncertain: poll.uncertain_frames || 0,
          message:
            poll.state === "completed"
              ? "Checking generated video…"
              : poll.stage_message || formatStage(poll.state),
        }));
      }

      if (isStale()) return;

      if (latest.state === "cancelled") {
        update({ pendingGeneration: null });
        setGenState((s) => ({
          ...s,
          busy: false,
          state: "cancelled",
          message: "Generation cancelled.",
        }));
        return;
      }

      if (latest.state !== "completed") {
        throw new Error(latest.error_message || "Video generation failed.");
      }

      if (
        latest.id !== jobId ||
        (latest.start_sec != null &&
          Math.abs(latest.start_sec - p.start) > 0.001) ||
        (latest.end_sec != null && Math.abs(latest.end_sec - p.end) > 0.001)
      )
        throw Error("Preview no longer matches this trim.");
      if (!latest.output_url || !(latest.replaced_frames > 0)) {
        throw new Error("Generation finished without a valid output video.");
      }

      setGenState((s) => ({
        ...s,
        state: "validating_output",
        stale: false,
        updated: performance.now(),
        progress: 1,
        message: "Loading generated preview video…",
      }));
      // Keep the completed id if transferring the preview is interrupted.
      const { data: mp4Blob } = await downloadOutput(jobId, ctrl.signal);
      if (isStale()) return;

      await verifyPreview(mp4Blob, ctrl.signal);
      if (isStale()) return;
      update({
        generatedVideo: mp4Blob,
        pendingGeneration: null,
        generatedJob: latest,
        generatedStart: p.start || 0,
      });

      setGenState({
        busy: false,
        jobId,
        state: "completed",
        progress: 1,
        framesDone: latest.frames_done ?? 0,
        framesTotal: latest.frames_total ?? 0,
        fps: latest.fps ?? null,
        eta: 0,
        elapsed: latest.elapsed_ms ?? null,
        device: latest.active_device,
        provider: latest.execution_provider,
        skipped: latest.skipped_frames || 0,
        replaced: latest.replaced_frames || 0,
        uncertain: latest.uncertain_frames || 0,
        stale: false,
        cancelling: false,
        updated: performance.now(),
        message: `Generated ${latest.replaced_frames}/${latest.frames_done} replaced frames (${deviceLabel(latest.active_device, latest.execution_provider)})`,
        error: "",
      });
    } catch (e) {
      if (
        ctrl.signal.aborted ||
        genRunSeq.current !== runSeq ||
        !studioStatusRef.current.mounted ||
        activeDraftIdRef.current !== draftId
      )
        return;
      const uncertain = e.status === 0 || e.status >= 500;
      const inaccessible = [401, 403, 404, 410].includes(e.status);
      if (inaccessible) {
        update({
          generatedVideo: null,
          generatedJob: null,
          pendingGeneration: null,
          submittingProject: null,
        });
      } else if (!uncertain) {
        update({ pendingGeneration: null, submittingProject: null });
      }
      setGenState((s) => ({
        ...s,
        busy: false,
        stale: false,
        cancelling: false,
        state: "failed",
        error: uncertain
          ? "Connection interrupted. Check Processing before continuing."
          : inaccessible
            ? "An upload or saved job is unavailable. Reanalyze the source and validate the portrait again."
            : e?.message || "Video generation failed.",
        message: "",
      }));
    } finally {
      if (genRunSeq.current === runSeq) {
        submitting.current = false;
        if (genAbort.current === ctrl) {
          genAbort.current = null;
        }
      }
    }
  }

  async function stopGeneration() {
    const jid = activeGenId.current,
      ctrl = genAbort.current;
    if (!jid || cancelSent.current) return;
    cancelSent.current = true;
    setGenState((s) => ({ ...s, cancelling: true }));
    try {
      await cancelJob(jid, "user_requested", ctrl.signal);
    } catch {
      if (ctrl.signal.aborted || activeGenId.current !== jid) return;
      cancelSent.current = false;
      setGenState((s) => ({ ...s, cancelling: false }));
      tell("Cancellation unconfirmed. Check Processing and retry.");
    }
  }
  const [revoking, setRevoking] = useState(false);
  const [withdrawError, withdrawFailed] = useState("");
  async function withdraw() {
    const id = p.serverProjectId;
    if (
      id &&
      !window.confirm(
        "Withdraw permission for this snapshot and stop access to its previews and exports?",
      )
    )
      return;
    update({
      consent: false,
      generatedJob: null,
      generatedVideo: null,
      reviewed: false,
    });
    if (!id) return;
    setRevoking(true);
    withdrawFailed("");
    try {
      const { data } = await patchProject(id, { consent: false });
      if (data.consent !== false) throw Error();
      tell("Permission withdrawn for this server snapshot.");
    } catch {
      withdrawFailed("Server withdrawal unconfirmed. Reconnect and retry.");
    } finally {
      setRevoking(false);
    }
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
    !p.pendingGeneration &&
    !p.submittingProject &&
    !p.pendingDetection && !p.pendingScan &&
    p.video &&
    p.consent &&
    p.detectionId &&
    hasTracks &&
    hasAssignedTrack &&
    !hasInvalidAssignedRef &&
    (!native512 || has512) &&
    !refChecking &&
    (p.settings["Identity strength"] ?? 85) > 0 &&
    studioVm.canGenerateEngine &&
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
    ? studioVm.state === "control_plane"
      ? studioVm.readinessOverride
      : "Add a video to start"
    : p.generatedJob && !p.generatedVideo
      ? "Checking preview access…"
      : p.generatedJob
        ? "Preview ready · " +
          p.generatedJob.replaced_frames +
          " of " +
          p.generatedJob.frames_done +
          " frames replaced"
        : genState.busy
          ? genState.message
          : studioVm.state === "control_plane"
            ? studioVm.readinessOverride
            : !p.consent
              ? "Confirm permission in Media"
              : studioVm.readinessOverride
                ? studioVm.readinessOverride
                : !p.detectionId || !hasTracks
                  ? "Analyze video to detect target faces"
                  : !hasAssignedTrack
                    ? "Assign a reference portrait to a detected face"
                    : hasInvalidAssignedRef
                      ? "Validate or select a reference face"
                      : (p.settings["Identity strength"] ?? 85) === 0
                        ? "Raise identity strength to generate"
                        : "Ready to generate";

  const locked = !!(
    revoking ||
    genState.busy ||
    detState.busy ||
    p.pendingGeneration ||
    p.submittingProject ||
    p.pendingDetection || p.pendingScan
  );
  const liveGen = formatLiveProgress(genState, {
    kind: "generation",
    stale: genState.stale,
    cancelling: genState.cancelling,
  });
  const stageAnnouncement = genState.busy
    ? liveGen.cancelling
      ? "Cancellation requested"
      : liveGen.isStale
        ? "Progress update delayed. Waiting for local engine."
        : liveGen.isFinalizing
          ? formatStage(liveGen.state)
          : formatStage(liveGen.state)
    : detState.busy
      ? detState.cancelling
        ? "Cancellation requested"
        : detState.stale
          ? "Analysis update delayed"
          : formatStage(detState.status)
      : refChecking
        ? "Validating portrait"
        : genState.error ||
          (genState.state === "cancelled"
            ? "Generation cancelled"
            : readinessMessage);
  const nextStep = !p.video
    ? 0
    : !p.consent
      ? 6
      : !hasTracks
        ? 1
        : !activeTrack && !hasAssignedTrack
          ? 2
          : !hasAssignedTrack
            ? 3
            : hasInvalidAssignedRef
              ? 4
              : 5;
  function visit(i) {
    if (i === 9) {
      location.hash = "export";
      return;
    }
    const panel = i === 5 || i === 7 ? "Settings" : "Media";
    choose(panel);

    const selectors = [
      ".media",
      ".detect-box",
      ".detected-faces",
      ".media:last-of-type",
      ".ref-validation",
      ".engine-status",
      ".consent",
      ".run",
      ".viewer",
    ];
    requestAnimationFrame(() => {
      const el =
        i === 3
          ? document.querySelectorAll(".editor .media")[1]
          : document.querySelector(".editor " + selectors[i]);
      if (i === 5)
        document.querySelector(".fine-tune")?.setAttribute("open", "");
      el?.scrollIntoView({ block: "center" });
      el?.querySelector(
        "button:not(:disabled),select,input:not([hidden])",
      )?.focus({ preventScroll: true });
    });
  }
  const sourceMedia = (
    <>
      {" "}
      <Media limit={caps?.video_limit_bytes}
        video
        dirty={dirty}
        file={p.video}
        thumb={p.thumb}
        disabled={locked || refChecking || loading}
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
            ...(!p.video &&
            meta &&
            p.duration &&
            p.duration === meta.duration &&
            p.dimensions === meta.dimensions
              ? { start: p.start, end: p.end }
              : {}),
          });
        }}
      />
      {!p.video && !p.refs.some(Boolean) && (
        <button
          disabled={loading || locked}
          className="sample"
          onClick={sample}
        >
          {loading ? "Loading…" : "Try synthetic sample"}
        </button>
      )}
    </>
  );
  const empty = (
    <section className="import-stage">
      <div className="import-card">
        <span className="local-label">Local Research Preview</span>
        <h2>New Face. Same Motion.</h2>
        <p>
          {p.duration
            ? "Edits restored. Reselect the source to continue."
            : "Start with a video you have permission to edit."}
        </p>
        {sourceMedia}
      </div>
    </section>
  );
  return (
    <main className={"editor" + (!p.video ? " is-empty" : "")+ (genState.busy?" generating":"")}>
      <div className="bar row">
        <input
          aria-label="Project name"
          maxLength="80"
          value={p.name}
          onChange={(e) => update({ name: e.target.value })}
        />
        {caps ? (
          <span className="device-pill" title={caps.active_execution_provider}>
            <Cpu />
            {deviceLabel(
              null,
              genState.provider ||
                p.generatedJob?.execution_provider ||
                caps.active_execution_provider,
            )}
          </span>
        ) : studioVm.badgeLabel ? (
          <span
            className="device-pill"
            role="status"
            title={studioVm.bannerMessage || studioVm.badgeLabel}
          >
            <Cpu />
            {studioVm.badgeLabel}
          </span>
        ) : null}
        {studioVm.showRecheck && (
          <button
            disabled={studioChecking}
            onClick={() => reconnect((v) => v + 1)}
          >
            {studioVm.recheckLabel}
          </button>
        )}
        <small
          role="status"
          className="save-indicator"
          data-save-state={
            /failed|unavailable/i.test(saveState)
              ? "error"
              : /saving/i.test(saveState)
                ? "saving"
                : /unsaved/i.test(saveState)
                  ? "unsaved"
                  : /saved/i.test(saveState)
                    ? "saved"
                    : "idle"
          }
        >
          {saveState}
        </small>
        <button
          title="Undo settings or trim"
          disabled={!canUndo || locked}
          onClick={() => travel(true)}
        >
          Undo
        </button>
        <button
          title="Redo settings or trim"
          disabled={!canRedo || locked}
          onClick={() => travel(false)}
        >
          Redo
        </button>
        <button
          disabled={!studioVm.canRunProcessing}
          title={
            studioVm.state === "control_plane"
              ? "Processing center requires the full local backend"
              : undefined
          }
          onClick={() => {
            if (
              !canRunStudioProcessing(studioStatusRef.current.snapshot, {
                checking: studioStatusRef.current.checking,
              })
            ) {
              return;
            }
            modal(
              <Processing
                p={p}
                close={() => modal(null)}
                retry={(det) => (det ? analyzeVideo() : generateVideo())}
              />,
            );
          }}
        >
          Processing
        </button>
        <button title="Save draft" onClick={() => store(p)}>
          <Save />
          Save draft
        </button>
        <a
          className={"btn" + (p.generatedVideo ? " primary" : "")}
          href="#export"
        >
          Export <ArrowRight />
        </a>
      </div>
      <div className="workspace">
        <div
          className="inspector-tabs segments"
          role="group"
          aria-label="Studio tools"
        >
          {["Media", "Settings"].map((t) => (
            <button key={t} aria-pressed={tab === t} onClick={() => choose(t)}>
              {t === "Media" ? <Film /> : <SlidersHorizontal />}
              {t}
            </button>
          ))}
        </div>
        <aside
          inert={
            !!(genState.busy || p.pendingGeneration || p.submittingProject)
          }
          className={tab === "Media" ? "shown" : ""}
        >
          <h3>
            <Film />
            {p.video ? "Media inputs" : "Your workflow"}
          </h3>
          {p.video && sourceMedia}
          {p.video && (
            <small>
              {p.dimensions} · {p.duration?.toFixed(2)} s ·{" "}
              {(p.video.size / 1048576).toFixed(2)} MiB{" "}
              {p.sourceFps ? " · " + p.sourceFps.toFixed(2) + " fps playback" : ""}
            </small>
          )}
          {uploadRatio != null && (
            <label>
              Uploading {Math.round(uploadRatio * 100)}%
              <progress max="1" value={uploadRatio} />
            </label>
          )}

          {!p.video ? (
            <ol className="guide">
              <li>
                Choose your clip
                <small>Review the source and set the in and out points.</small>
              </li>
              <li>
                Select a face
                <small>
                  Confirm permission, analyze the clip and choose the intended
                  person.
                </small>
              </li>
              <li>
                Assign a portrait
                <small>
                  Validate each reference and review the assignments.
                </small>
              </li>
              <li>
                Generate and compare
                <small>
                  Check motion and disclosure before exporting an MP4.
                </small>
              </li>
            </ol>
          ) : (
            <>
              <label className="consent">
                <input
                  type="checkbox"
                  disabled={locked || refChecking}
                  checked={!!p.consent}
                  onChange={(e) =>
                    e.target.checked ? update({ consent: true }) : withdraw()
                  }
                />
                I have permission from everyone shown to use the video and
                assigned portraits for this AI transformation. I will not use it
                for fraud, deceptive impersonation, harassment, identity misuse
                or nonconsensual intimate content. Morphix cannot verify
                consent.
              </label>
              {withdrawError && <p role="alert">{withdrawError}</p>}
              {p.serverProjectId && (p.generatedJob || withdrawError) && (
                <button className="remove" disabled={locked} onClick={withdraw}>
                  Withdraw snapshot permission
                </button>
              )}
              {p.video && (
                <div className="detect-box">
                  <details className="analysis-options">
                    <summary>Analysis settings</summary>
                    {Object.entries({
                      device: [
                        "auto",
                        "cpu",
                        ...(caps?.dml_runtime_verified ? ["dml"] : []),
                        ...(caps?.cuda_runtime_verified ? ["cuda"] : []),
                      ],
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
                        !studioVm.canRunProcessing ||
                        detState.busy ||
                        genState.busy ||
                        (!p.consent && !p.pendingDetection && !p.pendingScan) ||
                        refChecking
                      }
                      onClick={() => analyzeVideo(p.pendingDetection)}
                    >
                      <ScanFace />
                      {detState.busy
                        ? "Analyzing…"
                        : p.pendingDetection || p.pendingScan
                          ? "Reconnect analysis"
                          : hasTracks
                            ? "Re-analyze video"
                            : "Analyze video"}
                    </button>
                    {detState.busy && (
                      <button
                        disabled={!detState.jobId || detState.cancelling}
                        className="cancel-btn"
                        onClick={stopAnalysis}
                      >
                        Cancel
                      </button>
                    )}
                  </div>
                  {detState.busy && (
                    <progress aria-label="Analysis progress" value={detState.stale ? undefined : detState.progress || undefined} max={1} />
                  )}
                  {detState.message && (
                    <small className={"detect-msg" + (detState.stale ? " is-stale" : "")}>
                      {detState.cancelling
                        ? "Cancellation requested"
                        : detState.stale ? "Waiting for updated analysis…" : detState.message}
                    </small>
                  )}
                  {p.detectionBenchmark?.detection_provider &&
                    !detState.busy && (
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
                    disabled={locked || refChecking}
                    onClick={() => update({ multiple: !!i })}
                  >
                    {t}
                  </button>
                ))}
              </div>

              {hasTracks ? (
                <>
                  <p className="detect-meta">
                    {tracks.length} detected track
                    {tracks.length === 1 ? "" : "s"}
                    {p.detectionBenchmark?.frames_analyzed
                      ? ` · ${p.detectionBenchmark.frames_analyzed} frames`
                      : ""}
                  </p>
                  <div className="faces detected-faces">
                    {tracks.map((t) => {
                      const selected = activeTrackId === t.track_id;
                      const assigned = Boolean(
                        refsByTrack[t.track_id] && (p.multiple || selected),
                      );
                      const uncertain =
                        t.uncertainty_score > 0.28 ||
                        (t.quality_flags && t.quality_flags.length > 0);
                      return (
                        <button
                          key={t.track_id}
                          aria-pressed={selected}
                          disabled={locked || refChecking}
                          onClick={() => {
                            if (
                              p.syntheticDemo &&
                              p.refs[0] &&
                              !refsByTrack[t.track_id]
                            ) {
                              update({
                                activeTrackId: t.track_id,
                                refsByTrack: {
                                  ...refsByTrack,
                                  [t.track_id]: p.refs[0],
                                },
                              });
                              if (p.consent && studioVm.canRunProcessing)
                                runReferenceValidation(
                                  p.refs[0],
                                  t.track_id,
                                  true,
                                );
                            } else update({ activeTrackId: t.track_id });
                          }}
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
                      {activeTrack.track_id} · {activeTrack.total_duration}s
                      visible ·{" "}
                      {Math.round(activeTrack.uncertainty_score * 100)}%
                      uncertainty ·{" "}
                      {currentRefFile
                        ? currentValidation?.valid
                          ? "Assigned"
                          : "Needs validation"
                        : "Unassigned"}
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
                  No faces analyzed yet · Run Analyze video to detect real
                  tracks
                </p>
              )}

              {hasTracks && !activeTrack && (
                <small role="status">
                  Choose an authorized target to add a portrait. Uncertain
                  frames may be skipped.
                </small>
              )}
              {activeTrack && (
                <>
                  <h4>
                    Reference for{" "}
                    {activeTrack ? activeTrack.label : "analyzed track"}
                  </h4>
                  <Media limit={caps?.reference_limit_bytes}
                    key={activeTrackId || p.active}
                    dirty={dirty}
                    file={currentRefFile}
                    disabled={locked || refChecking}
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
                          refs: p.refs.map((r, i) =>
                            i === p.active ? file : r,
                          ),
                          refValidation: nextVal,
                          serverRefIds: nextRefIds,
                        });
                      }
                    }}
                  />

                  {currentRefFile && (
                    <div className="ref-validation">
                      {!p.consent && !currentValidation?.valid && (
                        <button className="sample" onClick={() => visit(6)}>
                          Confirm permission to validate
                        </button>
                      )}
                      {currentValidation?.face_count != null && (
                        <small>
                          {currentValidation.face_count}{" "}
                          {currentValidation.face_count === 1
                            ? "face"
                            : "faces"}{" "}
                          in reference
                        </small>
                      )}
                      {refChecking ? (
                        <small role="status">
                          Validating reference portrait…
                        </small>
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
                                    : currentValidation.quality?.score > 0
                                      ? `Valid portrait · ${Math.round(currentValidation.quality.score * 100)}% quality`
                                      : "Valid portrait"}
                            </span>
                          </div>
                          {currentValidation.offline && p.consent && (
                            <button
                              className="sample"
                              disabled={!studioVm.canRunProcessing}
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
                              disabled={!p.consent || !studioVm.canRunProcessing}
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
                            disabled={!studioVm.canRunProcessing}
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
            </>
          )}
          <p className="privacy-note">
            Drafts save edits. Reselect unuploaded files after refresh. Analysis
            sends authorized media to the local API.{" "}
            <a href="#responsible">Responsible use</a>
          </p>
        </aside>
        <div className="center">
          <Player {...{ p, update, empty, tell, locked,playhead }} />
        </div>
        <aside inert={locked} className={tab === "Settings" ? "shown" : ""}>
          <h3>
            <SlidersHorizontal />
            Transformation
          </h3>
          <button
            onClick={() =>
              update({ settings: { "Quality preset": "balanced" } })
            }
          >
            Reset to recommended defaults
          </button>
          <p className="engine-status" role="status">
            {studioVm.engineStatus}
          </p>
          <label className="spread">
            Face model
            <select
              aria-label="Face model"
              value={model}
              disabled={locked}
              onChange={(e) => setting("Face model", e.target.value)}
            >
              <option value="ghost_1_256">GHOST 1.0 · 256 px</option>
              <option disabled={!has512} value="simswap_unofficial_512">
                SimSwap · 512 px (unofficial)
              </option>
            </select>
          </label>
          {native512 && <small>Native 512 px generation. Check likeness and motion in the preview. Timing is shown during processing.</small>}
          <label className="spread">
            Render device
            <select
              disabled={genState.busy}
              value={renderDevice === "auto" ? "" : renderDevice}
              onChange={(e) => update({ device: e.target.value || "auto" })}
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
            <select
              disabled={genState.busy || !isFieldSupported("Quality preset")}
              value={preset}
              onChange={(e) => setting("Quality preset", e.target.value)}
            >
              <option value="fast">Fast</option>
              <option value="balanced">Balanced</option>
              <option value="high">High Quality</option>
            </select>
          </label>
          <small>
            {preset === "fast"
              ? "Fast uses lighter lighting and temporal processing."
              : preset === "balanced"
                ? "Balanced is recommended for motion stability and detail."
                : "High Quality adds optional bounded detail recovery."}
          </small>
          <details className="fine-tune">
            <summary>Fine adjustments</summary>
            <label
              className="spread"
              title="Heuristic contrast and optional motion checks keep suspected foreground objects visible."
            >
              Occlusion protection
              <select
                disabled={
                  genState.busy || !isFieldSupported("Occlusion protection")
                }
                value={p.settings["Occlusion protection"] ?? "enhanced"}
                onChange={(e) =>
                  setting("Occlusion protection", e.target.value)
                }
              >
                <option value="standard">Contrast</option>
                <option value="enhanced">Contrast + motion</option>
              </select>
            </label>
            <small>
              Check hands and glasses in preview. Similar skin tones can hide an
              obstruction.
            </small>
            {preset === "high" && (
              <small>
                Optional detail recovery checks identity on every enhanced face
                and takes longer. Bounded recovery can increase temporal
                variation.
              </small>
            )}
            {Object.entries(sliders).map(([key, [def, tip]]) => {
              const supported = isFieldSupported(key);
              const backendKey = SETTING_FIELDS[key]?.[0];
              const reason = unsupportedMap[backendKey] || "";
              return (
                <label
                  key={key}
                  className={"slider" + (supported ? "" : " unsupported-ctrl")}
                  title={
                    supported ? tip : reason || "Unavailable with this engine"
                  }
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
            {preset === "high" && (p.settings["Face restoration"] ?? true) && (
              <label
                className="slider"
                title="Scales a bounded luminance correction of up to four levels per channel."
              >
                <span className="spread">
                  Restoration strength{" "}
                  <b>{p.settings["Restoration strength"] ?? 45}%</b>
                </span>
                <input
                  type="range"
                  disabled={!isFieldSupported("Restoration strength")}
                  value={p.settings["Restoration strength"] ?? 45}
                  onChange={(e) =>
                    setting("Restoration strength", +e.target.value)
                  }
                />
              </label>
            )}
            {[
              "Lighting correction",
              ...(preset === "high" ? ["Face restoration"] : []),
              "Flicker reduction",
            ].map((k) => {
              const supported = isFieldSupported(k);
              const backendKey = SETTING_FIELDS[k]?.[0];
              return (
                <Toggle
                  key={k}
                  label={k}
                  disabled={!supported}
                  note={
                    unsupportedMap[backendKey] ||
                    {
                      "Lighting correction":
                        "Match brightness to the source face.",
                      "Face restoration":
                        "Recover bounded luminance detail only when identity checks pass.",
                      "Flicker reduction":
                        "Smooth contours and color across reliable frames.",
                    }[k]
                  }
                  value={p.settings[k] ?? true}
                  set={(v) => setting(k, v)}
                />
              );
            })}
          </details>{" "}
          {estimateSummary && (
            <div className="gen-panel estimate-card" aria-live="polite">
              <h4>Processing estimate</h4>
              <small className="detect-meta">
                <b>
                  {estimateSummary.detectionDone
                    ? `Preview generation ~${estimateSummary.genWithQueueSec} s`
                    : `Preview pipeline ~${estimateSummary.previewTotalSec} s`}
                </b>
                {estimateSummary.uncertaintyShort
                  ? ` (${estimateSummary.uncertaintyShort})`
                  : ""}
                {" · "}
                {estimateSummary.queueShort}
              </small>
              <small className="detect-meta">
                {!estimateSummary.detectionDone &&
                  `Detect ~${estimateSummary.detSec} s · `}
                Generate ~{estimateSummary.genSec} s
                {estimateSummary.totalFrames
                  ? ` · ${estimateSummary.totalFrames} frames`
                  : ""}
                {estimateSummary.estFps
                  ? ` @ ~${estimateSummary.estFps} frames/s`
                  : ""}
                {estimateSummary.devName ? ` · ${estimateSummary.devName}` : ""}
                {estimateSummary.warmupShort
                  ? ` · ${estimateSummary.warmupShort}`
                  : ""}
              </small>
              <small>
                {estimateSummary.queueAssumption} Export encoding runs separately only when requested.
              </small>
              {estimateSummary.uncertaintyNote && (
                <small>{estimateSummary.uncertaintyNote}</small>
              )}
            </div>
          )}
          {p.generatedVideo && p.generatedJob && (
            <div className="gen-panel">
              {!genState.busy && p.generatedJob && (
                <div className="val-card val-ok">
                  <div className="val-head">
                    <CheckCircle2 />
                    <span>Preview generated</span>
                  </div>
                  {!!p.generatedJob.benchmark?.restoration_rejected && (
                    <small>
                      Restoration withheld on{" "}
                      {p.generatedJob.benchmark.restoration_rejected} face crops
                      after quality checks.
                    </small>
                  )}
                  {!!p.generatedJob.skipped_frames && (
                    <small>
                      Review skipped frames. Original footage remains visible.
                    </small>
                  )}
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
                    {p.generatedJob.fps
                      ? ` · ${p.generatedJob.fps} frames/s avg`
                      : ""}
                    {p.generatedJob.audio_preserved ? " · Audio preserved" : ""}
                  </small>
                  <TimingBreakdown job={p.generatedJob} />
                </div>
              )}
            </div>
          )}
        </aside>
      </div>
      <div className="run row">
        <div className={"job-info" + (genState.busy && liveGen.isStale ? " is-stale" : "")}>
          <span className="sr-only" role="status" aria-live="polite">
            {stageAnnouncement}
          </span>
          <div className="job-primary">
            <strong id="readiness">
              {genState.busy
                ? liveGen.stageHeadline
                : detState.busy
                  ? detState.cancelling
                    ? "Cancellation requested"
                    : detState.stale
                      ? "Waiting for updated analysis…"
                      : detState.message
                  : refChecking
                    ? "Validating portrait…"
                    : genState.error ||
                      (genState.state === "cancelled"
                        ? "Generation cancelled"
                        : readinessMessage)}
            </strong>
            {genState.busy && (
              <small className="job-primary-stats">
                {[liveGen.frameLabel, liveGen.etaLabel]
                  .filter(Boolean)
                  .join(" · ")}
              </small>
            )}
          </div>
          {genState.busy && (
            <>
              <progress
                aria-label="Generation progress"
                value={liveGen.progressValue}
                max="1"
              />
              {(liveGen.rateLabel || liveGen.elapsedLabel || genState.provider) && (
                <small>
                  {[
                    liveGen.rateLabel,
                    liveGen.elapsedLabel,
                    native512 && genState.onBattery && "On battery · Plug in for faster rendering",
                    genState.provider &&
                      deviceLabel(genState.device, genState.provider),
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </small>
              )}
            </>
          )}
          {!genState.busy && estimateSummary && (
            <small>
              {[
                estimateSummary.detectionDone
                  ? `Est. generation ~${estimateSummary.genWithQueueSec} s`
                  : `Est. preview ~${estimateSummary.previewTotalSec} s`,
                estimateSummary.uncertaintyShort,
                estimateSummary.queueShort,
                preset,
                estimateSummary.devName,
                "Export separate",
              ]
                .filter(Boolean)
                .join(" · ")}
            </small>
          )}
          {!genState.busy && p.generatedJob && (
            <TimingBreakdown job={p.generatedJob} compact />
          )}
          {p.video && !genState.busy && (
            <small>
              {activeTrack?.label}{" "}
              {activeTrack &&
                (currentValidation?.valid
                  ? "· Portrait validated"
                  : "· Portrait required")}
            </small>
          )}
        </div>
        {p.generatedVideo && (
          <PreviewDownload p={p} update={update} onError={tell} />
        )}
        <button
          hidden={!p.video}
          disabled={!readyForReview || locked}
          onClick={() =>
            modal(
              <CopyAction
                p={p}
                modal={modal}
                done={() => (location.hash = "export")}
              />,
            )
          }
        >
          Save server copy
        </button>
        {genState.busy ? (
          <button
            className="cancel-btn"
            disabled={
              genState.cancelling ||
              !genState.jobId ||
              genState.state === "validating_output"
            }
            onClick={stopGeneration}
          >
            Cancel generation
          </button>
        ) : p.generatedVideo ? (
          <a className="btn primary" href="#export">
            Export MP4 <ArrowRight />
          </a>
        ) : p.submittingProject ? (
          <button
            disabled={!studioVm.canRunProcessing || genState.busy}
            onClick={recoverSubmission}
          >
            Find submitted job
          </button>
        ) : p.pendingGeneration ? (
          <button
            disabled={!studioVm.canRunProcessing}
            onClick={() => generateVideo(p.pendingGeneration)}
          >
            Reconnect generation
          </button>
        ) : p.generatedJob ? (
          <button
            disabled={!studioVm.canRunProcessing}
            onClick={() => generateVideo(p.generatedJob.id)}
          >
            Reload completed preview
          </button>
        ) : !canGenerate &&
          p.video &&
          !locked &&
          !refChecking &&
          studioVm.canGenerateEngine ? (
          <button className="primary" onClick={() => visit(nextStep)}>
            {
              [
                "Add video",
                "Review analysis",
                "Choose face",
                "Add portrait",
                "Review validation",
                "Adjust settings",
                "Review permission",
              ][nextStep]
            }{" "}
            <ArrowRight />
          </button>
        ) : (
          p.video && (
            <button
              className="primary"
              aria-describedby="readiness"
              disabled={!canGenerate}
              onClick={() => generateVideo()}
            >
              <Sparkles />
              {genState.error ? "Retry generation" : "Generate Video"}
            </button>
          )
        )}
      </div>
    </main>
  );
}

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
const presetName = { fast: "Fast", balanced: "Balanced", high: "High Quality" };
const ended = new Set([
  "completed",
  "failed",
  "cancelled",
  "expired",
  "missing",
  "corrupt","unavailable",
]);
const sizes = ["Original", "480p", "720p", "1080p"];
const compression = ["Standard", "High", "Maximum"];
const fileSize = (n) => (n / 1048576).toFixed(2) + " MiB";

export function Export({ p, update, store }) {
  const [page, setPage] = useState(0),
    [results, setResults] = useState({ items: [] }),
    [revision, reload] = useState(0);
  const [permission, confirmPermission] = useState(false),
    [offline, warn] = useState(""),
    [error, fail] = useState(""),
    [busy, start] = useState(false),
    [status, tell] = useState("");
  const [preview, play] = useState(null);
  const url = useURL(preview?.blob);
  const job = p.generatedVideo ? p.generatedJob : null;
  const filename = p.filename ?? p.name;
  const safeName =
    filename
      .trim()
      .replace(/[^a-zA-Z0-9 _-]/g, "-")
      .slice(0, 70) || "morphix";
  const options = {
    Resolution: sizes.includes(p.output.Resolution)
      ? p.output.Resolution
      : "Original",
    Quality: compression.includes(p.output.Quality) ? p.output.Quality : "High",
    audio: !!job?.audio_preserved && (p.output.audio ?? true),
  };
  const change = (key, value) =>
    update({ output: { ...options, [key]: value } });
  const copy =
    options.Resolution === "Original" &&
    options.Quality === "High" &&
    options.audio === !!job?.audio_preserved;
  useEffect(() => {
    const ctrl = new AbortController();
    let timer;
    async function refresh() {
      let delay = 3000;
      try {
        const { data } = await delivery.listExports(page * 10, ctrl.signal);
        if (ctrl.signal.aborted) return;
        if (!data.items.length && page) {
          setPage(page - 1);
          return;
        }
        play((previous) =>
          data.items.some(
            (item) => item.id === previous?.id && item.state === "completed",
          )
            ? previous
            : null,
        );
        setResults(data);
        warn("");
        if (data.items.some((x) => !ended.has(x.state))) delay = 500;
      } catch (e) {
        if (!ctrl.signal.aborted) {
          play(null);
          setResults({ items: [] });
          warn(e.message + " Reconnecting…");
        }
      }
      if (!ctrl.signal.aborted) timer = setTimeout(refresh, delay);
    }
    refresh();
    return () => {
      ctrl.abort();
      clearTimeout(timer);
    };
  }, [page, revision]);
  const working = useRef(false);
  async function act(fn) {
    if (working.current) return;
    working.current = true;
    start(true);
    fail("");
    tell("");
    try {
      await fn();
    } catch (e) {
      fail(e.message);
    } finally {
      working.current = false;
      start(false);
      reload((x) => x + 1);
    }
  }
  function submit(job_id, output) {
    if (
      !permission ||
      results.items.some((x) => x.job_id === job_id && !ended.has(x.state))
    )
      return;
    if (
      job_id !== job?.id &&
      !window.confirm(
        "I have permission to export the earlier generation in this history entry.",
      )
    )
      return;
    act(async () => {
      const { data } = await delivery.submitExport({
        job_id,
        consent: permission,
        output,
      });
      setPage(0);
      tell(
        data.reused
          ? "Verified export reused · " + data.name
          : "Export requested · " + data.name,
      );
    });
  }
  function fetchVideo(item, inline) {
    act(async () => {
      const filename = safeName + "-" + item.id.slice(0, 8) + ".mp4";
      if (
        !inline &&
        item.size_bytes > 32 * 1048576 &&
        window.showSaveFilePicker
      ) {
        try {
          await delivery.saveExport(item, filename);
          tell("Export saved.");
        } catch (e) {
          if (e.name !== "AbortError")
            throw Error(
              "Could not save the complete MP4. Check storage and retry.",
            );
        }
        return;
      }
      const { data } = await delivery.downloadExport(item.id, inline);
      if (data.size !== item.size_bytes)
        throw Error("Incomplete file. Retry the download.");
      if (inline) play({ id: item.id, blob: data });
      else triggerDownload(data, filename);
    });
  }
  return (
    <main className="page narrow delivery">
      <div className="eyebrow">Output settings</div>
      <h2>Export Studio</h2>
      <label className="spread">
        Download filename prefix
        <input
          maxLength={70}
          value={filename}
          onChange={(e) => update({ filename: e.target.value })}
        />
      </label>
      <p>
        {job
          ? p.name +
            " · " +
            presetName[job.settings?.quality_preset || "balanced"] +
            " processing · " +
            job.frames_done +
            " frames"
          : "Generate a preview in Studio to create an export."}
      </p>
      <small>
        Exports use the last completed generation. Change the processing preset
        in Studio and regenerate to apply AI edits.
      </small>
      {[
        ["Resolution", "Resolution", sizes],
        ["Quality", "Compression quality", compression],
      ].map(([k, label, values]) => (
        <label key={k} className="spread">
          {label}
          <select
            aria-label={label}
            value={options[k]}
            onChange={(e) => change(k, e.target.value)}
          >
            {values.map((v) => (
              <option key={v}>{v}</option>
            ))}
          </select>
        </label>
      ))}
      <p className="spread">
        <span>MP4 · H.264{options.audio ? " + AAC" : ""}</span>
        <span>Original timing & aspect ratio</span>
      </p>
      <small>
        Resolution sets the shorter side. Upscaling cannot recover missing
        detail. Maximum uses slower compression.
      </small>
      {job?.audio_preserved ? (
        <Toggle
          label="Preserve original audio"
          value={options.audio}
          set={(v) => change("audio", v)}
        />
      ) : (
        <p>Preview audio unavailable</p>
      )}
      <p>
        AI disclosure always included
        {copy && p.generatedVideo
          ? " · " + fileSize(p.generatedVideo.size)
          : ""}
      </p>
      <label className="consent">
        <input
          type="checkbox"
          checked={permission}
          onChange={(e) => confirmPermission(e.target.checked)}
        />
        I have permission from everyone depicted to export this AI-generated
        video.
      </label>
      <div className="row">
        <a href="#studio">Back to studio</a>
        <button onClick={() => store(p)}>
          <Save />
          Save draft
        </button>
        {p.generatedVideo && (
          <PreviewDownload p={p} update={update} onError={fail} />
        )}
        <button
          className="primary"
          disabled={
            !permission ||
            busy ||
            !job?.id ||
            results.items.some(
              (x) => x.job_id === job.id && !ended.has(x.state),
            )
          }
          onClick={() => submit(job.id, mapOutputToBackend(options))}
        >
          Export MP4
        </button>
      </div>

      <p role="status">{busy ? "Checking local files…" : status}</p>
      {(offline || error) && <p role="alert">{offline || error}</p>}
      <h3>Export history</h3>
      {!results.items.length && !offline && (
        <p>No exports in this workspace yet.</p>
      )}
      {results.items.map((item) => {
        const active = !ended.has(item.state);
        return (
          <article className="export-entry" key={item.id}>
            <div className="spread">
              <strong>{item.name}</strong>
              <span role="status">
                {item.cancel_requested && active
                  ? "Cancelling"
                  : item.state.replaceAll("_", " ")}
              </span>
            </div>
            <small>
              {new Date(item.created_at).toLocaleString()} · {item.width} ×{" "}
              {item.height} · {item.duration.toFixed(2)} s ·{" "}
              {item.output.quality} · {presetName[item.preset]} ·{" "}
              {item.audio ? "AAC" : "Silent"}
            </small>
            <small>
              {item.device} · {(item.elapsed_ms / 1000).toFixed(1)} s export
              {item.size_bytes ? " · " + fileSize(item.size_bytes) : ""}
              {item.fps && !item.passthrough ? " · " + item.fps + " frames/s encode" : ""}
            </small>
            <small>
              {item.replaced_frames} replaced · {item.skipped_frames} skipped
              {item.restoration_rejected
                ? " · " + item.restoration_rejected + " restorations withheld"
                : ""}
            </small>
            {item.skipped_frames > 0 && (
              <small>
                Review skipped frames where the original face remains visible.
              </small>
            )}
            {active && (
              <>
                <progress
                  aria-label="Frames processed"
                  value={item.frames_done}
                  max={item.frames}
                />
                <small>
                  {item.frames_done}/{item.frames} frames ·{" "}
                  {Math.floor(item.progress * 100)}% of frames
                  {item.eta_seconds > 0
                    ? " · ~" + item.eta_seconds + " s left (MP4 encoding)"
                    : ""}
                </small>
              </>
            )}
            {item.error && <p>{item.error}</p>}
            {item.state==="unavailable" && <small>Output access withdrawn or source unavailable.</small>}
            {item.state === "expired" && (
              <small>
                Retention expired. Generate a new preview to export again.
              </small>
            )}
            {preview?.id === item.id && url && (
              <video
                controls
                playsInline
                src={url}
                aria-label="Export preview"
              />
            )}
            <div className="row">
              {active ? (
                <button
                  disabled={busy || item.cancel_requested}
                  onClick={() => act(() => delivery.cancelExport(item.id))}
                >
                  Cancel export
                </button>
              ) : (
                <>
                  {item.state === "completed" ? (
                    <>
                      <button
                        disabled={busy}
                        onClick={() =>
                          preview?.id === item.id
                            ? play(null)
                            : fetchVideo(item, true)
                        }
                      >
                        {preview?.id === item.id
                          ? "Close preview"
                          : "Preview export"}
                      </button>
                      <button
                        disabled={busy}
                        onClick={() => fetchVideo(item, false)}
                      >
                        <Download />
                        Download MP4
                      </button>
                    </>
                  ) : (
                    !["expired","unavailable"].includes(item.state) && (
                      <button
                        disabled={busy || !permission}
                        onClick={() => submit(item.job_id, item.output)}
                      >
                        Retry export
                      </button>
                    )
                  )}
                  <button
                    disabled={busy}
                    onClick={() => {
                      if (
                        window.confirm(
                          "Delete this private export and its history entry?",
                        )
                      )
                        act(async () => {
                          await delivery.deleteExport(item.id);
                          if (preview?.id === item.id) play(null);
                        });
                    }}
                  >
                    Delete output
                  </button>
                </>
              )}
            </div>
          </article>
        );
      })}
      <div className="row">
        {page > 0 && (
          <button onClick={() => setPage(page - 1)}>Newer exports</button>
        )}
        {results.more && (
          <button onClick={() => setPage(page + 1)}>Older exports</button>
        )}
      </div>
    </main>
  );
}
