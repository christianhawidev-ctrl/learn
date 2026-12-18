# faceid/laravel: Sign in with AuraScan for Laravel 10 – 13

## Install
```bash
# from the AuraScan folder: copy integrations/laravel into your project, e.g. packages/faceid-laravel, then:
composer config repositories.faceid path packages/faceid-laravel
composer require faceid/laravel:@dev
php artisan vendor:publish --tag=faceid-config
php artisan migrate            # adds users.faceid_person_id
```

`.env`
```ini
FACEID_URL=https://faceid.myorg.ac.ke
FACEID_PUBLIC_KEY=pk_...        # Developers / API → API keys (public)
FACEID_SECRET_KEY=sk_...        # Developers / API → API keys (secret), server only
FACEID_CLIENT_ID=fid_...        # Developers / API → Single sign-on
FACEID_CLIENT_SECRET=fsec_...
```
In AuraScan, register the redirect URL **`https://YOUR-APP/auth/faceid/callback`**.

## Use
```blade
{{-- login page --}}
<x-faceid::button />                      {{-- "Sign in with AuraScan" (single sign-on) --}}
<x-faceid::button mode="face" />         {{-- face scan on your own page --}}

{{-- profile page (signed-in user): link their face to their account --}}
<x-faceid::enable />
```
```php
// Pages that need a fresh live face scan (not just a password)
Route::middleware(['auth', 'faceid.verified'])->group(function () {
    Route::get('/payroll', PayrollController::class);
});

// Server-side calls (secret key)
use FaceId\Laravel\Facades\FaceId;
FaceId::lookup('EMP-0042');
FaceId::searchImage($photoDataUrl, 'Visitor check');   // data:image/jpeg;base64,...
FaceId::deletePerson($user->faceid_person_id);   // off-boarding
```
Users are matched with the rules in `config/faceid.php` → `match` (AuraScan person ID, then `external_id` → `id`, then email). Set `FACEID_AUTO_CREATE_USERS=true` to create missing users.

Routes (prefix `auth/faceid`): `GET redirect`, `GET callback`, `POST token`, `POST|DELETE link`.
