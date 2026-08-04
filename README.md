# Ryoji

German vocabulary → Anki tooling.

## Save vocab directly into Anki

`core/anki_bridge.py` inserts notes into a locally running Anki through the
[AnkiConnect](https://foosoft.net/projects/anki-connect/) add-on
(add-on code `2055492159`), instead of exporting a TSV/CSV to import by hand.
It uses only the Python standard library — no `pip install` needed.

```bash
# 1. Check Anki + AnkiConnect are reachable
python core/anki_bridge.py ping

# 2. Add one note (the deck is created if it doesn't exist)
python core/anki_bridge.py add \
  --deck "German::Vocab" --model Basic \
  --front "<front html>" --back "<back html>" \
  --tag german --tag nagen

# 3. Add many notes from a JSON array (see examples/nagen.json)
python core/anki_bridge.py add-batch \
  --file examples/nagen.json --deck "German::Vocab" --tag german
```

Exit codes: `0` success · `1` usage/input error · `2` Anki unreachable ·
`3` AnkiConnect rejected the note. Run `python core/anki_bridge.py --help`
for all options.

> A remote/cloud session cannot reach your local Anki (`127.0.0.1:8765`).
> Run the script on the same machine where Anki is running.

## save-german-vocab skill

`.claude/skills/save-german-vocab/` is a project-local Claude Code skill that
builds cards in the "meaning → German" layout and calls `anki_bridge.py` to
insert them directly, rather than generating a TSV/CSV file.
