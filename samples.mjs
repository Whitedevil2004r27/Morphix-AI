// Offline renderer for the two synchronized synthetic performance samples.
import sharp from "sharp";
import encoder from "@ffmpeg-installer/ffmpeg";
import { spawn } from "node:child_process";
import { once } from "node:events";
const N = 768,
  FPS = 24,
  frames = 144;
const Z = new Float32Array(N * N),
  mask = Z.slice();
for (let k = 0; k < N * N; k++) {
  const a = Math.abs((2 * (k % N)) / N - 1),
    y = 1 - (2 * Math.floor(k / N)) / N;
  let g = (x, b, w, h) => Math.exp(-(((a - x) / w) ** 2 + ((y - b) / h) ** 2));
  Z[k] =
    0.41 * g(0, 0.15, 0.57, 0.83) +
    0.13 * g(0, -0.04, 0.095, 0.22) +
    0.07 * g(0.31, -0.04, 0.17, 0.15) -
    0.068 * g(0.26, 0.27, 0.13, 0.08) +
    0.05 * g(0.24, 0.4, 0.25, 0.08) +
    0.07 * g(0, -0.29, 0.2, 0.08) +
    0.055 * g(0, -0.49, 0.19, 0.11);
  mask[k] = Math.min(1, (1 - a) * 6, (1 - Math.abs(y)) * 6);
}
for (let name of ["original", "result"]) {
  const raw = await sharp("public/" + name + ".webp")
    .resize(N, N)
    .removeAlpha()
    .raw()
    .toBuffer();
  let proc = spawn(
    encoder.path,
    [
      "-loglevel",
      "error",
      "-y",
      "-f",
      "rawvideo",
      "-pix_fmt",
      "rgb24",
      "-s",
      "768x768",
      "-r",
      "24",
      "-i",
      "pipe:0",
      "-f",
      "lavfi",
      "-i",
      "aevalsrc=0.024*sin(2*PI*110*t)+0.012*sin(2*PI*165*t)+0.01*sin(2*PI*220*t):d=6",
      "-af",
      "afade=in:d=1,afade=out:st=4:d=2",
      "-c:v",
      "libx264",
      "-crf",
      "17",
      "-preset",
      "fast",
      "-pix_fmt",
      "yuv420p",
      "-movflags",
      "+faststart",
      "public/" + name + ".mp4",
    ],
    { stdio: ["pipe", "ignore", "inherit"], windowsHide: true },
  );
  let finished = once(proc, "exit");
  for (let i = 0; i < frames; i++) {
    const t = (i / frames) * Math.PI * 2,
      yaw = 0.145 * Math.sin(t) + 0.033 * Math.sin(2 * t),
      pitch = 0.06 * Math.sin(t * 2 + 0.5),
      roll = 0.028 * Math.sin(t - 0.5);
    let out = Buffer.allocUnsafe(raw.length);
    for (let k = 0; k < Z.length; k++) {
      let x = k % N,
        y = (k / N) | 0,
        u = x - N / 2,
        v = y - N * 0.4;
      // Inverse orthographic projection with a depth refinement pass
      let depth = Z[k] * N * 0.5;
      let X = x - mask[k] * (depth * yaw + v * roll),
        Y = y - mask[k] * (depth * pitch - u * roll);
      depth = Z[Math.floor(Y) * N + Math.floor(X)] * N * 0.5;
      X = x - mask[k] * (depth * yaw + v * roll);
      Y = y - mask[k] * (depth * pitch - u * roll);
      let ix = Math.floor(X),
        iy = Math.floor(Y),
        dx = X - ix,
        dy = Y - iy,
        j = (iy * N + ix) * 3;
      if (ix < 0 || iy < 0 || ix >= N - 1 || iy >= N - 1) {
        out.fill(0, k * 3, k * 3 + 3);
        continue;
      }
      for (let c = 0; c < 3; c++, j++) {
        let A = raw[j] * (1 - dx) + raw[j + 3] * dx,
          B = raw[j + N * 3] * (1 - dx) + raw[j + N * 3 + 3] * dx;
        out[k * 3 + c] = Math.min(
          255,
          (A * (1 - dy) + B * dy) * (1 + (0.35 * yaw * u) / N) + 0.5,
        );
      }
    }
    if (!proc.stdin.write(out)) await once(proc.stdin, "drain");
  }
  proc.stdin.end();
  if ((await finished)[0] !== 0) throw Error("Encoding failed");
  console.log(name + " rendered");
}
