# Publishing the ToTTI weights

ToTTI v1 is published on Hugging Face as
[`jacopo-grandi/totti-en-it`](https://huggingface.co/jacopo-grandi/totti-en-it), tag `v1`
(CC BY 4.0, model card in [`MODEL_CARD.md`](MODEL_CARD.md)). The app downloads exactly that
tag and refuses any file whose SHA-256 differs from `TOTTI_SHA256` in
`src/parola/totti/translator.py`.

The upload is done by hand, from a Mac that has the trained weights in
`data/models/opus-mt-en-it-totti-v1-ct2`.

1. **Assemble and check the folder** (repo root):

   ```bash
   sh training/totti/prepare_hf.sh
   ```

   It copies the five CTranslate2 files and the model card (as `README.md`) into
   `data/hf-upload/totti-en-it` (gitignored) and checks every digest.

2. **Log in** with a token that has write access (asked by the CLI, never stored in the repo):

   ```bash
   uv run hf auth login
   ```

3. **Create the repo, upload, tag**:

   ```bash
   uv run hf repos create jacopo-grandi/totti-en-it
   uv run hf upload jacopo-grandi/totti-en-it data/hf-upload/totti-en-it . --commit-message "ToTTI v1"
   uv run hf repos tag create jacopo-grandi/totti-en-it v1 -m "ToTTI v1, alpha 0.5"
   ```

4. **Check the download** as a fresh install would see it:

   ```bash
   uv run python -m parola.totti.translator --check-hub
   ```

A new version gets a new tag (`v2`) and new digests in the app; `v1` is never moved.
