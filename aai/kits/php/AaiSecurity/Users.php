<?php
namespace AaiSecurity;

/** Application accounts on PDO (prepared statements only). */
final class Users
{
    private string $dummy;

    public function __construct(private \PDO $db)
    {
        $db->setAttribute(\PDO::ATTR_ERRMODE, \PDO::ERRMODE_EXCEPTION);
        $db->exec('CREATE TABLE IF NOT EXISTS aai_users (username VARCHAR(100) PRIMARY KEY, password_hash VARCHAR(255)'
            . ' NOT NULL, role VARCHAR(50) NOT NULL, group_id VARCHAR(50), active INTEGER NOT NULL DEFAULT 1)');
        $this->dummy = Passwords::hash('not-a-real-password');
    }

    public function create(string $username, string $password, string $role, ?string $groupId = null): void
    {
        $this->db->prepare('DELETE FROM aai_users WHERE username = ?')->execute([$username]);
        $this->db->prepare('INSERT INTO aai_users (username, password_hash, role, group_id, active) VALUES (?,?,?,?,1)')
            ->execute([$username, Passwords::hash($password), $role, $groupId]);
    }

    public function authenticate(string $username, string $password): ?User
    {
        $st = $this->db->prepare('SELECT username, role, group_id, password_hash FROM aai_users WHERE username = ? AND active = 1');
        $st->execute([$username]);
        $row = $st->fetch(\PDO::FETCH_ASSOC);
        if (!$row) {
            Passwords::verify($password, $this->dummy); // same time for unknown users
            return null;
        }
        return Passwords::verify($password, $row['password_hash'])
            ? new User($row['username'], $row['role'], $row['group_id']) : null;
    }
}
