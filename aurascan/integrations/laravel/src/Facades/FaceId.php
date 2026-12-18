<?php

namespace FaceId\Laravel\Facades;

use Illuminate\Support\Facades\Facade;

/**
 * @method static array verifyToken(string $token, bool $consume = true)
 * @method static array linkFace(string $challengeId, array $person)
 * @method static array addFaces(int|string $personId, string $challengeId)
 * @method static array|null lookup(string $identifier)
 * @method static array person(int|string $personId)
 * @method static array searchImage(string $imageDataUrl, string $reason, int $topK = 5)
 * @method static array setPassword(int|string $personId, string $password)
 * @method static array deletePerson(int|string $personId)
 * @method static array health()
 * @method static array discovery()
 * @method static array authorizationUrl(string $redirectUri, array $extra = [])
 * @method static array exchangeCode(string $code, string $redirectUri, string $verifier, string $nonce)
 * @method static array verifyIdToken(string $jwt, ?string $nonce = null)
 *
 * @see \FaceId\Laravel\FaceId
 */
class FaceId extends Facade
{
    protected static function getFacadeAccessor(): string
    {
        return \FaceId\Laravel\FaceId::class;
    }
}
