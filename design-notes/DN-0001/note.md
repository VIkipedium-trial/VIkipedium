---
id: DN-0001
title: 'Unified memory on a dedicated GPU: mirrored copies or tracked placement?'
topic: memory/placement
author: sample-a
status: open
created: 2026-12-02
options:
- {id: mirrored-copies, name: Mirrored copies, state: current}
- {id: tracked-placement, name: Tracked placement, state: current}
sample: true
---
The console has one memory pool that the CPU and the GPU share. A PC with a dedicated GPU has two, so a layer must decide where each guest range lives and how both sides see the same data.

Mirrored copies: every guest range that the GPU uses has a copy in video memory and one in system memory, and the layer copies between them when one side writes.

Tracked placement: each guest range has one home, chosen from how it is used, and the layer moves a range when its use changes, so there is a single copy at a time.
