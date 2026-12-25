<?php

declare(strict_types=1);

namespace App\Core;

use Illuminate\Support\Facades\DB;

/** The definition of this application, made from its approved blueprint (definition.json). */
final class Definition
{
    /** @var ?array<string, mixed> */
    private static ?array $data = null;

    /** @return array<string, mixed> */
    public static function all(): array
    {
        return self::$data ??= json_decode((string) file_get_contents(base_path('definition.json')), true, 64, JSON_THROW_ON_ERROR);
    }

    /** @return array<string, mixed> */
    public static function entity(string $name): array
    {
        return self::all()['entities'][$name] ?? throw ApiError::notFound();
    }

    /** All or nothing. SQLite gets its lock at the start: a transaction that reads first and then writes would fail beside another one. @template T @param \Closure(): T $work @return T */
    public static function transaction(\Closure $work): mixed
    {
        return DB::transaction(function () use ($work): mixed {
            if (DB::transactionLevel() === 1 && DB::getDriverName() === 'sqlite') {
                DB::update('UPDATE sys_numbers SET last_number = last_number WHERE 1 = 0');
            }
            return $work();
        });
    }

    /** The time in the database: UTC, without a zone. */
    public static function now(): string
    {
        return gmdate('Y-m-d H:i:s');
    }

    /** The day of the people who use the application. */
    public static function today(): string
    {
        return (new \DateTimeImmutable('now', new \DateTimeZone(self::all()['timezone'])))->format('Y-m-d');
    }
}
