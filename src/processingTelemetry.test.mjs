import test from "node:test";
import assert from "node:assert/strict";
import {
  buildCompletionBreakdown,
  deviceLabel,
  formatLiveProgress,
  formatSeconds,
  formatStage,
  summarizeEstimate,
} from "./processingTelemetry.js";

test("SimSwap timings omit startup and idle GPU clock samples", () => {
  const job = {
    active_device: "dml",
    benchmark: {
      model: "simswap_unofficial_512",
      generator_precision: "mixed",
      timing_ms: { swap_ms: 13018 },
      gpu_samples: [
        { frame: 1, clock_mhz: 232, utilization_pct: 100 },
        { frame: 22, clock_mhz: 300, utilization_pct: 10 },
        { frame: 66, clock_mhz: 1605, utilization_pct: 77 },
      ],
    },
  };
  const { rows } = buildCompletionBreakdown(job);
  assert.ok(rows.some(row => row.value === "13.02 s"));
  assert.ok(rows.some(row => row.value === "Mixed FP16 / FP32"));
  assert.ok(rows.some(row => row.value === "1605 MHz"));
  job.active_device = "cpu";
  assert.ok(!buildCompletionBreakdown(job).rows.some(row => row.value.includes("MHz")));
});

test("deviceLabel maps hardware identifiers clearly", () => {
  assert.equal(deviceLabel("dml", "DmlExecutionProvider"), "GPU (DirectML)");
  assert.equal(deviceLabel("cuda", null), "GPU (CUDA)");
  assert.equal(deviceLabel("cpu", "CPUExecutionProvider"), "CPU");
  assert.equal(deviceLabel(null, null), "Offline");
});

test("formatStage and formatSeconds handle defaults cleanly", () => {
  assert.equal(formatStage("replacing_faces"), "Replacing faces");
  assert.equal(formatStage("custom_step_name"), "Custom step name");
  assert.equal(formatSeconds(12.34, 1), "12.3 s");
  assert.equal(formatSeconds(-1), null);
  assert.equal(formatSeconds(null), null);
});

test("summarizeEstimate keeps queue & uncertainty together and excludes separate export by default", () => {
  const estimate = {
    estimated_detection_seconds: 1.8,
    estimated_generation_seconds: 16.4,
    estimated_export_seconds: 9.5,
    estimated_total_seconds: 31.7,
    queue_depth: 1,
    queue_wait_seconds: 4.0,
    warmup_seconds: 2.5,
    estimated_fps: 11.1,
    total_frames: 96,
    device: "dml",
    model_warm: false,
    uncertainty_pct: 25,
    uncertainty_note: "First run includes model load.",
    verified_workload: true,
  };

  const beforeDetect = summarizeEstimate(estimate, { detectionDone: false });
  assert.equal(beforeDetect.detSec, 1.8);
  assert.equal(beforeDetect.genSec, 16.4);
  assert.equal(beforeDetect.genWithQueueSec, 20.4);
  assert.equal(beforeDetect.previewTotalSec, 22.2); // 1.8 + 16.4 + 4.0, NOT 31.7 with export!
  assert.equal(beforeDetect.queueShort, "1 queued (~4 s wait)");
  assert.equal(beforeDetect.uncertaintyShort, "±25%");
  assert.equal(beforeDetect.warmupShort, "includes ~2.5 s cold load");

  const afterDetect = summarizeEstimate(estimate, { detectionDone: true });
  assert.equal(afterDetect.detSec, 0);
  assert.equal(afterDetect.previewTotalSec, 20.4);

  const withExport = summarizeEstimate(estimate, {
    detectionDone: true,
    includeExport: true,
  });
  assert.equal(withExport.previewTotalSec, 29.9);
});

test("summarizeEstimate handles non-96 clips and warm runs cleanly", () => {
  const non96 = summarizeEstimate(
    {
      estimated_detection_seconds: 0.9,
      estimated_generation_seconds: 7.2,
      estimated_export_seconds: 3.1,
      queue_depth: 0,
      queue_wait_seconds: 0,
      warmup_seconds: 0,
      estimated_fps: 10.0,
      total_frames: 72,
      device: "dml",
      model_warm: true,
      uncertainty_pct: 15,
    },
    { detectionDone: true },
  );
  assert.equal(non96.totalFrames, 72);
  assert.equal(non96.warmupShort, "warm model");
  assert.equal(non96.queueShort, "queue empty (0 s wait)");
  assert.equal(non96.previewTotalSec, 7.2);
});

