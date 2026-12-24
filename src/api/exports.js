import { request } from "./client";
export const submitExport = (body, signal) =>
  request("/exports", { method: "POST", body, signal });
export const getExport = (id, signal) =>
  request("/exports/" + encodeURIComponent(id), { signal });

export const listExports = (offset = 0, signal) =>
  request("/exports?limit=10&offset=" + offset, { signal });
export const cancelExport = (id) =>
  request("/exports/" + encodeURIComponent(id) + "/cancel", { method: "POST" });
export const deleteExport = (id) =>
  request("/exports/" + encodeURIComponent(id), { method: "DELETE" });
export const downloadExport = (id, inline = false) =>
  request("/exports/" + encodeURIComponent(id) + "/download?inline=" + inline, {
    binary: true,
  });
export const exportEvents = (id, after = 0) =>
  request("/exports/" + encodeURIComponent(id) + "/events?after=" + after);

// Stream larger deliveries directly to a user-selected file where supported.
// The writable commits only after the authorized response ends at the expected size.
export async function saveExport(item, suggestedName) {
  const handle = await window.showSaveFilePicker({
    suggestedName,
    types: [{ description: "H.264 video", accept: { "video/mp4": [".mp4"] } }],
  });
  const { data } = await request(
    "/exports/" + encodeURIComponent(item.id) + "/download",
    { stream: true },
  );
  let total = 0;
  const check = new TransformStream({
    transform(chunk, controller) {
      total += chunk.byteLength;
      if (total > item.size_bytes)
        throw Error("Unexpected export size. Retry the download.");
      controller.enqueue(chunk);
    },
    flush() {
      if (total !== item.size_bytes)
        throw Error("Incomplete export. Retry the download.");
    },
  });
  await data.pipeThrough(check).pipeTo(await handle.createWritable());
}
