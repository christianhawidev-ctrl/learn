<?php

namespace FaceId\Laravel;

use Illuminate\Http\Client\PendingRequest;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\Http;
use Illuminate\Support\Str;
use RuntimeException;

/**
 * AuraScan client for Laravel.
 *
 *   FaceId::verifyToken($token)        // JS SDK sign-in → ['valid' => true, 'payload' => [...]]
 *   FaceId::authorizationUrl()         // SSO: where to send the browser
 *   FaceId::exchangeCode($code, ...)   // SSO: code → verified id_token claims
 *   FaceId::linkFace($challengeId, $user)   // enable face sign-in for an existing user
 *   FaceId::lookup('EMP-0042')         // member details by number / email / username
 *   FaceId::searchImage($dataUrl, 'Visitor check')   // identify from a picture (logged)
 *   FaceId::deletePerson($id)          // remove all biometric data (offboarding)
 */
class FaceId
{
    public function __construct(protected array $config)
    {
    }

    public function config(string $key, $default = null)
    {
        return $this->config[$key] ?? $default;
    }

    public function url(string $path = ''): string
    {
        return rtrim((string) $this->config('url'), '/') . $path;
    }

    /** HTTP client authenticated with the SECRET key. */
    protected function api(): PendingRequest
    {
        $sk = $this->config('secret_key');
        if (! $sk) {
            throw new RuntimeException('FACEID_SECRET_KEY is not set.');
        }

        return Http::baseUrl($this->url('/api/v1'))
            ->withHeaders(['X-API-Key' => $sk])
            ->acceptJson()
            ->timeout((int) $this->config('timeout', 15));
    }

    protected function json($response): array
    {
        $data = $response->json() ?? [];
        if ($response->failed()) {
            $msg = is_array($data['detail'] ?? null) ? ($data['detail']['message'] ?? json_encode($data['detail'])) : ($data['detail'] ?? $response->body());
            throw new FaceIdException((string) $msg, $response->status(), $data);
        }

        return $data;
    }

    /* ------------------------------------------------------------------ */
    /*  SDK flow                                                          */
    /* ------------------------------------------------------------------ */

    /** Checks a one-time sign-in token from the browser SDK. Tokens expire after 5 minutes and work once. */
    public function verifyToken(string $token, bool $consume = true): array
    {
        return $this->json($this->api()->post('/token/verify', ['token' => $token, 'consume' => $consume]));
    }

    /* ------------------------------------------------------------------ */
    /*  Members                                                           */
    /* ------------------------------------------------------------------ */

    /**
     * Links a passed LIVE face scan (challenge_id from the browser's fa.scan()) to an existing user.
     * Uses the secret key, so no AuraScan password is needed: your app keeps managing passwords.
     */
    public function linkFace(string $challengeId, array $person): array
    {
        return $this->json($this->api()->post('/signup', array_merge($person, ['challenge_id' => $challengeId])));
    }

    /** Refreshes the face data of an already-linked person with a new live scan. */
    public function addFaces(int|string $personId, string $challengeId): array
    {
        return $this->json($this->api()->post("/persons/{$personId}/faces", ['challenge_id' => $challengeId]));
    }

    public function lookup(string $identifier): ?array
    {
        $r = $this->api()->get('/persons/lookup', ['identifier' => $identifier]);
        if ($r->status() === 404) {
            return null;
        }

        return $this->json($r)['person'] ?? null;
    }

    public function person(int|string $personId): array
    {
        return $this->json($this->api()->get("/persons/{$personId}"));
    }

    /** Identifies people in a picture (data URL). The reason is stored in AuraScan's audit log. */
    public function searchImage(string $imageDataUrl, string $reason, int $topK = 5): array
    {
        return $this->json($this->api()->post('/search', ['image' => $imageDataUrl, 'reason' => $reason, 'top_k' => $topK]));
    }

    public function setPassword(int|string $personId, string $password): array
    {
        return $this->json($this->api()->put("/persons/{$personId}/password", ['password' => $password]));
    }

    /** Deletes a person and all their face data (staff leaves / student graduates). */
    public function deletePerson(int|string $personId): array
    {
        return $this->json($this->api()->delete("/persons/{$personId}"));
    }

    public function health(): array
    {
        return Http::timeout(5)->get($this->url('/api/v1/health'))->json() ?? [];
    }

    /* ------------------------------------------------------------------ */
    /*  Single sign-on (OpenID Connect)                                   */
    /* ------------------------------------------------------------------ */

    public function discovery(): array
    {
        return Cache::remember('faceid.discovery.' . md5($this->url()), 3600, function () {
            return $this->json(Http::timeout(10)->acceptJson()->get($this->url('/.well-known/openid-configuration')));
        });
    }

    /**
     * Builds the authorization URL and returns [url, state, nonce, code_verifier].
     * Store state, nonce and code_verifier in the session until the callback.
     */
    public function authorizationUrl(string $redirectUri, array $extra = []): array
    {
        $state = Str::random(40);
        $nonce = Str::random(40);
        $verifier = Str::random(64);
        $challenge = rtrim(strtr(base64_encode(hash('sha256', $verifier, true)), '+/', '-_'), '=');

        $query = http_build_query(array_merge([
            'response_type' => 'code',
            'client_id' => $this->config('client_id'),
            'redirect_uri' => $redirectUri,
            'scope' => $this->config('scopes', 'openid profile email'),
            'state' => $state,
            'nonce' => $nonce,
            'code_challenge' => $challenge,
            'code_challenge_method' => 'S256',
        ], $extra));

        return [$this->discovery()['authorization_endpoint'] . '?' . $query, $state, $nonce, $verifier];
    }

