<?php
// AuraScan sends the user back here after the face scan.
require __DIR__ . '/config.php';
$db = new PDO(getenv('DB_DSN') ?: 'sqlite:' . __DIR__ . '/app.db');

try {
    $claims = $faceid->handleCallback('https://myapp.example.com/callback.php');
} catch (FaceIdError $e) {
    header('Location: /login-form.php?error=' . urlencode($e->getMessage()));
    exit;
}

$user = find_local_user($db, $claims);
if (!$user) {
    header('Location: /login-form.php?error=' . urlencode('No account in this system is linked to your face.'));
    exit;
}
session_regenerate_id(true);
$_SESSION['user_id'] = $user['id'];
$_SESSION['signed_in_with'] = implode('+', $claims['amr'] ?? []);   // "face", "pwd" or "pwd+face+mfa"
header('Location: /dashboard.php');
