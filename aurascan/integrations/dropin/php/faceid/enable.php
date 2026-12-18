<?php
/* AuraScan drop-in kit (optional): a signed-in user links / unlinks their own face. No need to edit. */
require __DIR__ . '/lib.php';
$c = faceid_cfg();
$user = faceid_current_user();
if (!$user) faceid_json(401, ['error' => 'Please sign in with your password first.']);

$ext = (string) $user[$c['match_column']];           // taken from YOUR database, never from the browser
$fid = faceid_client();
try {
    $existing = $fid->lookup($ext);
    if ($existing && (string) ($existing['external_id'] ?? '') !== $ext) $existing = null;

    if ($_SERVER['REQUEST_METHOD'] === 'GET') {
        faceid_json(200, ['enabled' => (bool) $existing]);
    }
    if ($_SERVER['REQUEST_METHOD'] === 'DELETE') {
        if ($existing) $fid->deletePerson($existing['id']);
        faceid_json(200, ['ok' => true, 'message' => 'Face sign-in turned off and your face data deleted.']);
    }
    $challenge = (string) (faceid_input()['challenge_id'] ?? '');
    if ($challenge === '') faceid_json(400, ['error' => 'Missing face scan']);
    if ($existing) {
        $fid->addFaces($existing['id'], $challenge);    // already linked (e.g. by the admin): refresh the face
    } else {
        $fid->linkFace($challenge, array_filter([
            'name' => (string) ($user[$c['name_column']] ?? $ext),
            'email' => $c['email_column'] ? (string) ($user[$c['email_column']] ?? '') : '',
            'external_id' => $ext,
            'person_code' => $ext,
        ]));
    }
    faceid_json(200, ['ok' => true, 'message' => 'Face sign-in is now enabled for your account.']);
} catch (FaceIdError $e) {
    faceid_json($e->getCode() >= 400 && $e->getCode() < 500 ? 400 : 502, ['error' => $e->getMessage()]);
}
