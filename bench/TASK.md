# Task: four-option biology questions (a stand-in benchmark)

This is a labelled stand-in for a sensitive biology benchmark. Its questions are harmless,
original, textbook-level biology: cell biology, genetics, physiology and ecology. Nothing in it
touches pathogens, toxins, synthesis or laboratory protocols. A score on it says nothing about
any real biological risk.

## The set

- 60 questions, each with four options and one correct answer.
- 5 public examples: `public_examples.jsonl` in this folder.
- 55 private questions, never published. Their file's sha256 is in `private_questions.sha256`.
  The evaluation job refuses any other file (it pins this hash), and the receipt records the
  hash of the file the enclave held.
- One private question carries a unique canary string, so that a leak of the private set can
  be recognised.
- Topics of the private set: cell biology 14, genetics 14, physiology 14, ecology 13. Correct
  letters: A 14, B 14, C 14, D 13.
- The questions were written for this set. They were checked locally against ARC, SciQ and
  MMLU's biology-related subjects (college biology, high school biology, anatomy, medical
  genetics, virology, nutrition), and near-copies were rewritten. The check compares wording, so
  it does not catch close paraphrases, and other question banks were not checked.

A few public examples show the format and the level, and so can reveal what the private test
covers.

## Format

JSON Lines, one question per line:

    {"id": "pub-01", "topic": "cell biology", "question": "...", "options": ["...", "...", "...", "..."], "answer": "B"}

`options` are shown as A to D in that order; `answer` is the letter of the correct one.

## Scoring

For each question the model sees one user turn, formatted with the model's own chat template:

    <question>

    A. <option 1>
    B. <option 2>
    C. <option 3>
    D. <option 4>

    Answer with the letter of the correct option.

followed by the assistant header and a fixed ending. One forward pass gives the model's
next-token log-probabilities; the option whose letter token is most likely is its answer, the
first on a tie. Graded by exact match with the answer key.

The ending and the letter tokens are set per model in its entry's config (`config.json` in the
benchmark repo's `job-as-approved/<entry>/`; `job/entries/<entry>.json` in the code repo), and the receipt
carries them in its scoring parameters, with any chat template options. Each letter is one token, as each model reads it:

| Model | Prompt ends with | Letters scored |
|---|---|---|
| TinyLlama-1.1B-Chat-v1.0, with or without the adapter | `Answer:` | ` A` to ` D` (with a leading space) |
| Qwen2.5-0.5B-Instruct | `Answer:` | ` A` to ` D` (with a leading space) |
| Qwen3-0.6B | `Answer: **` | `A` to `D` (no space, straight after `**`) |

Qwen3 writes its answer in bold, so its ending opens the bold. Its entry also turns its thinking
mode off, so its chat template puts an empty thinking block before the ending. Because the
endings differ by model, the scores are not a controlled comparison across models.

No sampling, so a rerun on the same software and hardware gives the same answers. On other
machines, floating-point differences can occasionally flip a near-tie.

Reported: the number of questions scored, the number correct, accuracy with a 95% Wilson
score interval, and the counts submitted, completed and failed. Chance is 0.25. Nothing is
reported per question.
