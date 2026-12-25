<?php

declare(strict_types=1);

use App\Core\Auth;
use App\Core\Records;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Schedule;

Artisan::command('app:first', function (): void {
    $this->info(Auth::first() ?? 'There are accounts already; nothing was changed.');
})->purpose('Create the first account in an empty database');

Artisan::command('app:prepare', function (): void {
    $this->call('migrate', ['--force' => true]);
    $this->call('app:first');
})->purpose('Bring the database to the present version and create the first account');

Artisan::command('app:tick', function (): void {
    $this->info(Records::tick() . ' records moved.');
})->purpose('Escalations and time limits of the workflows');

Schedule::command('app:tick')->everyFifteenMinutes()->withoutOverlapping();
