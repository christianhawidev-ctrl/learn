<?php
/* AuraScan drop-in kit: the face button sends its one-time token here. No need to edit. */
require __DIR__ . '/lib.php';
if ($_SERVER['REQUEST_METHOD'] !== 'POST') faceid_json(405, ['error' => 'POST only']);
$c = faceid_cfg();

try {
    $r = faceid_client()->verifyToken((string) (faceid_input()['token'] ?? ''));
} catch (Throwable $e) {
    faceid_json(502, ['error' => 'Could not reach the AuraScan server. Please use your password.']);
}
if (empty($r['valid'])) {
    faceid_json(401, ['error' => 'Face sign-in failed: ' . ($r['reason'] ?? 'not verified') . '. Please try again.']);
}

$ext = trim((string) ($r['payload']['external_id'] ?? ''));
$user = $ext !== '' ? faceid_find_user($c['match_column'], $ext) : null;
if (!$user) {
    faceid_json(403, ['error' => 'Your face is recognised, but it is not linked to an account here yet. Please contact the administrator.']);
}

faceid_session_start();
session_regenerate_id(true);                         // fresh session id after sign-in
foreach ($c['session'] as $key => $column) {
    $_SESSION[$key] = $user[$column] ?? null;
}
foreach ($c['session_fixed'] as $key => $value) {
    $_SESSION[$key] = $value;
}
$_SESSION['faceid_login'] = ['method' => $r['payload']['method'] ?? 'face', 'at' => time()];
if (is_callable($c['on_login'])) {
    ($c['on_login'])($user);
}
faceid_json(200, ['ok' => true, 'redirect' => $c['after_login']]);
