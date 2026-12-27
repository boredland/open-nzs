# Training and releasing a small card-reading model

Goal: a model of about 1B parameters that reads these cards on ordinary hardware,
improved with volunteers' corrections and released openly at regular intervals.

Status: planned. The checking page and the training export exist; training does not.

## Starting point

[Kurrent Transcriber 1B](https://huggingface.co/13fragments/kurrent-transcriber-1b)
(CC BY-SA 4.0, based on LightOnOCR-3-1B) already reads Kurrent and Sütterlin and runs on
a CPU. It returns page text; we would train it to return our card fields as JSON.
Its share-alike licence would carry over to our releases. Starting from
LightOnOCR-3-1B itself (Apache-2.0) avoids that, but needs more training data.

## Data

| Source | Use | Licence |
|---|---|---|
| Corrections from the checking page | main training data | CC0, agreed by each contributor at sign-up |
| Fields agreed by independent readers | extra training data, lower weight | CC0 |
| [German 20th century, Bern](https://huggingface.co/datasets/dh-unibe/image-text_german-20th-century) (1880-1950) | general handwriting | MIT, per its card |
| [Kurrent 19th century, Bern](https://huggingface.co/datasets/dh-unibe/image-text_kurrent-xix) | general handwriting | MIT, per its card |
| Hidden test cards (`gold/`) | **measuring only, never training** | not published |

Answers from `kartei review` cover only the four main fields. Each exported row lists its
`fields`, so training must ask for those and not treat the others as empty. The fields nobody
disputed on such a card come from agreeing models, not from a person.

`kartei export-training` refuses test cards and any reel that also appears in the test set.

## Release cycle

1. **Collect** until there are enough new corrections to matter (start with 1,000 cards).
2. **Train** from the last release on all training data, with fixed settings and seed.
3. **Measure** on the hidden test cards, per field, typed and handwritten separately.
4. **Gate:** release only if handwritten names improve and no field gets clearly worse,
   judged with confidence intervals. Otherwise nothing is released.
5. **Publish** on Hugging Face: full weights, a GGUF version for llama.cpp, the training
   data snapshot, scores for every field, known weaknesses and a changelog.
   Versions are never overwritten.
6. **Use:** the client is pinned to a named version. Volunteers choose when to update.

The first release needs a person's approval. After that, releases that pass the gate can
be automatic.

## Traps

- **Agreeing with itself.** A model trained on agreed values repeats their mistakes. Our
  model counts as one family (`lighton`), whatever its version, so two versions can never
  confirm each other.
- **Wearing out the test set.** Choosing releases by the same cards slowly overfits to
  them. Replace about a third of the test cards every few releases.
- **Easy cards.** Corrections pile up on the cards people like to do. Track results by
  card type, script and decade.
