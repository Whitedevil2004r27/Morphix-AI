import { request } from "./client";

export const startDetection = (body, signal) =>
  request("/detections", { body, method: "POST", signal });

export const detect = startDetection;

export const getDetection = (id, { includeFrames = true, signal } = {}) =>
  request(
    "/detections/" +
      encodeURIComponent(id) +
      "?include_frames=" +
      (includeFrames ? "true" : "false"),
    { signal },
  );

export const getDetectionEvents = (id, after = 0, signal) =>
  request(
    "/detections/" +
      encodeURIComponent(id) +
      "/events?after=" +
      encodeURIComponent(after),
    { signal },
  );

export const cancelDetection = (id, reason = "user_requested", signal) =>
  request("/detections/" + encodeURIComponent(id) + "/cancel", {
    method: "POST",
    body: { reason },
    signal,
  });

export const getTrackThumbnail = (detectionId, trackId, signal) =>
  request(
    "/detections/" +
      encodeURIComponent(detectionId) +
      "/tracks/" +
      encodeURIComponent(trackId) +
      "/thumbnail",
    { signal, binary: true },
  );

export const validateReference = (body, signal) =>
  request("/detections/reference", { method: "POST", body, signal });

export const getFaces = (id, signal) =>
  request("/detections/" + encodeURIComponent(id) + "/faces", { signal });
