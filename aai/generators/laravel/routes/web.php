<?php

declare(strict_types=1);

use Illuminate\Support\Facades\Route;

// The user interface is one page; it reads the address itself.
Route::get('/{any?}', function () {
    $page = public_path('index.html');
    abort_unless(is_file($page), 404, 'Build the user interface first: npm ci and npm run build in the folder frontend.');
    return response()->file($page, ['Cache-Control' => 'no-cache']);
})->where('any', '^(?!api/).*$');
