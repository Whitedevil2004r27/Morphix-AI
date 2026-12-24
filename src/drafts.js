import { entries, createStore } from "idb-keyval";
import { workspaceId } from "./api/client";
const files = new WeakMap();
const storage = createStore("morphix-studio", "drafts");
const scope = workspaceId();
const slots = (p) => ({
  source: p.video,
  ...p.refsByTrack,
  ...Object.fromEntries((p.refs || []).map((x, i) => ["slot" + i, x])),
});
// Restore only the selected draft. New drafts never duplicate media into IndexedDB.
export async function restoreInputs(draft, signal) {
  const { downloadMedia } = await import("./api/media");
  const { getDetection, getTrackThumbnail } = await import("./api/detection");
  async function file(id) {
    const { data } = await downloadMedia(id, signal);
    return new File([data], "Local media." + data.type.split("/")[1], {
      type: data.type,
    });
  }
  async function sample(name) {
    const response = await fetch("/" + name, { signal });
    if (!response.ok) throw Error("Sample unavailable");
    const blob = await response.blob();
    return new File([blob], "Synthetic sample " + name, { type: blob.type });
  }
  const video = draft.video || (draft.serverVideoId
    ? await file(draft.serverVideoId)
    : draft.syntheticDemo
      ? await sample("original.mp4")
      : null);
  const refs = draft.syntheticDemo
    ? [await sample("result.webp"), null]
    : draft.refs || [null, null];
  const refsByTrack = {...draft.refsByTrack};
  for (const [track, id] of Object.entries(draft.serverRefIds || {})) {
    if (id && !refsByTrack[track]) refsByTrack[track] = await file(id);
  }
  const analysis = draft.detectionId
    ? (await getDetection(draft.detectionId, { includeFrames: true, signal }))
        .data
    : null;
  const tracks = await Promise.all(
    (analysis?.tracks || []).map(async (t) => {
      let thumbBlob = null;
      try {
        thumbBlob = (
          await getTrackThumbnail(draft.detectionId, t.track_id, signal)
        ).data;
      } catch {
        if (signal?.aborted) throw signal.reason;
      }
      return { ...t, thumbBlob };
    }),
  );
  return {
    ...draft,
    video,
    refs,
    refsByTrack,
    tracks,
    frames: analysis?.frames || [],
    sceneCuts: analysis?.scene_cuts || [],
    detectionBenchmark: analysis?.benchmark,
    consent: false,
    restoreInputs: false,
  };
}
export async function loadDrafts() {
  const prefix = await scope;
  const records = new Map(await entries(storage));
  const result = [];
  for (const [key, value] of records) {
    if (!key.startsWith(prefix + "/draft/")) continue;
    const read = (k) => {
      const id = value.assets[k],
        file = records.get(prefix + "/file/" + id);
      if (file) files.set(file, id);
      return file || null;
    };
    const refsByTrack = Object.fromEntries(
      Object.keys(value.assets)
        .filter((k) => !["source", "slot0", "slot1"].includes(k))
        .map((k) => [k, read(k)]),
    );
    result.push({
      ...value,
      video: read("source"),
      refs: [read("slot0"), read("slot1")],
      refsByTrack,
      consent: false,
    });
  }
  // Import pre-2.7 browser drafts once for this browser's existing local workspace.
  if (!records.has("legacy-imported")) {
    for (const [id, old] of await entries()) {
      if (
        !old?.id ||
        old.id !== id ||
        !old.settings ||
        result.some((x) => x.id === id)
      )
        continue;
      const item = { ...old, consent: false, generatedVideo: null };
      await persist(item);
      result.push(item);
    }
    await storage("readwrite", (s) => s.put(true, "legacy-imported"));
  }
  return result;
}
export async function persist(p, remove = false) {
  const prefix = await scope,
    key = prefix + "/draft/" + p.id;
  // Keep existing legacy references while their files are still in use.
  const assets = {},
    adds = new Map();
  for (const [slot, file] of Object.entries(slots(p))) {
    if (file && files.has(file)) {
      const id = files.get(file);
      assets[slot] = id;
      adds.set(id, file);
    }
  }
  const fields = [
    "id",
    "name",
    "date",
    "settings",
    "output",
    "device",
    "start",
    "end",
    "duration",
    "dimensions",
    "sourceFps",
    "serverVideoId",
    "serverRefIds",
    "serverProjectId",
    "active",
    "multiple",
    "activeTrackId",
    "detectionId",
    "pendingDetection","pendingScan",
    "pendingGeneration",
    "submittingProject",
    "generatedStart",
    "reviewed",
    "syntheticDemo",
    "filename",
  ];
  const record = {
    ...Object.fromEntries(fields.map((k) => [k, p[k]])),
    assets,
    restoreInputs: Boolean(p.serverVideoId || p.syntheticDemo),
    generatedJob: p.generatedJob?.id ? { id: p.generatedJob.id } : null,
    refValidation: Object.fromEntries(
      Object.entries(p.refValidation || {})
        .filter(([id]) => p.serverRefIds?.[id])
        .map(([id, v]) => [
          id,
          {
            valid: v?.valid === true,
            face_index: v?.face_index,
            restored: true,
          },
        ]),
    ),
    tracks: [],
    frames: [],
    sceneCuts: [],
    consent: false,
  };
  // Reference counts and draft metadata commit in one IndexedDB transaction.
  return storage(
    "readwrite",
    (s) =>
      new Promise((resolve, reject) => {
        s.transaction.oncomplete = () => resolve();
        s.transaction.onabort = () => reject(s.transaction.error);
        const previous = s.get(key);
        previous.onsuccess = () => {
          const old = new Set(Object.values(previous.result?.assets || {}));
          const next = new Set(remove ? [] : adds.keys());
          for (const id of new Set([...old, ...next])) {
            if (next.has(id) === old.has(id)) continue;
            const ref = prefix + "/count/" + id,
              k = prefix + "/file/" + id;
            const count = s.get(ref);
            count.onsuccess = () => {
              const n = (count.result || 0) + (next.has(id) ? 1 : -1);
              if (n > 0) {
                s.put(n, ref);
                if (!count.result) s.put(adds.get(id), k);
              } else {
                s.delete(ref);
                s.delete(k);
              }
            };
          }
          if (remove) s.delete(key);
          else s.put(record, key);
        };
      }),
  );
}
export async function resetDrafts() {
  const prefix = (await scope) + "/";
  await storage(
    "readwrite",
    (s) =>
      new Promise((resolve, reject) => {
        s.transaction.oncomplete = () => resolve();
        s.transaction.onabort = () => reject(s.transaction.error);
        s.delete(IDBKeyRange.bound(prefix, prefix + "\uffff"));
      }),
  );
  localStorage.removeItem("morphixActive");
  localStorage.removeItem("morphixDefaults");
}
export function preferences() {
  try {
    const data = JSON.parse(localStorage.morphixDefaults || "{}");
    const choices = {
      device: ["auto", "cpu", "dml", "cuda"],
      preset: ["balanced", "fast", "high"],
      compression: ["High", "Standard", "Maximum"],
      resolution: ["Original", "480p", "720p", "1080p"],
    };
    return Object.fromEntries(
      Object.entries(choices).map(([k, values]) => [
        k,
        values.includes(data?.[k]) ? data[k] : values[0],
      ]),
    );
  } catch {
    return {};
  }
}
