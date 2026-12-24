"""Loading TensorFlow Lite models with whichever runtime is installed."""

from __future__ import annotations

from pathlib import Path

import numpy as np


class RuntimeUnavailable(RuntimeError):
    pass


def tflite_interpreter(path: Path, num_threads: int | None = None, *, allocate: bool = True):
    """Return a TFLite interpreter from LiteRT, tflite-runtime or TensorFlow: allocated, unless the
    model takes input of any length and so can only be allocated once it is given some."""
    tried = []
    try:
        from ai_edge_litert.interpreter import Interpreter  # Google's LiteRT (Linux, macOS, Windows)
    except ImportError as exc:
        tried.append(f"ai-edge-litert ({exc})")
        try:
            from tflite_runtime.interpreter import Interpreter  # the older standalone runtime
        except ImportError as exc2:
            tried.append(f"tflite-runtime ({exc2})")
            try:
                from tensorflow.lite import Interpreter  # full TensorFlow (any platform)
            except ImportError as exc3:
                tried.append(f"tensorflow ({exc3})")
                raise RuntimeUnavailable(
                    "No TensorFlow Lite runtime is installed: install Wrennie with its 'tflite' "
                    "extra (ai-edge-litert). Tried: " + "; ".join(tried)
                ) from None
    interpreter = Interpreter(model_path=str(path), num_threads=num_threads)
    if allocate:
        interpreter.allocate_tensors()
    return interpreter


class TFLiteRunner:
    """Run a single-input TFLite model on batches, reading one of its outputs: the one at
    ``output_index``, or with ``output_size`` the one that many values wide (a model with several
    outputs does not always name them). ``also_size`` picks a second one the same way, for
    ``run_both``; a model that has none that wide gives None for it."""

    def __init__(
        self,
        interpreter,
        input_index: int = 0,
        output_index: int = 0,
        *,
        output_size: int | None = None,
        also_size: int | None = None,
    ) -> None:
        self._interp = interpreter
        self._input = interpreter.get_input_details()[input_index]
        outputs = interpreter.get_output_details()
        widths = [int(o.get("shape_signature", o["shape"])[-1]) for o in outputs]
        self._also = outputs[widths.index(also_size)] if also_size in widths else None
        if output_size is not None:
            if output_size not in widths:
                raise ValueError(f"the model has no output {output_size} wide (it has {widths})")
            output_index = widths.index(output_size)
        self._output = outputs[output_index]
        self._shape = tuple(int(n) for n in self._input["shape"])

    @property
    def input_shape(self) -> tuple[int, ...]:
        return self._shape

    def run(self, batch: np.ndarray) -> np.ndarray:
        self._invoke(batch)
        return self._read(self._output)

    def run_both(self, batch: np.ndarray) -> tuple[np.ndarray, np.ndarray | None]:
        """One run, both outputs: the one ``run`` gives, and the one ``also_size`` picked."""
        self._invoke(batch)
        return self._read(self._output), None if self._also is None else self._read(self._also)

    def _invoke(self, batch: np.ndarray) -> None:
        batch = np.ascontiguousarray(batch, dtype=np.float32)
        if batch.shape != self._shape:
            self._interp.resize_tensor_input(self._input["index"], list(batch.shape))
            self._interp.allocate_tensors()
            self._shape = batch.shape
        self._interp.set_tensor(self._input["index"], batch)
        self._interp.invoke()

    def _read(self, output: dict) -> np.ndarray:
        return np.array(self._interp.get_tensor(output["index"]), copy=True)
