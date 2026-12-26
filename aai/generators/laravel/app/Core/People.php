<?php

declare(strict_types=1);

namespace App\Core;

use Illuminate\Support\Facades\DB;

/** Accounts, roles and units. Only an administrator; and nobody changes the own rights. */
final class People
{
    public function __construct(private Person $person)
    {
    }

    private function admin(): void
    {
        if (!$this->person->admin) {
            throw ApiError::forbidden();
        }
    }

    /** @param array<string, mixed> $changes */
    private function audited(string $what, ?int $id, string $action, array $changes = []): void
    {
        unset($changes['password']);
        DB::table('sys_audit')->insert(['at' => Definition::now(), 'username' => $this->person->username, 'entity' => $what, 'record_id' => $id, 'action' => $action,
            'changes' => json_encode((object) $changes, JSON_THROW_ON_ERROR | JSON_UNESCAPED_UNICODE)]);
    }

    /** @return list<array<string, mixed>> */
    public function users(): array
    {
        $this->admin();
        $roles = DB::table('sys_user_roles')->orderBy('id')->get()->groupBy('member');
        return DB::table('sys_users')->orderBy('username')->get()->map(fn ($u) => ['id' => (int) $u->id, 'username' => $u->username, 'name' => $u->name,
            'active' => (bool) $u->active, 'admin' => (bool) $u->admin, 'org' => $u->org === null ? null : (int) $u->org,
            'roles' => $roles->get($u->id, collect())->map(fn ($r) => ['role' => $r->role, 'until' => $r->valid_until === null ? null : str_replace(' ', 'T', $r->valid_until),
                'granted_by' => $r->granted_by])->values()->all()])->all();
    }

    /** @param array<string, mixed> $in @return list<array<string, mixed>> */
    public function save(?int $id, array $in): array
    {
        $this->admin();
        if ($id === $this->person->id) {
            throw ApiError::forbidden('Another administrator must change your account.');
        }
        $username = mb_strtolower(trim((string) ($in['username'] ?? '')));
        $errors = [];
        if ($id === null && (!preg_match('/^[a-z0-9][a-z0-9._-]{1,59}$/D', $username) || DB::table('sys_users')->where('username', $username)->exists())) {
            $errors['username'] = 'invalid';
        }
        if (trim((string) ($in['name'] ?? '')) === '' || mb_strlen((string) $in['name']) > 120) {
            $errors['name'] = 'required';
        }
        if (($in['org'] ?? null) !== null && !DB::table('sys_org')->where('id', $in['org'])->exists()) {
            $errors['org'] = 'not_found';
        }
        $roles = [];
        foreach ($in['roles'] ?? [] as $r) {
            try {
                $until = \App\Rules\RuleRuntime::canonical('datetime', $r['until'] ?? null);
            } catch (\InvalidArgumentException) {
                $errors['roles'] = 'invalid';
                continue;
            }
            if (!isset(Definition::all()['roles'][$r['role'] ?? ''])) {
                $errors['roles'] = 'unknown';
                continue;
            }
            $roles[$r['role']] = ['role' => $r['role'], 'valid_until' => $until === null ? null : str_replace('T', ' ', $until), 'granted_by' => $this->person->username];
        }
        if ($errors) {
            throw new ApiError(422, 'validation', 'Some values are not valid.', $errors);
        }
        $row = ['name' => trim($in['name']), 'org' => $in['org'] ?? null, 'active' => (bool) ($in['active'] ?? true), 'admin' => (bool) ($in['admin'] ?? false)];
        if ($id === null || ($in['password'] ?? '') !== '') {
            $name = $id === null ? $username : (string) DB::table('sys_users')->where('id', $id)->value('username');
            Auth::good((string) ($in['password'] ?? ''), $name);
            $row += ['password' => Auth::hash($in['password']), 'must_change' => (bool) ($in['must_change'] ?? true)];
        }
        Definition::transaction(function () use (&$id, $row, $username, $roles, $in): void {
            $new = $id === null;
            if ($new) {
                $id = (int) DB::table('sys_users')->insertGetId($row + ['username' => $username, 'failures' => 0]);
            } elseif (!DB::table('sys_users')->where('id', $id)->exists()) {
                throw ApiError::notFound();
            } else {
                DB::table('sys_users')->where('id', $id)->update($row);
                DB::table('sys_user_roles')->where('member', $id)->delete();
                if (isset($row['password']) || !$row['active']) {
                    DB::table('sys_sessions')->where('member', $id)->delete();
                }
            }
            foreach ($roles as $r) {
                DB::table('sys_user_roles')->insert($r + ['member' => $id]);
            }
            $this->audited('sys_users', $id, $new ? 'create' : 'update', ['name' => $row['name'], 'active' => $row['active'], 'admin' => $row['admin'], 'org' => $row['org'],
                'roles' => array_values($roles)]);
        });
        return $this->users();
    }

