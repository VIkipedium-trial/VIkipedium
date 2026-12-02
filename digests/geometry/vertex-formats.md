---
topic: geometry/vertex-formats
status: under-review
findings:
- F-0005
- F-0016
adopted: '2026-12-03'
sample: true
---
Two vertex formats need care when geometry is decoded for the PC side. A stream with format 16 and a stride of 8 bytes carries packed positions rather than two floats, so acceleration-structure builders must decode it as positions (F-0005). Normals stored in format 26 are signed values and must be unpacked as signed, or lighting flips on surfaces facing away from the light (F-0016).
