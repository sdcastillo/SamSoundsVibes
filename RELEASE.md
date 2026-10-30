# Building the Sam Sounds release bundle

The paid bundle is a `git archive` of a committed ref. Uncommitted and git-ignored files are never included.

```bash
bash scripts/make_release.sh          # archives HEAD
bash scripts/make_release.sh v1.0     # or any tag/branch
```

Output goes to `~/SamSounds_release/sam-sounds-amp-<date>.tar.gz` with a `.sha256` file next to it. Never commit the tarball and never put it anywhere public.

## Delivery (manual)

1. Buyer pays `$samiamcastillo` on Cash App with their email in the note.
2. Sam checks Cash App and confirms the payment.
3. Sam shares the tarball privately with that buyer's email (for example, a Google Drive file shared to that one address) and includes the sha256 so they can verify it.