test("formatLiveProgress handles waiting, active frames/s, unknown total, and missing telemetry", () => {
  const waiting = formatLiveProgress({
    state: "loading_model",
    framesDone: 0,
    framesTotal: 96,
    progress: 0,
    fps: 0,
    eta: null,
  });
  assert.equal(waiting.isWaitingPhase, true);
  assert.equal(waiting.progressValue, undefined);
  assert.equal(waiting.frameLabel, "0/96 frames (0%)");
  assert.equal(waiting.etaLabel, "Waiting for initial frame rate");
  assert.equal(waiting.rateLabel, null);

  const missing = formatLiveProgress({ state: "queued" });
  assert.equal(missing.frameLabel, "Waiting for frame data");
  assert.equal(missing.progressValue, undefined);
  assert.equal(missing.etaLabel, "Waiting in single-worker queue");

  const active = formatLiveProgress({
    state: "replacing_faces",
    framesDone: 48,
    framesTotal: 96,
    fps: 11.13,
    eta: 4.3,
    elapsed: 6500,
  });
  assert.equal(active.progressValue, 0.5);
  assert.equal(active.frameLabel, "48/96 frames (50%)");
  assert.equal(active.rateLabel, "~11.13 frames/s processing");
  assert.equal(active.etaLabel, "~4.3 s left (frame processing)");
  assert.equal(active.elapsedLabel, "6.5 s elapsed");

  const unknownTotal = formatLiveProgress({
    state: "replacing_faces",
    framesDone: 25,
    framesTotal: 0,
    fps: 8.5,
  });
  assert.equal(unknownTotal.progressValue, undefined);
  assert.equal(unknownTotal.frameLabel, "25 frames (total pending)");
});

test("formatLiveProgress handles stale stall and last-frame finalization accurately", () => {
  const stalled = formatLiveProgress(
    {
      state: "replacing_faces",
      framesDone: 48,
      framesTotal: 96,
      fps: 11.13,
      eta: 4.3,
    },
    { stale: true },
  );
  assert.equal(stalled.isStale, true);
  assert.match(stalled.stageHeadline, /Waiting/);
  assert.equal(stalled.progressValue, 0.5);
  assert.equal(stalled.frameLabel, "48/96 frames (50%)");
  assert.equal(stalled.etaLabel, "Live rate & countdown paused");
  assert.equal(stalled.rateLabel, null);

  const lastFrame = formatLiveProgress({
    state: "replacing_faces",
    framesDone: 96,
    framesTotal: 96,
    fps: 11.13,
    eta: 0.1,
  });
  assert.equal(lastFrame.isFinalizing, true);
  assert.equal(lastFrame.stageHeadline, "Finalizing output");
  assert.equal(lastFrame.rateLabel, null);
  assert.equal(lastFrame.etaLabel, "Finalizing MP4 before preview opens");

  const validating = formatLiveProgress({
    state: "validating_output",
    framesDone: 96,
    framesTotal: 96,
  });
  assert.equal(validating.isFinalizing, true);
  assert.equal(validating.stageHeadline, "Checking generated output");

  const exp = formatLiveProgress(
    {
      state: "encoding",
      framesDone: 36,
      framesTotal: 72,
      fps: 24.0,
      eta: 1.5,
    },
    { kind: "export" },
  );
  assert.equal(exp.etaLabel, "~1.5 s left (MP4 encoding)");
});

test("buildCompletionBreakdown matches Phase 3.11 96-frame benchmark and omits absent/internal fields", () => {
  const cold96 = buildCompletionBreakdown({
    frames_done: 96,
    replaced_frames: 96,
    skipped_frames: 0,
    elapsed_ms: 15360,
    fps: 6.25,
    active_device: "dml",
    execution_provider: "DmlExecutionProvider",
    benchmark: {
      load_ms: 2100,
      reference_extract_ms: 420,
      timing_ms: { total_ms: 12840, audio_ms: 180, finalize_ms: 310 },
      windows: [{ frames: 96, fps: 11.13 }],
      peak_rss_bytes: 999999999,
      peak_gpu_used_mib: 1400,
      progress_db_ms: 18,
    },
  });

  const labels = cold96.rows.map((r) => r.label);
  assert.ok(labels.includes("Processed frames"));
  assert.ok(labels.includes("Total generation time"));
  assert.ok(labels.includes("Overall generation rate"));
  assert.ok(labels.includes("Model startup"));
  assert.ok(labels.includes("Frame loop speed"));
  assert.equal(
    cold96.rows.find((r) => r.label === "Overall generation rate").value,
    "6.25 frames/s avg",
  );
  assert.equal(
    cold96.rows.find((r) => r.label === "Frame loop speed").value,
    "11.13 frames/s",
  );
  assert.equal(
    cold96.rows.find((r) => r.label === "Model startup").value,
    "2.10 s (cold load)",
  );
  // Ensure internal diagnostics never leak into user rows
  const allText = JSON.stringify(cold96);
  assert.equal(/peak_rss|peak_gpu|progress_db|999999999/i.test(allText), false);

  const warmMinimal = buildCompletionBreakdown({
    frames_done: 72,
    replaced_frames: 70,
    skipped_frames: 2,
    elapsed_ms: 7200,
    fps: 10.0,
    benchmark: { load_ms: 0 },
  });
  assert.equal(
    warmMinimal.rows.find((r) => r.label === "Model startup").value,
    "0.00 s (warm)",
  );
  assert.equal(
    warmMinimal.rows.some((r) => r.label === "Audio preservation"),
    false,
  );
});
