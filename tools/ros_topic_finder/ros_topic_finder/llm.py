"""Optional local Hugging Face GGUF LLM for query-to-intent normalization only.

The model never sees a command interface and cannot add topics to the catalog.
"""

import gc
import json
import re
import threading
from typing import List

from .search import CONCEPTS


MODELS = {
    "small": (
        "bartowski/Qwen2.5-0.5B-Instruct-GGUF",
        "Qwen2.5-0.5B-Instruct-Q4_K_M.gguf",
    ),
    "better": (
        "bartowski/Qwen2.5-1.5B-Instruct-GGUF",
        "Qwen2.5-1.5B-Instruct-Q4_K_M.gguf",
    ),
    "large": (
        "bartowski/Qwen2.5-7B-Instruct-GGUF",
        "Qwen2.5-7B-Instruct-Q4_K_M.gguf",
    ),
}


class ModelError(RuntimeError):
    """Optional local inference was requested but is not available."""


class QueryModel:
    """Single-model cache; serializes inference and releases models on switch."""

    def __init__(self) -> None:
        self._model = None
        self._selection = None
        self._lock = threading.RLock()

    def _load(self, device: str, model: str) -> None:
        if device not in {"cpu", "gpu"} or model not in MODELS:
            raise ModelError("Invalid model or device")
        selection = (device, model)
        if self._selection == selection and self._model is not None:
            return
        try:
            from huggingface_hub import hf_hub_download
            import llama_cpp
            from llama_cpp import Llama
        except ImportError as exc:
            raise ModelError(
                "Local inference backend missing; run: ros-topic-finder backend install --device cpu (or --device gpu)"
            ) from exc
        if device == "gpu":
            probe = getattr(llama_cpp, "llama_supports_gpu_offload", None)
            if not callable(probe) or not probe():
                raise ModelError(
                    "GPU requested, but the installed llama-cpp-python does not support GPU offload. "
                    "Run: ros-topic-finder backend install --device gpu --cuda cu130 "
                    "(choose the CUDA wheel compatible with your driver)."
                )
        repo, filename = MODELS[model]
        try:
            path = hf_hub_download(repo_id=repo, filename=filename)
            self._model = None
            self._selection = None
            gc.collect()
            self._model = Llama(
                model_path=path,
                n_ctx=1024,
                n_gpu_layers=-1 if device == "gpu" else 0,
                n_threads=4,
                verbose=False,
            )
            self._selection = selection
        except Exception as exc:
            raise ModelError(f"Cannot load {model} model on {device}: {exc}") from exc

    def intents(self, query: str, device: str, model: str) -> List[str]:
        if not query.strip():
            return []
        with self._lock:
            self._load(device, model)
            prompt = (
                "You normalize user queries about ROS 2 messages. "
                "Return ONLY JSON like {\"intents\":[\"pose\",\"covariance\"]}. "
                "Select only directly relevant categories; never invent a category. "
                "Allowed: " + ", ".join(CONCEPTS) + ". "
                "Examples: 'robot position accuracy' => pose,covariance; "
                "'angular rates from odometry' => velocity,odometry; "
                "'laser distance ranges' => laser."
            )
            try:
                result = self._model.create_chat_completion(
                    messages=[
                        {"role": "system", "content": prompt},
                        {"role": "user", "content": query[:400]},
                    ],
                    max_tokens=96,
                    temperature=0.0,
                )
                raw = result["choices"][0]["message"]["content"] or ""
                obj_match = re.search(r"\{[^{}]*\}", raw, re.DOTALL)
                obj = json.loads(obj_match.group(0)) if obj_match else {}
            except (ValueError, KeyError, TypeError, IndexError) as exc:
                raise ModelError(f"LLM response could not be parsed: {exc}") from exc
            intents = obj.get("intents", [])
            if not isinstance(intents, list):
                raise ModelError("LLM output had invalid intents format")
            return [intent for intent in intents if isinstance(intent, str) and intent in CONCEPTS][:6]
