<?php

namespace FaceId\Laravel\Http\Middleware;

use Closure;
use Illuminate\Http\Request;

/**
 * Face step-up for sensitive pages (payroll approval, exam results, bank details...).
 *
 *   Route::post('/payroll/approve', ...)->middleware(['auth', 'faceid.verified']);
 *   Route::get('/results', ...)->middleware('faceid.verified:5');   // within 5 minutes
 *
 * If the user has not completed a live face scan recently, they are sent to the
 * AuraScan sign-in page and brought back afterwards. The scan must match the SAME user.
 */
class RequireFaceVerification
{
    public function handle(Request $request, Closure $next, ?string $minutes = null)
    {
        $minutes = (int) ($minutes ?: config('faceid.step_up_minutes', 10));
        $at = (int) $request->session()->get('faceid.face_verified_at', 0);
        $uid = $request->session()->get('faceid.face_verified_user');

        if ($at && $at > time() - $minutes * 60 && (! $request->user() || $uid == $request->user()->getAuthIdentifier())) {
            return $next($request);
        }

        if ($request->expectsJson()) {
            return response()->json(['message' => 'Face verification required', 'verify_url' => route('faceid.redirect', ['step_up' => 1])], 403);
        }

        $request->session()->put('faceid.step_up_return', $request->isMethod('GET') ? $request->fullUrl() : url()->previous());

        return redirect()->route('faceid.redirect', ['step_up' => 1]);
    }
}
