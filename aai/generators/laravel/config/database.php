<?php

declare(strict_types=1);

return [
    'default' => env('DB_CONNECTION', 'pgsql'),
    'connections' => [
        'pgsql' => ['driver' => 'pgsql', 'host' => env('DB_HOST', '127.0.0.1'), 'port' => env('DB_PORT', '5432'), 'database' => env('DB_DATABASE', 'app'),
            'username' => env('DB_USERNAME', 'app'), 'password' => env('DB_PASSWORD', ''), 'charset' => 'utf8', 'prefix' => '', 'search_path' => 'public', 'sslmode' => env('DB_SSLMODE', 'prefer')],
        'sqlite' => ['driver' => 'sqlite', 'database' => env('DB_DATABASE', database_path('app.sqlite')), 'prefix' => '', 'foreign_key_constraints' => true,
            'busy_timeout' => 10000, 'journal_mode' => 'wal', 'synchronous' => 'normal', 'transaction_mode' => 'IMMEDIATE'],
    ],
    'migrations' => ['table' => 'migrations', 'update_date_on_publish' => false],
];
