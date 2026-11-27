# Anki Cloze → MCQ Toolkit

A small, inspectable Python tool for turning **reviewed** multiple-choice questions derived from Anki Cloze notes into an importable `.apkg`. It preserves the source card's tags, red flag, suspended state, deck origin, images and selected note metadata.

This is an independent open-source study tool developed from the Mind4Ever workflow. It does **not** connect to the Mind4Ever website or a student database. It does not generate questions with AI: a person must write and check the question, four distinct options and explanation before packaging.

## Requirements

- Python 3.10 or newer; no third-party packages.
- A legacy Anki `.apkg` containing `collection.anki2` or uncompressed `collection.anki21`, with Cloze notes whose text field is named `Text`.
- The bundled MCQ note type has 12 fields: `Question`, `Option A`–`D`, `Correct`, `Back Extra`, `Glosario`, `Archivo`, `Pagina`, `Fecha`, `Creator`.

Keep a copy of the original deck. The tool reads it and writes a separate output file; it never overwrites the input intentionally. Test an exported deck in a separate Anki profile before importing into your main collection.

## Use

```powershell
python scripts/apkg_bridge.py inspect source.apkg manifest.json
```

This creates `manifest.json` and `manifest.review.json`. The review copy omits image HTML from the manifest for easier question authoring. Inspect `warnings` and `cloze_segments`; do not proceed if warnings are present.

Write `mcqs.json` as a JSON array, with at least one record for every `(source_nid, source_ord, segment_index)` in the manifest:

```json
[
  {
    "source_nid": 123456789,
    "source_ord": 0,
    "segment_index": 0,
    "question": "Which organelle produces most cellular ATP?",
    "options": ["Mitochondrion", "Golgi apparatus", "Lysosome", "Nucleolus"],
    "correct": "A",
    "back_extra": "The mitochondrion produces most ATP through oxidative phosphorylation."
  }
]
```

The identifiers above are examples; use the identifiers from **your own** manifest. A card's question and correct answer must match the original Cloze. Check each distractor and explanation yourself. `correct` is one of `A`, `B`, `C`, `D`; options must be nonempty and distinct.

```powershell
python scripts/apkg_bridge.py build source.apkg manifest.json mcqs.json converted.apkg
```

The builder rejects missing Cloze occurrences, invalid answer options and incomplete input. It puts images from the original `Imagem` field at the beginning of `Back Extra`, preserves media files, and creates subdecks named `<original deck>::MCQ`. Converted cards start without review history. The output replaces the source notes **inside the new package only**.

## Privacy and limitations

The full manifest contains the source notes and image markup; keep it private. Do not commit real `.apkg` files, manifests or generated questions containing private study material. This repository contains no user deck.

The current parser expects Anki's legacy collection layout and a specific Cloze field name. It does not support all modern Anki export formats or all note types. HTML in question text is accepted only within the restrictions enforced by the builder. Review the output in Anki before relying on it for study.

## Development

```powershell
python -m unittest discover -s tests -v
```

Issues and pull requests with small, reproducible synthetic decks are welcome. Please do not attach proprietary course slides, patient data or personal decks.

## License

MIT — see [LICENSE](LICENSE).
