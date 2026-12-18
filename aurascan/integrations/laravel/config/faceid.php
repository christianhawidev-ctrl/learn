<?php

return [
    /*
    |--------------------------------------------------------------------------
    | AuraScan server
    |--------------------------------------------------------------------------
    | The address of your organisation's AuraScan server (no trailing slash).
    */
    'url' => env('FACEID_URL', 'https://faceid.example.com'),

    /*
    | Keys from AuraScan → Dashboard → Developers / API
    |   public_key  (pk_...)  used by the "Sign in with face" button in the browser (SDK flow)
    |   secret_key  (sk_...)  server only: verifies sign-ins, links faces, looks up members
    */
    'public_key' => env('FACEID_PUBLIC_KEY'),
    'secret_key' => env('FACEID_SECRET_KEY'),

    /*
    | Single sign-on (OpenID Connect). Register this app under
    | Developers / API → Single sign-on, with the redirect URL:
    |   https://YOUR-APP/auth/faceid/callback
    */
    'client_id' => env('FACEID_CLIENT_ID'),
    'client_secret' => env('FACEID_CLIENT_SECRET'),
    'scopes' => 'openid profile email',

    /*
    | How to find the Laravel user who just signed in with AuraScan.
    | 'claim'  = AuraScan field: external_id | email | preferred_username | sub | person_code
    | 'column' = matching column on your users table
    | The package tries each rule in order. The first match wins.
    */
    'user_model' => env('FACEID_USER_MODEL', 'App\\Models\\User'),
    'match' => [
        ['claim' => 'sub',         'column' => 'faceid_person_id'],
        ['claim' => 'external_id', 'column' => 'id'],
        ['claim' => 'email',       'column' => 'email'],
    ],

    /*
    | Create a Laravel user automatically when no existing user matches.
    | Off by default: most organisations only let existing staff/students in.
    */
    'auto_create_users' => env('FACEID_AUTO_CREATE_USERS', false),

    /*
    | When a user enables face sign-in from their profile, which user attribute
    | becomes their AuraScan external_id (so AuraScan records point to your users).
    */
    'external_id_attribute' => 'id',

    /*
    | Routes
    */
    'route_prefix' => 'auth/faceid',
    'middleware' => ['web'],
    'redirect_after_login' => '/dashboard',
    'redirect_after_failure' => '/login',

    /*
    | Face step-up for sensitive pages: Route::middleware('faceid.verified')
    | The user must have scanned their face within this many minutes.
    */
    'step_up_minutes' => 10,

    /*
    | HTTP timeout (seconds) when calling the AuraScan server.
    */
    'timeout' => 15,
];
