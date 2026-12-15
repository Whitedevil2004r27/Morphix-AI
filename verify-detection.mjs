// Run with the local backend listening on 8000. Uses a fresh disposable workspace key.
import { createServer } from "vite";
import { readFile } from "node:fs/promises";
import assert from "node:assert/strict";
const storage = new Map();
Object.defineProperty(globalThis, "localStorage", {
  value: {
    getItem: (k) => storage.get(k),
    setItem: (k, v) => storage.set(k, v),
  },
  configurable: true,
});
const server = await createServer({
  server: { middlewareMode: true, hmr: false, watch: null },
  appType: "custom",
  optimizeDeps: { noDiscovery: true },
});
const load = (name) => server.ssrLoadModule("/src/api/" + name + ".js");
try {
  const media = await load("media"),
    api = await load("detection"),
    projects = await load("projects");
  const ids = [];
  let project;
  try {
    async function upload(name, kind) {
      const file = new File([await readFile("public/" + name)], name);
      const { data } = await media.upload(file, kind, true);
      ids.push(data.id);
      return [data.id, file];
    }
    const [video_id, video] = await upload("original.mp4", "video");
    const { data: job } = await api.startDetection({
      video_id,
      consent: true,
      end: 1,
      device: "cpu",
    });
    let d;
    for (let i = 0; i < 300; i++) {
      d = (await api.getDetection(job.id, { includeFrames: false })).data;
      if (["completed", "cancelled", "failed"].includes(d.state)) break;
      await new Promise((resolve) => setTimeout(resolve, 200));
    }
    assert.equal(d.state, "completed");
    const tracks = (await api.getFaces(job.id)).data.faces;
    const id = tracks[0].track_id;
    const [media_id, ref] = await upload("result.webp", "reference");
    const { data: validation } = await api.validateReference({
      media_id,
      consent: true,
    });
    assert.ok(validation.valid);
    project = (
      await projects.snapshot({
        name: "Synthetic QA",
        video,
        tracks,
        activeTrackId: id,
        consent: true,
        start: 0,
        end: 1,
        serverVideoId: video_id,
        detectionId: job.id,
        serverRefIds: { [id]: media_id },
        refsByTrack: { [id]: ref },
        refValidation: { [id]: validation },
      })
    ).data;
    const restored = await projects.restore(project.id);
    assert.equal(restored.activeTrackId, id);
    assert.equal(restored.detectionId, job.id);
    assert.ok(
      restored.frames.length &&
        restored.tracks[0].thumbBlob.size &&
        restored.refsByTrack[id].size,
    );
    assert.equal(restored.consent, false);
    console.log(
      "PASS upload, detection, portrait, assignment, save and restore",
    );
  } finally {
    if (project) await projects.deleteProject(project.id);
    for (const id of ids)
      try {
        await media.deleteMedia(id);
      } catch (e) {
        if (e.status !== 404) throw e;
      }
  }
} finally {
  await server.close();
}
