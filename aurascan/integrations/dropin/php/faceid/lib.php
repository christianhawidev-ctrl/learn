<?php
/* AuraScan drop-in kit: shared helpers. No need to edit. */
require_once __DIR__ . '/FaceIdClient.php';

function faceid_cfg(): array
{
    static $c = null;
    return $c ?? ($c = require __DIR__ . '/config.php');
}

function faceid_client(): FaceIdClient
{
    $c = faceid_cfg();
    return new FaceIdClient($c['faceid_url'], ['secret_key' => $c['secret_key']]);
}

function faceid_json($status, array $data): void
{
    http_response_code($status);
    header('Content-Type: application/json');
    header('Cache-Control: no-store');
    echo json_encode($data);
    exit;
}

function faceid_input(): array
{
    $in = json_decode(file_get_contents('php://input') ?: '', true);
    return is_array($in) ? $in : $_POST;
}

function faceid_ident(string $name): string
{
    if (!preg_match('/^[A-Za-z0-9_\.]+$/', $name)) {
        throw new RuntimeException("Invalid table/column name in config.php: $name");
    }
    return implode('.', array_map(fn($p) => "`$p`", explode('.', $name)));
}

function faceid_db(): PDO
{
    static $pdo = null;
    if ($pdo) return $pdo;
    $c = faceid_cfg();
    $pdo = new PDO($c['db_dsn'], $c['db_user'] ?: null, $c['db_pass'] ?: null, [PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION]);
    return $pdo;
}

function faceid_find_user(string $column, string $value): ?array
{
    $c = faceid_cfg();
    $pdo = faceid_db();
    $q = 'SELECT * FROM ' . faceid_ident($c['users_table']) . ' WHERE ' . faceid_ident($column) . ' = ? LIMIT 1';
    if ($pdo->getAttribute(PDO::ATTR_DRIVER_NAME) !== 'mysql') $q = str_replace('`', '"', $q);
    if ($pdo->getAttribute(PDO::ATTR_DRIVER_NAME) === 'sqlsrv') $q = str_replace(['SELECT *', ' LIMIT 1'], ['SELECT TOP 1 *', ''], $q);
    $st = $pdo->prepare($q);
    $st->execute([$value]);
    $row = $st->fetch(PDO::FETCH_ASSOC);
    return $row ?: null;
}

function faceid_session_start(): void
{
    if (session_status() === PHP_SESSION_ACTIVE) return;
    $c = faceid_cfg();
    if (!empty($c['session_name'])) session_name($c['session_name']);
    session_start();
}

/** The signed-in user of YOUR portal (for the optional "Enable face sign-in" button), or null. */
function faceid_current_user(): ?array
{
    $c = faceid_cfg();
    faceid_session_start();
    $v = $_SESSION[$c['current_user']['session_key']] ?? null;
    if ($v === null || $v === '') return null;
    return faceid_find_user($c['current_user']['column'], (string) $v);
}

/** Path of this folder as seen by the browser, e.g. "/faceid". */
function faceid_kit_url(): string
{
    $c = faceid_cfg();
    if (!empty($c['kit_url'])) return rtrim($c['kit_url'], '/');
    $root = realpath($_SERVER['DOCUMENT_ROOT'] ?? '') ?: '';
    $dir = realpath(__DIR__);
    if ($root && strpos($dir, $root) === 0) {
        return rtrim(str_replace('\\', '/', substr($dir, strlen($root))), '/') ?: '';
    }
    return '/faceid';
}

function faceid_h($s): string
{
    return htmlspecialchars((string) $s, ENT_QUOTES, 'UTF-8');
}
