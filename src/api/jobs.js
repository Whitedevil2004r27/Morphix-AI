import { request } from "./client";

export const submit = (body, signal) =>
  request("/jobs", { method: "POST", body, signal });

export const getJob = (id, signal) =>
  request("/jobs/" + encodeURIComponent(id), { signal });

export const events = (id, after = 0, signal) =>
  request(
    "/jobs/" +
      encodeURIComponent(id) +
      "/events?after=" +
      encodeURIComponent(after),
    { signal },
  );

export const cancel = (id, reason = "user_requested", signal) =>
  request("/jobs/" + encodeURIComponent(id) + "/cancel", {
    method: "POST",
    body: { reason },
    signal,
  });

export const checkPreview = (id, signal) =>
  request("/jobs/" + encodeURIComponent(id) + "/output?access_only=true", {
    signal,
  });

export const downloadOutput = (id, signal) =>
  request("/jobs/" + encodeURIComponent(id) + "/output", {
    signal,
    binary: true,
  });
