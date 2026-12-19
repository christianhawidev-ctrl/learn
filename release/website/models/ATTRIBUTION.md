# Asset attribution

## 3D brain model — BodyParts3D

- **Attribution (required):** BodyParts3D, (c) The Database Center for Life Science licensed under CC Attribution-Share Alike 2.1 Japan
- **License:** Creative Commons Attribution-ShareAlike 2.1 Japan — https://creativecommons.org/licenses/by-sa/2.1/jp/deed.en (full text distributed beside this file: `BodyParts3D-LICENSE.txt`)
- **Original database:** BodyParts3D/Anatomography 3.0 (release 2011-09-15), Database Center for Life Science (DBCLS), Japan. Archive DOI: 10.18908/lsdba.nbdc00837-000
- **Retrieved via:** the binary-STL conversion at https://github.com/Kevin-Mattheus-Moerman/BodyParts3D (MIT-licensed code; model content CC BY-SA 2.1 JP)
- **Citation:** Mitsuhashi N, Fujieda K, Tamura T, Kawamoto S, Takagi T, Okubo K. BodyParts3D: 3D structure database for anatomical concepts. _Nucleic Acids Res._ 2009;37(Database issue):D782–5. doi:10.1093/nar/gkn613

### Derivative work

`frontend/public/models/brain.glb` (produced in `assets/processed-models/` by the pipeline) is a derivative: 86 elements re-oriented to an LSA frame, centred, quadric-decimated (≈2.01 M → 0.34 M triangles), re-centred per element and meshopt-compressed by `scripts/model-optimization/`. **It is distributed under the same CC BY-SA 2.1 JP license**, and the attribution above must accompany any redistribution. Source-file SHA-1 hashes are recorded per mesh in `assets/model-manifest.json`.

## Software

Third-party libraries are used under their own licenses (MIT/Apache-2.0/BSD), listed in `frontend/package.json` and `backend/requirements.txt`.

## LearnLive derivative and medical content

The LearnLive viewer copies `brain.glb` without changing its geometry. Runtime grouping, selection, highlighting, hide/reveal, camera presets and reduced-detail rendering are viewer modifications; the model and those derivative materials remain under CC BY-SA 2.1 Japan with the attribution above. Keep this file and the full license with redistributions.

The Brain Lab's `brain_content.py` text is original draft educational material written for this integration. It has **not** been reviewed or approved by a qualified anatomist or clinician and is not a diagnostic resource. The upstream NeuroSphere attribution's general medical-content note does not constitute review of this new text.
