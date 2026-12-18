# Automatic knowledge learning report

Date: 2026-12-18
Branch: `arena/b4b57f4e-learn`

## Feature status

| Feature | Status | Evidence / limitation |
| --- | --- | --- |
| Approved material becomes searchable automatically | VERIFIED COMPLETE | Approval re-reads the approved row, rebuilds local chunks, moves shared material to approved knowledge, and registers its source version. |
| Pending/quarantine material excluded | VERIFIED COMPLETE | Pending documents were absent from student document lists and could not be retrieved. |
| Source/version tracking and withdrawal | VERIFIED COMPLETE | Knowledge items track document version and search status; withdrawal/deletion deactivate chunks and training candidates. |
| Cleaning and deduplication candidates | PARTIALLY VERIFIED | Conservative local checks and hashes are implemented; sensitive-content detection is not a guarantee of complete anonymization. |
| Marked assignment/project feedback linkage | PARTIALLY VERIFIED | The School Hub assignment path retained the official mark and created a separate pending feedback review. A distinct project-specific workflow was not separately tested. |
| Approved explanation publication | VERIFIED COMPLETE | An administrator-approved anonymized explanation was indexed and retrieved with a citation while the tested student identity and mark were absent. |
| Automatic anonymization of arbitrary feedback | PARTIALLY VERIFIED | Screening is heuristic; administrators must review explanations for names, identifiers, marks, and original submission text before publication. |
| Automatic sharing of raw student work or marks | NOT IMPLEMENTED | Raw submissions and marks are never automatically published. An administrator must approve a separate explanation. |
| Model-weight training on every upload | NOT IMPLEMENTED | Indexing and training are separate; datasets and runs require administrator control. |

## Evidence

`tests/local_ai_acceptance.py` covers approved mathematics and Kiswahili material, pending material, marked-work feedback, approved explanation publication, dataset creation, and retrieval citations. The existing 139-check AuraScan/School Hub regression also passed.

## Remaining limitation

Automatic PII recognition and educational relevance assessment are conservative heuristics. A teacher/administrator must review training candidates and approve any anonymized feedback explanation before use.
