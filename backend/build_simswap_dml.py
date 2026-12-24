"""Build the optional local SimSwap DirectML cache. No network or media access."""

import hashlib
import tempfile
from pathlib import Path

import numpy as np
import onnx
import onnxruntime as ort
from onnx import helper, numpy_helper

from app.engine.models import verify_model
from app.engine.simswap_dml import CACHE_NAME, CACHE_SHA256, SOURCE_SHA256


def mixed_graph(model):
    """Convert spatial operations in the pinned, constant-folded graph only.

    Identity projection, residuals, reductions, variance and output stay FP32.
    Resize scales and integer pad shapes retain their original types.
    """
    graph = model.graph
    weights = {w.name: w for w in graph.initializer}
    nodes = []
    half = set()
    for node in graph.node:
        use_half = node.op_type in {"Conv", "Relu", "Pad", "Resize"}
        for index, name in enumerate(node.input):
            if not name:
                continue
            if name in weights:
                weight = weights[name]
                if (
                    use_half
                    and weight.data_type == onnx.TensorProto.FLOAT
                    and node.op_type != "Resize"
                ):
                    array = numpy_helper.to_array(weight).astype(np.float16)
                    weight.CopyFrom(numpy_helper.from_array(array, name))
                continue
            if (name in half) != use_half:
                cast = f"{node.name}_{index}_cast"
                dtype = onnx.TensorProto.FLOAT16 if use_half else onnx.TensorProto.FLOAT
                nodes.append(helper.make_node("Cast", [name], [cast], name=cast, to=dtype))
                node.input[index] = cast
        if use_half:
            half.update(node.output)
        nodes.append(node)
    del graph.node[:]
    graph.node.extend(nodes)
    del graph.value_info[:]
    return model


def main():
    spec = verify_model("simswap_unofficial_512")
    if spec.sha256 != SOURCE_SHA256:
        raise ValueError("Unsupported source revision")
    output = spec.path.with_name(CACHE_NAME)
    if output.is_symlink():
        raise ValueError("Refusing a linked cache destination")
    with tempfile.TemporaryDirectory(dir=spec.path.parent) as scratch:
        basic = Path(scratch) / "basic.onnx"
        opts = ort.SessionOptions()
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
        opts.optimized_model_filepath = str(basic)
        opts.intra_op_num_threads = 1
        ort.InferenceSession(str(spec.path), opts, providers=["CPUExecutionProvider"])
        model = mixed_graph(onnx.load(basic))
        onnx.checker.check_model(model)
        data = model.SerializeToString()
        if hashlib.sha256(data).hexdigest() != CACHE_SHA256:
            raise ValueError("Unexpected graph. Check the pinned ONNX and runtime versions.")
        tmp = Path(scratch) / CACHE_NAME
        tmp.write_bytes(data)
        tmp.replace(output)
    print("Verified local mixed-precision SimSwap cache installed.")


if __name__ == "__main__":
    main()
