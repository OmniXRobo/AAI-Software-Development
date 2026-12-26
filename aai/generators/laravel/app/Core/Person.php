<?php

declare(strict_types=1);

namespace App\Core;

use Illuminate\Support\Facades\DB;

/** Who is signed in, with every role that counts now. */
final class Person
{
    /** @param list<string> $roles roles in effect, with those they include @param list<string> $own roles given without a time limit */
    private function __construct(public readonly int $id, public readonly string $username, public readonly string $name, public readonly bool $admin,
        public readonly bool $mustChange, public readonly ?int $org, public readonly array $roles, public readonly array $own)
    {
    }

    public static function load(int $id): ?self
    {
        $u = DB::table('sys_users')->where('id', $id)->where('active', true)->first();
        if (!$u) {
            return null;
        }
        $all = $own = [];
        foreach (DB::table('sys_user_roles')->where('member', $id)->get() as $r) {
            $known = Definition::all()['roles'][$r->role] ?? null;
            if (!$known || ($r->valid_until !== null && $r->valid_until <= Definition::now())) {
                continue;
            }
            array_push($all, ...$known['includes']);
            if ($r->valid_until === null) {
                $own[] = $r->role;
            }
        }
        return new self((int) $u->id, $u->username, $u->name, (bool) $u->admin, (bool) $u->must_change, $u->org === null ? null : (int) $u->org,
            array_values(array_unique($all)), $own);
    }

    /** @param list<string> $permitted */
    public function has(array $permitted): bool
    {
        return in_array('*', $permitted, true) || array_intersect($permitted, $this->roles) !== [];
    }

    /** The units of the given kind to which this person belongs, with everything below. @return list<int> */
    public function units(string $kind): array
    {
        $rows = DB::table('sys_org')->get(['id', 'kind', 'parent'])->keyBy('id');
        $at = $this->org === null ? null : $rows->get($this->org);
        for ($i = 0; $at && $at->kind !== $kind && $i < 20; $i++) {
            $at = $at->parent === null ? null : $rows->get($at->parent);
        }
        if (!$at || $at->kind !== $kind) {
            return [];
        }
        $out = [(int) $at->id];
        for ($i = 0; $i < count($out); $i++) {
            foreach ($rows as $r) {
                if ($r->parent !== null && (int) $r->parent === $out[$i] && !in_array((int) $r->id, $out, true)) {
                    $out[] = (int) $r->id;
                }
            }
        }
        return $out;
    }
}
