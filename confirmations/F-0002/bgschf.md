---
finding: F-0002
account: bgschf
kind: dispute
project: sample/alpha
commit: '0000000'
gpu: amd
driver: '24.10.1'
sample: true
---
On AMD with wave64 forced, pixel-shader masks built with the wave32 register width drop the upper half of the lanes; the masks have to follow the active wave size, not always wave32 (trial).
