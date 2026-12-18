<?php
// "Sign in with AuraScan" link target: sends the browser to the AuraScan hosted sign-in page.
require __DIR__ . '/config.php';
$faceid->redirectToSignIn('https://myapp.example.com/callback.php');
