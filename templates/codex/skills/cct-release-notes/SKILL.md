---
name: cct-release-notes
description: Draft user-facing release notes from a verified Git range. Use to prepare a release summary or changelog entry without publishing anything.
---

# Draft release notes

1. Use the user's tag or range. Otherwise check the latest reachable tag with `git describe --tags --abbrev=0`; if none exists, inspect the complete history including the first commit. Read relevant commit details or diffs to verify behaviour; do not trust commit titles alone.
2. Group visible changes under Added, Changed, Fixed, and Removed, omitting empty sections. Highlight breaking changes and what users need to do. Do not claim features, fixes, platform coverage or performance improvements without evidence.
3. Show the draft and note the inspected range. Write it to a file only if requested. Do not tag, publish, push, or update an external release without approval.
