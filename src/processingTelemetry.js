/**
 * Pure presentation and clock-boundary helpers for Morphix AI Studio.
 * Keeps pre-generation estimates, waiting states, active frame-processing rates,
 * stalled/stale telemetry, finalization, and post-completion breakdowns strictly grounded
 * in actual server payloads.
 */

export const STAGE_LABELS = {
  queued: "Queued on local worker",
  running: "Processing frames",
  validating: "Validating inputs",
  loading_model: "Loading face replacement model",
  preparing_reference: "Extracting reference identity",
  decoding: "Decoding video",
  detecting: "Detecting faces",
  tracking: "Tracking faces",
  replacing_faces: "Replacing faces",
  blending: "Blending & smoothing",
  rendering: "Finalizing & encoding MP4",
  validating_output: "Checking generated output",
  encoding: "Encoding MP4 export",
  copying: "Copying master MP4",
  audio_processing: "Preserving audio",
  finalizing: "Finalizing MP4",
  uploading: "Uploading media to local engine",
  initializing: "Starting export",
  completed: "Completed",
  failed: "Failed",
  cancelled: "Cancelled",
};

const WAITING_STATES = new Set([
  "queued",
  "validating",
  "loading_model",
  "preparing_reference",
  "uploading",
  "initializing",
]);

const FINALIZING_STATES = new Set([
  "rendering",
  "validating_output",
  "finalizing",
  "audio_processing",
]);

function isFiniteNum(v) {
  return typeof v === "number" && Number.isFinite(v);
}

function isNonNeg(v) {
  return isFiniteNum(v) && v >= 0;
}

function isPositive(v) {
  return isFiniteNum(v) && v > 0;
}

function round1(v) {
  return Math.round(v * 10) / 10;
}

export function formatSeconds(sec, decimals = 1) {
  if (!isNonNeg(sec)) return null;
  return `${sec.toFixed(decimals)} s`;
}

export function formatStage(state) {
  if (!state) return "Processing";
  if (STAGE_LABELS[state]) return STAGE_LABELS[state];
  const text = String(state).replaceAll("_", " ").trim();
  return text ? text[0].toUpperCase() + text.slice(1) : "Processing";
}

export function deviceLabel(dev, ep) {
  if (dev === "dml" || ep === "DmlExecutionProvider") return "GPU (DirectML)";
  if (dev === "cuda" || ep === "CUDAExecutionProvider") return "GPU (CUDA)";
  if (dev === "cpu" || ep === "CPUExecutionProvider") return "CPU";
  return dev || ep || "Offline";
}

/**
 * Summarize `/api/v1/system/estimate` for Studio pre-generation display.
 * Never adds separate export time unless `includeExport` is explicitly true.
 */
export function summarizeEstimate(
  est,
  { detectionDone = false, includeExport = false } = {},
) {
  if (!est || typeof est !== "object") return null;

  const detSec =
    !detectionDone && isNonNeg(est.estimated_detection_seconds)
      ? round1(est.estimated_detection_seconds)
      : 0;
  const genSec = isNonNeg(est.estimated_generation_seconds)
    ? round1(est.estimated_generation_seconds)
    : null;
  const queueDepth = isNonNeg(est.queue_depth) ? Math.round(est.queue_depth) : 0;
  const queueWaitSec = isNonNeg(est.queue_wait_seconds)
    ? round1(est.queue_wait_seconds)
    : 0;
  const exportSec =
    includeExport && isNonNeg(est.estimated_export_seconds)
      ? round1(est.estimated_export_seconds)
      : 0;
  const warmupSec = isNonNeg(est.warmup_seconds) ? round1(est.warmup_seconds) : null;
  const estFps = isPositive(est.estimated_fps) ? round1(est.estimated_fps) : null;
  const totalFrames = isPositive(est.total_frames) ? Math.round(est.total_frames) : null;
  const uncertaintyPct = isNonNeg(est.uncertainty_pct)
    ? Math.round(est.uncertainty_pct)
    : null;

  const genWithQueueSec =
    genSec != null ? round1(genSec + queueWaitSec) : null;
  const previewTotalSec =
    genSec != null ? round1(detSec + genSec + queueWaitSec + exportSec) : null;

  const devCode = typeof est.device === "string" && est.device ? est.device.toUpperCase() : "";
  const devName = deviceLabel(est.device, null);

  let warmupShort = "";
  if (est.model_warm === true || warmupSec === 0) {
    warmupShort = "warm model";
  } else if (warmupSec != null) {
    warmupShort = `includes ~${warmupSec} s cold load`;
  }

  const queueShort =
    queueDepth > 0
      ? `${queueDepth} queued (~${queueWaitSec} s wait)`
      : "queue empty (0 s wait)";

  const queueAssumption =
    queueDepth > 0
      ? `Queue: ${queueDepth} job${queueDepth === 1 ? "" : "s"} ahead on single local worker (~${queueWaitSec} s wait).`
      : "Queue: no jobs ahead on single local worker (0 s wait).";

  const uncertaintyShort =
    uncertaintyPct != null ? `±${uncertaintyPct}%` : "";
  const uncertaintyNote =
    typeof est.uncertainty_note === "string" && est.uncertainty_note.trim()
      ? est.uncertainty_note.trim()
      : uncertaintyPct != null
        ? `Estimated uncertainty ±${uncertaintyPct}%.`
        : "";

  return {
    detectionDone: Boolean(detectionDone),
    detSec,
    genSec,
    genWithQueueSec,
    previewTotalSec,
    queueDepth,
    queueWaitSec,
    warmupSec,
    estFps,
    totalFrames,
    devCode,
    devName,
    warmupShort,
    queueShort,
    queueAssumption,
    uncertaintyPct,
    uncertaintyShort,
    uncertaintyNote,
    verifiedWorkload: est.verified_workload,
  };
}

