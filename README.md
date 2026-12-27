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
  field comparison rules

## Development

```bash
cd client
uv sync
uv run pytest -n auto
```

Scans come from the [US National Archives](https://catalog.archives.gov/id/12044361).
