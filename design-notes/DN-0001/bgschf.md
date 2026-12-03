---
note: DN-0001
account: bgschf
sealed: 67alZBYAr2Z6WHHKOwOYifIGyGBqTRf1tSvDHPTlATOPV0TOocCbf6RunEC12KFtqYx0zIdbFbaepe5gjJYJI2frndyKHv628cQT8oId1m3NLaMEctrYwbSlrJZcG/6z
uses: mirrored-copies
previously: [tracked-placement]
updated: 2026-12-03
sample: true
---
We went back to mirrored copies after moving to tracked placement. Moving a range when its use changed cost more than the copies on workloads where many small buffers switched between CPU and GPU use every few frames, and the extra copies were cheaper than the moves.
