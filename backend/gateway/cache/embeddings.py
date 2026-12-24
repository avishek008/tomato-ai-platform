"""Opt-in CPU embeddings. Model loading is local-only unless explicitly provisioned."""
import asyncio
from hashlib import sha256
from pathlib import Path

import numpy as np

REPO = "sentence-transformers/all-MiniLM-L6-v2"
MODEL = "onnx/model_quint8_avx2.onnx"
CHECKSUM = "b941bf19f1f1283680f449fa6a7336bb5600bdcd5f84d10ddc5cd72218a0fd21"
DIM = 384


def files(download=False):
    from huggingface_hub import hf_hub_download
    paths = []
    for filename in (MODEL, "tokenizer.json"):
        path = hf_hub_download(REPO, filename, local_files_only=not download, token=False)
        paths.append(Path(path))
    with paths[0].open("rb") as stream:
        digest = sha256()
        for block in iter(lambda: stream.read(65536), b""):
            digest.update(block)
    if digest.hexdigest() != CHECKSUM:
        raise ValueError("Unexpected MiniLM model checksum")
    return paths


def pool(hidden, mask):
    if hidden.shape != (1, mask.size, DIM) or mask.shape != (1, mask.size):
        raise ValueError("Unexpected embedding shape")
    active = hidden[0, mask[0].astype(bool)]
    if not len(active):
        raise ValueError("Empty embedding mask")
    vector = active.mean(axis=0, dtype=np.float64)
    norm = np.linalg.norm(vector)
    if not np.isfinite(norm) or norm <= 0:
        raise ValueError("Invalid embedding")
    return (vector / norm).tolist()


class MiniLM:
    def __init__(self):
        from tokenizers import Tokenizer
        import onnxruntime as ort

        model, tokenizer = files()
        self.model_id = f"{REPO}:avx2:{CHECKSUM}:{sha256(tokenizer.read_bytes()).hexdigest()}:v1"
        self.tokenizer = Tokenizer.from_file(str(tokenizer))
        self.tokenizer.no_padding()
        self.tokenizer.no_truncation()
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        options.enable_cpu_mem_arena = False
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.session = ort.InferenceSession(str(model), sess_options=options,
                                            providers=["CPUExecutionProvider"])
        self.inputs = [node.name for node in self.session.get_inputs()]
        self._job = None

    def _encode(self, text):
        encoding = self.tokenizer.encode(text)
        if len(encoding.ids) > 256 or not any(i == 0 for i in encoding.special_tokens_mask):
            return None
        if self.tokenizer.token_to_id("[UNK]") in encoding.ids:
            return None
        data = {"input_ids": encoding.ids, "attention_mask": encoding.attention_mask,
                "token_type_ids": encoding.type_ids}
        feed = {name: np.asarray([data[name]], dtype=np.int64) for name in self.inputs}
        hidden = self.session.run(None, feed)[0]
        return pool(hidden, feed["attention_mask"])

    async def embed(self, text: str) -> list[float] | None:
        """Return None to skip the cache if busy or the input cannot be represented."""
        if not isinstance(text, str) or len(text) > 4096 or not text.strip():
            return None
        if self._job is not None and not self._job.done():
            return None
        self._job = asyncio.create_task(asyncio.to_thread(self._encode, text))
        self._job.add_done_callback(_consume)
        return await asyncio.shield(self._job)


def _consume(task):
    # Observe exceptions even if the caller disconnected during inference.
    if not task.cancelled():
        task.exception()
