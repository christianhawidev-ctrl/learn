# Document security report

Date: 2026-12-18
Branch: `arena/b4b57f4e-learn`

## Feature status

| Feature | Status | Evidence / limitation |
| --- | --- | --- |
| Encrypted private storage and separate areas | VERIFIED COMPLETE | Quarantine, teacher review, private notes, approved knowledge, academic records, training data, model weights, and audit logs have separate backend-controlled areas and permissions in the tested fixtures. |
| Upload validation and no execution | VERIFIED COMPLETE | Tested executable signatures, invalid PDFs, unsafe content, and face-image restrictions were refused; uploaded files are parsed as data, never executed. |
| Prompt-injection screening | PARTIALLY VERIFIED | Tested instruction-override payloads were rejected and could not be approved or retrieved; screening is heuristic, not a guarantee against every prompt injection. |
| Private notes and academic records | VERIFIED COMPLETE | Owner-only notes and restricted academic records were denied to other users and excluded from AI retrieval. |
| Role, class, school, and AI-access revocation | VERIFIED COMPLETE | Cross-school/class requests, unauthorized administration, revoked chat, and revoked internal status/inference were denied in the acceptance suites. |
| Malware scanning | PARTIALLY VERIFIED | ClamAV is used when installed; otherwise only built-in signature/structure heuristics run. No certified antivirus scan is claimed. |
| Image OCR | BLOCKED | Local Tesseract is not installed; image text extraction returns an honest blocked error rather than inventing text. |
| Encryption at rest and audit | VERIFIED COMPLETE | Documents, messages, datasets, weights, backups, and new audit files use the local vault; plaintext checks passed in the security suite. |
| Backup and recovery | PARTIALLY VERIFIED | Encrypted backup creation/decryption passed. Production restore and retention scheduling require an operator staging test. |
| HTTPS, rate limits, retention, and recovery operations | PARTIALLY VERIFIED | Existing rate-limit/retention controls and setup guidance are present; HTTPS deployment and operational recovery drills were not performed here. |

## Security boundary

The backend independently checks identity, school membership, role, class, subject, document status, ownership, and approval before retrieval. Questions and retrieved passages are untrusted data. Model administration requires an authorized administrator; internal inference/status requires an authenticated, approved LearnLive user.

## Remaining manual work

Install and test ClamAV and Tesseract for the desired deployment, perform a production backup/restore drill, and review retention requirements for conversations and retired model versions. SSD wear-leveling can prevent physical erasure; secure storage destruction must follow the operator's policy.