/**
 * Format active or terminal job progress while enforcing strict telemetry rules:
 * - Waiting/loading before frame data shows plain-language message and indeterminate progress.
 * - Stale updates preserve last confirmed progress & frame counts, mark stale, and hide live rate/ETA.
 * - Unknown total shows completed frames with indeterminate progress.
 * - At the last frame or rendering/validating_output, shows finalizing/checking output (no stale ETA).
 * - Processing speed uses explicit `frames/s` labels; ETA states its exact scope.
 */
export function formatLiveProgress(
  input,
  { kind = "generation", stale = false, cancelling = false, queuePosition = 0 } = {},
) {
  const job = input || {};
  const state = job.state || job.status || "queued";
  const framesDone = isNonNeg(job.framesDone ?? job.frames_done)
    ? Math.round(job.framesDone ?? job.frames_done)
    : null;
  const framesTotal = isPositive(job.framesTotal ?? job.frames_total)
    ? Math.round(job.framesTotal ?? job.frames_total)
    : null;
  const rawProgress = isNonNeg(job.progress) ? Math.min(1, job.progress) : null;
  const rawFps = isPositive(job.fps) ? job.fps : null;
  const rawEta = isNonNeg(job.eta ?? job.eta_seconds)
    ? Number(job.eta ?? job.eta_seconds)
    : null;
  const elapsedMs = isNonNeg(job.elapsed ?? job.elapsed_ms)
    ? Number(job.elapsed ?? job.elapsed_ms)
    : null;
  const rawMsg =
    typeof (job.message ?? job.stage_message) === "string"
      ? (job.message ?? job.stage_message).trim()
      : "";

  const isCompleted = state === "completed";
  const isTerminal = isCompleted || state === "failed" || state === "cancelled";
  const hasDone = framesDone !== null;
  const hasTotal = framesTotal !== null;
  const atLastFrame = hasTotal && hasDone && framesDone >= framesTotal;
  const isWaitingPhase =
    !isTerminal &&
    ((WAITING_STATES.has(state) && (!hasDone || framesDone === 0)) || !hasDone);
  const isFinalizing =
    !isTerminal &&
    !cancelling &&
    (FINALIZING_STATES.has(state) ||
      (kind === "generation" && atLastFrame));

  let stageHeadline;
  if (cancelling) {
    stageHeadline = "Cancellation requested · awaiting confirmation";
  } else if (stale && !isTerminal) {
    stageHeadline = "Stalled · Waiting for updated progress";
  } else if (isFinalizing) {
    if (state === "validating_output") {
      stageHeadline = "Checking generated output";
    } else if (state === "audio_processing") {
      stageHeadline = "Preserving original audio";
    } else if (state === "rendering") {
      stageHeadline = "Finalizing & encoding MP4";
    } else {
      stageHeadline = "Finalizing output";
    }
  } else if (state === "queued" && queuePosition > 0) {
    stageHeadline = `Queued on local worker (#${queuePosition})`;
  } else if (rawMsg && rawMsg.toLowerCase() !== state.toLowerCase()) {
    stageHeadline = rawMsg;
  } else {
    stageHeadline = formatStage(state);
  }

  // Never extrapolate progress with a timer. Keep undefined (indeterminate) while waiting or unknown total.
  let progressValue;
  if (isCompleted) {
    progressValue = 1;
  } else if (isWaitingPhase || !hasTotal) {
    progressValue = undefined;
  } else if (hasDone) {
    progressValue = Math.min(1, Math.max(0, framesDone / framesTotal));
  } else if (rawProgress !== null) {
    progressValue = rawProgress;
  } else {
    progressValue = undefined;
  }

  const pct =
    hasTotal && hasDone
      ? Math.min(100, Math.floor((framesDone / framesTotal) * 100))
      : null;

  let frameLabel;
  if (!hasDone) {
    frameLabel = "Waiting for frame data";
  } else if (hasTotal) {
    frameLabel = `${framesDone}/${framesTotal} frames${pct !== null ? ` (${pct}%)` : ""}`;
  } else {
    frameLabel = `${framesDone} frames (total pending)`;
  }

  let etaLabel = null;
  if (cancelling) {
    etaLabel = "Stopping at next checkpoint";
  } else if (stale && !isTerminal) {
    etaLabel = "Live rate & countdown paused";
  } else if (isFinalizing) {
    etaLabel =
      state === "validating_output"
        ? "Verifying MP4 playback & disclosure"
        : "Finalizing MP4 before preview opens";
  } else if (isWaitingPhase || (hasDone && framesDone === 0)) {
    etaLabel =
      state === "queued"
        ? "Waiting in single-worker queue"
        : kind === "generation"
          ? "Waiting for initial frame rate"
          : kind === "export"
            ? "Preparing export"
            : "Preparing analysis";
  } else if (isPositive(rawEta) && !isTerminal) {
    if (kind === "export") {
      etaLabel = `~${rawEta.toFixed(1).replace(/\.0$/, "")} s left (MP4 encoding)`;
    } else if (kind === "generation") {
      etaLabel = `~${rawEta.toFixed(1).replace(/\.0$/, "")} s left (frame processing)`;
    } else {
      etaLabel = `~${rawEta.toFixed(1).replace(/\.0$/, "")} s left (analysis)`;
    }
  }

  // Show live processing rate ONLY when fresh, actively processing frames (>0), and not finalizing/stale.
  const canShowLiveRate =
    !stale &&
    !cancelling &&
    !isTerminal &&
    !isWaitingPhase &&
    !isFinalizing &&
    hasDone &&
    framesDone > 0 &&
    rawFps !== null;

  const rateLabel = canShowLiveRate
    ? `~${rawFps} frames/s processing`
    : null;

  const elapsedLabel =
    isPositive(elapsedMs) ? `${(elapsedMs / 1000).toFixed(1)} s elapsed` : null;

  const milestoneKey = cancelling
    ? "cancelling"
    : stale && !isTerminal
      ? "stale"
      : isFinalizing
        ? `finalizing:${state}`
        : state;

  return {
    state,
    milestoneKey,
    stageHeadline,
    frameLabel,
    etaLabel,
    rateLabel,
    elapsedLabel,
    progressValue,
    isWaitingPhase,
    isFinalizing,
    isStale: Boolean(stale && !isTerminal),
  };
}