    /** While somebody is away, another person has the same roles until a given time. @return array<string, mixed> */
    public function substitute(string $username, string $until): array
    {
        $other = DB::table('sys_users')->where('username', $username)->where('active', true)->first();
        try {
            $until = str_replace('T', ' ', (string) \App\Rules\RuleRuntime::canonical('datetime', $until));
        } catch (\InvalidArgumentException) {
            $until = '';
        }
        if (!$other || (int) $other->id === $this->person->id || $until <= Definition::now() || $until > gmdate('Y-m-d H:i:s', time() + 90 * 86400)) {
            throw new ApiError(422, 'validation', 'Name another person and a time within the next 90 days.', [$other ? 'until' : 'username' => 'invalid']);
        }
        foreach ($this->person->own as $role) {
            DB::table('sys_user_roles')->insert(['member' => $other->id, 'role' => $role, 'valid_until' => $until, 'granted_by' => $this->person->username]);
        }
        $this->audited('sys_users', (int) $other->id, 'substitute', ['roles' => $this->person->own, 'until' => $until]);
        return ['roles' => $this->person->own, 'until' => str_replace(' ', 'T', $until)];
    }

    /** @return list<array<string, mixed>> */
    public function units(): array
    {
        return DB::table('sys_org')->orderBy('code')->get()->map(fn ($o) => ['id' => (int) $o->id, 'kind' => $o->kind, 'code' => $o->code, 'name' => $o->name,
            'name_ar' => $o->name_ar ?? '', 'parent' => $o->parent === null ? null : (int) $o->parent])->all();
    }

    /** @param array<string, mixed> $in @return list<array<string, mixed>> */
    public function saveUnit(?int $id, array $in): array
    {
        $this->admin();
        $above = ['company' => [null], 'branch' => ['company'], 'department' => ['company', 'branch']][$in['kind'] ?? ''] ?? null;
        $parent = $in['parent'] ?? null;
        $kind = $parent === null ? null : DB::table('sys_org')->where('id', $parent)->value('kind');
        $code = trim((string) ($in['code'] ?? ''));
        $name = trim((string) ($in['name'] ?? ''));
        $errors = array_filter(['kind' => $above === null ? 'invalid' : '', 'parent' => $above !== null && !in_array($kind, $above, true) ? 'invalid' : '',
            'code' => $code === '' || mb_strlen($code) > 30 || DB::table('sys_org')->where('code', $code)->when($id, fn ($q) => $q->where('id', '<>', $id))->exists() ? 'invalid' : '',
            'name' => $name === '' || mb_strlen($name) > 120 ? 'invalid' : '']);
        if ($errors) {
            throw new ApiError(422, 'validation', 'Some values are not valid.', $errors);
        }
        $row = ['kind' => $in['kind'], 'code' => $code, 'name' => $name, 'name_ar' => $in['name_ar'] ?? null, 'parent' => $parent];
        if ($id === null) {
            $id = (int) DB::table('sys_org')->insertGetId($row);
        } elseif (DB::table('sys_org')->where('id', $id)->value('kind') !== $in['kind']) {
            throw new ApiError(422, 'validation', 'The kind of a unit stays.', ['kind' => 'invalid']);
        } else {
            DB::table('sys_org')->where('id', $id)->update($row);
        }
        $this->audited('sys_org', $id, 'save', $row);
        return $this->units();
    }

    /** @return array<string, mixed> */
    public function audit(int $page): array
    {
        $this->admin();
        $rows = DB::table('sys_audit')->orderByDesc('id')->offset((max(1, $page) - 1) * 100)->limit(100)->get(['id', 'at', 'username', 'entity', 'record_id', 'action']);
        return ['total' => DB::table('sys_audit')->count(), 'items' => $rows->map(fn ($a) => ['id' => (int) $a->id, 'at' => str_replace(' ', 'T', $a->at), 'username' => $a->username,
            'entity' => $a->entity, 'record_id' => $a->record_id === null ? null : (int) $a->record_id, 'action' => $a->action])->all()];
    }
}
