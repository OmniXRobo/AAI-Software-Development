<?php

declare(strict_types=1);

use App\Core\ApiError;
use App\Http\Headers;
use Illuminate\Foundation\Application;
use Illuminate\Foundation\Configuration\Exceptions;
use Illuminate\Foundation\Configuration\Middleware;
use Illuminate\Http\Request;

return Application::configure(basePath: dirname(__DIR__))
    ->withRouting(web: __DIR__ . '/../routes/web.php', api: __DIR__ . '/../routes/api.php', commands: __DIR__ . '/../routes/console.php')
    ->withMiddleware(function (Middleware $middleware): void {
        $middleware->append(Headers::class);
        $middleware->remove([Illuminate\Foundation\Http\Middleware\ConvertEmptyStringsToNull::class, Illuminate\Foundation\Http\Middleware\TrimStrings::class]);
        $middleware->group('web', []);
        $middleware->group('api', [Illuminate\Routing\Middleware\SubstituteBindings::class]);
    })
    ->withExceptions(function (Exceptions $exceptions): void {
        $exceptions->dontReport(ApiError::class);
        $exceptions->shouldRenderJsonWhen(fn (Request $request): bool => $request->is('api/*'));
        $exceptions->render(fn (ApiError $e) => new Illuminate\Http\JsonResponse($e->body(), $e->status));
    })->create();
