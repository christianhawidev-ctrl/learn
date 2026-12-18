<?php
/*
 * AuraScan drop-in kit: THE ONLY FILE YOU EDIT.
 * Nothing in your existing system or database is changed. The kit only READS your users table.
 */
return [

    /* ---- 1. Your AuraScan server and keys (AuraScan dashboard -> Developers / API) ---- */
    'faceid_url' => 'https://faceid.myschool.ac.ke',
    'public_key' => 'pk_xxxxxxxx',      // create it in "face_only" mode (your own form still handles passwords)
    'secret_key' => 'sk_xxxxxxxx',      // stays on the server, never shown to browsers

    /* ---- 2. Your EXISTING database (read-only) ---- */
    'db_dsn'  => 'mysql:host=localhost;dbname=school_portal;charset=utf8mb4',
    'db_user' => 'root',
    'db_pass' => '',
    'users_table' => 'users',

    /*
     * The column whose value the administrator types into AuraScan's "External ID" box
     * when enrolling a person, e.g. 'id', 'admission_no', 'staff_no' or 'email'.
     */
    'match_column' => 'id',

    /* ---- 3. Sign the person in exactly like your password login does ---- */
    /* $_SESSION key => column in your users table. Copy what your login.php puts in $_SESSION. */
    'session' => [
        'user_id'  => 'id',
        'username' => 'username',
        'role'     => 'role',
    ],
    /* Fixed values your login also sets, e.g. ['logged_in' => true] */
    'session_fixed' => [],
    /* Only if your portal calls session_name('...') before session_start() */
    'session_name' => '',
    /* Where to go after a face sign-in (normally the same page as after a password login) */
    'after_login' => '/dashboard.php',

    /*
     * Advanced (optional): run your own code after a face sign-in instead of / in addition to 'session'.
     * 'on_login' => function (array $user) { $_SESSION['user'] = $user; },
     */
    'on_login' => null,

    /* ---- 4. Optional: let signed-in users enable face sign-in themselves (profile page) ---- */
    /* Which $_SESSION key holds the signed-in user's value, and which column that value is. */
    'current_user' => ['session_key' => 'user_id', 'column' => 'id'],
    'name_column'  => 'name',           // used to label the person in AuraScan
    'email_column' => 'email',          // optional, '' if you have none

    /* ---- Looks ---- */
    'button_text' => 'Sign in with face',
    'kit_url' => '',                    // leave empty: detected automatically (e.g. /faceid)
];
