<?php

declare(strict_types=1);

namespace App\Core;

/** Conditions of a blueprint and of a person's own filter, as part of a database query. Values are always bound, never written into it. */
final class Query
{
    private const SIGNS = ['=' => '=', '!=' => '<>', '<' => '<', '<=' => '<=', '>' => '>', '>=' => '>='];

    /** @param \Illuminate\Database\Eloquent\Builder<\Illuminate\Database\Eloquent\Model> $q @param array<string, mixed> $c */
    public static function condition(mixed $q, array $c, Person $person): void
    {
        $value = isset($c['user']) ? ['id' => $person->id, 'username' => $person->username, 'org' => $person->org][$c['user']] : ($c['value'] ?? null);
        match ($c['op']) {
            'is_empty' => $q->whereNull($c['field']),
            'is_not_empty' => $q->whereNotNull($c['field']),
            'in' => $q->whereIn($c['field'], $value),
            default => $value === null ? $q->whereRaw('1 = 0') : $q->where($c['field'], self::SIGNS[$c['op']], $value),
        };
    }

    /** "!" makes %, _ and itself ordinary signs. @param \Illuminate\Database\Eloquent\Builder<\Illuminate\Database\Eloquent\Model> $q */
    public static function contains(mixed $q, string $column, string $text, string $join = 'and'): void
    {
        $text = '%' . strtr(mb_strtolower($text), ['!' => '!!', '%' => '!%', '_' => '!_']) . '%';
        $column = $q->getQuery()->getGrammar()->wrap($column);
        $q->whereRaw("lower($column) like ? escape '!'", [$text], $join);
    }
}
