<?php
declare(strict_types=1);

namespace App;

use AaiSecurity\{AccessDenied, Audit, Policy, Sessions, User, Users};

/** Answers one request. Every route names the permission it needs. */
final class App
{
    private const PERMISSIONS = ['editor' => ['items.view', 'items.edit'], 'viewer' => ['items.view']];

    private Users $users;
    private Sessions $sessions;
    private Policy $policy;
    private Audit $audit;
    private Items $items;

    public function __construct(private \PDO $db)
    {
        $this->users = new Users($db);
        $this->sessions = new Sessions($db);
        $this->policy = new Policy(self::PERMISSIONS);
        $this->audit = new Audit($db);
        $this->items = new Items($db);
        if (in_array(getenv('APP_ENV'), ['dev', 'test'], true)) { // test accounts never exist in production
            foreach (['erin' => 'editor', 'victor' => 'viewer'] as $name => $role) {
                if ($this->users->authenticate($name, "$name-test-1") === null) {
                    $this->users->create($name, "$name-test-1", $role);
                }
            }
        }
    }

    /** @return array{int, mixed, array<string, string>} status, data, headers */
    public function handle(string $method, string $path, array $query, mixed $body, ?string $token, bool $https = false): array
    {
        try {
            $user = $this->sessions->get($token);
            $id = preg_match('#^/api/items/(\d{1,15})$#', $path, $m) ? (int) $m[1] : null;
            $route = $id === null ? "$method $path" : "$method /api/items/{id}";
            return match ($route) {
                'GET /health' => [200, ['status' => $this->db->query('SELECT 1')->fetchColumn() ? 'ok' : 'error'], []],
                'POST /auth/login' => $this->login($body, $https),
                'POST /auth/logout' => $this->logout($token),
                'GET /api/me' => $user ? [200, ['username' => $user->username, 'role' => $user->role, 'can_edit' => $this->policy->allowed($user, 'items.edit')], []]
                    : throw new AccessDenied('Sign in first', 401),
                'GET /api/items' => $this->allowed($user, 'items.view', fn () => [200, $this->items->search((string) ($query['q'] ?? '')), []]),
                'POST /api/items' => $this->allowed($user, 'items.edit', fn () => [201, $this->logged($user, 'item.add', $this->items->save($body)), []]),
                'PUT /api/items/{id}' => $this->allowed($user, 'items.edit', fn () => [200, $this->logged($user, 'item.change', $this->items->save($body, $id)), []]),
                'DELETE /api/items/{id}' => $this->allowed($user, 'items.edit', function () use ($user, $id) {
                    $this->items->delete($id);
                    $this->audit->log($user->username, 'item.delete', "item:$id");
                    return [204, null, []];
                }),
                default => [404, ['error' => 'There is no such page'], []],
            };
        } catch (AccessDenied | Refused $e) {
            return [$e->getCode() ?: 403, ['error' => $e->getMessage()], []];
        }
    }

    private function allowed(?User $user, string $permission, callable $work): array
    {
        $this->policy->require($user, $permission);
        return $work();
    }

    private function logged(User $user, string $action, array $item): array
    {
        $this->audit->log($user->username, $action, "item:{$item['id']}");
        return $item;
    }

    private function login(mixed $body, bool $https): array
    {
        $read = fn (string $key): string => is_array($body) && is_string($body[$key] ?? null) ? $body[$key] : '';
        $user = $this->users->authenticate($read('username'), $read('password'));
        if ($user === null) {
            return [401, ['error' => 'Wrong username or password'], []];
        }
        $token = $this->sessions->create($user);
        return [200, ['access_token' => $token, 'role' => $user->role],
            ['Set-Cookie' => "aai_session=$token; Path=/; HttpOnly; SameSite=Strict" . ($https ? '; Secure' : '')]];
    }

    private function logout(?string $token): array
    {
        if ($token !== null) {
            $this->sessions->revoke($token);
        }
        return [200, ['ok' => true], ['Set-Cookie' => 'aai_session=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0']];
    }
}
