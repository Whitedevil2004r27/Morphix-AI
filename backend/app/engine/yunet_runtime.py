"""Optional accelerator for the official static-shape YuNet graph.
Only advertise an EP after a profiled forward pass executes nodes on it."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np
import onnxruntime as ort


class AcceleratedYuNet:
    def __init__(self, path, provider):
        with TemporaryDirectory() as tmp:
            options = ort.SessionOptions()
            options.log_severity_level = 3
            options.enable_mem_pattern = False
            options.intra_op_num_threads = 2
            options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
            options.enable_profiling = True
            options.profile_file_prefix = str(Path(tmp) / "probe")
            self.session = ort.InferenceSession(
                str(path), options, providers=[provider, "CPUExecutionProvider"]
            )
            self.session.disable_fallback()
            self.name = self.session.get_inputs()[0].name
            self.outputs = [v.name for v in self.session.get_outputs()]
            probe = self.session.run(None, {self.name: np.zeros((1, 3, 640, 640), np.float32)})
            events = json.loads(Path(self.session.end_profiling()).read_text())
            if not any(
                e.get("args", {}).get("provider") == provider
                and "Memcpy" not in e.get("name", "")
                for e in events
            ) or not all(np.isfinite(a).all() for a in probe):
                raise RuntimeError("No verified GPU graph execution")
            self.provider = provider

    def infer(self, image, score, nms):
        h, w = image.shape[:2]
        if max(w, h) > 640:
            raise ValueError("Static YuNet input is 640 square")
        tensor = np.zeros((1, 3, 640, 640), np.float32)
        tensor[0, :, :h, :w] = image.transpose(2, 0, 1)
        out = dict(zip(self.outputs, self.session.run(None, {self.name: tensor}), strict=True))
        rows = []
        for stride in (8, 16, 32):
            cols = 640 // stride
            conf = np.sqrt(
                np.clip(out[f"cls_{stride}"].ravel(), 0, 1)
                * np.clip(out[f"obj_{stride}"].ravel(), 0, 1)
            )
            for i in np.flatnonzero(conf >= score):
                y, x = divmod(int(i), cols)
                grid = np.array([x, y], dtype=np.float32)
                box = out[f"bbox_{stride}"][0, i]
                center = (grid + box[:2]) * stride
                if center[0] >= w or center[1] >= h:
                    continue
                size = np.exp(np.clip(box[2:], -8, 8)) * stride
                pts = (out[f"kps_{stride}"][0, i].reshape(5, 2) + grid) * stride
                rows.append([*(center - size * 0.5), *size, *pts.ravel(), conf[i]])
        if not rows:
            return []
        raw = np.array(rows, dtype=np.float32)
        keep = cv2.dnn.NMSBoxes(raw[:, :4].tolist(), raw[:, 14].tolist(), score, nms)
        return raw[np.asarray(keep, dtype=int).reshape(-1)]
