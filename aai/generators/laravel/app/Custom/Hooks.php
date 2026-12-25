<?php

declare(strict_types=1);

namespace App\Custom;

use App\Core\Person;

/** Your own program parts. This file belongs to you: AAI creates it once and never overwrites it. */
final class Hooks
{
    /**
     * Before the checks of a new or changed record. Return the values, changed or not; throw App\Core\ApiError to refuse.
     *
     * @param array<string, mixed> $values @return array<string, mixed>
     */
    public static function beforeSave(string $entity, array $values, Person $person): array
    {
        return $values;
    }

    /** After a change, inside its transaction. $action: create, update, delete, total, reverse or a step of the workflow. */
    public static function afterSave(string $entity, int $id, string $action, Person $person): void
    {
    }
}
