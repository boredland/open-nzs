# open-nzs

A volunteer effort to improve the open transcription of the NSDAP membership
card index (NARA microfilm A3340, about 5,440 reels and 16 million frames) and to
publish it as open data and searchable DjVu files.

**Status: early development. There is nothing to join yet.**

## Idea

- Volunteers take small tasks: preparing scans, reading cards with a local model,
  an API key or a coding agent, or building DjVu files.
- Nobody sees earlier readings. A value counts as agreed only when independent
  readers, using different model families, arrive at it separately.
- [Kern & Vanberg's CC0 dataset](https://doi.org/10.7910/DVN/POLB8B) serves as one
  of those readings.
- Implausible values are flagged for another reading, never deleted. Example: a
  birth year after 1927 (under 18 in 1945) is probably a misread digit.

## Layout

- `client/`: Python package `kartei`: scan access, cropping, frame classification,
  field comparison rules, card reader
- `catalog/reels.csv`: all 5,443 known reels
- `tools/`: maintenance scripts
- `docs/model.md`: plan for training and releasing a small card-reading model

## Development

```bash
cd client
uv sync
uv run pytest -n auto
```

### Read some cards

```bash
# local server (llama.cpp, vLLM, Ollama)
uv run kartei read A3340-MFOK-Z0097 200-216 --model <vision model>

# Doubleword, 24-hour batch prices, through autobatcher
export DOUBLEWORD_API_KEY=...
uv run --extra doubleword kartei read A3340-MFOK-Z0097 200-216 \
  --backend doubleword --model Qwen/Qwen4-35B-A3B-FP8
```

Add `--dry-run` to prepare the images without sending anything. Keep a batch run
open until it finishes: results still in flight are lost if it stops.

### Check cards by hand

```bash
cd client
uv run kartei sample --reels ../catalog/reels.csv --count 300 --folder ../gold
uv run kartei label --folder ../gold     # opens the page in your browser
uv run kartei score --folder ../gold     # accuracy of each model, per field
```

`gold/` holds hidden test cards: never commit or train on it. For training data, use a
second folder: `kartei sample --purpose train --avoid ../gold --folder ../training ...`,
then `kartei export-training`.

Scans come from the [US National Archives](https://catalog.archives.gov/id/12044361).