    /** Exchanges the authorization code and returns the VERIFIED id_token claims (+ tokens). */
    public function exchangeCode(string $code, string $redirectUri, string $verifier, string $nonce): array
    {
        $d = $this->discovery();
        $r = Http::asForm()->acceptJson()->timeout((int) $this->config('timeout', 15))
            ->withBasicAuth(rawurlencode((string) $this->config('client_id')), rawurlencode((string) $this->config('client_secret')))
            ->post($d['token_endpoint'], [
                'grant_type' => 'authorization_code',
                'code' => $code,
                'redirect_uri' => $redirectUri,
                'code_verifier' => $verifier,
            ]);
        $tok = $r->json() ?? [];
        if ($r->failed() || empty($tok['id_token'])) {
            throw new FaceIdException('Token exchange failed: ' . ($tok['error_description'] ?? $tok['error'] ?? $r->body()), $r->status(), $tok);
        }
        $claims = $this->verifyIdToken($tok['id_token'], $nonce);

        return ['claims' => $claims, 'access_token' => $tok['access_token'] ?? null, 'id_token' => $tok['id_token']];
    }

    /** Verifies an RS256 id_token against AuraScan's published keys (JWKS). */
    public function verifyIdToken(string $jwt, ?string $nonce = null): array
    {
        $parts = explode('.', $jwt);
        if (count($parts) !== 3) {
            throw new FaceIdException('Malformed id_token');
        }
        [$h64, $p64, $s64] = $parts;
        $header = json_decode(self::b64urlDecode($h64), true);
        $claims = json_decode(self::b64urlDecode($p64), true);
        if (($header['alg'] ?? '') !== 'RS256') {
            throw new FaceIdException('Unexpected id_token algorithm');
        }

        $pem = $this->publicKeyPem($header['kid'] ?? null);
        $ok = openssl_verify("$h64.$p64", self::b64urlDecode($s64), $pem, OPENSSL_ALGO_SHA256);
        if ($ok !== 1) {
            // The key may have changed: refresh the JWKS once
            Cache::forget('faceid.jwks.' . md5($this->url()));
            $ok = openssl_verify("$h64.$p64", self::b64urlDecode($s64), $this->publicKeyPem($header['kid'] ?? null), OPENSSL_ALGO_SHA256);
        }
        if ($ok !== 1) {
            throw new FaceIdException('id_token signature is invalid');
        }

        $d = $this->discovery();
        $now = time();
        if (($claims['iss'] ?? null) !== $d['issuer']) {
            throw new FaceIdException('id_token issuer mismatch');
        }
        $aud = (array) ($claims['aud'] ?? []);
        if (! in_array($this->config('client_id'), $aud, true)) {
            throw new FaceIdException('id_token audience mismatch');
        }
        if (($claims['exp'] ?? 0) < $now - 60) {
            throw new FaceIdException('id_token expired');
        }
        if ($nonce !== null && ! hash_equals($nonce, (string) ($claims['nonce'] ?? ''))) {
            throw new FaceIdException('id_token nonce mismatch');
        }

        return $claims;
    }

    protected function publicKeyPem(?string $kid): string
    {
        $jwks = Cache::remember('faceid.jwks.' . md5($this->url()), 3600, function () {
            return $this->json(Http::timeout(10)->acceptJson()->get($this->discovery()['jwks_uri']));
        });
        foreach ($jwks['keys'] ?? [] as $k) {
            if (($k['kty'] ?? '') === 'RSA' && ($kid === null || ($k['kid'] ?? null) === $kid)) {
                return self::jwkToPem($k['n'], $k['e']);
            }
        }
        throw new FaceIdException('No matching signing key in JWKS');
    }

    /* ------------------------------------------------------------------ */
    /*  Helpers                                                           */
    /* ------------------------------------------------------------------ */

    public static function b64urlDecode(string $s): string
    {
        return base64_decode(strtr($s, '-_', '+/') . str_repeat('=', (4 - strlen($s) % 4) % 4));
    }

    /** Converts an RSA JWK (n, e) into a PEM public key without extra packages. */
    public static function jwkToPem(string $n, string $e): string
    {
        $len = function (int $l): string {
            if ($l < 0x80) {
                return chr($l);
            }
            $b = ltrim(pack('N', $l), "\0");

            return chr(0x80 | strlen($b)) . $b;
        };
        $int = function (string $bin) use ($len): string {
            if (ord($bin[0]) > 0x7F) {
                $bin = "\0" . $bin;
            }

            return "\x02" . $len(strlen($bin)) . $bin;
        };
        $rsa = $int(self::b64urlDecode($n)) . $int(self::b64urlDecode($e));
        $rsa = "\x30" . $len(strlen($rsa)) . $rsa;
        $bitString = "\x03" . $len(strlen($rsa) + 1) . "\0" . $rsa;
        $algo = "\x30\x0d\x06\x09\x2a\x86\x48\x86\xf7\x0d\x01\x01\x01\x05\x00";
        $spki = "\x30" . $len(strlen($algo . $bitString)) . $algo . $bitString;

        return "-----BEGIN PUBLIC KEY-----\n" . chunk_split(base64_encode($spki), 64, "\n") . "-----END PUBLIC KEY-----\n";
    }
}
