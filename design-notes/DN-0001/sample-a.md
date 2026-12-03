---
note: DN-0001
account: sample-a
project: sample/alpha
uses: tracked-placement
previously: [mirrored-copies]
updated: 2026-11-20
sample: true
---
In project alpha we started with mirrored copies. It was simple to build, but keeping both copies in step cost a synchronization point on every GPU write that the CPU later read, and frame times spiked on scenes with many small dynamic buffers. We moved to tracked placement: each range has one home, and a range written by the GPU stays in video memory until the CPU reads it. The spikes went away on NVIDIA and AMD cards.
