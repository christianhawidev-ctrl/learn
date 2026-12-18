<?php
// Shared setup for the examples. Keep real keys in environment variables or a config file outside the web root.
require __DIR__ . '/../FaceIdClient.php';
session_start();

$faceid = new FaceIdClient(getenv('FACEID_URL') ?: 'https://faceid.example.com', [
    'secret_key'    => getenv('FACEID_SECRET_KEY'),
    'client_id'     => getenv('FACEID_CLIENT_ID'),
    'client_secret' => getenv('FACEID_CLIENT_SECRET'),
]);

// CHANGE THIS: return the user ID in YOUR database for a AuraScan identity, or null.
function find_local_user(PDO $db, array $claims): ?array
{
    foreach ([['faceid_person_id', $claims['sub'] ?? null], ['id', $claims['external_id'] ?? null], ['email', $claims['email'] ?? null]] as [$col, $val]) {
        if (!$val) continue;
        $st = $db->prepare("SELECT * FROM users WHERE $col = ? LIMIT 1");
        $st->execute([$val]);
        if ($u = $st->fetch(PDO::FETCH_ASSOC)) return $u;
    }
    return null;
}
