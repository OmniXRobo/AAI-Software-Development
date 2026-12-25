<?php

declare(strict_types=1);

namespace App\Core;

use Illuminate\Database\Eloquent\Builder;

/** Which records and fields a person may use. Whatever is not permitted is refused. */
final class Access
{
    public function __construct(private Person $person)
    {
    }

    /** @param list<string> $roles */
    public function require(array $roles): void
    {
        if (!$this->person->has($roles)) {
            throw ApiError::forbidden();
        }
    }

    /** @param array<string, mixed> $field */
    public function readable(array $field): bool
    {
        return $this->person->has($field['read_roles']);
    }

    /** @param array<string, mixed> $field */
    public function writable(array $field): bool
    {
        return !$field['given'] && $this->person->has($field['write_roles']) && $this->readable($field);
    }

    /**
     * Only the records this person may use for the operation. Each role gives its own part: its scope and its filter together.
     *
     * @template M of \Illuminate\Database\Eloquent\Model
     * @param Builder<M> $query
     * @return Builder<M>
     */
    public function limit(Builder $query, string $entity, string $operation): Builder
    {
        $e = Definition::entity($entity);
        $roles = array_intersect($e['access'][$operation], [...$this->person->roles, '*']);
        if ($operation === 'read') {  // a role that inherits the right to read can have a wider scope of its own
            $roles = array_unique([...$roles, ...array_filter($this->person->roles, fn ($r) => isset($e['scopes'][$r])
                && array_intersect(Definition::all()['roles'][$r]['includes'], $e['access']['read']))]);
        }
        return $query->where(function (Builder $any) use ($e, $roles, $operation): void {
            $any->whereRaw('1 = 0');
            foreach ($roles as $role) {
                $any->orWhere(function (Builder $q) use ($e, $role): void {
                    $q->whereRaw('1 = 1');  // an empty group would be left out, and with it the whole role
                    $scope = $e['scopes'][$role] ?? 'all';
                    if ($scope === 'own') {
                        $q->where('sys_owner', $this->person->id);
                    } elseif ($scope !== 'all') {
                        $q->whereIn('sys_org', $this->person->units($scope));
                    }
                    foreach ($e['filters'][$role] ?? [] as $c) {
                        Query::condition($q, $c, $this->person);
                    }
                });
            }
            if ($operation === 'read' && $e['workflow']) {  // whoever decides for somebody else must see what about
                Query::contains($any, 'sys_waiting', "|user:{$this->person->username}|", 'or');
            }
        });
    }
}