/**
 * Build user-facing completion timing rows strictly from supported fields in a job response.
 * Omits absent metrics and omits internal system diagnostics (RSS, VRAM, SHA-256, DB write ms).
 */
export function buildCompletionBreakdown(job) {
  if (!job || typeof job !== "object") return { summary: null, rows: [], hasBenchmarkDetails: false };

  const rows = [];
  const framesDone = isNonNeg(job.frames_done) ? Math.round(job.frames_done) : null;
  const replaced = isNonNeg(job.replaced_frames) ? Math.round(job.replaced_frames) : null;
  const skipped = isNonNeg(job.skipped_frames) ? Math.round(job.skipped_frames) : 0;

  if (replaced !== null && framesDone !== null) {
    rows.push({
      label: "Processed frames",
      value: `${replaced}/${framesDone} replaced${skipped > 0 ? ` · ${skipped} skipped` : ""}`,
    });
  }

  const elapsedMs = isPositive(job.elapsed_ms) ? job.elapsed_ms : null;
  const avgFps = isPositive(job.fps) ? job.fps : null;
  if (elapsedMs !== null) {
    rows.push({
      label: "Total generation time",
      value: `${(elapsedMs / 1000).toFixed(2)} s`,
      note: "includes setup & output check",
    });
  }
  if (avgFps !== null && elapsedMs !== null) {
    rows.push({
      label: "Overall generation rate",
      value: `${avgFps} frames/s avg`,
      note: "frames ÷ total generation time",
    });
  }

  const bm = job.benchmark && typeof job.benchmark === "object" ? job.benchmark : null;
  let hasBenchmarkDetails = false;

  if (bm) {
    if (isNonNeg(bm.load_ms)) {
      hasBenchmarkDetails = true;
      rows.push({
        label: "Model startup",
        value:
          bm.load_ms === 0
            ? "0.00 s (warm)"
            : `${(bm.load_ms / 1000).toFixed(2)} s (cold load)`,
      });
    }
    if (isNonNeg(bm.reference_extract_ms)) {
      hasBenchmarkDetails = true;
      rows.push({
        label: "Reference prep",
        value: `${(bm.reference_extract_ms / 1000).toFixed(2)} s`,
      });
    }
    const tms = bm.timing_ms && typeof bm.timing_ms === "object" ? bm.timing_ms : null;
    if (bm.model === "simswap_unofficial_512" && Array.isArray(bm.gpu_samples)) {
      if (["mixed", "fp32"].includes(bm.generator_precision)) {
        hasBenchmarkDetails = true;
        rows.push({
          label: "Generator precision",
          value: bm.generator_precision === "mixed" ? "Mixed FP16 / FP32" : "FP32",
        });
      }
      if (isPositive(tms?.swap_ms)) {
        hasBenchmarkDetails = true;
        rows.push({
          label: "SimSwap 512",
          value: `${(tms.swap_ms / 1000).toFixed(2)} s`,
          note: "inference and tensor processing within render time",
        });
      }
      // The first reading can still reflect the GPU's idle clock.
      const clocks = bm.gpu_samples
        .filter(s => s?.frame > 1 && isPositive(s.clock_mhz) && s.utilization_pct >= 60)
        .map(s => s.clock_mhz);
      if (clocks.length && job.active_device === "dml") {
        const low = Math.min(...clocks), high = Math.max(...clocks);
        hasBenchmarkDetails = true;
        rows.push({
          label: "GPU clock under load",
          value: `${low === high ? low : low + "–" + high} MHz`,
          note: "sampled at 60% GPU utilization or higher",
        });
      }
    }
    if (tms && isPositive(tms.total_ms)) {
      hasBenchmarkDetails = true;
      rows.push({
        label: "Full render stage",
        value: `${(tms.total_ms / 1000).toFixed(2)} s`,
        note: "video loop, audio mux & validation",
      });
    }
    if (Array.isArray(bm.windows) && bm.windows.length > 0) {
      const lastWin = bm.windows[bm.windows.length - 1];
      if (lastWin && isPositive(lastWin.fps)) {
        hasBenchmarkDetails = true;
        rows.push({
          label: "Frame loop speed",
          value: `${lastWin.fps} frames/s`,
          note: "before finalization",
        });
      }
    }
    if (tms && isPositive(tms.audio_ms)) {
      hasBenchmarkDetails = true;
      rows.push({
        label: "Audio preservation",
        value: `${(tms.audio_ms / 1000).toFixed(2)} s`,
      });
    }
    if (tms && isPositive(tms.finalize_ms)) {
      hasBenchmarkDetails = true;
      rows.push({
        label: "Output playback check",
        value: `${(tms.finalize_ms / 1000).toFixed(2)} s`,
      });
    }
  }

  if (job.active_device || job.execution_provider) {
    rows.push({
      label: "Execution device",
      value: deviceLabel(job.active_device, job.execution_provider),
    });
  }

  const summaryParts = [];
  if (elapsedMs !== null) summaryParts.push(`Generated in ${(elapsedMs / 1000).toFixed(1)} s`);
  if (avgFps !== null && elapsedMs !== null) summaryParts.push(`${avgFps} frames/s avg`);
  if (job.active_device || job.execution_provider) {
    summaryParts.push(deviceLabel(job.active_device, job.execution_provider));
  }

  return {
    summary: summaryParts.length ? summaryParts.join(" · ") : null,
    rows,
    hasBenchmarkDetails,
  };
}
