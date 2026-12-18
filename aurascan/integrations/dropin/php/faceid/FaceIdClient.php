<?php
/**
 * AuraScan client for ANY PHP application (core PHP, CodeIgniter, Symfony, Yii, CakePHP, Slim, school/HR systems...).
 * One file, no Composer packages needed. Requires PHP 7.4+ with the curl, json and openssl extensions.
 *
 *   require 'FaceIdClient.php';
 *   $faceid = new FaceIdClient('https://faceid.myorg.ac.ke', [
 *       'secret_key'    => getenv('FACEID_SECRET_KEY'),      // sk_...   (server only)
 *       'client_id'     => getenv('FACEID_CLIENT_ID'),       // fid_...  (single sign-on)
 *       'client_secret' => getenv('FACEID_CLIENT_SECRET'),   // fsec_... (single sign-on)
 *   ]);
 *
 *   // A) JS SDK button flow: verify the one-time token your page posted
 *   $r = $faceid->verifyToken($_POST['token']);
 *   if ($r['valid']) { $_SESSION['user'] = $r['payload']['external_id']; }
 *
 *   // B) Single sign-on (OpenID Connect)
 *   $faceid->redirectToSignIn('https://myapp/callback.php');          // login.php
 *   $claims = $faceid->handleCallback('https://myapp/callback.php');  // callback.php → verified claims
 */
class FaceIdClient
{
    private string $url;
    private array $opt;
    private ?array $discovery = null;
    private ?array $jwks = null;

    public function __construct(string $url, array $options = [])
    {
        $this->url = rtrim($url, '/');
        $this->opt = $options + ['timeout' => 15, 'scopes' => 'openid profile email'];
    }

    /* ======================= SDK flow & members (secret key) ======================= */

    public function verifyToken(string $token, bool $consume = true): array
    {
        return $this->api('POST', '/token/verify', ['token' => $token, 'consume' => $consume]);
    }

    /** Link a passed LIVE face scan (challenge_id from the browser's fa.scan()) to one of your users. */
    public function linkFace(string $challengeId, array $person): array
    {
        return $this->api('POST', '/signup', $person + ['challenge_id' => $challengeId]);
    }

    public function addFaces($personId, string $challengeId): array
    {
        return $this->api('POST', "/persons/$personId/faces", ['challenge_id' => $challengeId]);
    }

    public function lookup(string $identifier): ?array
    {
        try {
            return $this->api('GET', '/persons/lookup?identifier=' . rawurlencode($identifier))['person'] ?? null;
        } catch (FaceIdError $e) {
            if ($e->getCode() === 404) {
                return null;
            }
            throw $e;
        }
    }

    public function person($personId): array
    {
        return $this->api('GET', "/persons/$personId");
    }

    /** Identify people in a picture (data URL or file path). The reason is written to AuraScan's audit log. */
    public function searchImage(string $imageOrPath, string $reason, int $topK = 5): array
    {
        if (is_file($imageOrPath)) {
            $mime = function_exists('mime_content_type') ? mime_content_type($imageOrPath) : 'image/jpeg';
            $imageOrPath = 'data:' . $mime . ';base64,' . base64_encode(file_get_contents($imageOrPath));
        }

        return $this->api('POST', '/search', ['image' => $imageOrPath, 'reason' => $reason, 'top_k' => $topK]);
    }

    public function setPassword($personId, string $password): array
    {
        return $this->api('PUT', "/persons/$personId/password", ['password' => $password]);
    }

    public function deletePerson($personId): array
    {
        return $this->api('DELETE', "/persons/$personId");
    }

    public function health(): array
    {
        return $this->http('GET', $this->url . '/api/v1/health');
    }

    /* ======================= Single sign-on (OpenID Connect) ======================= */

    public function discovery(): array
    {
        return $this->discovery ??= $this->http('GET', $this->url . '/.well-known/openid-configuration');
    }

