import { request } from "./client";
export const submitExport = (body, signal) =>
  request("/exports", { method: "POST", body, signal });
export const getExport = (id, signal) =>
  request("/exports/" + encodeURIComponent(id), { signal });
