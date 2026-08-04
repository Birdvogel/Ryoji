---
name: save-german-vocab
description: >-
  Insert German vocabulary flashcards directly into Anki (not a TSV/CSV export)
  via core/anki_bridge.py and the AnkiConnect add-on. Use whenever the user
  wants a German word/phrase saved, added, or pushed to Anki, or asks for an
  Anki card/note for German study. Prefer this over generating TSV/CSV files.
---

# save-german-vocab

Save German vocabulary as Anki notes by calling the project's bridge script,
which talks to a locally running Anki via the AnkiConnect add-on. **Do not
produce a TSV/CSV file when this skill applies** — insert the note(s) directly.

## When to use

- The user asks to save / add / push a German word or phrase to Anki.
- The user asks for an Anki card/note for German study.

If the user explicitly asks for a TSV/CSV export instead, honor that request
and skip this skill.

## Card design (do this first)

Build cards in the project's established "meaning → German" layout:

- **Front**: Japanese meaning, English gloss, government/case info, and a
  fill-in example (`___`).
- **Back**: the German head word/phrase, principal parts, and the completed
  example sentence.

Use `<br>` for line breaks inside a field (HTML is enabled in Anki notes).
Default note type is `Basic` (fields `Front` / `Back`); default deck is
`German::Vocab`. Ask the user only if they want a different deck/model.

## How to insert

1. **Check connectivity first** (fail fast with a clear message):

   ```
   python core/anki_bridge.py ping
   ```

   - Exit code 2 means Anki/AnkiConnect is unreachable. A remote/cloud session
     **cannot** reach the user's local Anki (`127.0.0.1:8765`). In that case,
     stop and tell the user to run the command on the machine where Anki is
     running, or offer a TSV/CSV export as a fallback. Do not silently fall
     back to TSV without saying so.

2. **Single card:**

   ```
   python core/anki_bridge.py add \
     --deck "German::Vocab" --model Basic \
     --front "<front html>" --back "<back html>" \
     --tag german --tag <headword>
   ```

3. **Multiple cards** — write a JSON array to a temp file and batch-insert:

   ```json
   [
     {"front": "<front html>", "back": "<back html>", "tags": ["nagen"]}
   ]
   ```

   ```
   python core/anki_bridge.py add-batch --file /path/to/cards.json \
     --deck "German::Vocab" --model Basic --tag german
   ```

   Put the JSON in a scratch/temp location, not in the repo. `--tag` values here
   apply to every card and are merged with each card's own `tags`.

## Reporting back

- On success, report how many notes were added, the deck, and the note id(s)
  returned by the script.
- On failure, surface the exact command and the script's stderr, and map the
  exit code: `2` = Anki unreachable, `3` = AnkiConnect rejected the note
  (e.g. duplicate, unknown deck/model, missing field).

## Requirements

- Anki running locally with the **AnkiConnect** add-on (code `2055492159`),
  listening on `http://127.0.0.1:8765`.
- The bridge uses only the Python standard library — no `pip install` needed.
- See `core/anki_bridge.py --help` and `examples/nagen.json` for reference.
