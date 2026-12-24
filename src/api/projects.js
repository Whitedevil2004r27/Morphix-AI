import { getDetection, getTrackThumbnail } from "./detection";
import { getJob } from "./jobs";
import { request } from "./client";
import { upload, deleteMedia, metadata, downloadMedia } from "./media";

export const listProjects = (signal, offset = 0) =>
  request("/projects?limit=25&offset=" + offset, { signal });
export const createProject = (body, signal) =>
  request("/projects", { method: "POST", body, signal });
export const getProject = (id, signal) =>
  request("/projects/" + encodeURIComponent(id), { signal });
export const patchProject = (id, body, signal) =>
  request("/projects/" + encodeURIComponent(id), {
    body,
    method: "PATCH",
    signal,
  });
export const deleteProject = (id, signal) =>
  request("/projects/" + encodeURIComponent(id), { method: "DELETE", signal });

export const SETTING_FIELDS = {
  "Face model": ["replacement_model", "ghost_1_256"],
  "Identity strength": ["identity_strength", 85],
  "Expression preservation": ["expression_preservation", 95],
  "Skin tone blending": ["skin_tone_blending", 70],
  "Facial detail enhancement": ["facial_detail_enhancement", 55],
  "Motion consistency": ["motion_consistency", 90],
  "Edge blending": ["edge_blending", 75],
  "Lighting correction": ["lighting_correction", true],
  "Quality preset": ["quality_preset", "balanced"],
  "Restoration strength": ["restoration_strength", 45],
  "Occlusion protection": ["occlusion_protection", "enhanced"],
  "Face restoration": ["face_restoration", true],
  "Flicker reduction": ["flicker_reduction", true],
};

export const OUTPUT_FIELDS = {
  Resolution: ["resolution", "Original"],
  "Frame rate": ["frame_rate", "Original"],
  Format: ["format", "MP4"],
  Quality: ["quality", "High"],
  "Aspect ratio": ["aspect_ratio", "Original"],
  audio: ["preserve_audio", true],
};

function mapFields(data, definition, reverse = false) {
  return Object.fromEntries(
    Object.entries(definition).map(([label, [key, def]]) => {
      const transform = typeof def === "number";
      if (reverse && data[key] == null) return [label, def];
      if (reverse)
        return [label, transform ? Math.round(data[key] * 100) : data[key]];
      const value = data[label] ?? def;
      return [key, transform ? value / 100 : value];
    }),
  );
}

export const mapSettingsToBackend = (settings = {}) =>
  mapFields(settings, SETTING_FIELDS);

export const mapOutputToBackend = (output = {}) => ({
  ...mapFields(output, OUTPUT_FIELDS),
  ai_generated_label: true,
});

export async function snapshot(p, signal, { reuseUploaded = false } = {}) {
  const newlyUploaded = [];
  async function send(file, kind) {
    const { data } = await upload(file, kind, p.consent, signal);
    newlyUploaded.push(data.id);
    return data.id;
  }
  try {
    const video_id =
      (reuseUploaded || p.detectionId) && p.serverVideoId
        ? p.serverVideoId
        : await send(p.video, "video");
    const assignments = [];
    const hasTracks = Array.isArray(p.tracks) && p.tracks.length > 0;
    if (hasTracks) {
      const refsByTrack = p.refsByTrack || {};
      const serverRefIds = p.serverRefIds || {};
      const selected = p.multiple
        ? p.tracks.map((t) => t.track_id).filter((id) => refsByTrack[id])
        : [p.activeTrackId].filter((id) => id && refsByTrack[id]);
      for (const trackId of selected) {
        const refId =
          (reuseUploaded || p.detectionId) && serverRefIds[trackId]
            ? serverRefIds[trackId]
            : await send(refsByTrack[trackId], "reference");
        assignments.push({
          track_id: trackId,
          detection_id: p.detectionId,
          face_index: p.refValidation?.[trackId]?.face_index,
          reference_id: refId,
        });
      }
    }
    return await createProject(
      {
        name: p.name.trim() || "Untitled project",
        video_id,
        assignments,
        start: p.start,
        end: p.end,
        consent: p.consent,
        settings: mapSettingsToBackend(p.settings),
        output: { ...mapOutputToBackend(p.output), preserve_audio: true },
      },
      signal,
    );
  } catch (error) {
    await Promise.allSettled(
      newlyUploaded.map((id) => deleteMedia(id, AbortSignal.timeout(4000))),
    );
    throw error;
  }
}

export async function restore(id, signal) {
  const { data: p } = await getProject(id, signal);
  if (!p.video_id) throw new Error("The video has expired or was removed.");
  const { data: m } = await metadata(p.video_id, signal);
  async function file(mid) {
    const { data } = await downloadMedia(mid, signal);
    return new File([data], "Local copy." + data.type.split("/")[1], {
      type: data.type,
    });
  }
  const refs = [null, null];
  const refsByTrack = {};
  const detectionId = p.assignments[0]?.detection_id;
  const analysis = detectionId
    ? (await getDetection(detectionId, { signal })).data
    : null;
  const restoredTracks = await Promise.all(
    (analysis?.tracks || []).map(async (t) => ({
      ...t,
      thumbBlob: (await getTrackThumbnail(detectionId, t.track_id, signal))
        .data,
    })),
  );
  const refValidation = {},
    serverRefIds = {};
  for (const a of p.assignments) {
    const refFile = await file(a.reference_id);
    if (!detectionId) {
      if (!refs[0]) refs[0] = refFile;
      continue;
    }
    refsByTrack[a.track_id] = refFile;
    serverRefIds[a.track_id] = a.reference_id;
    refValidation[a.track_id] = {
      valid: true,
      face_index: a.face_index,
      restored: true,
    };
  }
  return {
    id: crypto.randomUUID(),
    serverProjectId: id,
    generatedJob: p.master_id ? (await getJob(p.master_id, signal)).data : null,
    generatedStart: p.start,
    sourceFps: m.fps,
    name: p.name,
    video: await file(p.video_id),
    refs,
    refsByTrack,
    tracks: restoredTracks,
    serverRefIds,
    refValidation,
    detectionId,
    serverVideoId: p.video_id,
    frames: analysis?.frames || [],
    sceneCuts: analysis?.scene_cuts || [],
    detectionBenchmark: analysis?.benchmark,
    activeTrackId: detectionId ? p.assignments[0]?.track_id : null,
    multiple: p.assignments.length > 1,
    active: refs[0] ? 0 : refs[1] ? 1 : 0,
    consent: false,
    start: p.start,
    end: p.end ?? m.duration,
    duration: m.duration,
    dimensions: m.width + " × " + m.height,
    settings: mapFields(p.settings, SETTING_FIELDS, true),
    output: mapFields(p.output, OUTPUT_FIELDS, true),
  };
}
