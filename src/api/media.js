import { request } from "./client";
export function upload(file, kind, consent, signal, onUpload) {
  if (consent !== true) throw new Error("Confirm media permission first.");
  const body = new FormData();
  body.append("file", file, "media");
  return request("/media?kind=" + encodeURIComponent(kind), {
    method: "POST",
    body,
    onUpload,
    headers: { "X-Consent": "true" },
    signal,
  });
}
export const metadata = (id, signal) =>
  request("/media/" + encodeURIComponent(id), { signal });
export const downloadMedia = (id, signal) =>
  request("/media/" + encodeURIComponent(id) + "?content=true", {
    signal,
    binary: true,
  });
export const deleteMedia = (id, signal) =>
  request("/media/" + encodeURIComponent(id), { signal, method: "DELETE" });
