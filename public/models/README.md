# Brain Lab model provenance

- File: `brain.glb` (GLB 2.0, 86 named nodes/meshes).
- Source: HeyNerveStem/NeuroSphere, which derives its anatomy from BodyParts3D.
- Required attribution: BodyParts3D, (c) The Database Center for Life Science, licensed under CC Attribution-ShareAlike 2.1 Japan.
- License: CC BY-SA 2.1 Japan; full text is in `BodyParts3D-LICENSE.txt`.
- The NeuroSphere source code's MIT license does **not** make the anatomical model MIT-licensed.
- LearnLive copies the GLB without geometry edits. Runtime mesh grouping, highlighting, visibility and camera controls are derivative viewer features and remain subject to the same share-alike terms.
- The file uses `EXT_meshopt_compression` and `KHR_mesh_quantization`; the viewer loads Three.js's bundled meshopt decoder.
- Required structures are grouped from named meshes at runtime; standalone frontal/parietal/temporal lobe-named nodes are not present.
- Educational text in `aurascan/app/brain_content.py` is draft and requires qualified scientific review. This asset is not for diagnosis or treatment.

See `ATTRIBUTION.md` for citation, source hashes and derivative details, and `model-manifest.json` for per-mesh provenance.
