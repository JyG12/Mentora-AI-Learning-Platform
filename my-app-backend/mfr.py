"""Math formula recognition: a cropped formula image in, KaTeX-ready LaTeX out.

Used by docling_extract.py to fill in the formulas docling locates but leaves
undecoded. Nothing else should need it.

Where the model comes from
--------------------------
`breezedeus/pix2text-mfr` on the Hugging Face Hub:
<https://huggingface.co/breezedeus/pix2text-mfr>. MIT licensed, TrOCR-based,
about 130MB of ONNX weights. It is the math-formula-recognition half of the
Pix2Text project.

It is **not** a repo dependency and not vendored here. `_load()` downloads it
on first use into the local Hugging Face cache (`HF_HOME`, by default
`~/.cache/huggingface`) and reuses it after that, so the first formula on a
fresh machine pays a one-off download and nothing later does. No API key and
no network access after that first fetch.

We drive its ONNX graphs with onnxruntime directly rather than going through
the `pix2text` or `optimum` packages, for two reasons:

  * both of those pin `transformers<5`, and docling needs `transformers>=5`;
    installing either downgrades transformers and breaks docling.
  * `pix2text` additionally pulls doclayout-yolo -> albumentations ->
    stringzilla, which has no Windows wheel and needs MSVC build tools.

We only want the recogniser anyway: docling has already done layout analysis
and told us exactly where each formula is, so the detection half of pix2text
would be redundant work.

Why not docling's own `do_formula_enrichment`? It works, but it is a
vision-language model: measured at ~100s *per formula* on CPU, against ~1.7s
here, and its LaTeX comes out messier.

The exported decoder has no KV cache (`use_cache: false` in its generation
config), so each step re-runs the decoder over the whole prefix. That is
quadratic, but formulas are short and it is still far faster than a VLM.
"""

from __future__ import annotations

import logging
import os
import re
import threading

# Must be set before huggingface_hub is first imported. See the same note in
# docling_extract.py: without it, the download fails on Windows with
# "WinError 1314: A required privilege is not held".
if os.name == "nt":
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS", "1")

import numpy as np
import onnxruntime as ort
from huggingface_hub import hf_hub_download
from PIL.Image import Image
from transformers import TrOCRProcessor

logger = logging.getLogger(__name__)

MODEL_REPO = "breezedeus/pix2text-mfr"

# From the model's generation_config.json. decoder_start_token_id and
# eos_token_id are both 2, so the start token must not be mistaken for a stop.
_DECODER_START_TOKEN = 2
_EOS_TOKEN = 2
_MAX_NEW_TOKENS = 512

_lock = threading.Lock()
_loaded: tuple[TrOCRProcessor, ort.InferenceSession, ort.InferenceSession] | None = None


def _load() -> tuple[TrOCRProcessor, ort.InferenceSession, ort.InferenceSession]:
    """Fetch and open the model once, on first use.

    Downloads from the Hub on a cold cache; see the module docstring.
    """
    global _loaded
    with _lock:
        if _loaded is None:
            logger.info("loading %s (downloads on first use)", MODEL_REPO)
            processor = TrOCRProcessor.from_pretrained(MODEL_REPO)
            opts = ort.SessionOptions()
            opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            sessions = tuple(
                ort.InferenceSession(
                    hf_hub_download(MODEL_REPO, name),
                    sess_options=opts,
                    providers=["CPUExecutionProvider"],
                )
                for name in ("encoder_model.onnx", "decoder_model.onnx")
            )
            _loaded = (processor, *sessions)
    return _loaded


def recognize_formula(image: Image) -> str:
    """Return the LaTeX for a cropped formula image.

    The result is raw model output -- run it through `sanitize_latex` before
    handing it to KaTeX.
    """
    processor, encoder, decoder = _load()

    pixel_values = processor(
        images=[image.convert("RGB")], return_tensors="np"
    ).pixel_values.astype(np.float32)

    hidden = encoder.run(["last_hidden_state"], {"pixel_values": pixel_values})[0]

    tokens = [_DECODER_START_TOKEN]
    for _ in range(_MAX_NEW_TOKENS):
        logits = decoder.run(
            ["logits"],
            {
                "input_ids": np.array([tokens], dtype=np.int64),
                "encoder_hidden_states": hidden,
            },
        )[0]
        next_token = int(logits[0, -1].argmax())
        if next_token == _EOS_TOKEN:
            break
        tokens.append(next_token)

    # Drop the start token; it is not part of the text.
    return processor.batch_decode(
        np.array([tokens[1:]], dtype=np.int64), skip_special_tokens=True
    )[0].strip()


# -- making the output safe for KaTeX -------------------------------------
#
# Formula OCR reproduces what it sees, including the alignment tabs and
# equation numbers a typesetter used. KaTeX renders a single expression, not a
# LaTeX document, so a stray `&` outside an alignment environment is a hard
# parse error and the formula silently fails to render. These fixes are cheap
# and lossless for our purposes: we want the maths, not the paper's numbering.

# Trailing "(1)" / "(2.3)" / "(A.1)" equation numbers the OCR read off the page.
_EQUATION_NUMBER = re.compile(r"\s*\(\s*[0-9A-Za-z]+(?:\.[0-9A-Za-z]+)*\s*\)\s*$")

# Alignment tabs and explicit line breaks: meaningless outside an environment.
_ALIGNMENT_TABS = re.compile(r"&+")
_TRAILING_BREAK = re.compile(r"(?:\\\\|\\)+\s*$")

# Environments where `&` and `\\` are load-bearing and must survive. Note the
# doubled backslash: a single one would make this `\b`, a word boundary, and the
# guard would never fire.
_HAS_ENVIRONMENT = re.compile(
    r"\\begin\{(?:aligned|align|alignedat|array|matrix|[bBpvV]matrix"
    r"|cases|split|gathered|gather|subarray)\*?\}"
)

# Runs of whitespace the OCR inserts between glyphs ("A t t e n t i o n").
_SPACE_RUN = re.compile(r"[ \t]{2,}")

# Trailing spacing commands. The recogniser reproduces the gap a paper left
# between the formula and its equation number, so output often ends in a run
# of \qquad. Harmless to KaTeX but it pushes the formula off-centre.
_TRAILING_SPACING = re.compile(r"(?:\\(?:qquad|quad|[,;:!])|\s)+$")


def sanitize_latex(latex: str) -> str:
    """Return `latex` with the bits KaTeX rejects removed.

    Anything inside a real alignment environment is left alone -- there the `&`
    and `\\\\` carry meaning and stripping them would corrupt the formula.
    """
    out = latex.strip()
    if not out:
        return ""

    if not _HAS_ENVIRONMENT.search(out):
        out = _EQUATION_NUMBER.sub("", out)
        # Collapse tabs to a space so "V & & (1)" does not become "V(1)".
        out = _ALIGNMENT_TABS.sub(" ", out)
        out = _TRAILING_BREAK.sub("", out)
        # Strip the run-up to the equation number, then any number it revealed
        # (the spacing sits between the two: "...V \qquad \qquad (1)").
        out = _TRAILING_SPACING.sub("", out)
        out = _EQUATION_NUMBER.sub("", out)

    # KaTeX ignores spaces in math mode, so collapsing runs changes nothing
    # visually -- it just keeps the stored markdown readable.
    return _SPACE_RUN.sub(" ", out).strip()
