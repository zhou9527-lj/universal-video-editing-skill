# English quick guide

Use this skill to edit talking heads and interviews, repurpose long-form footage into vertical shorts, assemble vlogs or montages, edit tutorials and product demos, and export social-media variants.

Core commands:

```bash
python scripts/uve.py doctor
python scripts/uve.py init --source "/path/to/media" --preset long-to-short --mode review
python scripts/uve.py inventory --project "/path/to/media/edit-output"
python scripts/uve.py analyze --project "/path/to/media/edit-output"
python scripts/uve.py transcribe --project "/path/to/media/edit-output" --provider local
python scripts/uve.py draft-plan --project "/path/to/media/edit-output"
python scripts/uve.py validate --project "/path/to/media/edit-output"
python scripts/uve.py preview --project "/path/to/media/edit-output"
python scripts/uve.py render --project "/path/to/media/edit-output"
python scripts/uve.py verify --project "/path/to/media/edit-output"
```

The default `review` mode requires approval after the static HTML preview is generated. Never modify source media, expose API keys, download unlicensed assets, or overwrite an existing render without explicit approval.
