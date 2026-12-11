<?php
namespace AaiSecurity;

/** Server-side sessions: random tokens stored as SHA-256, sliding expiry, revoked at logout. */
final class Sessions
{
    public function __construct(private \PDO $db, private int $seconds = 1800)
    {
        $db->exec('CREATE TABLE IF NOT EXISTS aai_sessions (token_hash CHAR(64) PRIMARY KEY, username VARCHAR(100) NOT NULL,'
            . ' role VARCHAR(50) NOT NULL, group_id VARCHAR(50), expires INTEGER NOT NULL)');
    }

    public function create(User $u): string
    {
        $token = bin2hex(random_bytes(32));
        $this->db->prepare('INSERT INTO aai_sessions VALUES (?,?,?,?,?)')
            ->execute([hash('sha256', $token), $u->username, $u->role, $u->groupId, time() + $this->seconds]);
        return $token;
    }

    public function get(?string $token): ?User
    {
        if (!$token) {
            return null;
        }
        $h = hash('sha256', $token);
        $st = $this->db->prepare('SELECT username, role, group_id, expires FROM aai_sessions WHERE token_hash = ?');
        $st->execute([$h]);
        $row = $st->fetch(\PDO::FETCH_ASSOC);
        if (!$row) {
            return null;
        }
        if ((int)$row['expires'] < time()) {
            $this->revoke($token);
            return null;
        }
        $this->db->prepare('UPDATE aai_sessions SET expires = ? WHERE token_hash = ?')->execute([time() + $this->seconds, $h]);
        return new User($row['username'], $row['role'], $row['group_id']);
    }

    public function revoke(string $token): void
    {
        $this->db->prepare('DELETE FROM aai_sessions WHERE token_hash = ?')->execute([hash('sha256', $token)]);
    }

    /** Bearer header or the aai_session cookie. */
    public static function tokenFromRequest(array $server, array $cookies): ?string
    {
        $auth = $server['HTTP_AUTHORIZATION'] ?? '';
        if (stripos($auth, 'Bearer ') === 0) {
            return trim(substr($auth, 7));
        }
        return $cookies['aai_session'] ?? null;
    }
}
