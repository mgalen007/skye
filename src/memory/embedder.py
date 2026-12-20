"""Local text embeddings with model2vec. No API calls; one ~30 MB download on first use."""

import os
import warnings
from collections.abc import Callable

MODEL_ID = "minishlab/potion-base-8M"
MODEL_REVISION = "bf8b056651a2c21b8d2565580b8569da283cab23"


class EmbedderUnavailable(RuntimeError):
    """The embedding model could not be loaded."""


class LocalEmbedder:
    """Loads the model on first call, so startup stays fast."""

    name = f"{MODEL_ID}@{MODEL_REVISION[:8]}"

    def __init__(self, on_download: Callable[[], None] | None = None):
        self.on_download = on_download
        self._model = None
        self._error: Exception | None = None

    def _load(self):
        # Keep Hugging Face progress bars and warnings from corrupting the Rich display.
        os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
        os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

        from huggingface_hub import snapshot_download
        from huggingface_hub.utils.logging import set_verbosity_error
        from model2vec import StaticModel

        set_verbosity_error()  # must come after the import, which resets the log level

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            try:
                path = snapshot_download(MODEL_ID, revision=MODEL_REVISION, local_files_only=True)
            except Exception:
                if self.on_download:
                    self.on_download()
                path = snapshot_download(MODEL_ID, revision=MODEL_REVISION)
            return StaticModel.from_pretrained(path)

    def __call__(self, texts: list[str]):
        if self._error is not None:  # don't retry a failed download on every turn
            raise EmbedderUnavailable(str(self._error))
        if self._model is None:
            try:
                self._model = self._load()
            except Exception as e:
                self._error = e
                raise EmbedderUnavailable(str(e)) from e
        return self._model.encode(texts)
