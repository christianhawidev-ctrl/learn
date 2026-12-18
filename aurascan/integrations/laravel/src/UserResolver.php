<?php

namespace FaceId\Laravel;

use Illuminate\Contracts\Auth\Authenticatable;
use Illuminate\Support\Str;

/**
 * Finds (or optionally creates) the Laravel user for a AuraScan identity.
 * Override by binding your own class: app()->bind(UserResolver::class, MyResolver::class);
 */
class UserResolver
{
    public function resolve(array $claims): ?Authenticatable
    {
        $model = config('faceid.user_model', 'App\\Models\\User');

        foreach ((array) config('faceid.match', []) as $rule) {
            $value = $claims[$rule['claim']] ?? null;
            if ($value === null || $value === '') {
                continue;
            }
            try {
                $user = $model::query()->where($rule['column'], $value)->first();
            } catch (\Illuminate\Database\QueryException $e) {
                continue; // column does not exist (e.g. migration not run yet)
            }
            if ($user) {
                $this->remember($user, $claims);

                return $user;
            }
        }

        if (config('faceid.auto_create_users') && ! empty($claims['email'])) {
            $user = $model::query()->create([
                'name' => $claims['name'] ?? $claims['preferred_username'] ?? 'AuraScan user',
                'email' => $claims['email'],
                'password' => bcrypt(Str::random(40)),
            ]);
            $this->remember($user, $claims);

            return $user;
        }

        return null;
    }

    /** Saves the AuraScan person id on the user so the next sign-in is a direct match. */
    protected function remember($user, array $claims): void
    {
        if (empty($claims['sub'])) {
            return;
        }
        try {
            if ($user->getAttribute('faceid_person_id') != $claims['sub']) {
                $user->forceFill(['faceid_person_id' => (string) $claims['sub']])->save();
            }
        } catch (\Throwable $e) {
            // users table has no faceid_person_id column. Matching still works via the other rules.
        }
    }
}
