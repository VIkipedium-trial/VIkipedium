---
note: DN-0001
account: sample-f
project: five-star-recomp
uses: mirrored-copies
previously: []
updated: 2026-11-28
sample: true
---
five-star-recomp uses mirrored copies. Most of our GPU data is written once at load and rarely read back by the CPU, so the copies seldom need syncing, and the simple model made the first working build much faster to reach. We see good performance on NVIDIA cards; we have not measured AMD yet.