    /** Builds the sign-in URL. Returns [url, state, nonce, code_verifier]. */
    public function authorizationUrl(string $redirectUri, array $extra = []): array
    {
        $state = self::rand(32);
        $nonce = self::rand(32);
        $verifier = self::rand(48);
        $challenge = self::b64u(hash('sha256', $verifier, true));
        $q = http_build_query($extra + [
            'response_type' => 'code', 'client_id' => $this->opt['client_id'], 'redirect_uri' => $redirectUri,
            'scope' => $this->opt['scopes'], 'state' => $state, 'nonce' => $nonce,
            'code_challenge' => $challenge, 'code_challenge_method' => 'S256',
        ]);

        return [$this->discovery()['authorization_endpoint'] . '?' . $q, $state, $nonce, $verifier];
    }

    /** Session-based helper: sends the browser to AuraScan. Call from your login page. */
    public function redirectToSignIn(string $redirectUri, array $extra = []): void
    {
        if (session_status() !== PHP_SESSION_ACTIVE) {
            session_start();
        }
        [$url, $state, $nonce, $verifier] = $this->authorizationUrl($redirectUri, $extra);
        $_SESSION['faceid_oidc'] = compact('state', 'nonce', 'verifier');
        header('Location: ' . $url, true, 302);
        exit;
    }

    /** Session-based helper for your callback page. Returns the VERIFIED claims (sub, external_id, email, name, amr ...). */
    public function handleCallback(string $redirectUri, ?array $query = null): array
    {
        if (session_status() !== PHP_SESSION_ACTIVE) {
            session_start();
        }
        $query ??= $_GET;
        $saved = $_SESSION['faceid_oidc'] ?? [];
        unset($_SESSION['faceid_oidc']);
        if (!empty($query['error'])) {
            throw new FaceIdError($query['error'] === 'access_denied' ? 'Sign-in was cancelled.' : ('Sign-in failed: ' . ($query['error_description'] ?? $query['error'])));
        }
        if (empty($saved['state']) || !hash_equals($saved['state'], (string) ($query['state'] ?? ''))) {
            throw new FaceIdError('Sign-in session expired. Please try again.');
        }

        return $this->exchangeCode((string) ($query['code'] ?? ''), $redirectUri, $saved['verifier'], $saved['nonce'])['claims'];
    }

    public function exchangeCode(string $code, string $redirectUri, string $verifier, string $nonce): array
    {
        $tok = $this->http('POST', $this->discovery()['token_endpoint'], http_build_query([
            'grant_type' => 'authorization_code', 'code' => $code, 'redirect_uri' => $redirectUri, 'code_verifier' => $verifier,
        ]), [
            'Content-Type: application/x-www-form-urlencoded',
            'Authorization: Basic ' . base64_encode(rawurlencode($this->opt['client_id']) . ':' . rawurlencode($this->opt['client_secret'] ?? '')),
        ]);

        return ['claims' => $this->verifyIdToken($tok['id_token'], $nonce), 'access_token' => $tok['access_token'] ?? null];
    }

    public function verifyIdToken(string $jwt, ?string $nonce = null): array
    {
        $p = explode('.', $jwt);
        if (count($p) !== 3) {
            throw new FaceIdError('Malformed id_token');
        }
        $head = json_decode(self::b64d($p[0]), true);
        $claims = json_decode(self::b64d($p[1]), true);
        if (($head['alg'] ?? '') !== 'RS256') {
            throw new FaceIdError('Unexpected algorithm');
        }
        $key = null;
        $this->jwks ??= $this->http('GET', $this->discovery()['jwks_uri']);
        foreach ($this->jwks['keys'] as $k) {
            if (($k['kid'] ?? null) === ($head['kid'] ?? null)) {
                $key = self::jwkToPem($k['n'], $k['e']);
            }
        }
        if (!$key || openssl_verify($p[0] . '.' . $p[1], self::b64d($p[2]), $key, OPENSSL_ALGO_SHA256) !== 1) {
            throw new FaceIdError('id_token signature is invalid');
        }
        if (($claims['iss'] ?? '') !== $this->discovery()['issuer']) {
            throw new FaceIdError('id_token issuer mismatch');
        }
        if (!in_array($this->opt['client_id'], (array) ($claims['aud'] ?? []), true)) {
            throw new FaceIdError('id_token audience mismatch');
        }
        if (($claims['exp'] ?? 0) < time() - 60) {
            throw new FaceIdError('id_token expired');
        }
        if ($nonce !== null && !hash_equals($nonce, (string) ($claims['nonce'] ?? ''))) {
            throw new FaceIdError('id_token nonce mismatch');
        }

        return $claims;
    }

