<?php
// Receives the one-time token from face-button.html and signs the user in.
require __DIR__ . '/config.php';
header('Content-Type: application/json');
$db = new PDO(getenv('DB_DSN') ?: 'sqlite:' . __DIR__ . '/app.db');

$token = json_decode(file_get_contents('php://input'), true)['token'] ?? '';
$r = $faceid->verifyToken($token);
if (empty($r['valid'])) { http_response_code(401); exit(json_encode(['message' => $r['reason'] ?? 'Invalid sign-in'])); }

$p = $r['payload'];   // sub, name, email, username, external_id, method ("face" | "password" | "password+face")
$user = find_local_user($db, $p);
if (!$user) { http_response_code(403); exit(json_encode(['message' => 'No account is linked to this face.'])); }
session_regenerate_id(true);
$_SESSION['user_id'] = $user['id'];
echo json_encode(['ok' => true]);
