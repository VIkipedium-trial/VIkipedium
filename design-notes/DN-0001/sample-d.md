---
note: DN-0001
account: sample-d
project: sample/beta
uses: tracked-placement
previously: [mirrored-copies]
updated: 2026-11-24
sample: true
---
Project beta used mirrored copies for its first year. We kept finding stale data after GPU writes when a range was read back in the same frame, and every fix added another copy. We moved to tracked placement because a single home per range removed that class of bug. Memory use also dropped, since large textures no longer had a second copy in system memory.
