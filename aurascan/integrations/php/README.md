# AuraScan for plain PHP (7.4+)

One file: `FaceIdClient.php` (needs the curl and openssl extensions). Works in any PHP app: CodeIgniter, Yii, Symfony, CakePHP, Slim or hand-written.

```php
require 'FaceIdClient.php';
$faceid = new FaceIdClient('https://faceid.myorg.ac.ke', [
    'secret_key' => getenv('FACEID_SECRET_KEY'),
    'client_id' => getenv('FACEID_CLIENT_ID'),
    'client_secret' => getenv('FACEID_CLIENT_SECRET'),
]);

// login.php
$faceid->redirectToSignIn('https://portal.myorg.ac.ke/callback.php');

// callback.php
$claims = $faceid->handleCallback('https://portal.myorg.ac.ke/callback.php');
// $claims['external_id'], $claims['email'], $claims['amr'] → find your user, start your session

// Face button on your own page (faceauth.js) → verify the token
$r = $faceid->verifyToken($_POST['token']);
```
See `examples/` for complete pages: `config.php`, `login.php`, `callback.php`, `face-button.html`, `verify.php`.
Register `https://YOUR-APP/callback.php` as the redirect URL in AuraScan → Developers / API → Single sign-on.
