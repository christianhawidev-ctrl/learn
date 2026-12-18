# School and subject isolation report

Date: 2026-12-18
Branch: `arena/b4b57f4e-learn`

## Feature status

| Feature | Status | Evidence / limitation |
| --- | --- | --- |
| School-owned custom subjects | VERIFIED COMPLETE | Mathematics, Kiswahili, and Agriculture were configured independently in the test; no fixed subject dictionary is used for inference. |
| School Hub curriculum import | IMPLEMENTED, NOT VERIFIED | New School Hub tenants copy existing `sh_subjects`; a populated production database was not available for verification. Administrator configuration remains available when none exist. |
| Class and learning-level restrictions | VERIFIED COMPLETE | A student in another class was denied a subject restricted to the authorized class; optional `class_id` retrieval filtering is backend-enforced. |
| Teacher subject assignments | VERIFIED COMPLETE | Teacher assignment restrictions apply to teaching accounts without incorrectly blocking students. Saved class/teacher values round-trip through admin config. |
| Retrieval authorization before decryption | VERIFIED COMPLETE | Ambiguous questions now retrieve only permitted subjects; a regression confirmed an unauthorized school-wide passage was not decrypted. |
| Cross-school knowledge isolation | VERIFIED COMPLETE | Beta could not retrieve Alpha documents or sources; Alpha could not retrieve Beta documents. |
| Private notes and other students' records | VERIFIED COMPLETE | Owner/class/linked-parent checks and AI exclusions passed in the security suites. |
| Revoked AI/internal access | VERIFIED COMPLETE | Revocation caused subsequent chat, model-status, and internal-status requests to return 403. Document owner/class permissions remain separately enforced. |
| Parent access | PARTIALLY VERIFIED | Existing linked-parent checks passed in the legacy security suite; every parent policy requires explicit authorization review. |

## Evidence

The 123-check private local AI suite and 79-check security/isolation suite passed. The 139-check existing AuraScan/School Hub regression passed, covering the existing portals and authentication behavior.

## Remaining limitation

Subject names, class IDs, and teacher IDs are administrator-configured. Schools must review these mappings during onboarding; the system does not infer curriculum ownership from a question or a model prompt.
