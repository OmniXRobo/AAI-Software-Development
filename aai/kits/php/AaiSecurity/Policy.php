<?php
namespace AaiSecurity;

/** Server-side authorisation: role permissions, record owner, group, separation of duties. */
final class Policy
{
    /** @param array<string, string[]> $permissions role => permissions ('*' = all) */
    public function __construct(private array $permissions) {}

    public function allowed(?User $u, string $permission): bool
    {
        if ($u === null) {
            return false;
        }
        $p = $this->permissions[$u->role] ?? [];
        return in_array('*', $p, true) || in_array($permission, $p, true)
            || in_array(explode('.', $permission)[0] . '.*', $p, true);
    }

    /** 401 when not signed in, 403 when not allowed: call http() on the exception code in the front controller. */
    public function require(?User $u, string $permission): void
    {
        if ($u === null) {
            throw new AccessDenied('Sign in first', 401);
        }
        if (!$this->allowed($u, $permission)) {
            throw new AccessDenied("{$u->role} may not {$permission}", 403);
        }
    }

    public function checkOwner(User $u, ?string $owner, ?string $permissionAny = null): void
    {
        if ($owner === $u->username || ($permissionAny && $this->allowed($u, $permissionAny))) {
            return;
        }
        throw new AccessDenied("{$u->username} may not access a record owned by {$owner}", 403);
    }

    public function checkGroup(User $u, ?string $groupId, ?string $permissionAny = null): void
    {
        if (($groupId !== null && $groupId === $u->groupId) || ($permissionAny && $this->allowed($u, $permissionAny))) {
            return;
        }
        throw new AccessDenied("{$u->username} is not in group {$groupId}", 403);
    }

    public function checkNotCreator(User $u, ?string $creator, string $action): void
    {
        if ($creator !== null && $creator === $u->username) {
            throw new AccessDenied("{$u->username} created this record and cannot {$action} it (separation of duties)", 403);
        }
    }
}