    /* ======================= internals ======================= */

    private function api(string $method, string $path, ?array $body = null): array
    {
        if (empty($this->opt['secret_key'])) {
            throw new FaceIdError('secret_key is not configured');
        }

        return $this->http($method, $this->url . '/api/v1' . $path, $body === null ? null : json_encode($body),
            ['Content-Type: application/json', 'X-API-Key: ' . $this->opt['secret_key']]);
    }

    private function http(string $method, string $url, ?string $body = null, array $headers = []): array
    {
        $ch = curl_init($url);
        curl_setopt_array($ch, [
            CURLOPT_CUSTOMREQUEST => $method, CURLOPT_RETURNTRANSFER => true, CURLOPT_TIMEOUT => $this->opt['timeout'],
            CURLOPT_HTTPHEADER => array_merge(['Accept: application/json'], $headers),
        ]);
        if ($body !== null) {
            curl_setopt($ch, CURLOPT_POSTFIELDS, $body);
        }
        $raw = curl_exec($ch);
        if ($raw === false) {
            $e = curl_error($ch);
            curl_close($ch);
            throw new FaceIdError('Cannot reach AuraScan server: ' . $e);
        }
        $status = curl_getinfo($ch, CURLINFO_RESPONSE_CODE);
        curl_close($ch);
        $data = json_decode($raw, true) ?? [];
        if ($status >= 400) {
            $d = $data['detail'] ?? $data['error_description'] ?? $data['error'] ?? $raw;
            throw new FaceIdError(is_array($d) ? ($d['message'] ?? json_encode($d)) : (string) $d, $status);
        }

        return $data;
    }

    private static function rand(int $n): string
    {
        return self::b64u(random_bytes($n));
    }

    private static function b64u(string $b): string
    {
        return rtrim(strtr(base64_encode($b), '+/', '-_'), '=');
    }

    private static function b64d(string $s): string
    {
        return base64_decode(strtr($s, '-_', '+/') . str_repeat('=', (4 - strlen($s) % 4) % 4));
    }

    public static function jwkToPem(string $n, string $e): string
    {
        $len = function (int $l): string {
            if ($l < 0x80) {
                return chr($l);
            }
            $b = ltrim(pack('N', $l), "\0");

            return chr(0x80 | strlen($b)) . $b;
        };
        $int = function (string $b) use ($len): string {
            if (ord($b[0]) > 0x7F) {
                $b = "\0" . $b;
            }

            return "\x02" . $len(strlen($b)) . $b;
        };
        $rsa = $int(self::b64d($n)) . $int(self::b64d($e));
        $rsa = "\x30" . $len(strlen($rsa)) . $rsa;
        $bits = "\x03" . $len(strlen($rsa) + 1) . "\0" . $rsa;
        $alg = "\x30\x0d\x06\x09\x2a\x86\x48\x86\xf7\x0d\x01\x01\x01\x05\x00";
        $spki = "\x30" . $len(strlen($alg . $bits)) . $alg . $bits;

        return "-----BEGIN PUBLIC KEY-----\n" . chunk_split(base64_encode($spki), 64, "\n") . "-----END PUBLIC KEY-----\n";
    }
}

class FaceIdError extends RuntimeException
{
}
