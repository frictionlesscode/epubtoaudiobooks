"""Read back the phonemes espeak produces for a text, to check respellings without listening."""
import os
import re
import subprocess
import sys
from pathlib import Path

MARK = "@@E2A@@"
CHILD = r"""
import sys, sherpa_onnx as so
from pathlib import Path
d = Path(sys.argv[1])
t = so.OfflineTts(so.OfflineTtsConfig(model=so.OfflineTtsModelConfig(kokoro=so.OfflineTtsKokoroModelConfig(
    model=str(d / "model.onnx"), voices=str(d / "voices.bin"), tokens=str(d / "tokens.txt"),
    data_dir=str(d / "espeak-ng-data"), lexicon=f"{d / 'lexicon-us-en.txt'},{d / 'lexicon-gb-en.txt'}"),
    num_threads=2, debug=True)))
for text in sys.stdin.read().split("\n"):
    sys.stderr.write("MARK\n"); sys.stderr.flush()
    t.generate(text, sid=26, speed=1.0)
sys.stderr.write("MARK\n")
""".replace("MARK", MARK)


def phonemes(texts: list[str], model_dir: Path) -> list[str]:
    d = Path(model_dir)
    tokens = {}
    for line in (d / "tokens.txt").read_text(encoding="utf-8").splitlines():
        tok, _, i = line.rpartition(" ")
        if i.isdigit():
            tokens[int(i)] = tok or " "
    r = subprocess.run([sys.executable, "-c", CHILD, str(d)], input="\n".join(texts).encode("utf-8"),
                       capture_output=True, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    blocks = r.stderr.decode("utf-8", "replace").split(MARK)[1:-1]
    if len(blocks) != len(texts):
        raise RuntimeError(f"phoneme readback failed:\n{r.stderr.decode('utf-8', 'replace')[-2000:]}")
    out = []
    for b in blocks:
        ids = [l for l in b.splitlines() if re.fullmatch(r"\s*0( \d+)* 0\s*", l)]
        out.append(" | ".join("".join(tokens.get(int(i), "?") for i in l.split()[1:-1]) for l in ids))
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    words = sys.argv[1:]
    for w, p in zip(words, phonemes(words, Path("models") / "kokoro-multi-lang-v1_0")):
        print(f"{w} -> {p}")
