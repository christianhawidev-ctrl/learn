<?php

use FaceId\Laravel\Http\Controllers\FaceIdController;
use Illuminate\Support\Facades\Route;

Route::group([
    'prefix' => config('faceid.route_prefix', 'auth/faceid'),
    'middleware' => config('faceid.middleware', ['web']),
], function () {
    // Single sign-on (OpenID Connect): redirect to the AuraScan hosted sign-in page and back
    Route::get('/redirect', [FaceIdController::class, 'redirect'])->name('faceid.redirect');
    Route::get('/callback', [FaceIdController::class, 'callback'])->name('faceid.callback');

    // JS SDK flow: the "Sign in with face" button posts the one-time token here
    Route::post('/token', [FaceIdController::class, 'token'])->name('faceid.token');

    // Signed-in users: turn face sign-in on or off for their own account
    Route::post('/link', [FaceIdController::class, 'link'])->middleware('auth')->name('faceid.link');
    Route::delete('/link', [FaceIdController::class, 'unlink'])->middleware('auth')->name('faceid.unlink');
});
