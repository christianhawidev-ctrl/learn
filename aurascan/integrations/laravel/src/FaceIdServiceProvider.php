<?php

namespace FaceId\Laravel;

use FaceId\Laravel\Http\Middleware\RequireFaceVerification;
use Illuminate\Routing\Router;
use Illuminate\Support\Facades\Blade;
use Illuminate\Support\ServiceProvider;

class FaceIdServiceProvider extends ServiceProvider
{
    public function register(): void
    {
        $this->mergeConfigFrom(__DIR__ . '/../config/faceid.php', 'faceid');

        $this->app->singleton(FaceId::class, fn ($app) => new FaceId($app['config']->get('faceid', [])));
        $this->app->bind(UserResolver::class, UserResolver::class);
    }

    public function boot(Router $router): void
    {
        $this->loadRoutesFrom(__DIR__ . '/../routes/web.php');
        $this->loadViewsFrom(__DIR__ . '/../resources/views', 'faceid');
        Blade::anonymousComponentPath(__DIR__ . '/../resources/views/components', 'faceid');

        $router->aliasMiddleware('faceid.verified', RequireFaceVerification::class);

        if ($this->app->runningInConsole()) {
            $this->publishes([__DIR__ . '/../config/faceid.php' => config_path('faceid.php')], 'faceid-config');
            $this->publishes([__DIR__ . '/../resources/views' => resource_path('views/vendor/faceid')], 'faceid-views');
            $this->publishesMigrations([__DIR__ . '/../database/migrations' => database_path('migrations')], 'faceid-migrations');
        }
    }
}
