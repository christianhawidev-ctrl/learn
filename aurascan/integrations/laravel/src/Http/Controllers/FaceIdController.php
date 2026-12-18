<?php

namespace FaceId\Laravel\Http\Controllers;

use FaceId\Laravel\FaceId;
use FaceId\Laravel\FaceIdException;
use FaceId\Laravel\UserResolver;
use Illuminate\Http\Request;
use Illuminate\Routing\Controller;
use Illuminate\Support\Facades\Auth;
use Illuminate\Support\Facades\Log;

class FaceIdController extends Controller
{
    public function __construct(protected FaceId $faceid, protected UserResolver $users)
    {
    }

    /* ============================ Single sign-on (OpenID Connect) ============================ */

    /** GET /auth/faceid/redirect: sends the browser to the AuraScan hosted sign-in page. */
    public function redirect(Request $request)
    {
        $stepUp = $request->boolean('step_up');
        $extra = $stepUp ? ['acr_values' => 'face'] : [];
        if ($stepUp && $request->user()) {
            $extra['login_hint'] = (string) ($request->user()->email ?? '');
        }

        [$url, $state, $nonce, $verifier] = $this->faceid->authorizationUrl(route('faceid.callback'), $extra);
        $request->session()->put('faceid.oidc', compact('state', 'nonce', 'verifier', 'stepUp'));

        return redirect()->away($url);
    }

    /** GET /auth/faceid/callback: AuraScan sends the user back here with ?code=... */
    public function callback(Request $request)
    {
        $saved = $request->session()->pull('faceid.oidc', []);

        if ($request->filled('error')) {
            return $this->fail($request, $request->input('error') === 'access_denied' ? 'Sign-in was cancelled.' : 'AuraScan sign-in failed: ' . $request->input('error_description', $request->input('error')));
        }
        if (empty($saved['state']) || ! hash_equals($saved['state'], (string) $request->input('state'))) {
            return $this->fail($request, 'Your sign-in session expired. Please try again.');
        }

        try {
            $result = $this->faceid->exchangeCode((string) $request->input('code'), route('faceid.callback'), $saved['verifier'], $saved['nonce']);
        } catch (FaceIdException $e) {
            Log::warning('AuraScan token exchange failed', ['error' => $e->getMessage()]);

            return $this->fail($request, 'Could not complete AuraScan sign-in. Please try again.');
        }
        $claims = $result['claims'];

        // Face step-up: the scan must be a FACE scan of the SAME signed-in user
        if (! empty($saved['stepUp'])) {
            if (! in_array('face', (array) ($claims['amr'] ?? []), true)) {
                return $this->fail($request, 'A live face scan is required for this action.');
            }
            $user = $this->users->resolve($claims);
            if ($request->user() && (! $user || $user->getAuthIdentifier() != $request->user()->getAuthIdentifier())) {
                return $this->fail($request, 'The face scanned does not belong to the signed-in account.');
            }
            $this->markFaceVerified($request, $user ?? $request->user());

            return redirect()->to($request->session()->pull('faceid.step_up_return', config('faceid.redirect_after_login', '/')));
        }

        return $this->loginWith($request, $claims);
    }

    /* ============================ JS SDK flow ============================ */

    /** POST /auth/faceid/token { token }: the "Sign in with face" button sends the one-time token here. */
    public function token(Request $request)
    {
        $request->validate(['token' => 'required|string|max:4096']);

        try {
            $r = $this->faceid->verifyToken($request->input('token'));
        } catch (FaceIdException $e) {
            return response()->json(['message' => 'AuraScan server error: ' . $e->getMessage()], 502);
        }
        if (empty($r['valid'])) {
            return response()->json(['message' => $r['reason'] ?? 'Invalid sign-in'], 401);
        }

        $p = $r['payload'];
        $method = (string) ($p['method'] ?? '');
        $claims = $p + ['amr' => str_contains($method, 'face') ? (str_contains($method, 'password') ? ['pwd', 'face'] : ['face']) : ['pwd']];
        $claims['preferred_username'] = $p['username'] ?? null;

        $user = $this->users->resolve($claims);
        if (! $user) {
            return response()->json(['message' => 'Your face was recognised, but no account in this system is linked to it. Contact the administrator.'], 403);
        }
        Auth::login($user, (bool) $request->boolean('remember'));
        $request->session()->regenerate();
        if (in_array('face', $claims['amr'], true)) {
            $this->markFaceVerified($request, $user);
        }

        return response()->json(['ok' => true, 'redirect' => redirect()->intended(config('faceid.redirect_after_login', '/'))->getTargetUrl()]);
    }

    /* ============================ Enable / disable face sign-in ============================ */

    /** POST /auth/faceid/link { challenge_id }: links a LIVE face scan to the signed-in user. */
    public function link(Request $request)
    {
        $request->validate(['challenge_id' => 'required|string|max:200']);
        $user = $request->user();
        $attr = config('faceid.external_id_attribute', 'id');

        try {
            $res = $this->faceid->linkFace($request->input('challenge_id'), array_filter([
                'name' => (string) ($user->name ?? $user->email ?? 'User'),
                'email' => (string) ($user->email ?? ''),
                'external_id' => (string) $user->getAttribute($attr),
            ]));
        } catch (FaceIdException $e) {
            return response()->json(['message' => $e->getMessage()], $e->getCode() >= 400 && $e->getCode() < 500 ? $e->getCode() : 502);
        }

        try {
            $user->forceFill(['faceid_person_id' => (string) $res['person']['id']])->save();
        } catch (\Throwable $e) {
            // optional column. Matching by external_id still works
        }

        return response()->json(['ok' => true, 'message' => 'Face sign-in is now enabled for your account.']);
    }

    /** DELETE /auth/faceid/link: turns face sign-in off and deletes the user's face data in AuraScan. */
    public function unlink(Request $request)
    {
        $user = $request->user();
        $pid = $user->getAttribute('faceid_person_id');
        if (! $pid) {
            $found = $this->faceid->lookup((string) $user->getAttribute(config('faceid.external_id_attribute', 'id')));
            $pid = $found['id'] ?? null;
        }
        if ($pid) {
            $this->faceid->deletePerson($pid);
            try {
                $user->forceFill(['faceid_person_id' => null])->save();
            } catch (\Throwable $e) {
            }
        }

        return response()->json(['ok' => true, 'message' => 'Face sign-in has been turned off and your face data deleted.']);
    }

    /* ============================ Helpers ============================ */

    protected function loginWith(Request $request, array $claims)
    {
        $user = $this->users->resolve($claims);
        if (! $user) {
            return $this->fail($request, 'Your face was recognised, but no account in this system is linked to it. Contact the administrator.');
        }
        Auth::login($user);
        $request->session()->regenerate();
        if (in_array('face', (array) ($claims['amr'] ?? []), true)) {
            $this->markFaceVerified($request, $user);
        }

        return redirect()->intended(config('faceid.redirect_after_login', '/'));
    }

    protected function markFaceVerified(Request $request, $user): void
    {
        $request->session()->put('faceid.face_verified_at', time());
        $request->session()->put('faceid.face_verified_user', $user?->getAuthIdentifier());
    }

    protected function fail(Request $request, string $message)
    {
        return redirect()->to(config('faceid.redirect_after_failure', '/login'))->withErrors(['faceid' => $message]);
    }
}
