<?php

declare(strict_types=1);

namespace App\Http;

use Closure;
use Illuminate\Http\Request;
use Symfony\Component\HttpFoundation\Response;

/** Tells the browser what this application never does: foreign scripts, frames and guessed file types. */
final class Headers
{
    public function handle(Request $request, Closure $next): Response
    {
        $answer = $next($request);
        $answer->headers->add(['X-Content-Type-Options' => 'nosniff', 'X-Frame-Options' => 'DENY', 'Referrer-Policy' => 'same-origin',
            'Content-Security-Policy' => "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"]);
        if ($request->is('api/*')) {
            $answer->headers->set('Cache-Control', 'no-store');
        }
        return $answer;
    }
}
